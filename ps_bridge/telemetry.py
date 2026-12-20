"""Lightweight live hardware telemetry collector for Henji Bridge."""

from __future__ import annotations

import atexit
from collections.abc import Iterable
import ctypes
from dataclasses import dataclass
import math
import os
import re
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any

# ---------------------------------------------------------------------------
# GPU name cleaning & vendor inference
# ---------------------------------------------------------------------------

_GPU_PREFIX_RE = re.compile(
    r"^(?:cuda|xpu|npu|mlu|privateuseone|directml)(?::\d+)?\s+",
    re.IGNORECASE,
)
_GPU_ALLOCATOR_SUFFIX_RE = re.compile(r"\s+:\s*(?:[A-Za-z0-9_.-]+)?\s*$")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_VENDOR_NVIDIA = 0x10DE
_VENDOR_AMD = 0x1002
_VENDOR_INTEL = 0x8086
_VENDOR_APPLE = 0x106B


def _clean_gpu_name(raw: Any) -> str | None:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="ignore")
    if not isinstance(raw, str):
        return None
    cleaned = raw.replace("\x00", "").strip()
    if not cleaned:
        return None
    cleaned = _GPU_PREFIX_RE.sub("", cleaned).strip()
    cleaned = _GPU_ALLOCATOR_SUFFIX_RE.sub("", cleaned).strip()
    return cleaned or None


def _normalize_adapter_name(name: str | None) -> str:
    if not name:
        return ""
    return _NON_ALNUM_RE.sub(" ", name.lower()).strip()


def infer_gpu_vendor_id(device: Any = None, gpu_name: str | None = None) -> int | None:
    """Infer PCI vendor ID from GPU name or torch device metadata."""
    lower = (gpu_name or "").lower()
    if any(tok in lower for tok in ("nvidia", "geforce", "quadro", "tesla", "rtx", "gtx")):
        return _VENDOR_NVIDIA
    if any(tok in lower for tok in ("amd", "radeon")):
        return _VENDOR_AMD
    if any(tok in lower for tok in ("intel", "arc", "iris", "uhd")):
        return _VENDOR_INTEL
    if "apple" in lower or lower in ("mps", "metal"):
        return _VENDOR_APPLE

    dev_type = getattr(device, "type", None)
    if dev_type == "mps":
        return _VENDOR_APPLE
    if dev_type == "cuda":
        try:
            import torch

            if getattr(getattr(torch, "version", None), "hip", None):
                return _VENDOR_AMD
        except Exception:
            pass
        return _VENDOR_NVIDIA
    if dev_type == "xpu":
        return _VENDOR_INTEL
    return None


# ---------------------------------------------------------------------------
# Tier 1: NVML (installed pynvml -> zero-dep ctypes nvml.dll / libnvidia-ml.so.1)
# ---------------------------------------------------------------------------

_NVML_LOCK = threading.Lock()
_NVML_STATE: str = "uninitialized"  # "uninitialized" | "ready" | "unavailable"
_NVML_BACKEND: Any = None
_NVML_SUCCESS = 0
_NVML_TEMPERATURE_GPU = 0


class _NvmlMemory(ctypes.Structure):
    _fields_ = [
        ("total", ctypes.c_ulonglong),
        ("free", ctypes.c_ulonglong),
        ("used", ctypes.c_ulonglong),
    ]


class _NvmlUtilization(ctypes.Structure):
    _fields_ = [
        ("gpu", ctypes.c_uint),
        ("memory", ctypes.c_uint),
    ]


class _CtypesNvml:
    """Minimal pynvml-compatible adapter over system nvml.dll / libnvidia-ml.so.1."""

    NVML_TEMPERATURE_GPU = _NVML_TEMPERATURE_GPU

    def __init__(self, lib: Any) -> None:
        self._lib = lib
        self._init_fn = getattr(lib, "nvmlInit_v2", None) or getattr(lib, "nvmlInit")
        self._init_fn.argtypes = []
        self._init_fn.restype = ctypes.c_int

        self._get_handle_fn = getattr(
            lib, "nvmlDeviceGetHandleByIndex_v2", None
        ) or getattr(lib, "nvmlDeviceGetHandleByIndex")
        self._get_handle_fn.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
        self._get_handle_fn.restype = ctypes.c_int

        self._get_name_fn = getattr(lib, "nvmlDeviceGetName")
        self._get_name_fn.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]
        self._get_name_fn.restype = ctypes.c_int

        self._get_mem_fn = getattr(lib, "nvmlDeviceGetMemoryInfo")
        self._get_mem_fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(_NvmlMemory)]
        self._get_mem_fn.restype = ctypes.c_int

        self._get_util_fn = getattr(lib, "nvmlDeviceGetUtilizationRates")
        self._get_util_fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(_NvmlUtilization)]
        self._get_util_fn.restype = ctypes.c_int

        self._get_temp_fn = getattr(lib, "nvmlDeviceGetTemperature")
        self._get_temp_fn.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.POINTER(ctypes.c_uint),
        ]
        self._get_temp_fn.restype = ctypes.c_int

    def _check(self, status: int, op: str) -> None:
        if int(status) != _NVML_SUCCESS:
            raise RuntimeError(f"NVML {op} failed (code={int(status)})")

    def nvmlInit(self) -> None:
        self._check(self._init_fn(), "nvmlInit")

    def nvmlDeviceGetHandleByIndex(self, index: int) -> ctypes.c_void_p:
        handle = ctypes.c_void_p()
        self._check(
            self._get_handle_fn(ctypes.c_uint(int(index)), ctypes.byref(handle)),
            "nvmlDeviceGetHandleByIndex",
        )
        return handle

    def nvmlDeviceGetName(self, handle: Any) -> str:
        buf = ctypes.create_string_buffer(128)
        self._check(
            self._get_name_fn(handle, buf, ctypes.c_uint(len(buf))),
            "nvmlDeviceGetName",
        )
        return buf.value.decode("utf-8", errors="ignore")

    def nvmlDeviceGetMemoryInfo(self, handle: Any) -> SimpleNamespace:
        mem = _NvmlMemory()
        self._check(
            self._get_mem_fn(handle, ctypes.byref(mem)),
            "nvmlDeviceGetMemoryInfo",
        )
        return SimpleNamespace(
            total=int(mem.total),
            free=int(mem.free),
            used=int(mem.used),
        )

    def nvmlDeviceGetUtilizationRates(self, handle: Any) -> SimpleNamespace:
        util = _NvmlUtilization()
        self._check(
            self._get_util_fn(handle, ctypes.byref(util)),
            "nvmlDeviceGetUtilizationRates",
        )
        return SimpleNamespace(gpu=int(util.gpu), memory=int(util.memory))

    def nvmlDeviceGetTemperature(self, handle: Any, sensor_type: int) -> int:
        temp = ctypes.c_uint(0)
        self._check(
            self._get_temp_fn(handle, ctypes.c_uint(int(sensor_type)), ctypes.byref(temp)),
            "nvmlDeviceGetTemperature",
        )
        return int(temp.value)


