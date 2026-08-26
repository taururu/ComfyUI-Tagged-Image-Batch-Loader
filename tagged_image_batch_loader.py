import base64
import csv
import io
import json
import os
import random
import re
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9 fallback
    ZoneInfo = None

try:
    from aiohttp import web
    from server import PromptServer
    _SERVER_AVAILABLE = True
except Exception:
    _SERVER_AVAILABLE = False


# コメント行の判定に使う接頭辞
COMMENT_PREFIXES = ("#", ";", "//")

# ファイル名に使えない禁止文字
INVALID_FILENAME_CHARS = r'<>:"/\\|?*'


def _is_comment_line(stripped_line):
    """行頭の空白を除いた文字列がコメント接頭辞で始まるか判定する。"""
    for prefix in COMMENT_PREFIXES:
        if stripped_line.startswith(prefix):
            return True
    return False


def _read_text_with_fallback(path):
    """UTF-8（BOM付き含む）で読めなければ Shift-JIS (cp932) として読み直す。

    Windows で作成した日本語タグ入り CSV は cp932 保存になっていることが多いため。
    """
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp932")


def _parse_csv(csv_path, dedupe_tags):
    """CSVを読み込み、有効なエントリのリストを返す。

    各エントリは dict: {"filename": str, "tags": [str, ...], "line_no": int}
    """
    entries = []

    text = _read_text_with_fallback(csv_path)
    with io.StringIO(text, newline="") as f:
        reader = csv.reader(f)
        for line_no, row in enumerate(reader, start=1):
            # 完全な空行はスキップ
            if not row:
                continue

            # コメント判定は最初のセルの行頭空白を除いた文字列で行う
            first_cell = row[0].strip()
            if first_cell == "":
                # 1列目が空＝有効なファイル名がない。
                # ただし全セルが空ならただの空行扱いでスキップする。
                if all(cell.strip() == "" for cell in row):
                    continue
                raise ValueError(
                    "Invalid CSV at line {}: filename is empty.".format(line_no)
                )

            if _is_comment_line(first_cell):
                continue

            filename = first_cell
            raw_tags = [cell.strip() for cell in row[1:]]
            # 空のタグは無視する
            tags = [t for t in raw_tags if t != ""]

            if dedupe_tags:
                seen = set()
                deduped = []
                for t in tags:
                    if t not in seen:
                        seen.add(t)
                        deduped.append(t)
                tags = deduped

            entries.append(
                {"filename": filename, "tags": tags, "line_no": line_no}
            )

    return entries


def _resolve_safe_image_path(base_path, filename, line_no):
    """画像パスを解決し、base_path 配下にあることを確認する。"""
    image_path = (base_path / filename).resolve()
    try:
        image_path.relative_to(base_path)
    except ValueError:
        raise ValueError(
            "Unsafe path at line {}: {} is outside {}".format(
                line_no, filename, base_path
            )
        )
    return image_path


def _sanitize_filename_part(text):
    """ファイル名に使う1要素を安全化する。

    - 前後空白を削除
    - 禁止文字・改行・タブを `_` に置換
    - 連続する `_` を1つにまとめる
    - 空になったら空文字を返す（呼び出し側でスキップ）
    """
    if text is None:
        return ""
    text = text.strip()
    if text == "":
        return ""
    # 禁止文字を `_` に置換
    text = re.sub("[{}]".format(re.escape(INVALID_FILENAME_CHARS)), "_", text)
    # 改行・タブなどの空白文字を `_` に置換
    text = re.sub(r"\s", "_", text)
    # 連続する `_` を1つにまとめる
    text = re.sub(r"_+", "_", text)
    # 前後の `_` は削る
    text = text.strip("_")
    return text


def _get_now(timezone):
    """指定タイムゾーンの現在時刻を返す。失敗時はローカル時刻にフォールバック。"""
    if ZoneInfo is not None and timezone:
        try:
            return datetime.now(ZoneInfo(timezone))
        except Exception as e:
            print(
                "[TaggedImageBatchLoader] Invalid timezone '{}': {}. "
                "Falling back to local time.".format(timezone, e)
            )
    return datetime.now()


def _make_thumb_b64(path, size=(96, 96)):
    """画像を最大 size にリサイズして JPEG base64 文字列で返す。失敗時は None。"""
    try:
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail(size, Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=75)
            return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


