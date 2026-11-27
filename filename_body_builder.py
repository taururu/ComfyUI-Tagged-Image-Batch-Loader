from .tagged_image_loader import TaggedImageLoader


class FilenameBodyBuilder:
    """タグ文字列からファイル名（filename_body / save_prefix）だけを作る軽量ノード。

    Tagged Image Loader の through モードからファイル名生成の部分だけを
    取り出したもの。画像やCSVは扱わない。
    tag_separator="_" / filename_tag_mode="all" / dedupe_tags=True で固定。
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "tags_in": ("STRING", {"default": "", "multiline": False}),
                "action_text": ("STRING", {"default": "Dance"}),
                "date_folder_format": ("STRING", {"default": "%Y%m%d"}),
                "datetime_format": ("STRING", {"default": "%Y%m%d-%H%M%S"}),
                "timezone": ("STRING", {"default": "Asia/Tokyo"}),
                "filename_format": (
                    "STRING",
                    {"default": "{tag}_{action}_{datetime}"},
                ),
            },
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("filename_body", "save_prefix")
    FUNCTION = "build"
    CATEGORY = "taururu/Image"

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # 日時を含むため毎回再実行する
        return float("nan")

    def build(
        self,
        tags_in,
        action_text,
        date_folder_format,
        datetime_format,
        timezone,
        filename_format,
    ):
        tags = []
        seen = set()
        for t in (tags_in or "").split(","):
            t = t.strip()
            if t != "" and t not in seen:
                seen.add(t)
                tags.append(t)

        save_prefix, filename_body = TaggedImageLoader()._build_save_prefix(
            tags=tags,
            action_text=action_text,
            filename_tag_mode="all",
            tag_separator="_",
            date_folder_format=date_folder_format,
            datetime_format=datetime_format,
            timezone=timezone,
            filename_format=filename_format,
        )
        return (filename_body, save_prefix)