def _load_ctypes_nvml() -> _CtypesNvml | None:
    candidates: list[str] = []
    if sys.platform == "win32":
        candidates.append("nvml.dll")
        for env_key in ("ProgramW6432", "ProgramFiles"):
            base = os.environ.get(env_key)
            if base:
                nvsmi_path = os.path.join(base, "NVIDIA Corporation", "NVSMI", "nvml.dll")
                if os.path.isfile(nvsmi_path) and nvsmi_path not in candidates:
                    candidates.append(nvsmi_path)
    elif sys.platform.startswith("linux"):
        candidates.extend(["libnvidia-ml.so.1", "libnvidia-ml.so"])
    else:
        return None

    for candidate in candidates:
        try:
            lib = ctypes.CDLL(candidate)
            return _CtypesNvml(lib)
        except Exception:
            continue
    return None


def _ensure_nvml() -> Any | None:
    global _NVML_STATE, _NVML_BACKEND
    if _NVML_STATE == "ready":
        return _NVML_BACKEND
    if _NVML_STATE == "unavailable":
        return None
    with _NVML_LOCK:
        if _NVML_STATE == "ready":
            return _NVML_BACKEND
        if _NVML_STATE == "unavailable":
            return None
        try:
            import pynvml

            pynvml.nvmlInit()
            _NVML_BACKEND = pynvml
            _NVML_STATE = "ready"
            return _NVML_BACKEND
        except Exception:
            pass

        try:
            backend = _load_ctypes_nvml()
            if backend is not None:
                backend.nvmlInit()
                _NVML_BACKEND = backend
                _NVML_STATE = "ready"
                return _NVML_BACKEND
        except Exception:
            pass

        _NVML_STATE = "unavailable"
        return None


def _collect_nvml_metrics(device_index: int) -> dict[str, Any]:
    """Query NVML with per-metric isolation so NotSupported on one never drops others."""
    nvml = _ensure_nvml()
    if nvml is None:
        return {}
    try:
        handle = nvml.nvmlDeviceGetHandleByIndex(device_index)
    except Exception:
        return {}

    metrics: dict[str, Any] = {}

    try:
        name = _clean_gpu_name(nvml.nvmlDeviceGetName(handle))
        if name:
            metrics["gpuName"] = name
    except Exception:
        pass

    try:
        mem = nvml.nvmlDeviceGetMemoryInfo(handle)
        total = int(mem.total)
        used = max(0, int(mem.used))
        if total > 0:
            metrics["vramTotalBytes"] = total
            metrics["vramUsedBytes"] = used
    except Exception:
        pass

    try:
        util = nvml.nvmlDeviceGetUtilizationRates(handle)
        metrics["gpuUtil"] = int(max(0, min(100, int(util.gpu))))
    except Exception:
        pass

    try:
        sensor = getattr(nvml, "NVML_TEMPERATURE_GPU", _NVML_TEMPERATURE_GPU)
        temp = nvml.nvmlDeviceGetTemperature(handle, sensor)
        metrics["gpuTemp"] = int(temp)
    except Exception:
        pass

    return metrics


# ---------------------------------------------------------------------------
# Tier 2a: Windows DXGI adapter enumeration (process-level cached)
# ---------------------------------------------------------------------------

_DXGI_ERROR_NOT_FOUND = 0x887A0002
_DXGI_ADAPTER_FLAG_SOFTWARE = 0x2
_DXGI_LOCK = threading.Lock()
_DXGI_ADAPTERS_CACHE: tuple[DxgiAdapterInfo, ...] | None = None


@dataclass(frozen=True)
class DxgiAdapterInfo:
    index: int
    description: str
    vendor_id: int
    device_id: int
    dedicated_video_memory: int
    dedicated_system_memory: int
    shared_system_memory: int
    luid_high: int
    luid_low: int
    flags: int = 0

    @property
    def luid_tag(self) -> str:
        return (
            f"luid_0x{self.luid_high & 0xFFFFFFFF:08X}_"
            f"0x{self.luid_low & 0xFFFFFFFF:08X}"
        )


