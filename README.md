# ComfyUI-Tagged-Image-Batch-Loader

画像フォルダ内の画像を i2v（image-to-video）の起点画像として読み込みつつ、同じフォルダに置いた CSV 設定ファイルから画像ごとのタグを取得し、そのタグを動画保存時の `filename_prefix` に使える文字列（`save_prefix`）として出力する ComfyUI カスタムノードです。

WAS Node Suite などの既存ノードには依存しない、独立した実装です。

## ノード一覧

このリポジトリには 3 つのノードが含まれています。カテゴリはどれも `taururu/Image` です。

| ノード表示名 | 概要 |
|---|---|
| **Tagged Image Batch Loader** | 画像を 1 枚選択して出力する基本ノード |
| **Tagged Image Dual Loader** | メイン画像とサブ画像（ファイル名 suffix 付き）を同時に出力するノード |
| **Tagged Image Loader (single/dual/through)** | `loader_mode` で single・dual・through を切り替えられる統合ノード。後発の互換維持のため、上記 2 ノードとは別に新規追加したものです |

---

## Tagged Image Batch Loader

- CSV に書かれた画像だけを候補にして、1 枚を選択して読み込みます
- 選択画像に紐づくタグを CSV から取得し、保存ファイル名に使える `save_prefix` を生成します

```
[Tagged Image Batch Loader]
    ├─ image       → LTX i2v などの元画像入力
    └─ save_prefix → VHS Video Combine などの filename_prefix
```

## インストール方法

ComfyUI の `custom_nodes` フォルダにこのリポジトリを配置するだけです。追加の pip 依存はありません（Python 標準ライブラリ、PIL、numpy、torch のみ使用）。

```bash
cd <ComfyUI>/custom_nodes
git clone <このリポジトリのURL> ComfyUI-Tagged-Image-Batch-Loader
```

その後 ComfyUI を再起動してください。

### RunPod での配置例

```text
/workspace/runpod-slim/ComfyUI/custom_nodes/ComfyUI-Tagged-Image-Batch-Loader
```

RunPod の初期化ルーチンで上記の場所に `git clone` するだけで利用できます。

## 入力パラメータ一覧

| パラメータ | 型 | デフォルト | 説明 |
|---|---|---|---|
| `path` | STRING | `/workspace/images` | 画像フォルダのパス（絶対パス想定） |
| `csv_filename` | STRING | `image_tags.csv` | `path` 内の CSV 設定ファイル名 |
| `mode` | 選択 | `random` | 画像の選択方法（`random` / `incremental_image` / `shuffled_incremental` / `single_image`） |
| `seed` | INT | 0 | `random` モードで使う乱数 seed（control_after_generate 対応）。`shuffled_incremental` ではシャッフル順を決める種として使用 |
| `index` | INT | 0 | `single_image` の画像番号（0 始まり）。`incremental_image` では開始位置 |
| `label` | STRING | `default` | `incremental_image` / `shuffled_incremental` の内部状態を区別するラベル |
| `action_text` | STRING | `Dance` | 保存名に含める追加テキスト。空欄なら省略 |
| `filename_tag_mode` | 選択 | `all` | 保存名に含めるタグ（`all` / `first_only` / `first_two` / `none`） |
| `tag_separator` | STRING | `_` | タグや保存名構成要素を結合する区切り文字 |
| `date_folder_format` | STRING | `%Y%m%d` | 出力サブフォルダ名の日時フォーマット |
| `datetime_format` | STRING | `%Y%m%d-%H%M%S` | 保存ファイル名部分の日時フォーマット |
| `timezone` | STRING | `Asia/Tokyo` | 日時生成に使うタイムゾーン（`zoneinfo` 使用） |
| `missing_file_policy` | 選択 | `error` | CSV の画像が存在しない場合（`error` / `skip`） |
| `dedupe_tags` | BOOLEAN | `true` | 同一行内の重複タグを順序保持で除去 |
| `excluded_files`（optional） | STRING | `[]` | 読み込み候補から除外するファイル名の JSON 配列。通常は下記のプレビュー機能から自動設定 |

## CSV プレビュー機能

ノード上の **"Preview / Reload CSV"** ボタンを押すと、CSV の内容をサムネイル付きでプレビューできます。

