"""V3 standalone-runnable protocol nodes for Photoshop <-> ComfyUI Henji Bridge."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
import uuid

from comfy.cli_args import args
from comfy_api.latest import io
import folder_paths
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError
from PIL.PngImagePlugin import PngInfo
import torch
import torch.nn.functional as F

from ..image.image_collection import check_pixels, fail
from ..library.image_library import EXTENSIONS, ImageLibrary
from .protocol import (
    BLEND_MODES,
    BLEND_MODE_SET,
    MAX_BLOB_BYTES,
    MAX_IMAGE_EDGE,
    MAX_IMAGE_PIXELS,
    OUTPUT_ROLE_SET,
    POST_PROCESS_MODES,
    POST_PROCESS_SET,
)

MASK_OUTPUT_ROLES = frozenset({"ps_mask", "ps_selection"})
IMAGE_OUTPUT_ROLES = frozenset({"edit_result", "generated_layer", "rgba_cutout", "layer_stack"})
OUTPUT_FILENAME_PREFIX = "henjicc_ps_out"


def list_input_images() -> list[str]:
    """List top-level image files in ComfyUI's input directory with empty default first."""
    input_dir = Path(folder_paths.get_input_directory())
    files: list[str] = []
    if input_dir.is_dir():
        try:
            for entry in input_dir.iterdir():
                if entry.name.startswith("."):
                    continue
                if entry.is_file() and entry.suffix.lower() in EXTENSIONS:
                    files.append(entry.name)
        except OSError:
            pass
    files.sort()
    return [""] + files


def _normalize_input_image_path(image: Any) -> str:
    if image is None:
        return ""
    if not isinstance(image, str):
        fail("图层图片路径无效", "Invalid layer image path")
    value = image.strip()
    if not value:
        return ""
    if value.endswith(" [input]"):
        value = value[:-8]
    return value


def _resolve_layer_image(root: str | os.PathLike[str], relative: str) -> Path:
    normalized = _normalize_input_image_path(relative)
    if not normalized:
        fail("图层图片路径为空", "Layer image path is empty")
    try:
        resolved = ImageLibrary(root, Path(root) / ".unused.sqlite").resolve(
            normalized,
            extensions=EXTENSIONS,
        )
        size = resolved.stat().st_size
    except (OSError, ValueError):
        fail(f"图层图片不存在或无法读取：{normalized}", f"Layer image missing or unreadable: {normalized}")
    if size > MAX_BLOB_BYTES:
        fail("图层图片超过 64 MB 上限", "Layer image exceeds the 64 MB limit")
    return resolved


def _decode_layer_image(path: Path, display_path: str) -> tuple[torch.Tensor, torch.Tensor]:
    try:
        with Image.open(path) as source:
            if getattr(source, "n_frames", 1) != 1:
                fail(
                    f"不支持动画或多页图片：{display_path}",
                    f"Animated or multipage image is unsupported: {display_path}",
                )
            if source.width > MAX_IMAGE_EDGE or source.height > MAX_IMAGE_EDGE:
                fail(
                    f"图层图片单边尺寸超过 {MAX_IMAGE_EDGE}：{display_path}",
                    f"Layer image edge exceeds {MAX_IMAGE_EDGE}: {display_path}",
                )
            check_pixels(source.width * source.height)
            oriented = ImageOps.exif_transpose(source)
            rgba = np.asarray(oriented.convert("RGBA"), dtype=np.float32) / 255.0
            image_tensor = torch.from_numpy(rgba[:, :, :3].copy()).unsqueeze(0)
            mask_tensor = torch.from_numpy(1.0 - rgba[:, :, 3].copy()).unsqueeze(0)
            return image_tensor, mask_tensor
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        fail(f"无法解码图层图片：{display_path}", f"Cannot decode layer image: {display_path}")