class _Guid(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _Luid(ctypes.Structure):
    _fields_ = [
        ("LowPart", ctypes.c_uint32),
        ("HighPart", ctypes.c_int32),
    ]


class _DxgiAdapterDesc1(ctypes.Structure):
    _fields_ = [
        ("Description", ctypes.c_wchar * 128),
        ("VendorId", ctypes.c_uint32),
        ("DeviceId", ctypes.c_uint32),
        ("SubSysId", ctypes.c_uint32),
        ("Revision", ctypes.c_uint32),
        ("DedicatedVideoMemory", ctypes.c_size_t),
        ("DedicatedSystemMemory", ctypes.c_size_t),
        ("SharedSystemMemory", ctypes.c_size_t),
        ("AdapterLuid", _Luid),
        ("Flags", ctypes.c_uint32),
    ]


# IID_IDXGIFactory1 = {770aae78-f26f-4dba-a829-253c83d1b387}
_IID_IDXGIFACTORY1 = _Guid(
    0x770AAE78,
    0xF26F,
    0x4DBA,
    (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87),
)


def _enumerate_dxgi_adapters_win32() -> tuple[DxgiAdapterInfo, ...]:
    if sys.platform != "win32":
        return ()

    dxgi = ctypes.WinDLL("dxgi.dll")
    create_factory1 = dxgi.CreateDXGIFactory1
    create_factory1.argtypes = [ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)]
    create_factory1.restype = ctypes.c_long

    factory = ctypes.c_void_p()
    hr = create_factory1(ctypes.byref(_IID_IDXGIFACTORY1), ctypes.byref(factory))
    if hr < 0 or not factory.value:
        return ()

    release_proto = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    enum_adapters1_proto = ctypes.WINFUNCTYPE(
        ctypes.c_long,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    )
    get_desc1_proto = ctypes.WINFUNCTYPE(
        ctypes.c_long,
        ctypes.c_void_p,
        ctypes.POINTER(_DxgiAdapterDesc1),
    )

    factory_vtable = ctypes.cast(
        factory, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
    )[0]
    factory_release = release_proto(factory_vtable[2])
    enum_adapters1 = enum_adapters1_proto(factory_vtable[12])

    adapters: list[DxgiAdapterInfo] = []
    try:
        for idx in range(64):
            adapter = ctypes.c_void_p()
            hr_enum = enum_adapters1(factory, ctypes.c_uint32(idx), ctypes.byref(adapter))
            if (hr_enum & 0xFFFFFFFF) == _DXGI_ERROR_NOT_FOUND or hr_enum < 0 or not adapter.value:
                break
            adapter_vtable = ctypes.cast(
                adapter, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            )[0]
            adapter_release = release_proto(adapter_vtable[2])
            get_desc1 = get_desc1_proto(adapter_vtable[10])
            try:
                desc = _DxgiAdapterDesc1()
                hr_desc = get_desc1(adapter, ctypes.byref(desc))
                if hr_desc < 0:
                    continue
                if int(desc.Flags) & _DXGI_ADAPTER_FLAG_SOFTWARE:
                    continue
                adapters.append(
                    DxgiAdapterInfo(
                        index=idx,
                        description=_clean_gpu_name(desc.Description) or "",
                        vendor_id=int(desc.VendorId),
                        device_id=int(desc.DeviceId),
                        dedicated_video_memory=max(0, int(desc.DedicatedVideoMemory)),
                        dedicated_system_memory=max(0, int(desc.DedicatedSystemMemory)),
                        shared_system_memory=max(0, int(desc.SharedSystemMemory)),
                        luid_high=int(desc.AdapterLuid.HighPart),
                        luid_low=int(desc.AdapterLuid.LowPart),
                        flags=int(desc.Flags),
                    )
                )
            finally:
                adapter_release(adapter)
    finally:
        factory_release(factory)

    return tuple(adapters)


def _get_dxgi_adapters() -> tuple[DxgiAdapterInfo, ...]:
    global _DXGI_ADAPTERS_CACHE
    if sys.platform != "win32":
        return ()
    if _DXGI_ADAPTERS_CACHE is not None:
        return _DXGI_ADAPTERS_CACHE
    with _DXGI_LOCK:
        if _DXGI_ADAPTERS_CACHE is not None:
            return _DXGI_ADAPTERS_CACHE
        try:
            _DXGI_ADAPTERS_CACHE = _enumerate_dxgi_adapters_win32()
        except Exception:
            _DXGI_ADAPTERS_CACHE = ()
        return _DXGI_ADAPTERS_CACHE


