import hashlib
import os

import io
import json
import struct
import zlib

import av
import numpy as np
import torch
from PIL import Image

from .video_loader import LoadVideoWithFilename, json_tag, video_file_input

import folder_paths
import nodes

from comfy_api.latest import IO, InputImpl


# ---------------------------------------------------------------------------
# Load Image with Filename
# ---------------------------------------------------------------------------

class LoadImageWithFilename(IO.ComfyNode):

    @classmethod
    def define_schema(cls):
        input_dir = folder_paths.get_input_directory()

        files = [
            f
            for f in os.listdir(input_dir)
            if os.path.isfile(os.path.join(input_dir, f))
        ]

        files = folder_paths.filter_files_content_types(
            files,
            ["image"],
        )

        return IO.Schema(
            node_id="LoadImageWithFilename_KASKI",
            display_name="Load Image with Filename",
            category="KASKI/loaders",
            inputs=[
                IO.Combo.Input(
                    "image",
                    options=sorted(files),
                    upload=IO.UploadType.image,
                ),
            ],
            outputs=[
                IO.Image.Output(
                    display_name="image",
                ),
                IO.String.Output(
                    display_name="filename",
                ),
                IO.Mask.Output(
                    display_name="mask",
                ),
            ],
        )

    @classmethod
    def execute(
        cls,
        image: str,
    ) -> IO.NodeOutput:
        image_path = folder_paths.get_annotated_filepath(image)

        # Delegate decoding/mask handling to ComfyUI core.
        core_loader = nodes.LoadImage()

        image_tensor, mask = core_loader.load_image(image)

        if image_tensor.shape[1:3] != (64, 64) and mask.shape[-2:] == (64, 64):
            mask = image_tensor.new_zeros(image_tensor.shape[:3])

        return IO.NodeOutput(
            image_tensor,
            os.path.basename(image_path),
            mask,
        )

    @classmethod
    def fingerprint_inputs(
        cls,
        image: str,
    ):
        image_path = folder_paths.get_annotated_filepath(image)

        m = hashlib.sha256()

        with open(image_path, "rb") as f:
            m.update(f.read())

        return m.digest().hex()

    @classmethod
    def validate_inputs(
        cls,
        image: str,
    ):
        if not folder_paths.exists_annotated_filepath(image):
            return f"Invalid image file: {image}"

        return True


# ---------------------------------------------------------------------------
# KASKI PNG metadata and embedded references
# ---------------------------------------------------------------------------

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_REFERENCE_IMAGE_CHUNK = b"krFI"


def read_reference_images(image_path: str) -> list:
    """Read the saver's private krFI chunks, preserving order and image sizes.

    Each reference is a separate (1, H, W, C) float32 tensor. Preserve the
    saver's grayscale, RGB or RGBA channels and exact 8-bit sample values.
    Non-PNG images have no embedded references.
    """
    references = []
    with open(image_path, "rb") as source:
        if source.read(8) != _PNG_SIGNATURE:
            return references
        file_size = os.fstat(source.fileno()).st_size
        while True:
            header = source.read(8)
            if len(header) != 8:
                raise ValueError("PNG contains no complete IEND chunk.")
            length, chunk_type = struct.unpack(">I4s", header)
            if source.tell() + length + 4 > file_size:
                raise ValueError("Invalid or truncated PNG chunk stream.")
            if chunk_type == _REFERENCE_IMAGE_CHUNK:
                payload = source.read(length)
                crc, = struct.unpack(">I", source.read(4))
                if zlib.crc32(chunk_type + payload) & 0xFFFFFFFF != crc:
                    raise ValueError("Invalid CRC in embedded KASKI reference image.")
                if not payload.startswith(_PNG_SIGNATURE):
                    raise ValueError("Embedded KASKI reference is not a PNG.")
                with Image.open(io.BytesIO(payload)) as reference:
                    if reference.mode not in ("L", "RGB", "RGBA"):
                        raise ValueError(f"Unsupported KASKI reference mode: {reference.mode}")
                    pixels = np.array(reference, dtype=np.float32) / 255.0
                    if pixels.ndim == 2:
                        pixels = pixels[..., None]
                    references.append(torch.from_numpy(pixels).unsqueeze(0))
            else:
                source.seek(length + 4, os.SEEK_CUR)
            if chunk_type == b"IEND":
                return references


