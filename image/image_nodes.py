"""V3 image collection and multi-function workflow helper nodes."""

import math
import re

import torch
import torch.nn.functional as F
from comfy_api.latest import io

from .image_collection import check_pixels, fail


def _validate_image_tensor(tensor, label_zh, label_en):
    if (
        not isinstance(tensor, torch.Tensor)
        or tensor.ndim != 4
        or tensor.shape[0] < 1
        or min(tensor.shape[1:3]) < 1
        or tensor.shape[-1] not in (3, 4)
        or not tensor.is_floating_point()
    ):
        fail(f"{label_zh}无效", f"Invalid {label_en}")


def _validate_mask_tensor(mask):
    if (
        not isinstance(mask, torch.Tensor)
        or mask.ndim not in (2, 3)
        or min(mask.shape[-2:]) < 1
        or not mask.is_floating_point()
    ):
        fail("遮罩张量无效", "Invalid mask tensor")
    return mask.unsqueeze(0) if mask.ndim == 2 else mask


def _broadcast_batch(tensor, batch_size):
    if tensor.shape[0] == batch_size:
        return tensor
    if tensor.shape[0] == 1:
        return tensor.expand(batch_size, *tensor.shape[1:])
    if tensor.shape[0] > batch_size:
        return tensor[:batch_size]
    pad = tensor[-1:].expand(batch_size - tensor.shape[0], *tensor.shape[1:])
    return torch.cat((tensor, pad), dim=0)


def _feather_mask(mask, radius):
    """Apply a 2-pass separable box blur with edge clamping for smooth seam feathering."""
    if radius <= 0:
        return mask
    h, w = mask.shape[-2], mask.shape[-1]
    effective = min(radius, max(1, min(h, w) - 1))
    if effective <= 0:
        return mask
    kernel = 2 * effective + 1
    x = mask.unsqueeze(1)
    for _ in range(2):
        x = F.pad(x, (effective, effective, 0, 0), mode="replicate")
        x = F.avg_pool2d(x, kernel_size=(1, kernel), stride=1)
        x = F.pad(x, (0, 0, effective, effective), mode="replicate")
        x = F.avg_pool2d(x, kernel_size=(kernel, 1), stride=1)
    return x[:, 0].clamp(0.0, 1.0)


class HenjiccImageListToSlots(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="HenjiccImageListToSlots",
            display_name="Image List to Slots",
            category="Henjicc/Image",
            is_input_list=True,
            inputs=[
                io.Image.Input("images"),
                io.Boolean.Input("strip_alpha", default=False, optional=True),
            ],
            outputs=[io.Image.Output(f"image_{i}") for i in range(1, 17)],
        )

    @classmethod
    def execute(cls, images, strip_alpha=False):
        strip = bool(strip_alpha[0]) if isinstance(strip_alpha, (list, tuple)) and strip_alpha else bool(strip_alpha)
        slots = []
        for image in images:
            if (
                not isinstance(image, torch.Tensor)
                or image.ndim != 4
                or image.shape[0] < 1
                or min(image.shape[1:3]) < 1
                or image.shape[-1] not in (3, 4)
                or not image.is_floating_point()
            ):
                fail("图片列表包含无效图片", "Image list contains an invalid image")
            if len(slots) + image.shape[0] > 16:
                fail("当前分配器最多支持 16 张图片", "This slot allocator supports at most 16 images")
            if strip and image.shape[-1] == 4:
                image = image[..., :3]
            slots.extend(image[i : i + 1] for i in range(image.shape[0]))
        return io.NodeOutput(*slots, *([None] * (16 - len(slots))))


