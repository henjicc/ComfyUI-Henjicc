"""V3 standalone-runnable protocol nodes for Photoshop <-> ComfyUI Henji Bridge."""

from __future__ import annotations

import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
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
    LAYER_ORDER_MODES,
    LAYER_ORDER_SET,
    MAX_BLOB_BYTES,
    MAX_IMAGE_EDGE,
    MAX_IMAGE_PIXELS,
    MAX_SVG_BYTES,
    OUTPUT_ROLE_SET,
    POST_PROCESS_MODES,
    POST_PROCESS_SET,
)
from .svg_sanitize import extract_svg_from_text, sanitize_svg_bytes

MASK_OUTPUT_ROLES = frozenset({"ps_mask", "ps_selection"})
IMAGE_OUTPUT_ROLES = frozenset({"edit_result", "generated_layer", "rgba_cutout", "layer_stack"})
OPTION_PLACEMENTS = ("primary", "advanced")
OPTION_PLACEMENT_SET = frozenset(OPTION_PLACEMENTS)
OPTION_CONTROL_KINDS = ("dropdown", "slider", "toggle", "text")
OPTION_CONTROL_KIND_SET = frozenset(OPTION_CONTROL_KINDS)
OUTPUT_FILENAME_PREFIX = "henjicc_ps_out"
_LAYER_NAME_SPLIT_RE = re.compile(r"[,，\r\n]+")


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
    return torch.nan_to_num(images.detach().cpu().float(), nan=0.0, posinf=1.0, neginf=0.0).clamp_(0.0, 1.0)


def _normalize_mask_tensor(mask: Any) -> torch.Tensor:
    if not isinstance(mask, torch.Tensor):
        fail("遮罩必须是有效的张量", "Mask must be a valid tensor")
    if mask.ndim == 2:
        tensor = mask.unsqueeze(0)
    elif mask.ndim == 3:
        tensor = mask
    elif mask.ndim == 4 and mask.shape[-1] == 1:
        tensor = mask[..., 0]
    elif mask.ndim == 4 and mask.shape[1] == 1:
        tensor = mask[:, 0]
    else:
        fail("遮罩张量维度无效，应为 [B, H, W] 或 [H, W]", "Invalid mask tensor shape; expected [B, H, W] or [H, W]")
    if tensor.shape[0] < 1 or tensor.shape[1] < 1 or tensor.shape[2] < 1:
        fail("遮罩张量尺寸无效", "Invalid mask tensor dimensions")
    height, width = int(tensor.shape[1]), int(tensor.shape[2])
    if height > MAX_IMAGE_EDGE or width > MAX_IMAGE_EDGE or height * width > MAX_IMAGE_PIXELS:
        fail("输出遮罩尺寸超出安全上限", "Output mask dimensions exceed safe bounds")
    return torch.nan_to_num(tensor.detach().cpu().float(), nan=0.0, posinf=1.0, neginf=0.0).clamp_(0.0, 1.0)


def _prepare_rgba_cutout(
    images: torch.Tensor,
    mask: torch.Tensor | None,
    *,
    invert_mask: bool = False,
) -> torch.Tensor:
    """Build [B, H, W, 4] RGBA cutout tensor.

    Convention for ``rgba_cutout``:
    - When ``mask`` is provided, ``mask`` clamped to ``[0.0, 1.0]`` supplies the alpha
      channel directly where **white (1.0) = opaque** and **black (0.0) = transparent**
      (flipped when ``invert_mask=True`` to match ComfyUI's ``LoadImage`` mask polarity).
      Spatial dimensions are resized bilinearly to match ``images`` when needed.
    - When ``mask`` is omitted and ``images`` already has 4 channels, its alpha is preserved
      (or inverted when ``invert_mask=True``).
    - When ``mask`` is omitted and ``images`` has 3 channels, an opaque alpha channel (1.0)
      is appended.
    """
    batch, height, width, channels = images.shape
    rgb = images[..., :3]
    if mask is None:
        if channels == 4:
            if invert_mask:
                return torch.cat((rgb, (1.0 - images[..., 3:4]).clamp(0.0, 1.0)), dim=-1)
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
    if invert_mask:
        alpha = (1.0 - alpha).clamp(0.0, 1.0)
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
        img = torch.nan_to_num(images.detach().cpu().float(), nan=0.0, posinf=1.0, neginf=0.0).clamp_(0.0, 1.0)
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


