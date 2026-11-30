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


class KaskiLoadersExtension(ComfyExtension):
    async def get_node_list(self):
        return LOADER_NODES_LIST


async def comfy_entrypoint() -> KaskiLoadersExtension:
    return KaskiLoadersExtension()


__all__ = [
    "IMAGE_LOADER_NODES_LIST",
    "VIDEO_LOADER_NODES_LIST",
    "LOADER_NODES_LIST",
    "LoadImageWithFilename",
    "LoadImageWithKaskiMetadata",
    "LoadFrameFromVideo",
    "LoadVideoWithFilename",
    "LoadVideoWithKaskiMetadata",
    "comfy_entrypoint",
]