def select_primary_dxgi_adapter(
    adapters: Iterable[DxgiAdapterInfo],
    *,
    preferred_name: str | None = None,
    preferred_vendor_id: int | None = None,
) -> DxgiAdapterInfo | None:
    """Select the primary hardware DXGI adapter matching Torch/CUDA name or vendor ID."""
    hw_adapters = [
        a for a in adapters if not (int(a.flags) & _DXGI_ADAPTER_FLAG_SOFTWARE)
    ]
    if not hw_adapters:
        return None

    norm_pref = _normalize_adapter_name(_clean_gpu_name(preferred_name))
    if norm_pref:
        exact = [
            a for a in hw_adapters if _normalize_adapter_name(a.description) == norm_pref
        ]
        if exact:
            exact.sort(key=lambda a: (-a.dedicated_video_memory, a.index))
            return exact[0]

        partial = [
            a
            for a in hw_adapters
            if (norm_desc := _normalize_adapter_name(a.description))
            and (norm_pref in norm_desc or norm_desc in norm_pref)
        ]
        if partial:
            partial.sort(
                key=lambda a: (
                    -min(len(norm_pref), len(_normalize_adapter_name(a.description))),
                    -a.dedicated_video_memory,
                    a.index,
                )
            )
            return partial[0]

    if preferred_vendor_id is not None:
        vendor_matches = [a for a in hw_adapters if a.vendor_id == preferred_vendor_id]
        if vendor_matches:
            vendor_matches.sort(
                key=lambda a: (
                    -a.dedicated_video_memory,
                    -a.shared_system_memory,
                    a.index,
                )
            )
            return vendor_matches[0]

    hw_adapters.sort(
        key=lambda a: (-a.dedicated_video_memory, -a.shared_system_memory, a.index)
    )
    return hw_adapters[0]


def get_primary_dxgi_adapter(
    *,
    preferred_name: str | None = None,
    preferred_vendor_id: int | None = None,
) -> DxgiAdapterInfo | None:
    """Return the cached Windows primary DXGI adapter (None on non-Windows)."""
    adapters = _get_dxgi_adapters()
    if not adapters:
        return None
    return select_primary_dxgi_adapter(
        adapters,
        preferred_name=preferred_name,
        preferred_vendor_id=preferred_vendor_id,
    )


# ---------------------------------------------------------------------------
# Tier 2b: Windows PDH GPU utilization & memory usage (persistent, non-blocking)
# ---------------------------------------------------------------------------

_PDH_ERROR_SUCCESS = 0x00000000
_PDH_MORE_DATA = 0x800007D2
_PDH_CSTATUS_VALID_DATA = 0x00000000
_PDH_CSTATUS_NEW_DATA = 0x00000001
_PDH_FMT_DOUBLE = 0x00000200
_PDH_FMT_LARGE = 0x00000400

_PDH_COUNTER_ENGINE_UTIL = r"\GPU Engine(*)\Utilization Percentage"
_PDH_COUNTER_DEDICATED_MEM = r"\GPU Adapter Memory(*)\Dedicated Usage"
_PDH_COUNTER_SHARED_MEM = r"\GPU Adapter Memory(*)\Shared Usage"

_PDH_ENGINE_RE = re.compile(
    r"(?:^|_)luid_(0x[0-9a-f]+_0x[0-9a-f]+)_phys_(\d+)_eng_(\d+)_engtype_(.+)$",
    re.IGNORECASE,
)
_PDH_ADAPTER_MEM_RE = re.compile(
    r"(?:^|_)luid_(0x[0-9a-f]+_0x[0-9a-f]+)(?:_phys_(\d+))?$",
    re.IGNORECASE,
)


class _PdhFmtCounterValueUnion(ctypes.Union):
    _fields_ = [
        ("longValue", ctypes.c_long),
        ("doubleValue", ctypes.c_double),
        ("largeValue", ctypes.c_int64),
    ]


class _PdhFmtCounterValue(ctypes.Structure):
    _fields_ = [
        ("CStatus", ctypes.c_uint32),
        ("value", _PdhFmtCounterValueUnion),
    ]


class _PdhFmtCounterValueItemW(ctypes.Structure):
    _fields_ = [
        ("szName", ctypes.c_wchar_p),
        ("FmtValue", _PdhFmtCounterValue),
    ]


def aggregate_pdh_engine_utilization(
    items: Iterable[tuple[str, float]],
    luid_tag: str,
) -> int | None:
    """Aggregate PDH GPU Engine utilization: sum across PIDs per (phys, eng, engtype), then max()."""
    target = luid_tag.lower()
    engine_totals: dict[tuple[str, str, str], float] = {}
    for name, value in items:
        if not isinstance(name, str):
            continue
        match = _PDH_ENGINE_RE.search(name)
        if not match:
            continue
        if f"luid_{match.group(1)}".lower() != target:
            continue
        try:
            fval = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(fval) or fval < 0.0:
            continue
        key = (match.group(2), match.group(3), match.group(4).strip().lower())
        engine_totals[key] = engine_totals.get(key, 0.0) + fval

    if not engine_totals:
        return None
    peak = max(engine_totals.values())
    return int(round(max(0.0, min(100.0, peak))))


def aggregate_pdh_adapter_memory(
    items: Iterable[tuple[str, int]],
    luid_tag: str,
) -> int | None:
    """Sum PDH GPU Adapter Memory usage bytes matching the target adapter LUID."""
    target = luid_tag.lower()
    total = 0
    matched = False
    for name, value in items:
        if not isinstance(name, str):
            continue
        match = _PDH_ADAPTER_MEM_RE.search(name)
        if not match:
            continue
        if f"luid_{match.group(1)}".lower() != target:
            continue
        try:
            ival = int(value)
        except (TypeError, ValueError):
            continue
        matched = True
        total += max(0, ival)
    return total if matched else None


