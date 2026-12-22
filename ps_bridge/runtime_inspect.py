"""Read-only runtime environment inspection for Henji Bridge.

Returns lightweight, non-blocking ComfyUI host metadata for local/authenticated
agents without executing subprocesses, scanning model files recursively, or
exposing environment variables, tokens, or raw tracebacks.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import os
import platform
import re
import sys
from typing import Any

from aiohttp import web

from .protocol import BRIDGE_PROTOCOL

MODEL_SEARCH_CATEGORIES: tuple[str, ...] = (
    "checkpoints",
    "diffusion_models",
    "unet",
    "text_encoders",
    "clip",
    "vae",
    "loras",
    "controlnet",
    "upscale_models",
    "clip_vision",
    "audio_encoders",
    "model_patches",
)

MAX_CUSTOM_NODES = 500
MAX_SCAN_ENTRIES_PER_DIR = 2000
MAX_IMPORT_FAILURES = 50
_MAX_PLATFORM_LEN = 128
_MAX_MODULE_NAME_LEN = 120

_MANAGER_ROUTE_RE = re.compile(r"^(/api)?/manager/version$")
_EXCEPTION_NAME_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]{0,60}(?:Error|Exception|Warning))\b")


def _normalize_path(value: Any) -> str | None:
    if not isinstance(value, (str, os.PathLike)):
        return None
    text = os.fspath(value)
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped:
        return None
    return os.path.normpath(stripped)


def _dedupe_paths(raw_paths: Any) -> list[str]:
    if isinstance(raw_paths, (str, bytes, os.PathLike)) or not isinstance(raw_paths, Iterable):
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in raw_paths:
        norm = _normalize_path(item)
        if not norm:
            continue
        key = os.path.normcase(norm)
        if key not in seen:
            seen.add(key)
            result.append(norm)
    return result


def _safe_platform_string() -> str:
    try:
        text = str(platform.platform()).strip()
        if text:
            return text[:_MAX_PLATFORM_LEN]
    except Exception:
        pass
    return sys.platform


def _is_embedded_python(executable: str | None) -> bool:
    exe_lower = (executable or "").lower()
    return (
        "python_embeded" in exe_lower
        or "python_embedded" in exe_lower
        or bool(getattr(sys, "frozen", False))
    )


def _detect_torch_and_device() -> tuple[str | None, str | None, str]:
    """Read Torch version, CUDA version, and active backend without allocating VRAM."""
    device_type: str | None = None
    try:
        import comfy.model_management as mm

        dev = mm.get_torch_device()
        raw_type = getattr(dev, "type", None)
        if isinstance(raw_type, str) and raw_type.strip():
            device_type = raw_type.strip().lower()
    except Exception:
        pass

    torch_version: str | None = None
    cuda_version: str | None = None
    try:
        import torch

        raw_torch_ver = getattr(torch, "__version__", None)
        if isinstance(raw_torch_ver, str) and raw_torch_ver.strip():
            torch_version = raw_torch_ver.strip()

        raw_cuda_ver = getattr(getattr(torch, "version", None), "cuda", None)
        if isinstance(raw_cuda_ver, str) and raw_cuda_ver.strip():
            cuda_version = raw_cuda_ver.strip()

        if device_type is None:
            cuda_mod = getattr(torch, "cuda", None)
            cuda_avail = getattr(cuda_mod, "is_available", None)
            mps_mod = getattr(getattr(torch, "backends", None), "mps", None)
            mps_avail = getattr(mps_mod, "is_available", None)
            xpu_mod = getattr(torch, "xpu", None)
            xpu_avail = getattr(xpu_mod, "is_available", None)
            if callable(cuda_avail) and cuda_avail():
                device_type = "cuda"
            elif callable(mps_avail) and mps_avail():
                device_type = "mps"
            elif callable(xpu_avail) and xpu_avail():
                device_type = "xpu"
            elif getattr(torch, "privateuseone", None) is not None:
                device_type = "privateuseone"
    except Exception:
        pass

    return torch_version, cuda_version, (device_type or "cpu")


def _safe_call_path(fn: Any) -> str | None:
    if not callable(fn):
        return None
    try:
        return _normalize_path(fn())
    except Exception:
        return None


def _collect_folder_paths() -> dict[str, Any]:
    base_path: str | None = None
    models_root: str | None = None
    input_dir: str | None = None
    output_dir: str | None = None
    temp_dir: str | None = None
    user_dir: str | None = None
    custom_nodes_dirs: list[str] = []
    model_search_paths: dict[str, list[str]] = {}

    try:
        import folder_paths
    except Exception:
        return {
            "basePath": base_path,
            "modelsRoot": models_root,
            "inputDir": input_dir,
            "outputDir": output_dir,
            "tempDir": temp_dir,
            "userDir": user_dir,
            "customNodesDirs": custom_nodes_dirs,
            "modelSearchPaths": model_search_paths,
        }

    base_path = _normalize_path(getattr(folder_paths, "base_path", None))
    models_root = _normalize_path(getattr(folder_paths, "models_dir", None))
    input_dir = _safe_call_path(getattr(folder_paths, "get_input_directory", None))
    output_dir = _safe_call_path(getattr(folder_paths, "get_output_directory", None))
    temp_dir = _safe_call_path(getattr(folder_paths, "get_temp_directory", None))
    user_dir = _safe_call_path(getattr(folder_paths, "get_user_directory", None))

    get_folder_paths = getattr(folder_paths, "get_folder_paths", None)
    if callable(get_folder_paths):
        try:
            custom_nodes_dirs = _dedupe_paths(get_folder_paths("custom_nodes"))
        except Exception:
            custom_nodes_dirs = []

        for category in MODEL_SEARCH_CATEGORIES:
            try:
                resolved = _dedupe_paths(get_folder_paths(category))
            except Exception:
                continue
            if resolved:
                model_search_paths[category] = resolved

    return {
        "basePath": base_path,
        "modelsRoot": models_root,
        "inputDir": input_dir,
        "outputDir": output_dir,
        "tempDir": temp_dir,
        "userDir": user_dir,
        "customNodesDirs": custom_nodes_dirs,
        "modelSearchPaths": model_search_paths,
    }


def _scan_installed_custom_nodes(custom_nodes_dirs: Sequence[str]) -> list[str]:
    names: set[str] = set()
    for root in custom_nodes_dirs:
        try:
            with os.scandir(root) as entries:
                scanned = 0
                for entry in entries:
                    scanned += 1
                    if scanned > MAX_SCAN_ENTRIES_PER_DIR:
                        break
                    name = entry.name
                    if (
                        not name
                        or name.startswith(".")
                        or name == "__pycache__"
                        or name.endswith(".disabled")
                    ):
                        continue
                    try:
                        # Follow symlinks/junctions because custom_nodes commonly use them.
                        if not entry.is_dir(follow_symlinks=True):
                            continue
                    except OSError:
                        continue
                    names.add(name)
        except OSError:
            continue
    return sorted(names)[:MAX_CUSTOM_NODES]


def _is_manager_version_route(method: Any, path: Any) -> bool:
    if not isinstance(method, str) or not isinstance(path, str):
        return False
    return method.upper() in {"GET", "*"} and bool(_MANAGER_ROUTE_RE.fullmatch(path))


def detect_manager_route(server: Any, request: web.BaseRequest | None = None) -> bool:
    """Detect whether ComfyUI-Manager's /manager/version route is registered."""
    routes = getattr(server, "routes", None)
    if routes is not None:
        try:
            for route in routes:
                if isinstance(route, web.RouteDef) and _is_manager_version_route(
                    route.method, route.path
                ):
                    return True
        except TypeError:
            pass

    seen_apps: set[int] = set()
    for candidate_app in (
        getattr(server, "app", None),
        getattr(request, "app", None) if request is not None else None,
    ):
        if candidate_app is None or id(candidate_app) in seen_apps:
            continue
        seen_apps.add(id(candidate_app))
        router = getattr(candidate_app, "router", None)
        routes_fn = getattr(router, "routes", None)
        if not callable(routes_fn):
            continue
        try:
            for route in routes_fn():
                resource = getattr(route, "resource", None)
                canonical = getattr(resource, "canonical", None) if resource is not None else None
                if _is_manager_version_route(getattr(route, "method", None), canonical):
                    return True
        except TypeError:
            continue

    return False