- 各行にチェックボックス・サムネイル・ファイル名・タグが一覧表示されます
- チェックを外したエントリは読み込み候補から除外されます（`excluded_files` に自動保存）
- ⚠ 赤字はメイン画像が見つからないエントリです
- **Select All / Select None** で一括切り替え、**Apply** で確定します
- CSV を差し替えたあとは再度ボタンを押せば最新内容に更新されます

## 出力一覧

| 出力 | 型 | 説明 |
|---|---|---|
| `image` | IMAGE | 選択された画像（ComfyUI 標準 IMAGE 形式） |
| `filename_text` | STRING | 選択画像のファイル名（拡張子あり） |
| `filename_stem` | STRING | 選択画像の拡張子なしファイル名 |
| `tag_1` | STRING | 1 つ目のタグ。なければ空文字 |
| `tag_2` | STRING | 2 つ目のタグ。なければ空文字 |
| `tags_text` | STRING | 全タグを `tag_separator` で結合した文字列 |
| `save_prefix` | STRING | 保存ノードの `filename_prefix` に渡す文字列（日付フォルダ込み） |
| `filename_body` | STRING | `save_prefix` から日付フォルダ部分を除いた、ファイル名部分のみの文字列 |
| `selected_index` | INT | 選択された CSV エントリの 0 始まり index |

## CSV 仕様

- ヘッダー行はありません
- 1 列目: 画像ファイル名
- 2 列目以降: すべてタグ
- 空行は無視
- コメント行は無視
- UTF-8 / UTF-8 BOM 付きに対応
- CSV として正しくクォートされた値に対応
- 各セルの前後の空白は strip
- 空のタグは無視
- タグが 0 個でもエラーにしません（`tags = []` 扱い）

### コメント行仕様

行頭の空白を除いたあと、以下のいずれかで始まる行はコメント行として無視します。

```text
#
;
//
```

### CSV サンプル

```csv
# filename, character, outfit
x7kMFWfRhAEaJ4uVtz_Ye.jpg,Name-A,Dress
FJ_rHJ5_tmoJZGrdeUblj.jpg,Name-B,Casual

// comment line example
s8OcElHGwg-qx-mgkhcs-.jpg,Name-C,Suit
```

## mode の違い

- **random**: CSV 内の有効な画像から、`seed` を使ってランダムに 1 枚選びます。同じ seed なら同じ画像（決定的）。UI 側で seed を randomize にすれば、Queue ごとに選び直されます。
- **single_image**: `index` で指定した画像を選びます（0 始まり）。件数を超えた場合は剰余で循環します。
- **incremental_image**: 有効な画像を順番に 1 枚ずつ選びます。初回は `index % 件数` から開始し、Queue 実行ごとにカウンタが進みます。最後まで行くと先頭に戻ります。同じ `path` / `csv_filename` / `label` の組でカウンタを管理します。
- **shuffled_incremental**: 有効な画像を「順序だけランダムにシャッフルした並び」で 1 枚ずつ選びます。全件を 1 回ずつ使い切ると、次の Queue で自動的に新しいシャッフル順（次のラウンド）を作って続けます。少ない試行回数でも各画像がまんべんなく選ばれるのが `random` との違いです。`seed` はシャッフル順を決める種として使われ、同じ `seed` なら同じラウンドで同じ順序になります。同じ `path` / `csv_filename` / `label` の組で状態（現在の並びと消化位置）を管理し、CSV の内容や `excluded_files` による対象ファイルの変化を検知すると、その時点で自動的に新しいラウンドとして仕切り直します。

## save_prefix の出力例

CSV の `x7kMFWfRhAEaJ4uVtz_Ye.jpg,Name-A,Dress` を選択し、`action_text = Dance`、日時が 2026-06-18 15:30:20 の場合：

```text
save_prefix    = 20260618/Name-A_Dress_Dance_20260618-153020
filename_body  = Name-A_Dress_Dance_20260618-153020
```

`save_prefix` を Video Combine 等の `filename_prefix` に接続すると、ComfyUI の output 配下に次のように保存されます。

```text
output/20260618/Name-A_Dress_Dance_20260618-153020.mp4
```