class _PdhGpuCollector:
    """Persistent, lock-protected, non-blocking Windows PDH GPU metrics sampler."""

    def __init__(self, min_interval_sec: float = 0.25) -> None:
        self._lock = threading.Lock()
        self._min_interval_sec = max(0.25, float(min_interval_sec))
        self._state: str = "uninitialized"  # "uninitialized" | "ready" | "unavailable"
        self._pdh: Any = None
        self._query: ctypes.c_void_p | None = None
        self._h_engine: ctypes.c_void_p | None = None
        self._h_dedicated: ctypes.c_void_p | None = None
        self._h_shared: ctypes.c_void_p | None = None
        self._primed: bool = False
        self._last_collect_ts: float = 0.0
        self._last_snapshot: tuple[
            list[tuple[str, float]],
            list[tuple[str, int]],
            list[tuple[str, int]],
        ] | None = None

    def _init_locked(self) -> None:
        if sys.platform != "win32":
            self._state = "unavailable"
            return
        try:
            pdh = ctypes.WinDLL("pdh.dll")
            pdh.PdhOpenQueryW.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            pdh.PdhOpenQueryW.restype = ctypes.c_uint32

            pdh.PdhAddEnglishCounterW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_wchar_p,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            pdh.PdhAddEnglishCounterW.restype = ctypes.c_uint32

            pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
            pdh.PdhCollectQueryData.restype = ctypes.c_uint32

            pdh.PdhGetFormattedCounterArrayW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.c_void_p,
            ]
            pdh.PdhGetFormattedCounterArrayW.restype = ctypes.c_uint32

            pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
            pdh.PdhCloseQuery.restype = ctypes.c_uint32

            query = ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)) != _PDH_ERROR_SUCCESS or not query.value:
                self._state = "unavailable"
                return

            def _add_counter(path: str) -> ctypes.c_void_p | None:
                handle = ctypes.c_void_p()
                st = pdh.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(handle))
                if st == _PDH_ERROR_SUCCESS and handle.value:
                    return handle
                return None

            h_engine = _add_counter(_PDH_COUNTER_ENGINE_UTIL)
            h_dedicated = _add_counter(_PDH_COUNTER_DEDICATED_MEM)
            h_shared = _add_counter(_PDH_COUNTER_SHARED_MEM)
            if not (h_engine or h_dedicated or h_shared):
                pdh.PdhCloseQuery(query)
                self._state = "unavailable"
                return

            self._pdh = pdh
            self._query = query
            self._h_engine = h_engine
            self._h_dedicated = h_dedicated
            self._h_shared = h_shared
            self._state = "ready"
            atexit.register(self.close)
        except Exception:
            self._state = "unavailable"

    def close(self) -> None:
        with self._lock:
            if self._pdh is not None and self._query is not None and self._query.value:
                try:
                    self._pdh.PdhCloseQuery(self._query)
                except Exception:
                    pass
            self._query = None
            self._h_engine = None
            self._h_dedicated = None
            self._h_shared = None
            self._primed = False
            self._last_snapshot = None
            if self._state == "ready":
                self._state = "uninitialized"

    def _read_counter_array_locked(
        self, handle: ctypes.c_void_p | None, fmt: int
    ) -> list[tuple[str, Any]]:
        if handle is None or self._pdh is None:
            return []
        buf_size = ctypes.c_uint32(0)
        item_count = ctypes.c_uint32(0)
        status = self._pdh.PdhGetFormattedCounterArrayW(
            handle, fmt, ctypes.byref(buf_size), ctypes.byref(item_count), None
        )
        if status != _PDH_MORE_DATA or buf_size.value == 0:
            return []

        for _ in range(2):
            alloc_size = max(int(buf_size.value), 4096) + 4096
            buf = ctypes.create_string_buffer(alloc_size)
            buf_size.value = alloc_size
            item_count.value = 0
            status = self._pdh.PdhGetFormattedCounterArrayW(
                handle, fmt, ctypes.byref(buf_size), ctypes.byref(item_count), buf
            )
            if status == _PDH_ERROR_SUCCESS:
                items = ctypes.cast(buf, ctypes.POINTER(_PdhFmtCounterValueItemW))
                out: list[tuple[str, Any]] = []
                for idx in range(item_count.value):
                    entry = items[idx]
                    cstatus = int(entry.FmtValue.CStatus)
                    if cstatus not in (_PDH_CSTATUS_VALID_DATA, _PDH_CSTATUS_NEW_DATA):
                        continue
                    name = entry.szName
                    if not name:
                        continue
                    if fmt == _PDH_FMT_DOUBLE:
                        out.append((name, float(entry.FmtValue.value.doubleValue)))
                    else:
                        out.append((name, int(entry.FmtValue.value.largeValue)))
                return out
            if status != _PDH_MORE_DATA or buf_size.value == 0:
                return []
        return []

    def _collect_raw_locked(
        self,
    ) -> tuple[
        list[tuple[str, float]],
        list[tuple[str, int]],
        list[tuple[str, int]],
    ] | None:
        if self._pdh is None or self._query is None:
            return None
        if self._pdh.PdhCollectQueryData(self._query) != _PDH_ERROR_SUCCESS:
            return None
        engine = self._read_counter_array_locked(self._h_engine, _PDH_FMT_DOUBLE)
        dedicated = self._read_counter_array_locked(self._h_dedicated, _PDH_FMT_LARGE)
        shared = self._read_counter_array_locked(self._h_shared, _PDH_FMT_LARGE)
        return (engine, dedicated, shared)

    def _prime_locked(self) -> bool:
        if self._pdh is None or self._query is None:
            return False
        return self._pdh.PdhCollectQueryData(self._query) == _PDH_ERROR_SUCCESS

    def sample(
        self,
        luid_tag: str,
        *,
        monotonic_fn: Any = time.monotonic,
    ) -> dict[str, int] | None:
        """Collect or return cached PDH metrics for `luid_tag` without sleeping."""
        if not luid_tag:
            return None
        with self._lock:
            if self._state == "uninitialized":
                self._init_locked()
            if self._state != "ready":
                return None

            now = float(monotonic_fn())
            if not self._primed:
                # First call only primes the rate counters; never block or sleep in HTTP handlers.
                if self._prime_locked():
                    self._primed = True
                    self._last_collect_ts = now
                return None

            if (now - self._last_collect_ts) >= self._min_interval_sec:
                snapshot = self._collect_raw_locked()
                if snapshot is not None:
                    self._last_snapshot = snapshot
                    self._last_collect_ts = now

            if self._last_snapshot is None:
                return None

            engine_items, dedicated_items, shared_items = self._last_snapshot
            result: dict[str, int] = {}

            gpu_util = aggregate_pdh_engine_utilization(engine_items, luid_tag)
            if gpu_util is not None:
                result["gpuUtil"] = gpu_util

            ded_used = aggregate_pdh_adapter_memory(dedicated_items, luid_tag)
            if ded_used is not None:
                result["vramDedicatedUsedBytes"] = ded_used

            shr_used = aggregate_pdh_adapter_memory(shared_items, luid_tag)
            if shr_used is not None:
                result["vramSharedUsedBytes"] = shr_used

            return result or None


