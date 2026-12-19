"""Content-addressed PNG cache and safe output image reader for Henji Bridge."""

from __future__ import annotations

import hashlib
import hmac
from io import BytesIO
import os
from pathlib import Path
import threading
import time
import uuid

import numpy as np
from PIL import Image, ImageOps

from .protocol import (
    MAX_BLOB_BYTES,
    MAX_IMAGE_EDGE,
    MAX_IMAGE_PIXELS,
    MAX_SVG_BYTES,
    RAW_FORMATS,
    validate_sha256,
)
from .svg_sanitize import sanitize_svg_bytes

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"})
SVG_EXTENSIONS = frozenset({".svg"})
OUTPUT_FORMATS = frozenset({"png", "svg", *RAW_FORMATS.keys()})
MAX_OUTPUT_FILE_BYTES = 128 * 1024 * 1024

def _open_image_guarded(source: BytesIO | Path) -> Image.Image:
    """Open and verify image headers before decoding pixels, without mutating process-global PIL limits."""
    with Image.open(source) as img:
        width, height = img.size
        if not (1 <= width <= MAX_IMAGE_EDGE and 1 <= height <= MAX_IMAGE_EDGE):
            raise ValueError(f"图像尺寸超出允许范围（1-{MAX_IMAGE_EDGE}）: {width}x{height}")
        if width * height > MAX_IMAGE_PIXELS:
            raise ValueError(f"图像总像素超出上限（{MAX_IMAGE_PIXELS}）: {width}x{height}")
        src_format = img.format
        img.load()
        if img.getexif().get(274) in {2, 3, 4, 5, 6, 7, 8}:
            transposed = ImageOps.exif_transpose(img)
            transposed.format = src_format
            return transposed
        copied = img.copy()
        copied.format = src_format
        return copied


def _normalize_png_mode(img: Image.Image) -> Image.Image:
    if img.mode in {"RGBA", "RGB", "L", "LA"}:
        return img
    if "A" in img.getbands() or "transparency" in img.info:
        return img.convert("RGBA")
    return img.convert("RGB")


def _validate_output_parts(subfolder: str | None, filename: str) -> list[str]:
    if not isinstance(filename, str) or not filename or len(filename) > 512:
        raise ValueError("输出文件名无效")
    if "/" in filename or "\\" in filename or ":" in filename or "\x00" in filename:
        raise ValueError("输出文件名不能包含路径分隔符或特殊字符")
    if filename in {".", ".."} or filename.startswith("."):
        raise ValueError("不能访问隐藏文件或上级目录")

    if subfolder is None:
        subfolder = ""
    if not isinstance(subfolder, str) or len(subfolder) > 1024:
        raise ValueError("输出子目录路径无效")
    if "\\" in subfolder or ":" in subfolder or "\x00" in subfolder:
        raise ValueError("请使用目录内的相对路径")

    sub_parts = subfolder.split("/") if subfolder else []
    if any(not part or part in {".", ".."} or part.startswith(".") for part in sub_parts):
        raise ValueError("不能访问隐藏路径或上级目录")

    return [*sub_parts, filename]