**重要:** `save_prefix` には `output/` を含めません。保存ノードが output 配下に保存する前提のため、相対 prefix として返します。

**`filename_body` の用途:** D2 Send Eagle の `filename_template` のように、フォルダ区切り（`/`）を含む文字列を受け付けないノードに接続する場合はこちらを使います。日付フォルダ分けが不要な出力名にそのまま使えます。

---

## Tagged Image Dual Loader

全身像と顔のアップなど、**1 エントリにつき 2 枚の画像を同時に出力**したい場合に使うノードです。

CSV は Tagged Image Batch Loader と共通のフォーマットです。CSV の変更は不要で、ファイル名の命名規則だけで 2 枚目を自動取得します。

### ファイル名の命名規則

メイン画像のファイル名（拡張子なし）に `secondary_suffix` を付けたファイルをサブ画像として読み込みます。

```
hogehoge.jpg      → image（メイン）
hogehoge_l.jpg    → image_secondary（サブ）
```

拡張子はメイン画像と同じものが使われます。

### 接続例

```
[Tagged Image Dual Loader]
    ├─ image           → 全身像の入力（LTX i2v など）
    ├─ image_secondary → 顔アップの入力（IPAdapter など）
    └─ save_prefix     → VHS Video Combine などの filename_prefix
```

### 追加パラメータ

Tagged Image Batch Loader の全パラメータに加え、以下が追加されます。

| パラメータ | 型 | デフォルト | 説明 |
|---|---|---|---|
| `secondary_suffix` | STRING | `_l` | メイン画像のステムに付けるサフィックス |
| `missing_secondary_policy` | 選択 | `use_main` | サブ画像が存在しない場合の挙動 |

#### `missing_secondary_policy` の選択肢

| 値 | 挙動 |
|---|---|
| `use_main` | サブ画像がなければ `image_secondary` にメイン画像をそのまま使う |
| `skip` | サブ画像がないエントリを CSV 候補から除外する |
| `error` | サブ画像が見つからなければエラーで停止する |

### CSV プレビュー機能

Tagged Image Batch Loader と同様に **"Preview / Reload CSV"** ボタンでプレビューできます。こちらはメイン画像・サブ画像の両方のサムネイルが並んで表示されます。△ 黄字はサブ画像（`_l` など）が見つからないエントリです。

### 出力一覧

| 出力 | 型 | 説明 |
|---|---|---|
| `image` | IMAGE | メイン画像 |
| `image_secondary` | IMAGE | サブ画像（suffix 付き）。`use_main` 時はメイン画像と同じ |
| `filename_text` | STRING | メイン画像のファイル名（拡張子あり） |
| `filename_stem` | STRING | メイン画像の拡張子なしファイル名 |
| `tag_1` | STRING | 1 つ目のタグ。なければ空文字 |
| `tag_2` | STRING | 2 つ目のタグ。なければ空文字 |
| `tags_text` | STRING | 全タグを `tag_separator` で結合した文字列 |
| `save_prefix` | STRING | 保存ノードの `filename_prefix` に渡す文字列（日付フォルダ込み） |
| `filename_body` | STRING | `save_prefix` から日付フォルダ部分を除いた、ファイル名部分のみの文字列 |
| `selected_index` | INT | 選択された CSV エントリの 0 始まり index |

---

## Tagged Image Loader (single/dual/through)

`loader_mode` パラメータで挙動を切り替える統合ノードです。既存の Batch Loader / Dual Loader はそのまま残しており、こちらは新しい選択肢として追加したものです。

| `loader_mode` | 挙動 |
|---|---|
| `single` | Tagged Image Batch Loader と同じ。CSV から 1 枚選択して読み込みます。`image_secondary` にはメイン画像がそのまま複製出力されます |
| `dual` | Tagged Image Dual Loader と同じ。CSV から 1 枚選び、`secondary_suffix` 付きのサブ画像も同時に読み込みます |
| `through` | CSV を使いません。`image_in` に接続した画像と `tags_in` に入力したタグ文字列をそのまま使い、`save_prefix` / `filename_body` などのファイル名生成だけを行います |

### through モードの使い方

