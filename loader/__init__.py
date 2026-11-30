"""KASKI loaders: import LOADER_NODES_LIST or use as a standalone V3 extension."""

from comfy_api.latest import ComfyExtension

from .image_loader import (
    IMAGE_LOADER_NODES_LIST,
    LoadFrameFromVideo,
    LoadImageWithFilename,
    LoadImageWithKaskiMetadata,
)
from .video_loader import (
    VIDEO_LOADER_NODES_LIST,
    LoadVideoWithFilename,
    LoadVideoWithKaskiMetadata,
)


LOADER_NODES_LIST = IMAGE_LOADER_NODES_LIST + VIDEO_LOADER_NODES_LIST
