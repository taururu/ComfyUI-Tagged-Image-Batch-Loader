import json
import os
import random
import re
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps

from .tagged_image_batch_loader import (
    _get_now,
    _make_thumb_b64,
    _parse_csv,
    _resolve_safe_image_path,
    _sanitize_filename_part,
    _select_shuffled_incremental_index,
    _snapshot_key_base,
    _store_snapshot_to,
)

try:
    from aiohttp import web
    from server import PromptServer
    _SERVER_AVAILABLE = True
except Exception:
    _SERVER_AVAILABLE = False


if _SERVER_AVAILABLE:
    @PromptServer.instance.routes.get("/taururu/loader/preview")
    async def tagged_image_loader_preview(request):
        path             = request.rel_url.query.get("path", "")
        csv_filename     = request.rel_url.query.get("csv_filename", "image_tags.csv")
        secondary_suffix = request.rel_url.query.get("secondary_suffix", "_l")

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

            stem = image_path.stem
            ext  = image_path.suffix
            secondary_filename = "{}{}{}".format(stem, secondary_suffix, ext)
            secondary_path = base_path / secondary_filename

            main_exists      = image_path.exists()
            secondary_exists = secondary_path.exists()

            result.append({
                "filename":           entry["filename"],
                "secondary_filename": secondary_filename,
                "main_exists":        main_exists,
                "secondary_exists":   secondary_exists,
                "main_thumb":         _make_thumb_b64(image_path)     if main_exists      else None,
                "secondary_thumb":    _make_thumb_b64(secondary_path) if secondary_exists else None,
                "tags":               entry["tags"],
            })

        return web.json_response(result)