class HenjiccPixelSnapback(io.ComfyNode):
    """Restore unedited pixels from the reference image to eliminate multi-round VAE drift."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="HenjiccPixelSnapback",
            display_name="Pixel Snapback",
            category="Henjicc/Image",
            inputs=[
                io.Image.Input("edited"),
                io.Image.Input("reference"),
                io.Mask.Input("mask", optional=True),
                io.Float.Input("threshold", default=0.06, min=0.0, max=0.5, step=0.005),
                io.Int.Input("feather_px", default=6, min=0, max=64, step=1),
                io.Combo.Input("mode", options=["auto_diff", "mask_only", "mask_and_diff"], default="auto_diff"),
                io.Boolean.Input("enabled", default=True),
            ],
            outputs=[
                io.Image.Output("image"),
                io.Mask.Output("diff_mask"),
            ],
        )

    @classmethod
    def execute(cls, edited, reference, mask=None, threshold=0.06, feather_px=6, mode="auto_diff", enabled=True):
        _validate_image_tensor(edited, "编辑图", "edited image")
        _validate_image_tensor(reference, "原图", "reference image")
        if mode not in {"auto_diff", "mask_only", "mask_and_diff"}:
            fail("像素回弹模式无效", "Invalid pixel snapback mode")
        if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0.0 <= threshold <= 0.5:
            fail("像素回弹阈值无效", "Invalid snapback threshold")
        if type(feather_px) is not int or not 0 <= feather_px <= 64:
            fail("羽化半径无效", "Invalid feather radius")

        batch, height, width, channels = edited.shape
        check_pixels(batch * height * width)
        if not enabled:
            return io.NodeOutput(edited, torch.ones((batch, height, width), dtype=edited.dtype, device=edited.device))

        ref = _broadcast_batch(reference.to(device=edited.device, dtype=edited.dtype), batch)
        if ref.shape[1:3] != (height, width):
            ref = F.interpolate(
                ref.movedim(-1, 1),
                size=(height, width),
                mode="bicubic",
                align_corners=False,
            ).clamp(0.0, 1.0).movedim(1, -1)

        edited_rgb = edited[..., :3]
        ref_rgb = ref[..., :3]

        diff_map = (edited_rgb - ref_rgb).abs().amax(dim=-1)
        if threshold <= 0.0:
            diff_alpha = (diff_map > 1e-5).to(edited.dtype)
        else:
            low = threshold * 0.5
            diff_alpha = ((diff_map - low) / max(threshold - low, 1e-5)).clamp(0.0, 1.0)

        ext_mask = None
        if mask is not None:
            m = _validate_mask_tensor(mask).to(device=edited.device, dtype=edited.dtype)
            m = _broadcast_batch(m, batch)
            if m.shape[1:3] != (height, width):
                m = F.interpolate(
                    m.unsqueeze(1),
                    size=(height, width),
                    mode="bilinear",
                    align_corners=False,
                )[:, 0].clamp(0.0, 1.0)
            ext_mask = m.clamp(0.0, 1.0)

        if mode == "mask_only":
            alpha = ext_mask if ext_mask is not None else torch.ones((batch, height, width), dtype=edited.dtype, device=edited.device)
        elif mode == "mask_and_diff":
            if ext_mask is not None and bool(torch.any(ext_mask > 1e-4).item()):
                alpha = (ext_mask * diff_alpha).clamp(0.0, 1.0)
            else:
                alpha = diff_alpha
        else:
            alpha = diff_alpha

        alpha = _feather_mask(alpha, feather_px)
        blended_rgb = (ref_rgb * (1.0 - alpha.unsqueeze(-1)) + edited_rgb * alpha.unsqueeze(-1)).clamp(0.0, 1.0)
        if channels == 4:
            if ref.shape[-1] == 4:
                blended_a = (ref[..., 3:4] * (1.0 - alpha.unsqueeze(-1)) + edited[..., 3:4] * alpha.unsqueeze(-1)).clamp(0.0, 1.0)
            else:
                blended_a = edited[..., 3:4]
            result = torch.cat((blended_rgb, blended_a), dim=-1)
        else:
            result = blended_rgb
        return io.NodeOutput(result, alpha)


class HenjiccMinMegapixelResize(io.ComfyNode):
    """Clamp image megapixels between an optional floor and ceiling with stride alignment."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="HenjiccMinMegapixelResize",
            display_name="Megapixel Clamp & Align",
            category="Henjicc/Image",
            inputs=[
                io.Image.Input("image"),
                io.Float.Input("min_megapixels", default=1.0, min=0.0, max=16.0, step=0.1),
                io.Float.Input("max_megapixels", default=2.2, min=0.0, max=32.0, step=0.1),
                io.Combo.Input("alignment", options=["8", "16", "32", "64"], default="32"),
                io.Combo.Input("method", options=["lanczos", "bicubic", "bilinear", "area"], default="lanczos"),
            ],
            outputs=[
                io.Image.Output("image"),
                io.Int.Output("width"),
                io.Int.Output("height"),
                io.Boolean.Output("was_resized"),
            ],
        )

    @classmethod
    def execute(cls, image, min_megapixels=1.0, max_megapixels=2.2, alignment="32", method="lanczos"):
        _validate_image_tensor(image, "输入图片", "input image")
        if alignment not in {"8", "16", "32", "64"}:
            fail("对齐倍数无效", "Invalid alignment")
        if method not in {"lanczos", "bicubic", "bilinear", "area"}:
            fail("缩放插值方式无效", "Invalid resize method")
        if (
            type(min_megapixels) not in (int, float)
            or type(max_megapixels) not in (int, float)
            or not math.isfinite(min_megapixels)
            or not math.isfinite(max_megapixels)
            or min_megapixels < 0
            or max_megapixels < 0
        ):
            fail("百万像素范围无效", "Invalid megapixel bounds")
        if min_megapixels > 0 and max_megapixels > 0 and min_megapixels > max_megapixels:
            fail("最小百万像素不能大于最大百万像素", "min_megapixels cannot exceed max_megapixels")

        batch, orig_h, orig_w, _ = image.shape
        grid = int(alignment)
        pixels = orig_w * orig_h
        if min_megapixels > 0 and pixels < min_megapixels * 1_000_000:
            scale = math.sqrt((min_megapixels * 1_000_000) / pixels)
            target_w = max(grid, math.ceil(orig_w * scale / grid) * grid)
            target_h = max(grid, math.ceil(orig_h * scale / grid) * grid)
        elif max_megapixels > 0 and pixels > max_megapixels * 1_000_000:
            scale = math.sqrt((max_megapixels * 1_000_000) / pixels)
            target_w = max(grid, math.floor(orig_w * scale / grid) * grid)
            target_h = max(grid, math.floor(orig_h * scale / grid) * grid)
        else:
            target_w = max(grid, round(orig_w / grid) * grid)
            target_h = max(grid, round(orig_h / grid) * grid)
        check_pixels(batch * target_w * target_h)

        if (target_w, target_h) == (orig_w, orig_h):
            return io.NodeOutput(image, orig_w, orig_h, False)

        import comfy.utils

        resized = comfy.utils.common_upscale(
            image.movedim(-1, 1),
            target_w,
            target_h,
            method,
            "disabled",
        ).movedim(1, -1)
        return io.NodeOutput(resized, target_w, target_h, True)