def _tensor_frame_to_pil(frame: torch.Tensor, is_mask: bool) -> tuple[Image.Image, bool]:
    raw_np = np.nan_to_num(frame.numpy(), nan=0.0, posinf=1.0, neginf=0.0)
    array = np.clip(np.rint(raw_np * 255.0), 0.0, 255.0).astype(np.uint8)
    if is_mask:
        return Image.fromarray(array, mode="L"), False
    if array.shape[-1] == 4:
        has_alpha = bool(np.any(array[..., 3] < 252))
        return Image.fromarray(array, mode="RGBA"), has_alpha
    return Image.fromarray(array, mode="RGB"), False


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
    for _ in range(64):
        token = uuid.uuid4().hex[:8]
        file_name = f"{filename}_{counter:05}_{token}.png"
        target_path = folder / file_name
        try:
            handle = target_path.open("xb")
        except FileExistsError:
            counter += 1
            continue
        try:
            with handle:
                pil_img.save(handle, format="PNG", pnginfo=metadata, compress_level=1)
            return file_name, counter + 1
        except Exception:
            target_path.unlink(missing_ok=True)
            raise
    raise RuntimeError("无法生成唯一 PNG 输出文件名")


def _save_svg_unique(
    svg_bytes: bytes,
    full_output_folder: str,
    filename: str,
    counter: int,
) -> tuple[str, int]:
    """Write sanitized SVG bytes using exclusive creation so existing files are never overwritten."""
    folder = Path(full_output_folder)
    folder.mkdir(parents=True, exist_ok=True)
    for _ in range(64):
        token = uuid.uuid4().hex[:8]
        file_name = f"{filename}_{counter:05}_{token}.svg"
        target_path = folder / file_name
        try:
            handle = target_path.open("xb")
        except FileExistsError:
            counter += 1
            continue
        try:
            with handle:
                handle.write(svg_bytes)
            return file_name, counter + 1
        except Exception:
            target_path.unlink(missing_ok=True)
            raise
    raise RuntimeError("无法生成唯一 SVG 输出文件名")


def _read_svg_item(item: Any) -> bytes:
    if isinstance(item, BytesIO) or hasattr(item, "read"):
        pos = item.tell() if hasattr(item, "tell") else None
        try:
            if hasattr(item, "seek"):
                item.seek(0)
            raw = item.read(MAX_SVG_BYTES + 1)
        finally:
            if pos is not None and hasattr(item, "seek"):
                item.seek(pos)
        if isinstance(raw, str):
            if len(raw) > MAX_SVG_BYTES:
                fail("SVG 数据体积超出限制", "SVG payload exceeds maximum size limit")
            raw_bytes = extract_svg_from_text(raw).encode("utf-8")
            if len(raw_bytes) > MAX_SVG_BYTES:
                fail("SVG 数据体积超出限制", "SVG payload exceeds maximum size limit")
            return raw_bytes
        if isinstance(raw, (bytes, bytearray, memoryview)):
            if len(raw) > MAX_SVG_BYTES:
                fail("SVG 数据体积超出限制", "SVG payload exceeds maximum size limit")
            return bytes(raw)
        fail("SVG 输入对象数据无效", "Invalid SVG input stream")
    if isinstance(item, (bytes, bytearray, memoryview)):
        if len(item) > MAX_SVG_BYTES:
            fail("SVG 数据体积超出限制", "SVG payload exceeds maximum size limit")
        return bytes(item)
    if isinstance(item, str):
        if len(item) > MAX_SVG_BYTES:
            fail("SVG 数据体积超出限制", "SVG payload exceeds maximum size limit")
        raw_bytes = extract_svg_from_text(item).encode("utf-8")
        if len(raw_bytes) > MAX_SVG_BYTES:
            fail("SVG 数据体积超出限制", "SVG payload exceeds maximum size limit")
        return raw_bytes
    fail("SVG 输入类型无效", "Invalid SVG input type")


def _collect_svg_payloads(svg: Any, svg_text: Any) -> list[bytes]:
    if svg is not None:
        raw_items = getattr(svg, "data", None)
        items = list(raw_items) if isinstance(raw_items, (list, tuple)) else [svg]
        payloads = [_read_svg_item(item) for item in items if item is not None]
        if payloads:
            return payloads
    if isinstance(svg_text, str) and svg_text.strip():
        if len(svg_text) > MAX_SVG_BYTES:
            fail("SVG 数据体积超出限制", "SVG payload exceeds maximum size limit")
        raw_bytes = extract_svg_from_text(svg_text).encode("utf-8")
        if len(raw_bytes) > MAX_SVG_BYTES:
            fail("SVG 数据体积超出限制", "SVG payload exceeds maximum size limit")
        return [raw_bytes]
    fail(
        "输出模式 svg_vector 需要连接 svg 或 svg_text 输入",
        "Output mode svg_vector requires an svg or svg_text input",
    )