def _detect_has_comfy_manager(
    installed_custom_nodes: Sequence[str],
    *,
    has_manager_route: bool = False,
) -> bool:
    if has_manager_route:
        return True
    if any(name.lower() in {"comfyui-manager", "comfyui_manager"} for name in installed_custom_nodes):
        return True
    return "comfyui_manager" in sys.modules


def _safe_short_module_name(raw: Any) -> str | None:
    if not isinstance(raw, (str, os.PathLike)):
        return None
    text = os.fspath(raw)
    if not isinstance(text, str):
        return None
    cleaned = text.strip().rstrip("/\\")
    if not cleaned:
        return None
    base = cleaned.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if base.endswith(".py"):
        base = base[:-3]
    safe = "".join(ch for ch in base if 0x20 <= ord(ch) <= 0x7E or ord(ch) >= 0xA0).strip()
    return safe[:_MAX_MODULE_NAME_LEN] or None


def _safe_error_type(raw: Any) -> str:
    """Extract only a short exception class name or generic label; never raw tracebacks."""
    if isinstance(raw, BaseException):
        return type(raw).__name__[:64] or "ImportFailed"
    if isinstance(raw, type) and issubclass(raw, BaseException):
        return raw.__name__[:64] or "ImportFailed"
    if isinstance(raw, str):
        matches = _EXCEPTION_NAME_RE.findall(raw)
        if matches:
            return matches[-1][:64]
    return "ImportFailed"