if _SERVER_AVAILABLE:
    @PromptServer.instance.routes.get("/taururu/batch_loader/preview")
    async def batch_loader_preview(request):
        path         = request.rel_url.query.get("path", "")
        csv_filename = request.rel_url.query.get("csv_filename", "image_tags.csv")

        try:
            base_path = Path(path).resolve()
            if not base_path.exists():
                return web.json_response(
                    {"error": "Path does not exist: {}".format(base_path)}, status=400
                )
            csv_path = base_path / csv_filename
            if not csv_path.exists():
                return web.json_response(
                    {"error": "CSV not found: {}".format(csv_path)}, status=400
                )
            entries = _parse_csv(str(csv_path), dedupe_tags=True)
        except Exception as e:
            return web.json_response({"error": str(e)}, status=500)

        result = []
        for entry in entries:
            try:
                image_path = _resolve_safe_image_path(
                    base_path, entry["filename"], entry["line_no"]
                )
            except ValueError:
                continue

            main_exists = image_path.exists()

            result.append({
                "filename":    entry["filename"],
                "main_exists": main_exists,
                "main_thumb":  _make_thumb_b64(image_path) if main_exists else None,
                "tags":        entry["tags"],
            })

        return web.json_response(result)


def _snapshot_key_base(path, csv_filename, mode, seed, index, label, dedupe_tags):
    """スナップショットを識別する入力シグネチャを作る（モジュール共有用）。

    seed を含めるため、ランダムモードで control_after_generate を
    randomize にしていると、キュー1件ごとに固有のキーになる。
    非文字列（他ノード接続時）でも安全にキー化できるよう str() で正規化する。
    """
    try:
        base = str(Path(path).resolve())
    except Exception:
        base = str(path)
    return (
        base,
        str(csv_filename),
        str(mode),
        str(seed),
        str(index),
        str(label),
        bool(dedupe_tags),
    )


def _store_snapshot_to(snapshots_dict, max_snapshots, key, entries):
    """スナップショットを保存し、上限を超えたら古いものから破棄する（モジュール共有用）。"""
    if key in snapshots_dict:
        del snapshots_dict[key]
    snapshots_dict[key] = entries
    while len(snapshots_dict) > max_snapshots:
        oldest = next(iter(snapshots_dict))
        del snapshots_dict[oldest]


def _select_shuffled_incremental_index(state_dict, state_key, n, signature, seed):
    """shuffled_incremental モード用のインデックス選択（モジュール共有用）。

    有効なファイルの並び（signature）が前回と変わっていたら、CSVの差し替えや
    excluded_files の変更とみなして新しいラウンド（シャッフルし直し）を開始する。
    そうでなければ、同じラウンドの順列を先頭から順に消化し、
    使い切ったら次のラウンドとして自動的に再シャッフルする。
    これにより「N件を1回ずつランダムな順序で使い切ってから次の周へ」という
    挙動になる。
    """
    state = state_dict.get(state_key)
    same_signature = state is not None and state.get("signature") == signature

    if same_signature:
        permutation = state["permutation"]
        pos = state["pos"]
        round_no = state["round"]
    else:
        permutation = None
        pos = 0
        round_no = 0

    if permutation is None or pos >= len(permutation):
        if same_signature and permutation is not None:
            round_no += 1
        rng_seed = "|".join([str(seed), str(round_no)] + list(signature))
        rng = random.Random(rng_seed)
        permutation = list(range(n))
        rng.shuffle(permutation)
        pos = 0

    selected_index = permutation[pos]
    state_dict[state_key] = {
        "signature": signature,
        "permutation": permutation,
        "pos": pos + 1,
        "round": round_no,
    }
    return selected_index


