"""Lightweight live hardware telemetry collector for Henji Bridge."""

from __future__ import annotations

import threading
from typing import Any

_NVML_LOCK = threading.Lock()
_NVML_STATE: str = "uninitialized"  # "uninitialized" | "ready" | "unavailable"


def _ensure_nvml() -> Any | None:
    global _NVML_STATE
    if _NVML_STATE == "unavailable":
        return None
    with _NVML_LOCK:
        if _NVML_STATE == "unavailable":
            return None
        try:
            import pynvml

            if _NVML_STATE == "uninitialized":
                pynvml.nvmlInit()
                _NVML_STATE = "ready"
            return pynvml
        except Exception:
            _NVML_STATE = "unavailable"
            return None


def _clean_gpu_name(raw: Any) -> str | None:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="ignore")
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    return cleaned or None


def collect_system_telemetry(server: Any = None) -> dict[str, Any]:
    """Collect GPU, VRAM, RAM, CPU, and queue metrics without blocking or raising."""
    result: dict[str, Any] = {}

    # 1. Host RAM & CPU via psutil
    try:
        import psutil

        vm = psutil.virtual_memory()
        result["ramTotalBytes"] = int(vm.total)
        result["ramUsedBytes"] = int(vm.total - vm.available)
        cpu = psutil.cpu_percent(interval=None)
        if isinstance(cpu, (int, float)):
            result["cpuUtil"] = int(round(max(0.0, min(100.0, float(cpu)))))
    except Exception:
        pass

    # 2. Primary GPU utilization, temperature, and VRAM via pynvml
    nvml_ok = False
    pynvml = _ensure_nvml()
    if pynvml is not None:
        try:
            device_index = 0
            try:
                import torch

                if torch.cuda.is_available():
                    device_index = int(torch.cuda.current_device())
            except Exception:
                device_index = 0

            handle = pynvml.nvmlDeviceGetHandleByIndex(device_index)
            name = _clean_gpu_name(pynvml.nvmlDeviceGetName(handle))
            if name:
                result["gpuName"] = name
            mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
            result["vramUsedBytes"] = int(mem.used)
            result["vramTotalBytes"] = int(mem.total)
            util = pynvml.nvmlDeviceGetUtilizationRates(handle)
            result["gpuUtil"] = int(max(0, min(100, int(util.gpu))))
            try:
                temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                result["gpuTemp"] = int(temp)
            except Exception:
                pass
            nvml_ok = True
        except Exception:
            nvml_ok = False

    # 3. Fallback VRAM via ComfyUI model_management / torch.cuda (non-NVIDIA or no pynvml)
    if not nvml_ok:
        try:
            import comfy.model_management as mm

            dev = mm.get_torch_device()
            total = int(mm.get_total_memory(dev))
            free = int(mm.get_free_memory(dev))
            if total > 0:
                result["vramTotalBytes"] = total
                result["vramUsedBytes"] = max(0, total - free)
            dev_name = _clean_gpu_name(mm.get_torch_device_name(dev))
            if dev_name:
                result["gpuName"] = dev_name
        except Exception:
            pass

    # 3b. Report ComfyUI --reserve-vram when configured so clients know effective VRAM ceiling
    try:
        import comfy.model_management as mm

        extra_reserved = getattr(mm, "EXTRA_RESERVED_VRAM", 0)
        if isinstance(extra_reserved, (int, float)) and extra_reserved > 0:
            result["vramReservedBytes"] = int(extra_reserved)
    except Exception:
        pass

    # 4. ComfyUI queue counts when PromptServer instance is available
    try:
        prompt_queue = getattr(server, "prompt_queue", None)
        if prompt_queue is not None and hasattr(prompt_queue, "get_current_queue"):
            running, pending = prompt_queue.get_current_queue()
            result["queueRunning"] = len(running)
            result["queuePending"] = len(pending)
    except Exception:
        pass

    return result