class LoadImageWithKaskiMetadata(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        # A fresh schema; no inheritance or shared ComfyUI class caches.
        schema = LoadImageWithFilename.define_schema()
        schema.node_id = "LoadImageWithKaskiMetadata_KASKI"
        schema.display_name = "Load Image with KASKI Metadata"
        schema.outputs += [
            IO.String.Output(display_name="user_prompt"),
            IO.String.Output(
                display_name="reference_files_json",
                tooltip="Saved reference filenames as a JSON array; [] if absent.",
            ),
            IO.String.Output(display_name="model_name"),
            IO.Int.Output(display_name="seed", tooltip="-1 if no valid seed was saved."),
            IO.String.Output(display_name="workflow_json"),
            IO.String.Output(display_name="workflow_prompt_json"),
            IO.String.Output(display_name="metadata_json"),
            IO.Image.Output(
                display_name="reference_images",
                is_output_list=True,
                tooltip="Embedded krFI references in saved order, each as a separate batch. Empty list if absent.",
            ),
        ]
        return schema

    @classmethod
    def execute(cls, image: str) -> IO.NodeOutput:
        image_path = folder_paths.get_annotated_filepath(image)
        outputs = LoadImageWithFilename.execute(image).result

        with Image.open(image_path) as source:
            if source.format == "PNG":
                tags = dict(source.text)
            else:
                tags = {key: value for key, value in source.info.items() if isinstance(value, str)}

        try:
            seed = int(tags.get("seed", "-1"), 10)
        except ValueError:
            seed = -1

        return IO.NodeOutput(
            *outputs,
            tags.get("user_prompt", ""),
            json_tag(tags, "reference_files", []),
            tags.get("model_name", ""),
            seed,
            json_tag(tags, "workflow", {}),
            json_tag(tags, "prompt", {}),
            json.dumps(tags, ensure_ascii=False),
            read_reference_images(image_path),
        )

    @classmethod
    def fingerprint_inputs(cls, image: str):
        return LoadImageWithFilename.fingerprint_inputs(image)

    @classmethod
    def validate_inputs(cls, image: str):
        return LoadImageWithFilename.validate_inputs(image)


# ---------------------------------------------------------------------------
# Load Frame from Video
# ---------------------------------------------------------------------------

def load_video_frame(file: str, frame_index: int):
    """Decode in display order up to one exact, zero-based frame index.

    Streaming keeps memory bounded and works for VFR videos without using
    frame_index / average_fps as an approximate timestamp. Later indices
    take longer because decoding starts at the beginning of the stream.
    """
    if isinstance(frame_index, bool) or not isinstance(frame_index, int) or frame_index < 0:
        raise ValueError("frame_index must be a non-negative integer (0 = first frame).")
    video_path = folder_paths.get_annotated_filepath(file)
    with av.open(video_path) as container:
        if not container.streams.video:
            raise ValueError(f"No video stream found in: {file}")
        count = 0
        for index, frame in enumerate(container.decode(container.streams.video[0])):
            count = index + 1
            if index != frame_index:
                continue
            # Retain high-bit-depth video and transparency instead of forcing RGB8.
            high_depth = any(component.bits > 8 for component in frame.format.components)
            has_alpha = any(component.is_alpha for component in frame.format.components)
            has_alpha = has_alpha or frame.format.name == "pal8"
            pixel_format = ("rgba64le" if has_alpha else "rgb48le") if high_depth else ("rgba" if has_alpha else "rgb24")
            pixels = frame.to_ndarray(format=pixel_format).astype(np.float32)
            pixels /= 65535.0 if high_depth else 255.0
            rotation = getattr(frame, "rotation", 0)
            if rotation:
                pixels = np.rot90(pixels, k=round(rotation / 90) % 4).copy()
            tensor = torch.from_numpy(pixels).unsqueeze(0)
            if has_alpha:
                images, mask = tensor[..., :3], 1.0 - tensor[..., 3]
            else:
                images, mask = tensor, tensor.new_zeros(tensor.shape[:3])
            return images, os.path.basename(video_path), mask
    raise ValueError(f"frame_index {frame_index} is out of range: {file} contains {count} decoded frames.")


class LoadFrameFromVideo(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="LoadFrameFromVideo_KASKI",
            display_name="Load Frame from Video",
            category="KASKI/loaders",
            inputs=[
                video_file_input(),
                IO.Int.Input("frame_index", default=0, min=0, max=2147483647,
                             tooltip="Zero-based index in display order: 0 = first frame."),
            ],
            outputs=[
                IO.Image.Output(display_name="image"),
                IO.String.Output(display_name="filename"),
                IO.Mask.Output(display_name="mask"),
            ],
        )

    @classmethod
    def execute(cls, file: str, frame_index: int = 0) -> IO.NodeOutput:
        return IO.NodeOutput(*load_video_frame(file, frame_index))

    @classmethod
    def fingerprint_inputs(cls, file: str, frame_index: int = 0):
        return LoadVideoWithFilename.fingerprint_inputs(file), frame_index

    @classmethod
    def validate_inputs(cls, file: str, frame_index: int = 0):
        valid = LoadVideoWithFilename.validate_inputs(file)
        if valid is not True:
            return valid
        if isinstance(frame_index, bool) or not isinstance(frame_index, int) or frame_index < 0:
            return "frame_index must be a non-negative integer (0 = first frame)."
        return True


# ---------------------------------------------------------------------------
# V3 registration
# ---------------------------------------------------------------------------

IMAGE_LOADER_NODES_LIST = [
    LoadImageWithFilename,
    LoadImageWithKaskiMetadata,
    LoadFrameFromVideo,
]