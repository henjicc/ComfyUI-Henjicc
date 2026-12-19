"""Hardware- and model-footprint-aware safe resolution budget for ComfyUI workflows."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import math
import os
from typing import Any

_GIB = 1024 ** 3
_DEFAULT_UNET_GIB = 8.0
_BASE_GIB_PER_MP = 2.6
_MIN_SAFE_MP = 0.75
_UNKNOWN_VRAM_FALLBACK_MP = 2.0
_UNKNOWN_VRAM_FALLBACK_MAX_SIDE = 2048

_UNET_CLASSES = frozenset({
    "UNETLoader",
    "UnetLoaderGGUF",
    "DiffusionModelLoader",
    "CheckpointLoaderSimple",
    "CheckpointLoader",
    "CheckpointLoaderNF4",
    "NunchakuFluxDiTLoader",
    "NunchakuQwenImageDiTLoader",
})

_CLIP_CLASSES = frozenset({
    "CLIPLoader",
    "DualCLIPLoader",
    "TripleCLIPLoader",
    "QuadrupleCLIPLoader",
    "CLIPLoaderGGUF",
    "DualCLIPLoaderGGUF",
})

_VAE_CLASSES = frozenset({"VAELoader"})

_CFG_NODE_CLASSES = frozenset({
    "KSampler",
    "KSamplerAdvanced",
    "CFGGuider",
    "DualCFGGuider",
})

_MULTI_REF_NODE_CLASSES = frozenset({
    "ReferenceMultiLatent",
    "ReferenceLatent",
    "TextEncodeQwenImage21",
    "TextEncodeQwenImageEdit",
    "TextEncodeQwenImageEditPlus",
    "TextEncodeMOSSImageEdit",
    "TextEncodeMingImageEdit",
    "MiniMaxH3ImageConditioning",
    "HiDreamO1ReferenceImages",
})

_LAYERED_NODE_CLASSES = frozenset({"EmptyQwenImageLayeredLatentImage"})

_FIELD_FOLDERS: dict[str, tuple[str, ...]] = {
    "unet_name": ("diffusion_models", "unet"),
    "ckpt_name": ("checkpoints",),
    "clip_name": ("text_encoders", "clip"),
    "clip_name1": ("text_encoders", "clip"),
    "clip_name2": ("text_encoders", "clip"),
    "clip_name3": ("text_encoders", "clip"),
    "vae_name": ("vae",),
    "lora_name": ("loras",),
    "model_name": ("diffusion_models", "unet", "checkpoints"),
}


def detect_vram_info() -> dict[str, int]:
    """Detect GPU total VRAM, ComfyUI reserved VRAM, and host RAM without raising."""
    total_vram = 0
    reserved_vram = 0
    total_ram = 0

    try:
        import comfy.model_management as mm

        dev = mm.get_torch_device()
        total_vram = max(0, int(mm.get_total_memory(dev)))
        extra_reserved = getattr(mm, "EXTRA_RESERVED_VRAM", 0)
        if isinstance(extra_reserved, (int, float)) and extra_reserved > 0:
            reserved_vram = int(extra_reserved)
    except Exception:
        pass

    if total_vram <= 0:
        try:
            import pynvml

            pynvml.nvmlInit()
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
            total_vram = max(0, int(mem.total))
        except Exception:
            pass

    try:
        import psutil

        total_ram = max(0, int(psutil.virtual_memory().total))
    except Exception:
        pass

    return {
        "vramTotalBytes": total_vram,
        "vramReservedBytes": reserved_vram,
        "ramTotalBytes": total_ram,
    }


def _default_file_size_resolver(class_type: str, field: str, filename: str) -> int:
    """Resolve real on-disk byte size of a model reference via ComfyUI's folder_paths."""
    if not filename:
        return 0
    folders = _FIELD_FOLDERS.get(field)
    if not folders:
        if class_type in _UNET_CLASSES:
            folders = ("diffusion_models", "unet", "checkpoints")
        elif class_type in _CLIP_CLASSES:
            folders = ("text_encoders", "clip")
        elif class_type in _VAE_CLASSES:
            folders = ("vae",)
        else:
            return 0

    try:
        import folder_paths
    except Exception:
        return 0

    for folder in folders:
        try:
            full_path = folder_paths.get_full_path(folder, filename)
            if full_path and os.path.isfile(full_path):
                return int(os.path.getsize(full_path))
        except Exception:
            continue
    return 0


def _classify_model_role(class_type: str, field: str) -> str | None:
    if field in ("unet_name", "ckpt_name") or (class_type in _UNET_CLASSES and field == "model_name"):
        return "unet"
    if field in ("clip_name", "clip_name1", "clip_name2", "clip_name3") or class_type in _CLIP_CLASSES:
        return "clip"
    if field == "vae_name" or class_type in _VAE_CLASSES:
        return "vae"
    return None


