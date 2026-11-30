"""Video loaders and metadata helpers shared with the image loaders."""

import json
import os

import folder_paths
from comfy_api.latest import IO, InputImpl


def video_file_input():
    input_dir = folder_paths.get_input_directory()
    files = [
        name for name in os.listdir(input_dir)
        if os.path.isfile(os.path.join(input_dir, name))
    ]
    files = folder_paths.filter_files_content_types(files, ["video"])
    return IO.Combo.Input("file", options=sorted(files), upload=IO.UploadType.video)


def video_outputs():
    return [
        IO.Video.Output(display_name="video"),
        IO.String.Output(display_name="filename"),
        IO.Image.Output(display_name="images"),
        IO.Mask.Output(display_name="alpha"),
    ]


def load_video(file: str):
    video_path = folder_paths.get_annotated_filepath(file)
    video = InputImpl.VideoFromFile(video_path)
    components = video.get_components()
    images = components.images
    alpha = components.alpha
    alpha = alpha[..., 0] if alpha is not None else images.new_ones(images.shape[:3])
    return (video, os.path.basename(video_path), images, alpha), components


def json_tag(tags: dict, key: str, default: list | dict) -> str:
    """Return a JSON tag only if it contains the expected container type."""
    value = tags.get(key, "")
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError, RecursionError):
        return json.dumps(default)
    return value if isinstance(decoded, type(default)) else json.dumps(default)


def kaski_metadata_outputs():
    """Keep the same metadata socket order for image and video loaders."""
    return [
        IO.String.Output(display_name="user_prompt"),
        IO.String.Output(
            display_name="reference_files_json",
            tooltip="Saved reference filenames as a JSON array; [] if absent.",
        ),
        IO.String.Output(display_name="model_name"),
        IO.Int.Output(display_name="seed", tooltip="-1 if no valid seed was saved."),
        IO.String.Output(display_name="workflow_json", tooltip="Saved ComfyUI UI graph."),
        IO.String.Output(display_name="workflow_prompt_json", tooltip="Saved ComfyUI API graph."),
        IO.String.Output(display_name="metadata_json", tooltip="All text metadata as stored."),
    ]


def kaski_metadata_values(tags: dict):
    try:
        seed = int(str(tags.get("seed", "-1")).strip(), 10)
    except ValueError:
        seed = -1
    return (
        tags.get("user_prompt", ""),
        json_tag(tags, "reference_files", []),
        tags.get("model_name", ""),
        seed,
        json_tag(tags, "workflow", {}),
        json_tag(tags, "prompt", {}),
        json.dumps(tags, ensure_ascii=False),
    )


class LoadVideoWithFilename(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="LoadVideoWithFilename_KASKI",
            display_name="Load Video with Filename",
            category="KASKI/loaders",
            inputs=[video_file_input()],
            outputs=video_outputs(),
        )

    @classmethod
    def execute(cls, file: str) -> IO.NodeOutput:
        outputs, _ = load_video(file)
        return IO.NodeOutput(*outputs)

    @classmethod
    def fingerprint_inputs(cls, file: str):
        stat = os.stat(folder_paths.get_annotated_filepath(file))
        return stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size

    @classmethod
    def validate_inputs(cls, file: str):
        if not folder_paths.exists_annotated_filepath(file):
            return f"Invalid video file: {file}"
        return True


class LoadVideoWithKaskiMetadata(LoadVideoWithFilename):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="LoadVideoWithKaskiMetadata_KASKI",
            display_name="Load Video with KASKI Metadata",
            category="KASKI/loaders",
            inputs=[video_file_input()],
            outputs=[*video_outputs(), *kaski_metadata_outputs()],
        )

    @classmethod
    def execute(cls, file: str) -> IO.NodeOutput:
        outputs, components = load_video(file)
        tags = dict(components.metadata or {})
        return IO.NodeOutput(*outputs, *kaski_metadata_values(tags))


VIDEO_LOADER_NODES_LIST = [LoadVideoWithFilename, LoadVideoWithKaskiMetadata]
