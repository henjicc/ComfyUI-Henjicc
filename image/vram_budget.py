"""Loose hardware safety ceiling (VRAM + RAM offloading pool + Tiled VAE) for ComfyUI."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import math
import os
from typing import Any

_GIB = 1024 ** 3
_DEFAULT_RAM_GIB = 32.0
_DEFAULT_WEIGHTS_GIB = 12.0
_MIN_SAFE_MP = 0.5
_MAX_ABSOLUTE_MP = 24.0
_UNKNOWN_VRAM_FALLBACK_MP = 4.2
_UNKNOWN_VRAM_FALLBACK_MAX_SIDE = 3072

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

_TILED_VAE_CLASSES = frozenset({"VAEDecodeTiled", "VAEEncodeTiled"})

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


def _detect_dxgi_dedicated_vram(
    *,
    device: Any = None,
    preferred_name: str | None = None,
) -> int:
    """Return Windows DXGI DedicatedVideoMemory bytes for the active GPU, or 0 if unavailable."""
    try:
        from ..ps_bridge.telemetry import get_primary_dxgi_adapter, infer_gpu_vendor_id

        vendor_id = infer_gpu_vendor_id(device, preferred_name)
        adapter = get_primary_dxgi_adapter(
            preferred_name=preferred_name,
            preferred_vendor_id=vendor_id,
        )
        if adapter is not None and adapter.dedicated_video_memory > 0:
            return int(adapter.dedicated_video_memory)
    except Exception:
        pass
    return 0


def detect_vram_info() -> dict[str, Any]:
    """Detect GPU total VRAM, ComfyUI reserved VRAM, host RAM, and shared unified memory."""
    total_vram = 0
    reserved_vram = 0
    total_ram = 0
    dev = None
    dev_type: str | None = None
    is_cpu = False
    preferred_name: str | None = None

    try:
        import comfy.model_management as mm

        dev = mm.get_torch_device()
        dev_type = getattr(dev, "type", None)
        is_cpu = dev_type == "cpu"
        total_vram = max(0, int(mm.get_total_memory(dev)))
        extra_reserved = getattr(mm, "EXTRA_RESERVED_VRAM", 0)
        if isinstance(extra_reserved, (int, float)) and extra_reserved > 0:
            reserved_vram = int(extra_reserved)
        try:
            raw_name = mm.get_torch_device_name(dev)
            if isinstance(raw_name, str) and raw_name.strip():
                preferred_name = raw_name.strip()
        except Exception:
            pass
    except Exception:
        pass

    # On Windows (especially unified-memory WDDM devices), torch.cuda.mem_get_info includes
    # WDDM shared system memory. Prefer DXGI DedicatedVideoMemory so vram_gib + usable_ram_gib
    # does not double-count the shared pool. Skip DXGI/NVML when the active torch device is MPS.
    is_mps = isinstance(dev_type, str) and dev_type.lower() == "mps"
    dxgi_dedicated = 0
    if not is_cpu and not is_mps:
        dxgi_dedicated = _detect_dxgi_dedicated_vram(
            device=dev,
            preferred_name=preferred_name,
        )
        if dxgi_dedicated > 0:
            total_vram = dxgi_dedicated

    if total_vram <= 0 and is_mps:
        try:
            import torch

            mps = getattr(torch, "mps", None)
            if mps is not None and callable(getattr(mps, "recommended_max_memory", None)):
                total_vram = max(0, int(mps.recommended_max_memory()))
        except Exception:
            pass

    if total_vram <= 0 and not is_mps:
        try:
            from ..ps_bridge.telemetry import _ensure_nvml

            nvml = _ensure_nvml()
            if nvml is not None:
                handle = nvml.nvmlDeviceGetHandleByIndex(0)
                mem = nvml.nvmlDeviceGetMemoryInfo(handle)
                total_vram = max(0, int(mem.total))
        except Exception:
            pass

    try:
        import psutil

        total_ram = max(0, int(psutil.virtual_memory().total))
    except Exception:
        pass

    if total_ram <= 0:
        try:
            from ..ps_bridge.telemetry import _get_physical_ram_total_bytes

            total_ram = max(0, int(_get_physical_ram_total_bytes()))
        except Exception:
            pass

    if total_vram <= 0 and is_mps and total_ram > 0:
        total_vram = int(total_ram * 0.67)

    # Apple Silicon MPS shares a single unified memory pool with host RAM (vramTotalBytes
    # is a recommended slice of ramTotalBytes, not a separate discrete/carved-out bank).
    unified_memory = is_mps

    return {
        "vramTotalBytes": total_vram,
        "vramReservedBytes": reserved_vram,
        "ramTotalBytes": total_ram,
        "unifiedMemory": unified_memory,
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
    """Extract real disk weight footprint and structural execution flags from a workflow."""
    resolver = file_size_resolver or _default_file_size_resolver
    refs: list[tuple[str, str, str]] = []
    seen_refs: set[tuple[str, str, str]] = set()

    uses_cfg = False
    has_multi_ref_node = False
    is_layered = False
    uses_tiled_vae = False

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
            if cls in _TILED_VAE_CLASSES:
                uses_tiled_vae = True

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
            if cls in _TILED_VAE_CLASSES:
                uses_tiled_vae = True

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
            is_multi_ref = False

    if isinstance(hints, Mapping):
        if isinstance(hints.get("usesCfg"), bool):
            uses_cfg = hints["usesCfg"]
        if isinstance(hints.get("isMultiRef"), bool):
            is_multi_ref = hints["isMultiRef"]
        if isinstance(hints.get("isLayered"), bool):
            is_layered = hints["isLayered"]
        if isinstance(hints.get("usesTiledVae"), bool):
            uses_tiled_vae = hints["usesTiledVae"]

    return {
        "unetBytes": unet_bytes,
        "clipBytes": clip_bytes,
        "vaeBytes": vae_bytes,
        "usesCfg": uses_cfg,
        "isMultiRef": is_multi_ref,
        "isLayered": is_layered,
        "usesTiledVae": uses_tiled_vae,
    }


def compute_vram_resolution_budget(
    *,
    vram_total_bytes: int,
    vram_reserved_bytes: int = 0,
    ram_total_bytes: int = 0,
    unified_memory: bool = False,
    unet_bytes: int = 0,
    clip_bytes: int = 0,
    uses_cfg: bool = False,
    is_multi_ref: bool = False,
    is_layered: bool = False,
    uses_tiled_vae: bool = False,
    hard_max_mp: float | None = None,
) -> dict[str, Any]:
    """Compute a loose crash-prevention resolution ceiling using VRAM + RAM offload pool + Tiled VAE.

    Unlike naive VRAM-minus-weights formulas, this accounts for ComfyUI's async weight
    offloading into host RAM and tiled VAE decoding so high-RAM machines can run native
    2K-4K models while still preventing OOM/pagefile freezes on extreme canvases or
    low-memory systems.
    """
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
            "ramTotalBytes": max(0, int(ram_total_bytes or 0)),
            "unifiedMemory": bool(unified_memory),
            "unetBytes": max(0, int(unet_bytes or 0)),
            "clipBytes": max(0, int(clip_bytes or 0)),
            "usesCfg": bool(uses_cfg),
            "isMultiRef": bool(is_multi_ref),
            "isLayered": bool(is_layered),
            "usesTiledVae": bool(uses_tiled_vae),
            "safeMegapixels": safe_mp,
            "maxSide": _UNKNOWN_VRAM_FALLBACK_MAX_SIDE,
        }

    vram_gib = float(vram_total_bytes) / _GIB
    ram_gib = (float(ram_total_bytes) / _GIB) if ram_total_bytes and ram_total_bytes > 0 else _DEFAULT_RAM_GIB

    # 1. Total memory pool check (VRAM + usable host RAM for ComfyUI async weight offloading).
    # On shared unified-memory platforms (Apple Silicon MPS) where GPU memory is a slice of
    # host RAM rather than a separate bank, NEVER add vram_gib + usable_ram_gib (would
    # double-count physical RAM and underestimate swap/OOM risk).
    if unified_memory and ram_total_bytes and ram_total_bytes > 0 and vram_total_bytes <= ram_total_bytes:
        os_reserve_gib = min(6.0, max(3.5, ram_gib * 0.20))
        total_pool_gib = max(2.0, min(ram_gib - os_reserve_gib, max(vram_gib, ram_gib * 0.75)))
    else:
        usable_ram_gib = max(0.0, ram_gib * 0.65 - 4.0)
        total_pool_gib = vram_gib + usable_ram_gib
    total_weights_bytes = max(0, int(unet_bytes or 0)) + max(0, int(clip_bytes or 0))
    weights_gib = (float(total_weights_bytes) / _GIB) if total_weights_bytes > 0 else _DEFAULT_WEIGHTS_GIB

    if weights_gib <= total_pool_gib * 0.85:
        pool_factor = 1.0
    else:
        pool_factor = max(0.35, (total_pool_gib * 0.85) / max(0.1, weights_gib))

    # 2. GPU activation + decode ceiling.
    # Weights can stream from RAM, so transient activation + VAE decode memory is the
    # true GPU crash wall. Tiled VAE eliminates full-frame decode spikes and unlocks 4K.
    os_overhead_gib = min(2.5, max(0.8, vram_gib * 0.10))
    usable_vram_gib = max(2.0, vram_gib - os_overhead_gib)

    if uses_tiled_vae:
        vram_ceiling_mp = 0.38 * (usable_vram_gib ** 1.27)
    else:
        vram_ceiling_mp = 0.24 * (usable_vram_gib ** 1.16)

    # 3. Gentle structural modifiers
    effective_mp = vram_ceiling_mp * pool_factor
    if uses_cfg:
        effective_mp *= 0.85
    if is_multi_ref:
        effective_mp *= 0.90
    if is_layered:
        effective_mp *= 0.35

    ceiling_cap = min(_MAX_ABSOLUTE_MP, hard_cap) if hard_cap is not None else _MAX_ABSOLUTE_MP
    safe_mp = round(max(_MIN_SAFE_MP, min(ceiling_cap, effective_mp)), 2)

    # Generous maxSide supporting ultra-wide / tall ratios (~2.4:1) within safe_mp.
    max_side = int(min(8192, max(1024, round(math.sqrt(safe_mp * 1_000_000) * 1.75 / 64) * 64)))

    return {
        "vramTotalBytes": int(vram_total_bytes),
        "vramReservedBytes": int(max(0, vram_reserved_bytes or 0)),
        "ramTotalBytes": int(max(0, ram_total_bytes or 0)),
        "unifiedMemory": bool(unified_memory),
        "unetBytes": int(max(0, unet_bytes or 0)),
        "clipBytes": int(max(0, clip_bytes or 0)),
        "usesCfg": bool(uses_cfg),
        "isMultiRef": bool(is_multi_ref),
        "isLayered": bool(is_layered),
        "usesTiledVae": bool(uses_tiled_vae),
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
    vram_info: Mapping[str, Any] | None = None,
    file_size_resolver: Callable[[str, str, str], int] | None = None,
) -> dict[str, Any]:
    """Convenience entry combining live VRAM/RAM detection, disk model sizes, and safety ceiling."""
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
        ram_total_bytes=int(hw.get("ramTotalBytes", 0) or 0),
        unified_memory=bool(hw.get("unifiedMemory", False)),
        unet_bytes=fp["unetBytes"],
        clip_bytes=fp["clipBytes"],
        uses_cfg=fp["usesCfg"],
        is_multi_ref=fp["isMultiRef"],
        is_layered=fp["isLayered"],
        uses_tiled_vae=fp["usesTiledVae"],
        hard_max_mp=hard_max_mp,
    )