Load Image ノードなどから画像を `image_in` に接続し、カンマ区切りのタグ文字列（例: `Arisa,TG,Handjob`）を `tags_in` に接続します。CSV によるランダム選択は行われず、渡された画像とタグがそのまま使われます。

```
[Load Image] ── image ──────────────→ image_in
[任意のテキストノード] ── "Arisa,TG" → tags_in
                                          │
                              [Tagged Image Loader (loader_mode=through)]
                                          └─ save_prefix / filename_body → 保存ノードの filename_prefix
```

- `image_secondary_in` を接続しなければ、`image_secondary` にはメイン画像がそのまま複製出力されます（dual モードの `use_main` と同じ考え方）
- `image_in` が未接続のまま `loader_mode=through` で実行するとエラーになります
- `tags_in` が空欄の場合、タグなし（`tags = []`）として `save_prefix` / `filename_body` が生成されます
- `filename_text` / `filename_stem` は空文字になります（参照元の CSV エントリが存在しないため）
- `path` / `csv_filename` / `excluded_files` など CSV 関連のパラメータは through モードでは無視されます

### 追加・変更パラメータ

Tagged Image Dual Loader の全パラメータに加え、以下が追加されます。

| パラメータ | 型 | デフォルト | 説明 |
|---|---|---|---|
| `loader_mode` | 選択 | `single` | ノードの動作モード（`single` / `dual` / `through`） |
| `image_in`（optional） | IMAGE | - | through モードで使うメイン画像 |
| `image_secondary_in`（optional） | IMAGE | - | through モードで使うサブ画像。未接続なら `image_in` を複製 |
| `tags_in`（optional） | STRING | `""` | through モードで使うカンマ区切りのタグ文字列 |
| `filename_format`（optional） | STRING | `{tag}_{action}_{datetime}` | `filename_body` の並び順・区切りを決める書式（下記） |

### `filename_format` の書き方

`filename_body`（`save_prefix` のフォルダ名を除いた部分）の並びを自由に決められます。

使える項目：

| 項目 | 中身 |
|---|---|
| `{tag}` | `filename_tag_mode` で選んだタグを `tag_separator` でつないだもの |
| `{action}` | `action_text` |
| `{datetime}` | `datetime_format` で作った日時 |

- 項目の間に書いた文字（`_` や `-` など）がそのまま区切りになります。
- 値が空の項目は、隣の区切り文字ごと省かれます（`__` は残りません）。
- 上記以外の `{...}` はそのまま文字として扱われます。
- 区切りなどに使えない文字（`/` `\` `:` `*` `?` `"` `<` `>` `|`、改行、タブ）は `_` に置き換わります。
- 空欄、または結果が空になる場合は、デフォルトの書式で作ります。
- 日付フォルダ（`date_folder_format`）は変わりません。`save_prefix` の先頭に今まで通り付きます。
- 既存ワークフローを開くと、入力欄が末尾に増えた影響で optional の値がずれる場合があります。

例（タグ `cat` `smile`、アクション `Dance`、日時 `20261016-123456`）：

| `filename_format` | `filename_body` |
|---|---|
| `{tag}_{action}_{datetime}`（デフォルト） | `cat_smile_Dance_20261016-123456` |
| `{datetime}_{tag}_{action}` | `20261016-123456_cat_smile_Dance` |
| `{datetime}-{action}` | `20261016-123456-Dance` |

### 出力一覧

Tagged Image Dual Loader と同じ 10 出力です（`image` / `image_secondary` / `filename_text` / `filename_stem` / `tag_1` / `tag_2` / `tags_text` / `save_prefix` / `filename_body` / `selected_index`）。

### CSV プレビュー機能

`loader_mode` が `single` / `dual` のときは、他の 2 ノードと同様に **"Preview / Reload CSV"** ボタンが使えます。`dual` のときのみサブ画像のサムネイルも表示されます。`through` のときはボタンを押すとアラートが表示され、プレビューは行われません（CSV を使わないため）。

---

## 既知の制限

- `incremental_image` / `shuffled_incremental` の内部状態は ComfyUI 再起動でリセットされます
- Queue の並列実行時、順序保証は限定的です
- 接続先の保存ノード側が STRING 入力（`filename_prefix`）を受けられる必要があります