class TaggedImageLoader:
    """single / dual / through の3モードを切り替えて使える統合ローダー。

    - single:  CSVから1枚選んで読み込む（Tagged Image Batch Loaderと同等）。
               image_secondary にはメイン画像がそのまま複製出力される。
    - dual:    CSVから1枚選び、suffix付きのサブ画像も同時に読み込む
               （Tagged Image Dual Loaderと同等）。
    - ab_random: Aグループ（csv_filename、タグ付き・従来の動き）から1枚、
               Bグループ（csv_filename_b、ファイル名のみ）からランダムに1枚選び、
               それぞれ image / image_secondary として出力する。
    - through: CSVを使わず、image_in / tags_in に接続した外部の画像・タグ文字列を
               そのまま使う。ファイル名生成（save_prefix / filename_body）だけを
               タグ入力から行いたい場合に使う。
    """

    COUNTERS = {}
    SHUFFLE_STATE = {}
    _CSV_SNAPSHOTS = {}
    _MAX_SNAPSHOTS = 1000

    @classmethod
    def _snapshot_key(cls, path, csv_filename, mode, seed, index, label, dedupe_tags):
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
                "loader_mode": (["single", "dual", "through", "ab_random"],),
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
                "secondary_suffix": ("STRING", {"default": "_l"}),
                "missing_secondary_policy": (
                    ["use_main", "skip", "error"],
                ),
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
                "image_in": ("IMAGE",),
                "image_secondary_in": ("IMAGE",),
                "tags_in": ("STRING", {"default": "", "multiline": False}),
                "csv_filename_b": ("STRING", {"default": "image_B.csv"}),
                "path_b": ("STRING", {"default": ""}),
                "filename_format": (
                    "STRING",
                    {"default": "{tag}_{action}_{datetime}"},
                ),
            },
        }

    RETURN_TYPES = (
        "IMAGE",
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
        "image_secondary",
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
        # through モードは CSV を使わないため、パス/CSVの検証は不要
        if kwargs.get("loader_mode") == "through":
            return True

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

            if kwargs.get("loader_mode") == "ab_random":
                base_b = cls._resolve_base_b(base_path, kwargs.get("path_b"))
                if not base_b.exists():
                    return "Path (group B) does not exist: {}".format(base_b)
                csv_b = os.path.join(str(base_b), kwargs.get("csv_filename_b") or "image_B.csv")
                if not os.path.exists(csv_b):
                    return "CSV file (group B) does not exist: {}".format(csv_b)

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
        return time.time()

    def _build_valid_entries(
        self,
        entries,
        base_path,
        missing_file_policy,
        loader_mode,
        secondary_suffix,
        missing_secondary_policy,
    ):
        """画像存在チェックを行い、有効なエントリだけを返す。

        loader_mode == "dual" のときだけサブ画像の探索・存在チェックを行う。
        """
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
                continue

            secondary_path = None
            if loader_mode == "dual":
                stem = image_path.stem
                ext = image_path.suffix
                secondary_filename = "{}{}{}".format(stem, secondary_suffix, ext)
                candidate = image_path.parent / secondary_filename

                if candidate.exists():
                    secondary_path = candidate
                else:
                    if missing_secondary_policy == "error":
                        raise ValueError(
                            "Missing secondary image at line {}: {}".format(
                                entry["line_no"], candidate
                            )
                        )
                    elif missing_secondary_policy == "skip":
                        continue
                    # use_main: secondary_path は None のままメイン画像で代用

            entry = dict(entry)
            entry["image_path"] = image_path
            entry["secondary_path"] = secondary_path
            valid.append(entry)
        return valid

    def load(
        self,
        loader_mode,
        path,
        csv_filename,
        mode,
        seed,
        index,
        label,
        secondary_suffix,
        missing_secondary_policy,
        action_text,
        filename_tag_mode,
        tag_separator,
        date_folder_format,
        datetime_format,
        timezone,
        missing_file_policy,
        dedupe_tags,
        excluded_files="[]",
        image_in=None,
        image_secondary_in=None,
        tags_in="",
        csv_filename_b="image_B.csv",
        path_b="",
        filename_format="{tag}_{action}_{datetime}",
    ):
        if loader_mode == "through":
            if image_in is None:
                raise ValueError(
                    "loader_mode='through' requires image_in to be connected."
                )
            tensor = image_in
            tensor_secondary = (
                image_secondary_in if image_secondary_in is not None else image_in
            )

            raw_tags = [t.strip() for t in tags_in.split(",")] if tags_in else []
            tags = [t for t in raw_tags if t != ""]
            if dedupe_tags:
                seen = set()
                deduped = []
                for t in tags:
                    if t not in seen:
                        seen.add(t)
                        deduped.append(t)
                tags = deduped

            filename_text = ""
            filename_stem = ""
            selected_index = 0
        else:
            # --- パスとCSVの存在確認 ---
            base_path = Path(path).resolve()
            if not base_path.exists():
                raise ValueError("Path does not exist: {}".format(base_path))

            csv_path = os.path.join(str(base_path), csv_filename)
            if not os.path.exists(csv_path):
                raise ValueError("CSV file does not exist: {}".format(csv_path))

            # --- CSV読み込み（キュー投入時のスナップショットを使う）---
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
                excluded = (
                    set(json.loads(excluded_files)) if excluded_files.strip() else set()
                )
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
                entries,
                base_path,
                missing_file_policy,
                loader_mode,
                secondary_suffix,
                missing_secondary_policy,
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
            secondary_path = selected["secondary_path"]
            tags = selected["tags"]

            tensor = self._load_image_tensor(image_path, selected["line_no"])

            if loader_mode == "dual" and secondary_path is not None:
                tensor_secondary = self._load_image_tensor(
                    secondary_path, selected["line_no"]
                )
            elif loader_mode == "ab_random":
                tensor_secondary = self._load_group_b_tensor(
                    base_path, path_b, csv_filename_b, seed, missing_file_policy
                )
            else:
                # single モード、または dual で use_main のときはメイン画像を複製
                tensor_secondary = tensor

            filename_text = selected["filename"]
            filename_stem = Path(selected["filename"]).stem

        tag_1 = tags[0] if len(tags) >= 1 else ""
        tag_2 = tags[1] if len(tags) >= 2 else ""
        tags_text = tag_separator.join(tags) if tags else ""

        save_prefix, filename_body = self._build_save_prefix(
            tags=tags,
            action_text=action_text,
            filename_tag_mode=filename_tag_mode,
            tag_separator=tag_separator,
            date_folder_format=date_folder_format,
            datetime_format=datetime_format,
            timezone=timezone,
            filename_format=filename_format,
        )

        return (
            tensor,
            tensor_secondary,
            filename_text,
            filename_stem,
            tag_1,
            tag_2,
            tags_text,
            save_prefix,
            filename_body,
            selected_index,
        )

    @staticmethod
    def _resolve_base_b(base_path, path_b):
        """path_b が空・null・none ならAと同じフォルダ、それ以外は指定フォルダ。"""
        if not isinstance(path_b, str) or path_b.strip().lower() in ("", "null", "none"):
            return base_path
        return Path(path_b.strip()).resolve()

    def _load_group_b_tensor(self, base_path, path_b, csv_filename_b, seed, missing_file_policy):
        """Bグループ用CSV（ファイル名のみ）からランダムに1枚選んで読み込む。

        Aとは独立した乱数列にするため、seedに "B" を付けて別のRandomを使う。
        """
        base_path = self._resolve_base_b(base_path, path_b)
        if not base_path.exists():
            raise ValueError("Path (group B) does not exist: {}".format(base_path))
        csv_path_b = os.path.join(str(base_path), csv_filename_b)
        if not os.path.exists(csv_path_b):
            raise ValueError("CSV file (group B) does not exist: {}".format(csv_path_b))

        entries_b = _parse_csv(csv_path_b, dedupe_tags=True)
        valid_b = []
        for entry in entries_b:
            image_path = _resolve_safe_image_path(
                base_path, entry["filename"], entry["line_no"]
            )
            if not image_path.exists():
                if missing_file_policy == "error":
                    raise ValueError(
                        "Missing image file (group B) at line {}: {}".format(
                            entry["line_no"], image_path
                        )
                    )
                continue
            valid_b.append((image_path, entry["line_no"]))
        if not valid_b:
            raise ValueError(
                "No existing image files found in CSV (group B): {}".format(csv_path_b)
            )

        rng = random.Random("B:{}".format(seed))
        image_path, line_no = valid_b[rng.randrange(len(valid_b))]
        return self._load_image_tensor(image_path, line_no)

    def _load_image_tensor(self, image_path, line_no):
        try:
            img = Image.open(image_path)
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
        except Exception as e:
            raise ValueError(
                "Failed to open image at line {}: {} ({})".format(
                    line_no, image_path, e
                )
            )
        arr = np.array(img).astype(np.float32) / 255.0
        return torch.from_numpy(arr)[None,]

    @staticmethod
    def _apply_filename_format(fmt, values):
        """{tag}/{action}/{datetime} を差し込む。値が空の項目は、隣の区切り文字ごと省く。"""
        tokens = re.split(r"(\{tag\}|\{action\}|\{datetime\})", fmt or "")
        out = ""
        pending = ""
        emitted = False
        skip_next_literal = False
        for tok in tokens:
            if tok in ("{tag}", "{action}", "{datetime}"):
                val = values[tok[1:-1]]
                if val == "":
                    pending = ""
                    if not emitted:
                        skip_next_literal = True
                else:
                    out += pending + val
                    pending = ""
                    emitted = True
                    skip_next_literal = False
            elif tok != "":
                lit = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", tok)
                if skip_next_literal:
                    skip_next_literal = False
                else:
                    pending += lit
        return out + pending if emitted else ""

    def _build_save_prefix(
        self,
        tags,
        action_text,
        filename_tag_mode,
        tag_separator,
        date_folder_format,
        datetime_format,
        timezone,
        filename_format="{tag}_{action}_{datetime}",
    ):
        now = _get_now(timezone)
        date_folder = now.strftime(date_folder_format)
        datetime_str = now.strftime(datetime_format)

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

        safe_tags = [
            s for s in (_sanitize_filename_part(t) for t in used_tags) if s != ""
        ]
        values = {
            "tag": tag_separator.join(safe_tags),
            "action": _sanitize_filename_part(action_text or ""),
            "datetime": _sanitize_filename_part(datetime_str),
        }

        filename_body = self._apply_filename_format(filename_format, values)
        if filename_body == "":
            filename_body = self._apply_filename_format(
                "{tag}_{action}_{datetime}", values
            )
        safe_date_folder = _sanitize_filename_part(date_folder)

        if safe_date_folder:
            save_prefix = "{}/{}".format(safe_date_folder, filename_body)
        else:
            save_prefix = filename_body
        return save_prefix, filename_body