class HenjiccMaskOverlay(io.ComfyNode):
    """Overlay a semi-transparent tint color on masked regions (e.g. 40% green for Qwen removal LoRA)."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="HenjiccMaskOverlay",
            display_name="Mask Color Overlay",
            category="Henjicc/Image",
            inputs=[
                io.Image.Input("image"),
                io.Mask.Input("mask", optional=True),
                io.String.Input("color", default="#00FF00"),
                io.Float.Input("opacity", default=0.4, min=0.0, max=1.0, step=0.05),
                io.Boolean.Input("invert_mask", default=False),
                io.Boolean.Input("enabled", default=True),
            ],
            outputs=[io.Image.Output("image")],
        )

    @classmethod
    def execute(cls, image, mask=None, color="#00FF00", opacity=0.4, invert_mask=False, enabled=True):
        _validate_image_tensor(image, "输入图片", "input image")
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color.strip()):
            fail("叠加颜色应为 #RRGGBB", "Overlay color must be #RRGGBB")
        if type(opacity) not in (int, float) or not math.isfinite(opacity) or not 0.0 <= opacity <= 1.0:
            fail("不透明度必须在 0 到 1 之间", "Opacity must be between 0 and 1")

        if not enabled or mask is None or opacity <= 0.0:
            return io.NodeOutput(image)

        batch, height, width, channels = image.shape
        check_pixels(batch * height * width)
        m = _validate_mask_tensor(mask).to(device=image.device, dtype=image.dtype)
        m = _broadcast_batch(m, batch)
        if m.shape[1:3] != (height, width):
            m = F.interpolate(
                m.unsqueeze(1),
                size=(height, width),
                mode="bilinear",
                align_corners=False,
            )[:, 0].clamp(0.0, 1.0)
        if invert_mask:
            m = (1.0 - m).clamp(0.0, 1.0)
        else:
            m = m.clamp(0.0, 1.0)

        hex_color = color.strip()
        rgb_tint = torch.tensor(
            [int(hex_color[i : i + 2], 16) / 255.0 for i in (1, 3, 5)],
            dtype=image.dtype,
            device=image.device,
        ).view(1, 1, 1, 3)

        weight = (m * float(opacity)).unsqueeze(-1)
        blended_rgb = (image[..., :3] * (1.0 - weight) + rgb_tint * weight).clamp(0.0, 1.0)
        if channels == 4:
            result = torch.cat((blended_rgb, image[..., 3:4]), dim=-1)
        else:
            result = blended_rgb
        return io.NodeOutput(result)