class TaggedImageBatchLoader:
    # incremental_image モード用の内部カウンタ
    # key = f"{resolved_path}|{csv_filename}|{label}"
    COUNTERS = {}

    # shuffled_incremental モード用の内部状態
    # key = f"{resolved_path}|{csv_filename}|{label}"
    # value = {"signature", "permutation", "pos", "round"}
    SHUFFLE_STATE = {}

    # キュー投入時(VALIDATE_INPUTS)に撮ったCSVスナップショット。
    # key = 入力シグネチャ（path/csv/mode/seed/index/label/dedupe_tags）, value = entries
    # seedをキーに含めることで、ランダムモードではキューごとに固有スロットになり、
    # 実行時にキュー投入時点のCSV内容を確定して使える。
    _CSV_SNAPSHOTS = {}
    # スナップショットの最大保持数（古いものから破棄してメモリ肥大を防ぐ）
    _MAX_SNAPSHOTS = 1000

    @staticmethod
    def _snapshot_key(path, csv_filename, mode, seed, index, label, dedupe_tags):
        return _snapshot_key_base(
            path, csv_filename, mode, seed, index, label, dedupe_tags
        )

    @classmethod
    def _store_snapshot(cls, key, entries):
        _store_snapshot_to(cls._CSV_SNAPSHOTS, cls._MAX_SNAPSHOTS, key, entries)

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "path": ("STRING", {"default": "/workspace/images"}),
                "csv_filename": ("STRING", {"default": "image_tags.csv"}),
                "mode": (
                    ["random", "incremental_image", "shuffled_incremental", "single_image"],
                ),
                "seed": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 18446744073709551615,
                        "control_after_generate": True,
                    },
                ),
                "index": (
                    "INT",
                    {"default": 0, "min": 0, "max": 999999},
                ),
                "label": ("STRING", {"default": "default"}),
                "action_text": ("STRING", {"default": "Dance"}),
                "filename_tag_mode": (
                    ["all", "first_only", "first_two", "none"],
                ),
                "tag_separator": ("STRING", {"default": "_"}),
                "date_folder_format": ("STRING", {"default": "%Y%m%d"}),
                "datetime_format": ("STRING", {"default": "%Y%m%d-%H%M%S"}),
                "timezone": ("STRING", {"default": "Asia/Tokyo"}),
                "missing_file_policy": (
                    ["error", "skip"],
                ),
                "dedupe_tags": ("BOOLEAN", {"default": True}),
            },
            "optional": {
                "excluded_files": ("STRING", {"default": "[]"}),
            },
        }

    RETURN_TYPES = (
        "IMAGE",
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "STRING",
        "INT",
    )
    RETURN_NAMES = (
        "image",
        "filename_text",
        "filename_stem",
        "tag_1",
        "tag_2",
        "tags_text",
        "save_prefix",
        "filename_body",
        "selected_index",
    )
    FUNCTION = "load"
    CATEGORY = "taururu/Image"

    @classmethod
    def VALIDATE_INPUTS(cls, **kwargs):
        """キュー投入時に呼ばれる。パス/CSVの存在チェックとスナップショット保存を行う。

        ここはキュー投入時（実行前）に呼ばれるため、この時点でCSVを読み込んで
        スナップショットとして保存しておく。実行時の load() はこのスナップショットを
        使うので、投入後にCSVを差し替えても投入済みキューには影響しない。

        path/csv_filename が他ノードに接続されている場合は値が文字列でないため、
        isinstance チェックで非文字列ならスナップショット保存はスキップして True を返す。
        """
        path = kwargs.get("path")
        csv_filename = kwargs.get("csv_filename")

        if not isinstance(path, str) or not isinstance(csv_filename, str):
            return True

        try:
            base_path = Path(path).resolve()
            if not base_path.exists():
                return "Path does not exist: {}".format(base_path)
            csv_path = os.path.join(str(base_path), csv_filename)
            if not os.path.exists(csv_path):
                return "CSV file does not exist: {}".format(csv_path)

            # キュー投入時点のCSV内容を読み、スナップショットとして確定保存する
            dedupe_tags = kwargs.get("dedupe_tags", True)
            entries = _parse_csv(csv_path, dedupe_tags)
            key = cls._snapshot_key(
                path,
                csv_filename,
                kwargs.get("mode"),
                kwargs.get("seed"),
                kwargs.get("index"),
                kwargs.get("label"),
                dedupe_tags,
            )
            cls._store_snapshot(key, entries)
        except Exception as e:
            return str(e)
        return True

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # キャッシュで再実行が止まらないよう、毎回違う値を返して常に再実行させる
        return time.time()

    def _build_valid_entries(self, entries, base_path, missing_file_policy):
        """画像存在チェックを行い、有効なエントリだけを返す。"""
        valid = []
        for entry in entries:
            image_path = _resolve_safe_image_path(
                base_path, entry["filename"], entry["line_no"]
            )
            if not image_path.exists():
                if missing_file_policy == "error":
                    raise ValueError(
                        "Missing image file at line {}: {}".format(
                            entry["line_no"], image_path
                        )
                    )
                # skip の場合は候補から除外
                continue
            entry = dict(entry)
            entry["image_path"] = image_path
            valid.append(entry)
        return valid

    def load(
        self,
        path,
        csv_filename,
        mode,
        seed,
        index,
        label,
        action_text,
        filename_tag_mode,
        tag_separator,
        date_folder_format,
        datetime_format,
        timezone,
        missing_file_policy,
        dedupe_tags,
        excluded_files="[]",
    ):
        # --- パスとCSVの存在確認 ---
        base_path = Path(path).resolve()
        if not base_path.exists():
            raise ValueError("Path does not exist: {}".format(base_path))

        csv_path = os.path.join(str(base_path), csv_filename)
        if not os.path.exists(csv_path):
            raise ValueError("CSV file does not exist: {}".format(csv_path))

        # --- CSV読み込み（キュー投入時のスナップショットを使う）---
        # VALIDATE_INPUTS がキュー投入時に保存したスナップショットを取り出す。
        # これにより、投入後にCSVを差し替えても投入済みキューには影響しない。
        # スナップショットが無い場合（VALIDATE_INPUTS未経由など）はディスクから読む。
        key = self._snapshot_key(
            path, csv_filename, mode, seed, index, label, dedupe_tags
        )
        entries = self._CSV_SNAPSHOTS.get(key)
        if entries is None:
            entries = _parse_csv(csv_path, dedupe_tags)
        if not entries:
            raise ValueError(
                "No valid entries found in CSV: {}".format(csv_path)
            )

        # --- excluded_files でエントリを絞り込む ---
        try:
            excluded = set(json.loads(excluded_files)) if excluded_files.strip() else set()
        except Exception:
            excluded = set()
        if excluded:
            entries = [e for e in entries if e["filename"] not in excluded]
        if not entries:
            raise ValueError(
                "No entries remain after excluded_files filter."
            )

        # --- 画像存在チェック ---
        valid_entries = self._build_valid_entries(
            entries, base_path, missing_file_policy
        )
        if not valid_entries:
            raise ValueError(
                "No existing image files found in CSV: {}".format(csv_path)
            )

        n = len(valid_entries)

        # --- modeごとの選択 ---
        if mode == "random":
            rng = random.Random(seed)
            selected_index = rng.randrange(n)
        elif mode == "single_image":
            selected_index = index % n
        elif mode == "incremental_image":
            counter_key = "{}|{}|{}".format(str(base_path), csv_filename, label)
            if counter_key not in self.COUNTERS:
                # 初回は index を開始位置とする
                selected_index = index % n
                self.COUNTERS[counter_key] = selected_index
            else:
                selected_index = (self.COUNTERS[counter_key] + 1) % n
                self.COUNTERS[counter_key] = selected_index
        elif mode == "shuffled_incremental":
            counter_key = "{}|{}|{}".format(str(base_path), csv_filename, label)
            signature = tuple(e["filename"] for e in valid_entries)
            selected_index = _select_shuffled_incremental_index(
                self.SHUFFLE_STATE, counter_key, n, signature, seed
            )
        else:
            raise ValueError("Unknown mode: {}".format(mode))

        selected = valid_entries[selected_index]
        image_path = selected["image_path"]
        tags = selected["tags"]

        # --- 画像読み込み ---
        try:
            img = Image.open(image_path)
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
        except Exception as e:
            raise ValueError(
                "Failed to open image at line {}: {} ({})".format(
                    selected["line_no"], image_path, e
                )
            )

        arr = np.array(img).astype(np.float32) / 255.0
        tensor = torch.from_numpy(arr)[None,]

        # --- 出力テキスト ---
        filename_text = selected["filename"]
        filename_stem = Path(selected["filename"]).stem
        tag_1 = tags[0] if len(tags) >= 1 else ""
        tag_2 = tags[1] if len(tags) >= 2 else ""
        tags_text = tag_separator.join(tags) if tags else ""

        # --- save_prefix 生成 ---
        save_prefix, filename_body = self._build_save_prefix(
            tags=tags,
            action_text=action_text,
            filename_tag_mode=filename_tag_mode,
            tag_separator=tag_separator,
            date_folder_format=date_folder_format,
            datetime_format=datetime_format,
            timezone=timezone,
        )

        return (
            tensor,
            filename_text,
            filename_stem,
            tag_1,
            tag_2,
            tags_text,
            save_prefix,
            filename_body,
            selected_index,
        )

    def _build_save_prefix(
        self,
        tags,
        action_text,
        filename_tag_mode,
        tag_separator,
        date_folder_format,
        datetime_format,
        timezone,
    ):
        now = _get_now(timezone)
        date_folder = now.strftime(date_folder_format)
        datetime_str = now.strftime(datetime_format)

        # filename_tag_mode に応じて使うタグを決める
        if filename_tag_mode == "all":
            used_tags = list(tags)
        elif filename_tag_mode == "first_only":
            used_tags = tags[:1]
        elif filename_tag_mode == "first_two":
            used_tags = tags[:2]
        elif filename_tag_mode == "none":
            used_tags = []
        else:
            used_tags = list(tags)

        # filename_body の構成要素を順に組み立てる
        parts = []
        for t in used_tags:
            parts.append(t)
        if action_text:
            parts.append(action_text)
        parts.append(datetime_str)

        # 各要素を安全化し、空になったものはスキップ
        safe_parts = []
        for p in parts:
            safe = _sanitize_filename_part(p)
            if safe != "":
                safe_parts.append(safe)

        filename_body = tag_separator.join(safe_parts)

        # date_folder も安全化（区切りの / は残す必要があるため要素単位で処理）
        safe_date_folder = _sanitize_filename_part(date_folder)

        if safe_date_folder:
            save_prefix = "{}/{}".format(safe_date_folder, filename_body)
        else:
            save_prefix = filename_body
        return save_prefix, filename_body