def _parse_layer_names(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, str):
        fail("layer_names 必须是字符串", "layer_names must be a string")
    return [part.strip() for part in _LAYER_NAME_SPLIT_RE.split(raw) if part.strip()]


class HenjiccOutput(io.ComfyNode):
    """Structured Photoshop bridge output node with standalone ComfyUI preview support."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        blend_choices = list(BLEND_MODES)
        post_choices = list(POST_PROCESS_MODES)
        order_choices = list(LAYER_ORDER_MODES)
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
                io.SVG.Input(
                    "svg",
                    optional=True,
                    tooltip="SVG vector input for svg_vector mode (from native SVG or vector generator nodes).",
                ),
                io.String.Input(
                    "svg_text",
                    default="",
                    multiline=True,
                    optional=True,
                    force_input=True,
                    tooltip="Raw <svg>...</svg> string input for svg_vector mode (e.g. OmniSVG / StarVector / LLM nodes).",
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
                                io.Boolean.Input("invert_mask", default=False, optional=True),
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
                                io.Combo.Input(
                                    "layer_order",
                                    options=order_choices,
                                    default="bottom_to_top",
                                    optional=True,
                                    tooltip="Stacking order for batch frames imported into the PS Layer Decomposition group.",
                                ),
                                io.String.Input(
                                    "layer_names",
                                    default="",
                                    multiline=False,
                                    optional=True,
                                    tooltip="Optional comma-separated layer names (e.g. Background, Subject, Foreground).",
                                ),
                                io.Combo.Input("blend_mode", options=blend_choices, default="normal"),
                                io.Int.Input("opacity", default=100, min=0, max=100, step=1),
                                io.Boolean.Input("save_to_disk", default=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "svg_vector",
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
        svg: Any = None,
        svg_text: str | None = None,
        layer_name: str = "",
    ) -> io.NodeOutput:
        if isinstance(output_mode, str):
            mode_cfg: dict[str, Any] = {"output_mode": output_mode}
        elif isinstance(output_mode, dict):
            # The host passes None for optional sub-inputs that the prompt omits.
            mode_cfg = {key: value for key, value in output_mode.items() if value is not None}
        else:
            fail("输出模式配置无效", "Invalid output_mode configuration")

        role = mode_cfg.get("output_mode")
        if role not in OUTPUT_ROLE_SET:
            fail(f"不支持的输出角色：{role}", f"Unsupported output role: {role}")

        save_to_disk = mode_cfg.get("save_to_disk", False)
        if type(save_to_disk) is not bool:
            fail("save_to_disk 必须是布尔值", "save_to_disk must be a boolean")

        clean_layer_name = layer_name.strip() if isinstance(layer_name, str) else ""

        folder_type = "output" if save_to_disk else "temp"
        base_dir = folder_paths.get_output_directory() if save_to_disk else folder_paths.get_temp_directory()
        os.makedirs(base_dir, exist_ok=True)

        if role == "svg_vector":
            blend_mode = mode_cfg.get("blend_mode", "normal")
            if blend_mode not in BLEND_MODE_SET:
                fail(f"不支持的混合模式：{blend_mode}", f"Unsupported blend mode: {blend_mode}")
            opacity = mode_cfg.get("opacity", 100)
            if type(opacity) is not int or not 0 <= opacity <= 100:
                fail("不透明度必须是 0 到 100 的整数", "Opacity must be an integer between 0 and 100")

            raw_svgs = _collect_svg_payloads(svg, svg_text)
            sanitized_items = [sanitize_svg_bytes(raw) for raw in raw_svgs]
            first_width, first_height = sanitized_items[0][1], sanitized_items[0][2]
            full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
                OUTPUT_FILENAME_PREFIX,
                base_dir,
                first_width,
                first_height,
            )
            subfolder_norm = subfolder.replace("\\", "/")

            saved_ui_entries: list[dict[str, str]] = []
            structured_entries: list[dict[str, Any]] = []
            total_svgs = len(sanitized_items)
            for index, (svg_bytes, width, height) in enumerate(sanitized_items):
                saved_filename, counter = _save_svg_unique(
                    svg_bytes,
                    full_output_folder,
                    filename,
                    counter,
                )
                item_layer_name = (
                    f"{clean_layer_name} {index + 1}"
                    if clean_layer_name and total_svgs > 1
                    else clean_layer_name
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
                        "format": "svg",
                        "hasAlpha": True,
                        "layerName": item_layer_name,
                        "blendMode": blend_mode,
                        "opacity": opacity,
                        "postProcess": None,
                        "width": int(width),
                        "height": int(height),
                        "index": index,
                    }
                )

            return io.NodeOutput(
                ui={
                    "images": saved_ui_entries,
                    "henjicc_outputs": structured_entries,
                }
            )

        is_mask_role = role in MASK_OUTPUT_ROLES
        blend_mode: str | None = None
        opacity: int | None = None
        post_process: str | None = None
        layer_order = "bottom_to_top"
        custom_layer_names: list[str] = []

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
                invert_mask = mode_cfg.get("invert_mask", False)
                if type(invert_mask) is not bool:
                    fail("invert_mask 必须是布尔值", "invert_mask must be a boolean")
                frames = _prepare_rgba_cutout(validated_images, mask, invert_mask=invert_mask)
            elif role == "layer_stack":
                layer_order = mode_cfg.get("layer_order", "bottom_to_top")
                if layer_order not in LAYER_ORDER_SET:
                    fail(f"不支持的图层顺序：{layer_order}", f"Unsupported layer order: {layer_order}")
                custom_layer_names = _parse_layer_names(mode_cfg.get("layer_names", ""))
                frames = validated_images
            else:
                frames = validated_images

        first_height, first_width = int(frames.shape[1]), int(frames.shape[2])
        full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
            OUTPUT_FILENAME_PREFIX,
            base_dir,
            first_width,
            first_height,
        )
        subfolder_norm = subfolder.replace("\\", "/")
        metadata = _create_png_metadata(cls)

        batch_size = int(frames.shape[0])
        ordered_items: list[tuple[torch.Tensor, str]] = []
        for orig_index in range(batch_size):
            explicit_name = custom_layer_names[orig_index] if orig_index < len(custom_layer_names) else ""
            ordered_items.append((frames[orig_index], explicit_name))
        if role == "layer_stack" and layer_order == "top_to_bottom":
            ordered_items.reverse()

        saved_ui_entries = []
        structured_entries = []

        for index, (frame, explicit_name) in enumerate(ordered_items):
            pil_img, has_alpha = _tensor_frame_to_pil(frame, is_mask=is_mask_role)
            saved_filename, counter = _save_png_unique(
                pil_img,
                full_output_folder,
                filename,
                counter,
                metadata,
            )
            if role == "layer_stack":
                frame_layer_name = (
                    explicit_name
                    or (f"{clean_layer_name} {index + 1}" if clean_layer_name and batch_size > 1 else clean_layer_name)
                )
            else:
                frame_layer_name = clean_layer_name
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
                    "format": "png",
                    "hasAlpha": has_alpha,
                    "layerName": frame_layer_name,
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


def _parse_option_choices(raw_choices: Any) -> list[tuple[str, str]]:
    """Parse multiline dropdown choices ('Label=Value' or 'Value') into (label, value) pairs."""
    if not isinstance(raw_choices, str):
        return []
    parsed: list[tuple[str, str]] = []
    seen_values: set[str] = set()
    for line in raw_choices.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if "=" in stripped:
            lhs, rhs = stripped.split("=", 1)
            opt_label = lhs.strip()
            opt_value = rhs.strip()
            if opt_value:
                entry = (opt_label or opt_value, opt_value)
            elif opt_label:
                entry = (opt_label, opt_label)
            else:
                continue
        else:
            entry = (stripped, stripped)
        if entry[1] in seen_values:
            continue
        seen_values.add(entry[1])
        parsed.append(entry)
    return parsed


def _require_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        fail(f"PS 选项的 {name} 必须是有限数值", f"PS Option {name} must be a finite number")
    return float(value)


class HenjiccPSOption(io.ComfyNode):
    """Custom Photoshop parameter node exposing dropdown, slider, toggle, or text options."""

    @classmethod
    def define_schema(cls) -> io.Schema:
        return io.Schema(
            node_id="HenjiccPSOption",
            display_name="PS Option",
            category="Henjicc/PS",
            inputs=[
                io.String.Input("label", default="", multiline=False, optional=True),
                io.Combo.Input("placement", options=list(OPTION_PLACEMENTS), default="primary"),
                io.DynamicCombo.Input(
                    "control",
                    options=[
                        io.DynamicCombo.Option(
                            "dropdown",
                            [
                                io.String.Input("choices", default="", multiline=True),
                                io.String.Input("value", default="", multiline=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "slider",
                            [
                                io.Float.Input("value", default=0.5, min=-1e9, max=1e9, step=0.01),
                                io.Float.Input("min", default=0.0, min=-1e9, max=1e9, step=0.01),
                                io.Float.Input("max", default=1.0, min=-1e9, max=1e9, step=0.01),
                                io.Float.Input("step", default=0.05, min=1e-6, max=1e9, step=0.01),
                                io.Boolean.Input("integer", default=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "toggle",
                            [
                                io.Boolean.Input("value", default=False),
                            ],
                        ),
                        io.DynamicCombo.Option(
                            "text",
                            [
                                io.String.Input("value", default="", multiline=True),
                            ],
                        ),
                    ],
                ),
            ],
            outputs=[
                io.AnyType.Output("value"),
            ],
        )

    @classmethod
    def execute(
        cls,
        control: io.DynamicCombo.Type,
        placement: str = "primary",
        label: str = "",
    ) -> io.NodeOutput:
        if placement not in OPTION_PLACEMENT_SET:
            fail(f"不支持的显示位置：{placement}", f"Unsupported placement: {placement}")

        if isinstance(control, str):
            cfg: dict[str, Any] = {"control": control}
        elif isinstance(control, dict):
            cfg = {k: v for k, v in control.items() if v is not None}
        else:
            fail("PS 选项控件配置无效", "Invalid PS Option control configuration")

        kind = cfg.get("control")
        if kind not in OPTION_CONTROL_KIND_SET:
            fail(f"不支持的控件类型：{kind}", f"Unsupported control kind: {kind}")

        if kind == "dropdown":
            choices = _parse_option_choices(cfg.get("choices", ""))
            if not choices:
                fail(
                    "PS 选项的下拉选项不能为空，请至少填写一行选项",
                    "PS Option dropdown choices cannot be empty; provide at least one option line",
                )
            raw_val = cfg.get("value", "")
            if not isinstance(raw_val, str):
                fail("PS 选项的下拉当前值必须是字符串", "PS Option dropdown value must be a string")
            out_val = raw_val if raw_val else choices[0][1]
            return io.NodeOutput(out_val)

        if kind == "slider":
            num_val = _require_finite_number(cfg.get("value", 0.5), "value")
            min_val = _require_finite_number(cfg.get("min", 0.0), "min")
            max_val = _require_finite_number(cfg.get("max", 1.0), "max")
            step_val = _require_finite_number(cfg.get("step", 0.05), "step")
            if min_val >= max_val:
                fail(
                    f"PS 选项的最小值（{min_val}）必须小于最大值（{max_val}）",
                    f"PS Option min ({min_val}) must be less than max ({max_val})",
                )
            if step_val <= 0:
                fail("PS 选项的步长必须大于 0", "PS Option step must be greater than 0")
            if num_val < min_val or num_val > max_val:
                fail(
                    f"PS 选项的数值 {num_val} 超出范围 [{min_val}, {max_val}]",
                    f"PS Option value {num_val} is out of range [{min_val}, {max_val}]",
                )
            is_integer = cfg.get("integer", False)
            if type(is_integer) is not bool:
                fail("PS 选项的 integer 必须是布尔值", "PS Option integer flag must be a boolean")
            return io.NodeOutput(int(round(num_val)) if is_integer else float(num_val))

        if kind == "toggle":
            bool_val = cfg.get("value", False)
            if type(bool_val) is not bool:
                fail("PS 选项的开关值必须是布尔值", "PS Option toggle value must be a boolean")
            return io.NodeOutput(bool_val)

        text_val = cfg.get("value", "")
        if not isinstance(text_val, str):
            fail("PS 选项的文本值必须是字符串", "PS Option text value must be a string")
        return io.NodeOutput(text_val)


PS_BRIDGE_NODES = [HenjiccLayerInput, HenjiccOutput, HenjiccPSOption]