class HenjiccLayerInput(io.ComfyNode):
    """Auxiliary Photoshop layer input node that also runs standalone in ComfyUI."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="HenjiccLayerInput",
            display_name="PS Layer Input",
            category="Henjicc/PS",
            inputs=[
                io.String.Input("role_name", default="layer", multiline=False),
                io.Combo.Input(
                    "image",
                    options=list_input_images(),
                    default="",
                    optional=True,
                    upload=io.UploadType.image,
                ),
                io.Boolean.Input("required", default=False),
            ],
            outputs=[
                io.Image.Output("image"),
                io.Mask.Output("mask"),
                io.Boolean.Output("has_image"),
            ],
        )

    @classmethod
    def validate_inputs(cls, image: str = "", required: bool = False) -> bool | str:
        # Accept empty value during validation so optional inputs and lazy branches
        # never fail schema checks; also allow safe relative paths under input/.
        if image is None or (isinstance(image, str) and not image.strip()):
            return True
        try:
            _resolve_layer_image(folder_paths.get_input_directory(), image)
        except ValueError as err:
            return str(err)
        return True

    @classmethod
    def fingerprint_inputs(cls, role_name: str = "layer", image: str = "", required: bool = False) -> Any:
        normalized = _normalize_input_image_path(image)
        if not normalized:
            return "empty"
        try:
            path = _resolve_layer_image(folder_paths.get_input_directory(), normalized)
            digest = hashlib.sha256()
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            return digest.hexdigest()
        except (ValueError, OSError):
            return float("nan")

    @classmethod
    def execute(cls, role_name: str = "layer", image: str = "", required: bool = False) -> io.NodeOutput:
        normalized = _normalize_input_image_path(image)
        if not normalized:
            if required:
                label = role_name.strip() if isinstance(role_name, str) and role_name.strip() else "layer"
                fail(
                    f"缺少必需的 PS 图层输入：{label}",
                    f"Required PS layer input is missing: {label}",
                )
            return io.NodeOutput(
                torch.zeros((1, 64, 64, 3), dtype=torch.float32),
                torch.zeros((1, 64, 64), dtype=torch.float32),
                False,
            )

        path = _resolve_layer_image(folder_paths.get_input_directory(), normalized)
        img_tensor, mask_tensor = _decode_layer_image(path, normalized)
        return io.NodeOutput(img_tensor, mask_tensor, True)


def _create_png_metadata(cls: type[io.ComfyNode]) -> PngInfo | None:
    if args.disable_metadata or cls.hidden is None:
        return None
    metadata = PngInfo()
    has_any = False
    if cls.hidden.prompt is not None:
        metadata.add_text("prompt", json.dumps(cls.hidden.prompt))
        has_any = True
    if isinstance(cls.hidden.extra_pnginfo, dict):
        for key, value in cls.hidden.extra_pnginfo.items():
            metadata.add_text(str(key), json.dumps(value))
            has_any = True
    return metadata if has_any else None


def _validate_image_tensor(images: Any, role: str) -> torch.Tensor:
    if not isinstance(images, torch.Tensor):
        fail(f"输出模式 {role} 需要连接有效的图像张量", f"Output mode {role} requires a valid image tensor")
    if images.ndim != 4 or images.shape[0] < 1 or images.shape[1] < 1 or images.shape[2] < 1:
        fail("图像张量维度无效，应为 [B, H, W, C]", "Invalid image tensor shape; expected [B, H, W, C]")
    if images.shape[-1] not in (3, 4):
        fail("图像通道数仅支持 RGB(3) 或 RGBA(4)", "Image channel count must be RGB(3) or RGBA(4)")
    height, width = int(images.shape[1]), int(images.shape[2])
    if height > MAX_IMAGE_EDGE or width > MAX_IMAGE_EDGE or height * width > MAX_IMAGE_PIXELS:
        fail("输出图像尺寸超出安全上限", "Output image dimensions exceed safe bounds")
    return images.detach().cpu().float().clamp(0.0, 1.0)


def _normalize_mask_tensor(mask: Any) -> torch.Tensor:
    if not isinstance(mask, torch.Tensor):
        fail("遮罩必须是有效的张量", "Mask must be a valid tensor")
    if mask.ndim == 2:
        tensor = mask.unsqueeze(0)
    elif mask.ndim == 3:
        tensor = mask
    elif mask.ndim == 4 and mask.shape[1] == 1:
        tensor = mask[:, 0]
    elif mask.ndim == 4 and mask.shape[-1] == 1:
        tensor = mask[..., 0]
    else:
        fail("遮罩张量维度无效，应为 [B, H, W] 或 [H, W]", "Invalid mask tensor shape; expected [B, H, W] or [H, W]")
    if tensor.shape[0] < 1 or tensor.shape[1] < 1 or tensor.shape[2] < 1:
        fail("遮罩张量尺寸无效", "Invalid mask tensor dimensions")
    height, width = int(tensor.shape[1]), int(tensor.shape[2])
    if height > MAX_IMAGE_EDGE or width > MAX_IMAGE_EDGE or height * width > MAX_IMAGE_PIXELS:
        fail("输出遮罩尺寸超出安全上限", "Output mask dimensions exceed safe bounds")
    return tensor.detach().cpu().float().clamp(0.0, 1.0)


def _prepare_rgba_cutout(images: torch.Tensor, mask: torch.Tensor | None) -> torch.Tensor:
    """Build [B, H, W, 4] RGBA cutout tensor.

    Convention for ``rgba_cutout``:
    - When ``mask`` is provided, ``mask`` clamped to ``[0.0, 1.0]`` supplies the alpha
      channel directly where **white (1.0) = opaque** and **black (0.0) = transparent**.
      Spatial dimensions are resized bilinearly to match ``images`` when needed.
    - When ``mask`` is omitted and ``images`` already has 4 channels, its alpha is preserved.
    - When ``mask`` is omitted and ``images`` has 3 channels, an opaque alpha channel (1.0)
      is appended.
    """
    batch, height, width, channels = images.shape
    rgb = images[..., :3]
    if mask is None:
        if channels == 4:
            return images
        opaque = torch.ones((batch, height, width, 1), dtype=torch.float32)
        return torch.cat((rgb, opaque), dim=-1)

    alpha = _normalize_mask_tensor(mask)
    if alpha.shape[0] == 1 and batch > 1:
        alpha = alpha.expand(batch, -1, -1)
    elif alpha.shape[0] != batch:
        fail("抠图遮罩批次数量与图像不匹配", "Cutout mask batch size does not match images")
    if alpha.shape[1:] != (height, width):
        alpha = F.interpolate(
            alpha.unsqueeze(1),
            size=(height, width),
            mode="bilinear",
            align_corners=False,
        )[:, 0].clamp(0.0, 1.0)
    return torch.cat((rgb, alpha.unsqueeze(-1)), dim=-1)


def _prepare_mask_output(
    images: torch.Tensor | None,
    mask: torch.Tensor | None,
    invert_mask: bool,
    role: str,
) -> torch.Tensor:
    if mask is not None:
        mask_batch = _normalize_mask_tensor(mask)
    elif images is not None:
        if not isinstance(images, torch.Tensor) or images.ndim != 4 or images.shape[0] < 1:
            fail("图像张量维度无效", "Invalid image tensor shape")
        if images.shape[-1] not in (1, 3, 4):
            fail("图像通道数无效", "Invalid image channel count")
        height, width = int(images.shape[1]), int(images.shape[2])
        if height < 1 or width < 1 or height > MAX_IMAGE_EDGE or width > MAX_IMAGE_EDGE or height * width > MAX_IMAGE_PIXELS:
            fail("输出图像尺寸超出安全上限", "Output image dimensions exceed safe bounds")
        img = images.detach().cpu().float().clamp(0.0, 1.0)
        if img.shape[-1] == 1:
            mask_batch = img[..., 0]
        else:
            mask_batch = (0.299 * img[..., 0] + 0.587 * img[..., 1] + 0.114 * img[..., 2]).clamp(0.0, 1.0)
    else:
        fail(
            f"输出模式 {role} 需要连接遮罩或图像输入",
            f"Output mode {role} requires a mask or images input",
        )

    if invert_mask:
        mask_batch = (1.0 - mask_batch).clamp(0.0, 1.0)
    return mask_batch


def _tensor_frame_to_pil(frame: torch.Tensor, is_mask: bool) -> Image.Image:
    array = np.clip(np.rint(frame.numpy() * 255.0), 0.0, 255.0).astype(np.uint8)
    if is_mask:
        return Image.fromarray(array, mode="L")
    if array.shape[-1] == 4:
        return Image.fromarray(array, mode="RGBA")
    return Image.fromarray(array, mode="RGB")


def _save_png_unique(
    pil_img: Image.Image,
    full_output_folder: str,
    filename: str,
    counter: int,
    metadata: PngInfo | None,
) -> tuple[str, int]:
    """Write PNG with compress_level=1 using exclusive creation so existing files are never overwritten."""
    folder = Path(full_output_folder)
    folder.mkdir(parents=True, exist_ok=True)
    while True:
        token = uuid.uuid4().hex[:8]
        file_name = f"{filename}_{counter:05}_{token}.png"
        target_path = folder / file_name
        try:
            with target_path.open("xb") as handle:
                pil_img.save(handle, format="PNG", pnginfo=metadata, compress_level=1)
            return file_name, counter + 1
        except FileExistsError:
            counter += 1


class HenjiccOutput(io.ComfyNode):
    """Structured Photoshop bridge output node with standalone ComfyUI preview support."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        blend_choices = list(BLEND_MODES)
        post_choices = list(POST_PROCESS_MODES)
        return io.Schema(
            node_id="HenjiccOutput",
            display_name="PS Output",
            category="Henjicc/PS",
            is_output_node=True,
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo, io.Hidden.unique_id],
            inputs=[
                io.Image.Input("images", optional=True),
                io.Mask.Input(
                    "mask",
                    optional=True,
                    tooltip="Mask input for ps_mask / ps_selection, or alpha mask for rgba_cutout (white=1.0 opaque, black=0.0 transparent).",
                ),
                io.String.Input("layer_name", default="", multiline=False, optional=True),
                io.DynamicCombo.Input(
                    "output_mode",
                    options=[
                        io.DynamicCombo.Option(
                            "edit_result",
                            [
                                io.Combo.Input("post_process", options=post_choices, default="auto"),
                                io.Combo.Input("blend_mode", options=blend_choices, default="normal"),
                                io.Int.Input("opacity", default=100, min=0, max=100, step=1),
                                io.Boolean.Input("save_to_disk", default=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "generated_layer",
                            [
                                io.Combo.Input("blend_mode", options=blend_choices, default="normal"),
                                io.Int.Input("opacity", default=100, min=0, max=100, step=1),
                                io.Boolean.Input("save_to_disk", default=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "rgba_cutout",
                            [
                                io.Combo.Input("blend_mode", options=blend_choices, default="normal"),
                                io.Int.Input("opacity", default=100, min=0, max=100, step=1),
                                io.Boolean.Input("save_to_disk", default=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "ps_mask",
                            [
                                io.Boolean.Input("invert_mask", default=False),
                                io.Boolean.Input("save_to_disk", default=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "ps_selection",
                            [
                                io.Boolean.Input("invert_mask", default=False),
                                io.Boolean.Input("save_to_disk", default=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "layer_stack",
                            [
                                io.Combo.Input("blend_mode", options=blend_choices, default="normal"),
                                io.Int.Input("opacity", default=100, min=0, max=100, step=1),
                                io.Boolean.Input("save_to_disk", default=False),
                            ],
                        ),
                    ],
                ),
            ],
            outputs=[],
        )

    @classmethod
    def execute(
        cls,
        output_mode: io.DynamicCombo.Type,
        images: torch.Tensor | None = None,
        mask: torch.Tensor | None = None,
        layer_name: str = "",
    ) -> io.NodeOutput:
        if isinstance(output_mode, str):
            mode_cfg: dict[str, Any] = {"output_mode": output_mode}
        elif isinstance(output_mode, dict):
            mode_cfg = output_mode
        else:
            fail("输出模式配置无效", "Invalid output_mode configuration")

        role = mode_cfg.get("output_mode")
        if role not in OUTPUT_ROLE_SET:
            fail(f"不支持的输出角色：{role}", f"Unsupported output role: {role}")

        save_to_disk = mode_cfg.get("save_to_disk", False)
        if type(save_to_disk) is not bool:
            fail("save_to_disk 必须是布尔值", "save_to_disk must be a boolean")

        clean_layer_name = layer_name.strip() if isinstance(layer_name, str) else ""

        is_mask_role = role in MASK_OUTPUT_ROLES
        blend_mode: str | None = None
        opacity: int | None = None
        post_process: str | None = None

        if is_mask_role:
            invert_mask = mode_cfg.get("invert_mask", False)
            if type(invert_mask) is not bool:
                fail("invert_mask 必须是布尔值", "invert_mask must be a boolean")
            frames = _prepare_mask_output(images, mask, invert_mask, role)
        else:
            blend_mode = mode_cfg.get("blend_mode", "normal")
            if blend_mode not in BLEND_MODE_SET:
                fail(f"不支持的混合模式：{blend_mode}", f"Unsupported blend mode: {blend_mode}")
            opacity = mode_cfg.get("opacity", 100)
            if type(opacity) is not int or not 0 <= opacity <= 100:
                fail("不透明度必须是 0 到 100 的整数", "Opacity must be an integer between 0 and 100")
            if role == "edit_result":
                post_process = mode_cfg.get("post_process", "auto")
                if post_process not in POST_PROCESS_SET:
                    fail(f"不支持的后处理模式：{post_process}", f"Unsupported post-process mode: {post_process}")

            validated_images = _validate_image_tensor(images, role)
            if role == "rgba_cutout":
                frames = _prepare_rgba_cutout(validated_images, mask)
            else:
                frames = validated_images

        folder_type = "output" if save_to_disk else "temp"
        base_dir = folder_paths.get_output_directory() if save_to_disk else folder_paths.get_temp_directory()
        os.makedirs(base_dir, exist_ok=True)

        first_height, first_width = int(frames.shape[1]), int(frames.shape[2])
        full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
            OUTPUT_FILENAME_PREFIX,
            base_dir,
            first_width,
            first_height,
        )
        subfolder_norm = subfolder.replace("\\", "/")
        metadata = _create_png_metadata(cls)

        saved_ui_entries: list[dict[str, str]] = []
        structured_entries: list[dict[str, Any]] = []

        for index in range(int(frames.shape[0])):
            pil_img = _tensor_frame_to_pil(frames[index], is_mask=is_mask_role)
            saved_filename, counter = _save_png_unique(
                pil_img,
                full_output_folder,
                filename,
                counter,
                metadata,
            )
            saved_ui_entries.append(
                {
                    "filename": saved_filename,
                    "subfolder": subfolder_norm,
                    "type": folder_type,
                }
            )
            structured_entries.append(
                {
                    "filename": saved_filename,
                    "subfolder": subfolder_norm,
                    "type": folder_type,
                    "role": role,
                    "layerName": clean_layer_name,
                    "blendMode": blend_mode,
                    "opacity": opacity,
                    "postProcess": post_process,
                    "width": int(pil_img.width),
                    "height": int(pil_img.height),
                    "index": index,
                }
            )

        return io.NodeOutput(
            ui={
                "images": saved_ui_entries,
                "henjicc_outputs": structured_entries,
            }
        )


PS_BRIDGE_NODES = [HenjiccLayerInput, HenjiccOutput]