_PDH_COLLECTOR = _PdhGpuCollector(min_interval_sec=0.25)


def _sample_pdh_gpu(luid_tag: str) -> dict[str, int] | None:
    return _PDH_COLLECTOR.sample(luid_tag)


# ---------------------------------------------------------------------------
# Physical RAM & Unified Memory detection
# ---------------------------------------------------------------------------

_PHYSICAL_RAM_LOCK = threading.Lock()
_PHYSICAL_RAM_CACHE: int | None = None
_DARWIN_CHIP_LOCK = threading.Lock()
_DARWIN_CHIP_NAME_CACHE: str | None = None
_DARWIN_CHIP_PROBED: bool = False


def _get_darwin_apple_chip_name() -> str | None:
    """Read Apple Silicon / macOS CPU/SoC brand string via sysctlbyname (cached, zero-dep)."""
    global _DARWIN_CHIP_NAME_CACHE, _DARWIN_CHIP_PROBED
    if sys.platform != "darwin":
        return None
    if _DARWIN_CHIP_PROBED:
        return _DARWIN_CHIP_NAME_CACHE
    with _DARWIN_CHIP_LOCK:
        if _DARWIN_CHIP_PROBED:
            return _DARWIN_CHIP_NAME_CACHE
        name: str | None = None
        try:
            libc = ctypes.CDLL("libSystem.B.dylib")
            fn = libc.sysctlbyname
            fn.argtypes = [
                ctypes.c_char_p,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.c_void_p,
                ctypes.c_size_t,
            ]
            fn.restype = ctypes.c_int
            size = ctypes.c_size_t(0)
            if fn(b"machdep.cpu.brand_string", None, ctypes.byref(size), None, 0) == 0 and 0 < size.value < 512:
                buf = ctypes.create_string_buffer(size.value)
                if fn(b"machdep.cpu.brand_string", buf, ctypes.byref(size), None, 0) == 0:
                    name = _clean_gpu_name(buf.value)
        except Exception:
            name = None
        _DARWIN_CHIP_NAME_CACHE = name
        _DARWIN_CHIP_PROBED = True
        return _DARWIN_CHIP_NAME_CACHE


def _get_physical_ram_total_bytes() -> int:
    """Query host physically installed RAM via Win32 or macOS sysctlbyname (cached)."""
    global _PHYSICAL_RAM_CACHE
    if sys.platform not in ("win32", "darwin"):
        return 0
    if _PHYSICAL_RAM_CACHE is not None:
        return _PHYSICAL_RAM_CACHE
    with _PHYSICAL_RAM_LOCK:
        if _PHYSICAL_RAM_CACHE is not None:
            return _PHYSICAL_RAM_CACHE
        total_bytes = 0
        if sys.platform == "win32":
            try:
                kernel32 = ctypes.WinDLL("kernel32.dll")
                fn = kernel32.GetPhysicallyInstalledSystemMemory
                fn.argtypes = [ctypes.POINTER(ctypes.c_uint64)]
                fn.restype = ctypes.c_int
                kb = ctypes.c_uint64(0)
                if fn(ctypes.byref(kb)) and kb.value > 0:
                    total_bytes = int(kb.value) * 1024
            except Exception:
                total_bytes = 0
        elif sys.platform == "darwin":
            try:
                libc = ctypes.CDLL("libSystem.B.dylib")
                fn = libc.sysctlbyname
                fn.argtypes = [
                    ctypes.c_char_p,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_size_t),
                    ctypes.c_void_p,
                    ctypes.c_size_t,
                ]
                fn.restype = ctypes.c_int
                memsize = ctypes.c_uint64(0)
                size = ctypes.c_size_t(ctypes.sizeof(memsize))
                if fn(b"hw.memsize", ctypes.byref(memsize), ctypes.byref(size), None, 0) == 0 and memsize.value > 0:
                    total_bytes = int(memsize.value)
            except Exception:
                total_bytes = 0
        _PHYSICAL_RAM_CACHE = total_bytes
        return _PHYSICAL_RAM_CACHE