def _prompt_has_active_media_images(prompt: Mapping[str, Any]) -> bool | None:
    """Inspect HenjiccSuperLoader / LoadImage inputs to see if edit images are active."""
    saw_super_loader = False
    for node in prompt.values():
        if not isinstance(node, Mapping):
            continue
        cls = node.get("class_type")
        inputs = node.get("inputs")
        if not isinstance(inputs, Mapping):
            continue
        if cls == "HenjiccSuperLoader":
            saw_super_loader = True
            raw_media = inputs.get("media")
            if isinstance(raw_media, str) and raw_media.strip():
                try:
                    import json

                    parsed = json.loads(raw_media)
                    if isinstance(parsed, Mapping):
                        items = parsed.get("items")
                        if isinstance(items, list) and len(items) > 0:
                            return True
                        if parsed.get("task_mode") == "edit":
                            return True
                except Exception:
                    pass
        elif cls == "LoadImage":
            img = inputs.get("image")
            if isinstance(img, str) and img.strip():
                return True
    return False if saw_super_loader else None


def inspect_model_footprint(
    *,
    prompt: Mapping[str, Any] | None = None,
    model_refs: list[Mapping[str, Any]] | None = None,
    node_classes: list[str] | None = None,
    hints: Mapping[str, Any] | None = None,
    file_size_resolver: Callable[[str, str, str], int] | None = None,
) -> dict[str, Any]:
    """Extract real disk weight footprint and structural activation flags from a workflow."""
    resolver = file_size_resolver or _default_file_size_resolver
    refs: list[tuple[str, str, str]] = []
    seen_refs: set[tuple[str, str, str]] = set()

    uses_cfg = False
    has_multi_ref_node = False
    is_layered = False

    if isinstance(prompt, Mapping):
        for node in prompt.values():
            if not isinstance(node, Mapping):
                continue
            cls = node.get("class_type")
            inputs = node.get("inputs")
            if not isinstance(cls, str) or not isinstance(inputs, Mapping):
                continue
            if cls in _CFG_NODE_CLASSES:
                cfg_val = inputs.get("cfg")
                if isinstance(cfg_val, (int, float)) and not isinstance(cfg_val, bool) and float(cfg_val) > 1.05:
                    uses_cfg = True
            if cls in _MULTI_REF_NODE_CLASSES:
                has_multi_ref_node = True
            if cls in _LAYERED_NODE_CLASSES:
                is_layered = True

            for field, val in inputs.items():
                if not isinstance(val, str) or not val.strip():
                    continue
                if _classify_model_role(cls, field) is not None:
                    key = (cls, field, val)
                    if key not in seen_refs:
                        seen_refs.add(key)
                        refs.append(key)

    if isinstance(node_classes, list):
        for cls in node_classes:
            if not isinstance(cls, str):
                continue
            if cls in _MULTI_REF_NODE_CLASSES:
                has_multi_ref_node = True
            if cls in _LAYERED_NODE_CLASSES:
                is_layered = True

    if isinstance(model_refs, list):
        for ref in model_refs:
            if not isinstance(ref, Mapping):
                continue
            cls = ref.get("classType")
            field = ref.get("field")
            val = ref.get("value")
            if not (isinstance(cls, str) and isinstance(field, str) and isinstance(val, str) and val.strip()):
                continue
            key = (cls, field, val)
            if key not in seen_refs:
                seen_refs.add(key)
                refs.append(key)

    unet_bytes = 0
    clip_bytes = 0
    vae_bytes = 0
    seen_files: set[tuple[str, str]] = set()
    for cls, field, val in refs:
        role = _classify_model_role(cls, field)
        if role is None:
            continue
        file_key = (role, val)
        if file_key in seen_files:
            continue
        seen_files.add(file_key)
        size = max(0, int(resolver(cls, field, val) or 0))
        if role == "unet":
            unet_bytes = max(unet_bytes, size)
        elif role == "clip":
            clip_bytes += size
        elif role == "vae":
            vae_bytes = max(vae_bytes, size)

    is_multi_ref = has_multi_ref_node
    if isinstance(prompt, Mapping) and has_multi_ref_node:
        active_media = _prompt_has_active_media_images(prompt)
        if active_media is False:
            # Dual-mode T2I+Edit workflow executing in pure T2I mode has no reference tokens.
            is_multi_ref = False

    if isinstance(hints, Mapping):
        if isinstance(hints.get("usesCfg"), bool):
            uses_cfg = hints["usesCfg"]
        if isinstance(hints.get("isMultiRef"), bool):
            is_multi_ref = hints["isMultiRef"]
        if isinstance(hints.get("isLayered"), bool):
            is_layered = hints["isLayered"]

    return {
        "unetBytes": unet_bytes,
        "clipBytes": clip_bytes,
        "vaeBytes": vae_bytes,
        "usesCfg": uses_cfg,
        "isMultiRef": is_multi_ref,
        "isLayered": is_layered,
    }