class PsBlobStore:
    """Content-addressed cache under `<input_root>/henjicc/ps_cache/<sha256>.png`."""

    def __init__(
        self,
        input_root: str | os.PathLike[str],
        *,
        max_bytes: int = 512 * 1024 * 1024,
        max_files: int = 200,
    ) -> None:
        if max_bytes < 1 or max_files < 1:
            raise ValueError("缓存配额必须是正整数")
        self.input_root = Path(input_root).resolve()
        self.cache_dir = (self.input_root / "henjicc" / "ps_cache").resolve()
        if not self.cache_dir.is_relative_to(self.input_root):
            raise ValueError("缓存目录超出输入目录边界")
        self.max_bytes = max_bytes
        self.max_files = max_files
        self._touch_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._last_touch_ns = 0

    def _next_touch_ns(self) -> int:
        with self._touch_lock:
            now_ns = time.time_ns()
            if now_ns <= self._last_touch_ns:
                now_ns = self._last_touch_ns + 1000
            self._last_touch_ns = now_ns
            return now_ns

    def _touch(self, path: Path) -> None:
        stamp = self._next_touch_ns()
        try:
            os.utime(path, ns=(stamp, stamp))
        except OSError:
            pass

    def _ensure_cache_dir(self) -> Path:
        resolved_root = self.input_root.resolve(strict=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        resolved_cache = self.cache_dir.resolve(strict=True)
        if not resolved_cache.is_relative_to(resolved_root):
            raise ValueError("缓存目录超出输入目录边界")
        return resolved_cache

    def _blob_path(self, sha256: str) -> Path:
        digest = validate_sha256(sha256)
        candidate = (self.cache_dir / f"{digest}.png").resolve()
        if not candidate.is_relative_to(self.cache_dir) or candidate.parent != self.cache_dir:
            raise ValueError("缓存文件路径越界")
        return candidate

    def relative_path(self, sha256: str) -> str:
        digest = validate_sha256(sha256)
        return f"henjicc/ps_cache/{digest}.png"

    def peek_blob(self, sha256: str) -> bool:
        """Check cache presence without touching LRU timestamp."""
        digest = validate_sha256(sha256)
        with self._cache_lock:
            path = self._blob_path(digest)
            if not path.is_file():
                return False
            try:
                resolved = path.resolve(strict=True)
            except OSError:
                return False
            return resolved.is_relative_to(self.cache_dir) and resolved.parent == self.cache_dir

    def has_blob(self, sha256: str) -> bool:
        """Return True if blob is cached, updating mtime for LRU tracking."""
        digest = validate_sha256(sha256)
        with self._cache_lock:
            path = self._blob_path(digest)
            if not path.is_file():
                return False
            try:
                resolved = path.resolve(strict=True)
            except OSError:
                return False
            if not resolved.is_relative_to(self.cache_dir) or resolved.parent != self.cache_dir:
                return False
            self._touch(resolved)
            return True

    def _write_png_atomic(self, img: Image.Image, digest: str) -> Path:
        cache_dir = self._ensure_cache_dir()
        target = (cache_dir / f"{digest}.png").resolve()
        if not target.is_relative_to(cache_dir) or target.parent != cache_dir:
            raise ValueError("缓存文件路径越界")
        tmp_path = cache_dir / f".{digest}.{uuid.uuid4().hex}.tmp"
        try:
            with tmp_path.open("wb") as handle:
                img.save(handle, format="PNG", compress_level=1)
                handle.flush()
            with self._cache_lock:
                if target.is_file():
                    tmp_path.unlink(missing_ok=True)
                    self._touch(target)
                else:
                    try:
                        os.replace(tmp_path, target)
                    except PermissionError:
                        # Content-addressed file may already exist & be open on Windows.
                        if target.is_file():
                            tmp_path.unlink(missing_ok=True)
                        else:
                            raise
                    self._touch(target)
                self._prune(keep=target)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return target

    def _prune(self, *, keep: Path | None = None) -> None:
        if not self.cache_dir.is_dir():
            return
        entries: list[tuple[int, str, int, Path]] = []
        total_bytes = 0
        for entry in self.cache_dir.glob("*.png"):
            if entry.name.startswith("."):
                continue
            try:
                resolved = entry.resolve(strict=True)
                if not resolved.is_relative_to(self.cache_dir) or resolved.parent != self.cache_dir:
                    continue
                stat = resolved.stat()
            except OSError:
                continue
            entries.append((stat.st_mtime_ns, resolved.name, stat.st_size, resolved))
            total_bytes += stat.st_size

        if total_bytes <= self.max_bytes and len(entries) <= self.max_files:
            return

        # Oldest files first for LRU eviction.
        entries.sort(key=lambda item: (item[0], item[1]))
        remaining_count = len(entries)
        for _mtime_ns, _name, size, path in entries:
            if total_bytes <= self.max_bytes and remaining_count <= self.max_files:
                break
            if keep is not None and path == keep:
                continue
            try:
                path.unlink(missing_ok=True)
                total_bytes -= size
                remaining_count -= 1
            except OSError:
                continue

    def put_raw_blob(
        self,
        raw_bytes: bytes | bytearray | memoryview,
        fmt: str,
        width: int,
        height: int,
        expected_sha256: str | None = None,
        *,
        precomputed_sha256: str | None = None,
    ) -> tuple[str, str]:
        if not isinstance(raw_bytes, (bytes, bytearray, memoryview)):
            raise ValueError("原始图像数据必须是字节流")
        if fmt not in RAW_FORMATS:
            raise ValueError(f"不支持的原始像素格式: {fmt}")
        if type(width) is not int or type(height) is not int:
            raise ValueError("图像宽高必须是整数")
        if not (1 <= width <= MAX_IMAGE_EDGE and 1 <= height <= MAX_IMAGE_EDGE):
            raise ValueError(f"图像尺寸超出允许范围（1-{MAX_IMAGE_EDGE}）")
        if width * height > MAX_IMAGE_PIXELS:
            raise ValueError(f"图像总像素超出上限（{MAX_IMAGE_PIXELS}）")

        channels = RAW_FORMATS[fmt]
        expected_len = width * height * channels
        raw_len = len(raw_bytes)
        if expected_len > MAX_BLOB_BYTES or raw_len > MAX_BLOB_BYTES:
            raise ValueError(f"原始图像大小超出上限（{MAX_BLOB_BYTES} 字节）")
        if raw_len != expected_len:
            raise ValueError(f"原始像素字节长度不匹配: 期望 {expected_len}, 实际 {raw_len}")

        data = bytes(raw_bytes) if not isinstance(raw_bytes, bytes) else raw_bytes
        digest = validate_sha256(precomputed_sha256) if precomputed_sha256 is not None else hashlib.sha256(data).hexdigest()
        if expected_sha256 is not None:
            norm_expected = validate_sha256(expected_sha256)
            if not hmac.compare_digest(digest, norm_expected):
                raise ValueError("SHA-256 校验失败")

        if self.has_blob(digest):
            return digest, self.relative_path(digest)

        buf = np.frombuffer(data, dtype=np.uint8)
        if fmt == "raw-rgba8":
            img = Image.fromarray(buf.reshape((height, width, 4)), mode="RGBA")
        elif fmt == "raw-rgb8":
            img = Image.fromarray(buf.reshape((height, width, 3)), mode="RGB")
        else:
            img = Image.fromarray(buf.reshape((height, width)), mode="L")

        self._write_png_atomic(img, digest)
        return digest, self.relative_path(digest)

    def put_encoded_blob(
        self,
        encoded_bytes: bytes | bytearray | memoryview,
        expected_sha256: str | None = None,
        *,
        precomputed_sha256: str | None = None,
    ) -> tuple[str, str]:
        if not isinstance(encoded_bytes, (bytes, bytearray, memoryview)) or len(encoded_bytes) == 0:
            raise ValueError("图像数据不能为空")
        if len(encoded_bytes) > MAX_BLOB_BYTES:
            raise ValueError(f"图像大小超出上限（{MAX_BLOB_BYTES} 字节）")

        data = bytes(encoded_bytes) if not isinstance(encoded_bytes, bytes) else encoded_bytes
        digest = validate_sha256(precomputed_sha256) if precomputed_sha256 is not None else hashlib.sha256(data).hexdigest()
        if expected_sha256 is not None:
            norm_expected = validate_sha256(expected_sha256)
            if not hmac.compare_digest(digest, norm_expected):
                raise ValueError("SHA-256 校验失败")

        if self.has_blob(digest):
            return digest, self.relative_path(digest)

        img = _open_image_guarded(BytesIO(data))
        normalized = _normalize_png_mode(img)
        self._write_png_atomic(normalized, digest)
        return digest, self.relative_path(digest)

    @staticmethod
    def read_output_image_with_format(
        folder_root: str | os.PathLike[str],
        subfolder: str | None,
        filename: str,
        target_format: str = "png",
    ) -> tuple[bytes, str, int, int, str]:
        if target_format != "raw" and target_format not in OUTPUT_FORMATS:
            raise ValueError(f"不支持的输出格式: {target_format}")

        root = Path(folder_root).resolve(strict=True)
        parts = _validate_output_parts(subfolder, filename)
        candidate = root.joinpath(*parts).resolve(strict=True)
        if not candidate.is_relative_to(root):
            raise ValueError("输出路径超出允许目录")
        if not candidate.is_file():
            raise FileNotFoundError("输出图片不存在")

        suffix = candidate.suffix.lower()
        if target_format == "svg":
            if suffix not in SVG_EXTENSIONS:
                raise ValueError("输出文件不是 SVG 矢量格式")
            with candidate.open("rb") as f:
                raw_svg = f.read(MAX_SVG_BYTES + 1)
            if len(raw_svg) > MAX_SVG_BYTES:
                raise ValueError("SVG 输出文件体积超出限制")
            sanitized, width, height = sanitize_svg_bytes(raw_svg)
            return sanitized, "image/svg+xml", width, height, "svg"

        if suffix not in IMAGE_EXTENSIONS:
            raise ValueError("不是支持的输出图片格式")

        # Single bounded read eliminates stat/open/read TOCTOU and enforces MAX_OUTPUT_FILE_BYTES.
        with candidate.open("rb") as f:
            raw_bytes = f.read(MAX_OUTPUT_FILE_BYTES + 1)
        if len(raw_bytes) > MAX_OUTPUT_FILE_BYTES:
            raise ValueError("输出图片体积超出限制")

        if target_format == "png":
            with Image.open(BytesIO(raw_bytes)) as header_img:
                width, height = header_img.size
                if not (1 <= width <= MAX_IMAGE_EDGE and 1 <= height <= MAX_IMAGE_EDGE):
                    raise ValueError(
                        f"图像尺寸超出允许范围（1-{MAX_IMAGE_EDGE}）: {width}x{height}"
                    )
                if width * height > MAX_IMAGE_PIXELS:
                    raise ValueError(
                        f"图像总像素超出上限（{MAX_IMAGE_PIXELS}）: {width}x{height}"
                    )
                src_format = (header_img.format or "").upper()
                needs_transpose = header_img.getexif().get(274) in {2, 3, 4, 5, 6, 7, 8}
            if src_format == "PNG" and not needs_transpose:
                return raw_bytes, "image/png", width, height, "png"

        img = _open_image_guarded(BytesIO(raw_bytes))
        if target_format == "png":
            normalized = _normalize_png_mode(img)
            out = BytesIO()
            normalized.save(out, format="PNG", compress_level=1)
            return out.getvalue(), "image/png", normalized.width, normalized.height, "png"

        effective_format = (
            ("raw-gray8" if img.mode == "L" else "raw-rgba8")
            if target_format == "raw"
            else target_format
        )
        if effective_format == "raw-rgba8":
            converted = img.convert("RGBA")
            return converted.tobytes(), "application/octet-stream", converted.width, converted.height, "raw-rgba8"
        if effective_format == "raw-rgb8":
            converted = img.convert("RGB")
            return converted.tobytes(), "application/octet-stream", converted.width, converted.height, "raw-rgb8"

        converted = img.convert("L")
        return converted.tobytes(), "application/octet-stream", converted.width, converted.height, "raw-gray8"

    @staticmethod
    def read_output_image(
        folder_root: str | os.PathLike[str],
        subfolder: str | None,
        filename: str,
        target_format: str = "png",
    ) -> tuple[bytes, str, int, int]:
        payload, content_type, width, height, _resolved = PsBlobStore.read_output_image_with_format(
            folder_root,
            subfolder,
            filename,
            target_format,
        )
        return payload, content_type, width, height


read_output_image = PsBlobStore.read_output_image
