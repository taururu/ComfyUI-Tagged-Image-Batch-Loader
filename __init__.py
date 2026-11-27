from .tagged_image_batch_loader import TaggedImageBatchLoader
from .tagged_image_dual_loader import TaggedImageDualLoader
from .tagged_image_loader import TaggedImageLoader
from .filename_body_builder import FilenameBodyBuilder

NODE_CLASS_MAPPINGS = {
    "FilenameBodyBuilder": FilenameBodyBuilder,
    "TaggedImageBatchLoader": TaggedImageBatchLoader,
    "TaggedImageDualLoader": TaggedImageDualLoader,
    "TaggedImageLoader": TaggedImageLoader,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "FilenameBodyBuilder": "Filename Body Builder",
    "TaggedImageBatchLoader": "Tagged Image Batch Loader",
    "TaggedImageDualLoader": "Tagged Image Dual Loader",
    "TaggedImageLoader": "Tagged Image Loader (single/dual/through)",
}

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