def detect_unified_memory(
    *,
    device_type: str | None = None,
    is_integrated: bool | None = None,
    physical_ram_total_bytes: int = 0,
    ram_total_bytes: int = 0,
    dedicated_vram_total_bytes: int = 0,
) -> bool:
    """Determine whether the host uses unified memory (Apple MPS, integrated CUDA, or carved-out UMA)."""
    if isinstance(device_type, str) and device_type.lower() == "mps":
        return True
    if bool(is_integrated):
        return True
    if (
        physical_ram_total_bytes > 0
        and ram_total_bytes > 0
        and dedicated_vram_total_bytes > 0
        and (physical_ram_total_bytes - ram_total_bytes) >= dedicated_vram_total_bytes * 0.85
    ):
        return True
    return False


# ---------------------------------------------------------------------------
# Torch / ComfyUI model_management helpers
# ---------------------------------------------------------------------------


def _probe_torch_device_info() -> dict[str, Any]:
    """Read lightweight Torch/ComfyUI device metadata without triggering mem_get_info."""
    info: dict[str, Any] = {"device_index": 0}
    dev = None
    try:
        import comfy.model_management as mm

        dev = mm.get_torch_device()
        info["device"] = dev
        dev_type = getattr(dev, "type", None)
        if isinstance(dev_type, str):
            info["device_type"] = dev_type
        dev_idx = getattr(dev, "index", None)
        if isinstance(dev_idx, int) and dev_idx >= 0:
            info["device_index"] = dev_idx
        try:
            cleaned = _clean_gpu_name(mm.get_torch_device_name(dev))
            if cleaned:
                info["gpu_name"] = cleaned
        except Exception:
            pass
        extra_reserved = getattr(mm, "EXTRA_RESERVED_VRAM", 0)
        if isinstance(extra_reserved, (int, float)) and extra_reserved > 0:
            info["vram_reserved_bytes"] = int(extra_reserved)
    except Exception:
        pass

    try:
        import torch

        if info.get("device_type") in (None, "cuda") and torch.cuda.is_available():
            if info.get("device_type") is None:
                info["device_type"] = "cuda"
            if getattr(dev, "index", None) is None:
                info["device_index"] = int(torch.cuda.current_device())
            idx = int(info["device_index"])
            if "gpu_name" not in info:
                try:
                    cleaned = _clean_gpu_name(torch.cuda.get_device_name(idx))
                    if cleaned:
                        info["gpu_name"] = cleaned
                except Exception:
                    pass
            try:
                props = torch.cuda.get_device_properties(idx)
                info["is_integrated"] = bool(getattr(props, "is_integrated", False))
            except Exception:
                pass
        elif info.get("device_type") is None:
            mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
            if mps_backend is not None and callable(getattr(mps_backend, "is_available", None)) and mps_backend.is_available():
                info["device_type"] = "mps"
    except Exception:
        pass

    # On Apple Silicon (macOS MPS), torch/ComfyUI typically reports generic "mps";
    # enrich with the actual Apple SoC name (e.g. "Apple M4") via sysctlbyname.
    if info.get("device_type") == "mps":
        cur_name = str(info.get("gpu_name") or "").strip().lower()
        if not cur_name or cur_name in ("mps", "mps:0", "metal"):
            chip_name = _get_darwin_apple_chip_name()
            if chip_name:
                info["gpu_name"] = chip_name

    return info


def _probe_mps_torch_memory() -> tuple[int, int]:
    """Fallback memory probe for PyTorch MPS on Apple Silicon."""
    try:
        import torch

        mps = getattr(torch, "mps", None)
        if mps is None:
            return 0, 0
        total = 0
        if callable(getattr(mps, "recommended_max_memory", None)):
            total = max(0, int(mps.recommended_max_memory()))
        used = 0
        if callable(getattr(mps, "driver_allocated_memory", None)):
            used = max(0, int(mps.driver_allocated_memory()))
        elif callable(getattr(mps, "current_allocated_memory", None)):
            used = max(0, int(mps.current_allocated_memory()))
        if total > 0:
            return total, min(total, used)
        return 0, used
    except Exception:
        return 0, 0


def _probe_torch_vram(device: Any = None) -> tuple[int, int]:
    """Query (total_bytes, used_bytes) from comfy.model_management (with MPS fallback)."""
    dev_type = getattr(device, "type", None)
    try:
        import comfy.model_management as mm

        dev = device if device is not None else mm.get_torch_device()
        dev_type = getattr(dev, "type", None)
        total = max(0, int(mm.get_total_memory(dev)))
        free = max(0, int(mm.get_free_memory(dev)))
        if total > 0:
            used = max(0, min(total, total - free))
            if dev_type == "mps" and used == 0:
                _, mps_used = _probe_mps_torch_memory()
                if mps_used > 0:
                    used = min(total, mps_used)
            return total, used
    except Exception:
        pass
    if dev_type == "mps":
        mps_total, mps_used = _probe_mps_torch_memory()
        if mps_total > 0:
            return mps_total, mps_used
    return 0, 0


# ---------------------------------------------------------------------------
# Public telemetry entrypoint
# ---------------------------------------------------------------------------