def _collect_import_failures() -> list[dict[str, str]]:
    seen: dict[str, str] = {}

    def add_failure(raw_module: Any, raw_error: Any = None) -> None:
        if len(seen) >= MAX_IMPORT_FAILURES:
            return
        short_name = _safe_short_module_name(raw_module)
        if not short_name or short_name in seen:
            return
        seen[short_name] = _safe_error_type(raw_error)

    try:
        cm_global = sys.modules.get("cm_global")
        error_dict = getattr(cm_global, "error_dict", None) if cm_global is not None else None
        if isinstance(error_dict, Mapping):
            for key, entry in list(error_dict.items()):
                if len(seen) >= MAX_IMPORT_FAILURES:
                    break
                if isinstance(entry, Mapping):
                    add_failure(
                        entry.get("name") or entry.get("path") or key,
                        entry.get("error") or entry.get("msg"),
                    )
                else:
                    add_failure(key, entry)
    except Exception:
        pass

    try:
        nodes_mod = sys.modules.get("nodes")
        if nodes_mod is not None:
            for attr in ("IMPORT_FAILED", "FAILED_CUSTOM_NODES", "import_failed"):
                if len(seen) >= MAX_IMPORT_FAILURES:
                    break
                val = getattr(nodes_mod, attr, None)
                if isinstance(val, Mapping):
                    for key, err in list(val.items()):
                        add_failure(key, err)
                elif isinstance(val, (list, tuple, set, frozenset)):
                    for item in list(val):
                        if isinstance(item, Mapping):
                            add_failure(
                                item.get("module") or item.get("name") or item.get("path"),
                                item.get("errorType") or item.get("error") or item.get("msg"),
                            )
                        elif isinstance(item, (tuple, list)) and len(item) >= 2:
                            add_failure(item[0], item[1])
                        else:
                            add_failure(item, None)

            import_times = getattr(nodes_mod, "node_import_times", None)
            if isinstance(import_times, (list, tuple)):
                for item in list(import_times):
                    if len(seen) >= MAX_IMPORT_FAILURES:
                        break
                    if isinstance(item, (tuple, list)) and len(item) >= 3 and item[2] is False:
                        add_failure(item[1], None)
    except Exception:
        pass

    return [{"module": mod, "errorType": seen[mod]} for mod in sorted(seen)][:MAX_IMPORT_FAILURES]


def collect_runtime_info(
    *,
    node_version: str = "unknown",
    comfyui_version: str = "unknown",
    has_manager_route: bool = False,
) -> dict[str, Any]:
    """Collect read-only runtime metadata for local or Bearer-authenticated inspection."""
    paths_info = _collect_folder_paths()
    custom_nodes_dirs = paths_info["customNodesDirs"]
    installed_custom_nodes = _scan_installed_custom_nodes(custom_nodes_dirs)
    torch_version, cuda_version, device_type = _detect_torch_and_device()
    python_executable = _normalize_path(sys.executable)

    return {
        "bridgeProtocol": BRIDGE_PROTOCOL,
        "nodeVersion": node_version,
        "comfyuiVersion": comfyui_version,
        "os": sys.platform,
        "platform": _safe_platform_string(),
        "basePath": paths_info["basePath"],
        "modelsRoot": paths_info["modelsRoot"],
        "inputDir": paths_info["inputDir"],
        "outputDir": paths_info["outputDir"],
        "tempDir": paths_info["tempDir"],
        "userDir": paths_info["userDir"],
        "customNodesDirs": custom_nodes_dirs,
        "modelSearchPaths": paths_info["modelSearchPaths"],
        "pythonExecutable": python_executable,
        "pythonVersion": platform.python_version(),
        "torchVersion": torch_version,
        "cudaVersion": cuda_version,
        "deviceType": device_type,
        "embeddedPython": _is_embedded_python(python_executable),
        "installedCustomNodes": installed_custom_nodes,
        "hasComfyManager": _detect_has_comfy_manager(
            installed_custom_nodes,
            has_manager_route=has_manager_route,
        ),
        "importFailures": _collect_import_failures(),
    }