def compute_vram_resolution_budget(
    *,
    vram_total_bytes: int,
    vram_reserved_bytes: int = 0,
    unet_bytes: int = 0,
    clip_bytes: int = 0,
    uses_cfg: bool = False,
    is_multi_ref: bool = False,
    is_layered: bool = False,
    hard_max_mp: float | None = None,
) -> dict[str, Any]:
    """Compute theoretical safe megapixel & maxSide limits from GPU VRAM and model weights."""
    hard_cap = (
        float(hard_max_mp)
        if isinstance(hard_max_mp, (int, float))
        and not isinstance(hard_max_mp, bool)
        and math.isfinite(hard_max_mp)
        and hard_max_mp > 0
        else None
    )

    if not isinstance(vram_total_bytes, (int, float)) or vram_total_bytes <= 0:
        safe_mp = _UNKNOWN_VRAM_FALLBACK_MP
        if hard_cap is not None:
            safe_mp = min(safe_mp, hard_cap)
        safe_mp = round(max(_MIN_SAFE_MP, safe_mp), 2)
        return {
            "vramTotalBytes": 0,
            "vramReservedBytes": max(0, int(vram_reserved_bytes or 0)),
            "unetBytes": max(0, int(unet_bytes or 0)),
            "clipBytes": max(0, int(clip_bytes or 0)),
            "usesCfg": bool(uses_cfg),
            "isMultiRef": bool(is_multi_ref),
            "isLayered": bool(is_layered),
            "safeMegapixels": safe_mp,
            "maxSide": _UNKNOWN_VRAM_FALLBACK_MAX_SIDE,
        }

    vram_total_gib = float(vram_total_bytes) / _GIB
    vram_reserved_gib = max(0.0, float(vram_reserved_bytes or 0)) / _GIB

    # 1. Usable VRAM after OS/WDDM display reserve and explicit --reserve-vram
    os_reserve_gib = min(3.0, max(1.0, vram_total_gib * 0.12))
    effective_reserve_gib = max(os_reserve_gib, vram_reserved_gib)
    usable_gib = max(2.0, vram_total_gib - effective_reserve_gib)

    # 2. Activation headroom during DiT denoising
    # When UNet exceeds ~78% of usable VRAM, ComfyUI activates async weight offloading and
    # keeps ~22% of usable VRAM for activations — keep resolution lean to prevent PCIe thrashing.
    unet_gib = (float(unet_bytes) / _GIB) if unet_bytes > 0 else _DEFAULT_UNET_GIB
    headroom_gib = max(usable_gib * 0.22, usable_gib - unet_gib * 1.05)

    if clip_bytes > 0 and (float(clip_bytes) / _GIB) > usable_gib * 0.85:
        headroom_gib *= 0.90

    # 3. Activation + VAE peak memory per megapixel
    gib_per_mp = _BASE_GIB_PER_MP
    if uses_cfg:
        gib_per_mp *= 1.32
    if is_multi_ref:
        gib_per_mp *= 1.28
    if is_layered:
        gib_per_mp *= 2.5

    raw_mp = headroom_gib / gib_per_mp

    # 4. Architectural / RoPE coherence ceiling scaled gently with GPU VRAM tier
    if vram_total_gib >= 32.0:
        arch_max_mp = 6.0
    elif vram_total_gib >= 20.0:
        arch_max_mp = 4.2
    else:
        arch_max_mp = 3.2

    if hard_cap is not None:
        arch_max_mp = min(arch_max_mp, hard_cap)

    safe_mp = round(max(_MIN_SAFE_MP, min(arch_max_mp, raw_mp)), 2)
    # Allow wide/tall aspects up to ~2.4:1 within the megapixel ceiling.
    max_side = int(min(4096, max(1024, round(math.sqrt(safe_mp * 1_000_000) * 1.65 / 64) * 64)))

    return {
        "vramTotalBytes": int(vram_total_bytes),
        "vramReservedBytes": int(max(0, vram_reserved_bytes or 0)),
        "unetBytes": int(max(0, unet_bytes or 0)),
        "clipBytes": int(max(0, clip_bytes or 0)),
        "usesCfg": bool(uses_cfg),
        "isMultiRef": bool(is_multi_ref),
        "isLayered": bool(is_layered),
        "safeMegapixels": safe_mp,
        "maxSide": max_side,
    }


def estimate_prompt_vram_budget(
    *,
    prompt: Mapping[str, Any] | None = None,
    model_refs: list[Mapping[str, Any]] | None = None,
    node_classes: list[str] | None = None,
    hints: Mapping[str, Any] | None = None,
    hard_max_mp: float | None = None,
    vram_info: Mapping[str, int] | None = None,
    file_size_resolver: Callable[[str, str, str], int] | None = None,
) -> dict[str, Any]:
    """Convenience entry combining live VRAM detection, disk model sizes, and physics budget."""
    hw = dict(vram_info) if vram_info is not None else detect_vram_info()
    fp = inspect_model_footprint(
        prompt=prompt,
        model_refs=model_refs,
        node_classes=node_classes,
        hints=hints,
        file_size_resolver=file_size_resolver,
    )
    return compute_vram_resolution_budget(
        vram_total_bytes=int(hw.get("vramTotalBytes", 0) or 0),
        vram_reserved_bytes=int(hw.get("vramReservedBytes", 0) or 0),
        unet_bytes=fp["unetBytes"],
        clip_bytes=fp["clipBytes"],
        uses_cfg=fp["usesCfg"],
        is_multi_ref=fp["isMultiRef"],
        is_layered=fp["isLayered"],
        hard_max_mp=hard_max_mp,
    )