def collect_system_telemetry(server: Any = None) -> dict[str, Any]:
    """Collect GPU, VRAM, RAM, CPU, unified-memory, and queue metrics without blocking or raising."""
    result: dict[str, Any] = {}
    sources: list[str] = []

    # 1. Host RAM & CPU via psutil
    ram_total_bytes = 0
    try:
        import psutil

        vm = psutil.virtual_memory()
        ram_total_bytes = max(0, int(vm.total))
        result["ramTotalBytes"] = ram_total_bytes
        result["ramUsedBytes"] = max(0, int(vm.total - vm.available))
        cpu = psutil.cpu_percent(interval=None)
        if isinstance(cpu, (int, float)):
            result["cpuUtil"] = int(round(max(0.0, min(100.0, float(cpu)))))
    except Exception:
        pass

    # 1b. Lightweight Torch / ComfyUI device context
    torch_info = _probe_torch_device_info()
    device = torch_info.get("device")
    device_index = int(torch_info.get("device_index", 0) or 0)
    torch_gpu_name = torch_info.get("gpu_name")
    if int(torch_info.get("vram_reserved_bytes", 0) or 0) > 0:
        result["vramReservedBytes"] = int(torch_info["vram_reserved_bytes"])

    # 2. Tier 1: NVML (installed pynvml or zero-dep ctypes nvml.dll / libnvidia-ml.so.1)
    nvml_metrics = _collect_nvml_metrics(device_index)
    if nvml_metrics:
        sources.append("nvml")
        if "gpuName" in nvml_metrics:
            result["gpuName"] = nvml_metrics["gpuName"]
        if "gpuUtil" in nvml_metrics:
            result["gpuUtil"] = nvml_metrics["gpuUtil"]
        if "gpuTemp" in nvml_metrics:
            result["gpuTemp"] = nvml_metrics["gpuTemp"]

    # 3. Tier 2: Windows native DXGI (cached) + PDH (persistent, non-blocking)
    preferred_name = result.get("gpuName") or torch_gpu_name
    preferred_vendor_id = infer_gpu_vendor_id(device, preferred_name)
    dxgi_adapter = get_primary_dxgi_adapter(
        preferred_name=preferred_name,
        preferred_vendor_id=preferred_vendor_id,
    )
    pdh_metrics: dict[str, int] | None = None
    if dxgi_adapter is not None:
        sources.append("dxgi")
        if "gpuName" not in result and dxgi_adapter.description:
            result["gpuName"] = dxgi_adapter.description
        if dxgi_adapter.dedicated_video_memory > 0:
            result["vramDedicatedTotalBytes"] = int(dxgi_adapter.dedicated_video_memory)
        if dxgi_adapter.shared_system_memory > 0:
            result["vramSharedTotalBytes"] = int(dxgi_adapter.shared_system_memory)

        pdh_metrics = _sample_pdh_gpu(dxgi_adapter.luid_tag)
        if pdh_metrics:
            sources.append("pdh")
            if "gpuUtil" not in result and "gpuUtil" in pdh_metrics:
                result["gpuUtil"] = pdh_metrics["gpuUtil"]
            if "vramDedicatedUsedBytes" in pdh_metrics:
                result["vramDedicatedUsedBytes"] = pdh_metrics["vramDedicatedUsedBytes"]
            if "vramSharedUsedBytes" in pdh_metrics:
                result["vramSharedUsedBytes"] = pdh_metrics["vramSharedUsedBytes"]

    # 4. Authoritative VRAM totals & usage (DXGI dedicated avoids UMA shared double-counting)
    torch_contributed = False
    dxgi_dedicated_total = (
        int(dxgi_adapter.dedicated_video_memory) if dxgi_adapter is not None else 0
    )
    if dxgi_dedicated_total > 0:
        result["vramTotalBytes"] = dxgi_dedicated_total
        if pdh_metrics and "vramDedicatedUsedBytes" in pdh_metrics:
            result["vramUsedBytes"] = int(pdh_metrics["vramDedicatedUsedBytes"])
        elif "vramUsedBytes" in nvml_metrics:
            result["vramUsedBytes"] = int(nvml_metrics["vramUsedBytes"])
        else:
            mm_total, mm_used = _probe_torch_vram(device)
            if mm_total > 0:
                result["vramUsedBytes"] = mm_used
                torch_contributed = True
    elif "vramTotalBytes" in nvml_metrics:
        result["vramTotalBytes"] = int(nvml_metrics["vramTotalBytes"])
        if "vramUsedBytes" in nvml_metrics:
            result["vramUsedBytes"] = int(nvml_metrics["vramUsedBytes"])
    else:
        mm_total, mm_used = _probe_torch_vram(device)
        if mm_total > 0:
            result["vramTotalBytes"] = mm_total
            result["vramUsedBytes"] = mm_used
            torch_contributed = True

    if "gpuName" not in result and torch_gpu_name:
        result["gpuName"] = torch_gpu_name
        torch_contributed = True

    if torch_contributed:
        sources.append("torch")

    # 5. Physical RAM & unified memory identification
    physical_ram_total = _get_physical_ram_total_bytes()
    if physical_ram_total > 0:
        result["physicalRamTotalBytes"] = int(physical_ram_total)
        if ram_total_bytes <= 0:
            ram_total_bytes = int(physical_ram_total)
            result["ramTotalBytes"] = ram_total_bytes

    result["unifiedMemory"] = detect_unified_memory(
        device_type=torch_info.get("device_type"),
        is_integrated=torch_info.get("is_integrated"),
        physical_ram_total_bytes=physical_ram_total,
        ram_total_bytes=ram_total_bytes,
        dedicated_vram_total_bytes=dxgi_dedicated_total,
    )

    if sources:
        result["telemetrySource"] = "+".join(sources)

    # 6. ComfyUI queue counts when PromptServer instance is available
    try:
        prompt_queue = getattr(server, "prompt_queue", None)
        if prompt_queue is not None and hasattr(prompt_queue, "get_current_queue"):
            running, pending = prompt_queue.get_current_queue()
            result["queueRunning"] = len(running)
            result["queuePending"] = len(pending)
    except Exception:
        pass

    return result
