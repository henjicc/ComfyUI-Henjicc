"""HTTP API routes for the Henji Bridge ComfyUI companion service."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from functools import lru_cache, wraps
import hashlib
import json
import logging
import pathlib
import re
from typing import Any

from aiohttp import web
from PIL import Image, UnidentifiedImageError

from .blob_store import OUTPUT_FORMATS, PsBlobStore
from .preflight import run_preflight
from .protocol import (
    HEADER_FORMAT,
    HEADER_HEIGHT,
    HEADER_INPUT_PATH,
    HEADER_SHA256,
    HEADER_WIDTH,
    MAX_BLOB_BYTES,
    MAX_WORKFLOW_BYTES,
    PREFIX,
    PROTOCOL_VERSION,
    validate_sha256,
    validate_workflow_id,
)
from .security import check_ps_request
from .telemetry import collect_system_telemetry
from .workflow_store import PsWorkflowStore

log = logging.getLogger(__name__)

ENCODED_CONTENT_TYPES = frozenset({"image/png", "image/webp", "image/jpeg"})
OUTPUT_FOLDER_TYPES = frozenset({"temp", "output", "input"})


def _detect_comfyui_version() -> str:
    try:
        import comfyui_version

        version = getattr(comfyui_version, "__version__", None)
        if isinstance(version, str) and version.strip():
            return version.strip()
    except Exception:
        pass
    return "unknown"


@lru_cache(maxsize=1)
def _detect_node_version() -> str:
    pyproject = pathlib.Path(__file__).resolve().parent.parent / "pyproject.toml"
    try:
        text = pyproject.read_text(encoding="utf-8")
        sections = re.split(r"(?m)^\[", text)
        for part in sections:
            if part.startswith("project]"):
                match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', part)
                if match:
                    return match.group(1).strip()
    except OSError:
        pass
    return "unknown"


def _parse_positive_int_header(request: web.BaseRequest, name: str) -> int:
    raw = request.headers.get(name)
    if raw is None or not raw.strip():
        raise ValueError(f"缺少请求头 {name}")
    text = raw.strip()
    if not text.isdigit():
        raise ValueError(f"请求头 {name} 必须是正整数")
    return int(text)


async def _read_bounded_bytes(request: web.BaseRequest, max_bytes: int) -> bytes:
    # aiohttp's BaseRequest.read() rejects when len(body) >= _client_max_size,
    # so pass max_bytes + 1 to allow payloads of exactly max_bytes.
    return await request.clone(client_max_size=max_bytes + 1).read()


async def _read_bounded_json(request: web.BaseRequest, max_bytes: int) -> Any:
    raw = await _read_bounded_bytes(request, max_bytes)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("请求体不是有效的 UTF-8 JSON") from exc


def register_ps_bridge_routes(
    server: Any = None,
    *,
    input_dir_provider: Callable[[], str] | None = None,
    dir_by_type_provider: Callable[[str], str | None] | None = None,
    node_mappings_provider: Callable[[], Mapping[str, Any]] | None = None,
    object_info_provider: Callable[[str], Any] | Mapping[str, Any] | None = None,
) -> None:
    """Register all `/henjicc/ps/*` endpoints on PromptServer routes."""
    if server is None:
        from server import PromptServer

        server = PromptServer.instance

    semaphore = asyncio.Semaphore(4)
    upload_semaphore = asyncio.Semaphore(4)
    blob_stores: dict[str, PsBlobStore] = {}
    workflow_stores: dict[str, PsWorkflowStore] = {}

    async def run_limited(fn: Callable[..., Any], *args: Any) -> Any:
        """Run blocking work in a worker thread, holding the semaphore until the worker thread truly exits."""
        await semaphore.acquire()
        loop = asyncio.get_running_loop()
        released = False

        def _release_once() -> None:
            nonlocal released
            if not released:
                released = True
                semaphore.release()

        def _worker() -> Any:
            try:
                return fn(*args)
            finally:
                try:
                    loop.call_soon_threadsafe(_release_once)
                except RuntimeError:
                    pass

        try:
            task = asyncio.ensure_future(asyncio.to_thread(_worker))
        except BaseException:
            _release_once()
            raise
        return await task

    def get_input_dir() -> str:
        if input_dir_provider is not None:
            return input_dir_provider()
        import folder_paths

        return folder_paths.get_input_directory()

    def get_dir_by_type(folder_type: str) -> str | None:
        if dir_by_type_provider is not None:
            return dir_by_type_provider(folder_type)
        import folder_paths

        return folder_paths.get_directory_by_type(folder_type)

    def get_blob_store() -> PsBlobStore:
        input_dir = str(get_input_dir())
        store = blob_stores.get(input_dir)
        if store is None:
            store = PsBlobStore(input_dir)
            blob_stores[input_dir] = store
        return store

    def get_workflow_store(request: web.BaseRequest) -> PsWorkflowStore:
        try:
            root = server.user_manager.get_request_user_filepath(request, "henjicc/ps_workflows")
        except KeyError as exc:
            raise web.HTTPForbidden(text="未知用户") from exc
        if not root:
            raise web.HTTPForbidden(text="无法获取用户工作流存储目录")
        norm_root = str(pathlib.Path(root).resolve())
        store = workflow_stores.get(norm_root)
        if store is None:
            store = PsWorkflowStore(norm_root)
            workflow_stores[norm_root] = store
        return store

    def run_preflight_sync(
        requirements: Mapping[str, Any],
        prompt: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        node_mappings = node_mappings_provider() if node_mappings_provider is not None else None
        try:
            import folder_paths

            cache_helper = getattr(folder_paths, "cache_helper", None)
        except Exception:
            cache_helper = None

        if cache_helper is not None:
            with cache_helper:
                return run_preflight(
                    requirements,
                    prompt=prompt,
                    object_info_provider=object_info_provider,
                    node_mappings=node_mappings,
                )
        return run_preflight(
            requirements,
            prompt=prompt,
            object_info_provider=object_info_provider,
            node_mappings=node_mappings,
        )

    def endpoint(
        *,
        expect_json: bool = False,
        max_bytes: int | None = None,
    ):
        def decorator(fn):
            @wraps(fn)
            async def handle(request: web.BaseRequest) -> web.StreamResponse:
                is_head = request.method.upper() == "HEAD"
                try:
                    check_ps_request(request, expect_json=expect_json, max_bytes=max_bytes)
                    return await fn(request)
                except web.HTTPException:
                    raise
                except FileNotFoundError as exc:
                    if is_head:
                        return web.Response(status=404, headers={"Cache-Control": "no-store"})
                    return web.json_response({"error": str(exc) or "资源不存在"}, status=404)
                except (
                    ValueError,
                    TypeError,
                    UnidentifiedImageError,
                    Image.DecompressionBombError,
                ) as exc:
                    if is_head:
                        return web.Response(status=400, headers={"Cache-Control": "no-store"})
                    return web.json_response({"error": str(exc)}, status=400)
                except OSError:
                    log.exception("Henji Bridge I/O failed")
                    if is_head:
                        return web.Response(status=500, headers={"Cache-Control": "no-store"})
                    return web.json_response(
                        {"error": "Henji Bridge 文件读写失败，请检查文件权限与宿主日志"},
                        status=500,
                    )

            return handle

        return decorator

    @server.routes.get(PREFIX + "/capabilities")
    @endpoint()
    async def capabilities(request: web.BaseRequest) -> web.Response:
        return web.json_response(
            {
                "bridgeAvailable": True,
                "protocolVersion": PROTOCOL_VERSION,
                "nodeVersion": _detect_node_version(),
                "comfyuiVersion": _detect_comfyui_version(),
                "rawBlobTransfer": True,
                "workflowSync": True,
                "preflight": True,
                "rawOutputTransfer": True,
                "svgOutput": True,
                "jobsApi": True,
                "telemetry": True,
            },
            headers={"Cache-Control": "no-store"},
        )

    @server.routes.get(PREFIX + "/telemetry")
    @endpoint()
    async def telemetry(request: web.BaseRequest) -> web.Response:
        data = await run_limited(collect_system_telemetry, server)
        return web.json_response(data, headers={"Cache-Control": "no-store"})

    @server.routes.head(PREFIX + "/blob/{sha256}")
    @endpoint()
    async def head_blob(request: web.BaseRequest) -> web.Response:
        digest = validate_sha256(request.match_info.get("sha256", ""))
        store = get_blob_store()
        exists = await run_limited(store.has_blob, digest)
        if not exists:
            return web.Response(status=404, headers={"Cache-Control": "no-store"})
        return web.Response(
            status=200,
            headers={
                HEADER_INPUT_PATH: store.relative_path(digest),
                "Cache-Control": "no-store",
            },
        )

    @server.routes.post(PREFIX + "/blob")
    @endpoint(expect_json=False, max_bytes=MAX_BLOB_BYTES)
    async def post_blob(request: web.BaseRequest) -> web.Response:
        content_type = (request.content_type or "").lower()
        if content_type != "application/octet-stream" and content_type not in ENCODED_CONTENT_TYPES:
            raise web.HTTPUnsupportedMediaType(text=f"不支持的媒体类型: {content_type}")

        expected_sha = request.headers.get(HEADER_SHA256)
        expected_sha = expected_sha.strip() if expected_sha is not None and expected_sha.strip() else None

        async with upload_semaphore:
            body = await _read_bounded_bytes(request, MAX_BLOB_BYTES)
            store = get_blob_store()

            if content_type == "application/octet-stream":
                fmt = (request.headers.get(HEADER_FORMAT) or "").strip().lower()
                width = _parse_positive_int_header(request, HEADER_WIDTH)
                height = _parse_positive_int_header(request, HEADER_HEIGHT)

                def _store_raw() -> tuple[str, str, bool]:
                    digest_preview = hashlib.sha256(body).hexdigest()
                    was_cached = store.peek_blob(digest_preview)
                    sha256, input_path = store.put_raw_blob(
                        body, fmt, width, height, expected_sha, precomputed_sha256=digest_preview
                    )
                    return sha256, input_path, was_cached

                sha256, input_path, was_cached = await run_limited(_store_raw)
            else:
                def _store_encoded() -> tuple[str, str, bool]:
                    digest_preview = hashlib.sha256(body).hexdigest()
                    was_cached = store.peek_blob(digest_preview)
                    sha256, input_path = store.put_encoded_blob(
                        body, expected_sha, precomputed_sha256=digest_preview
                    )
                    return sha256, input_path, was_cached

                sha256, input_path, was_cached = await run_limited(_store_encoded)

        return web.json_response(
            {"sha256": sha256, "inputPath": input_path, "cached": was_cached},
            headers={
                HEADER_INPUT_PATH: input_path,
                "Cache-Control": "no-store",
            },
        )

    @server.routes.get(PREFIX + "/workflows")
    @endpoint()
    async def list_workflows(request: web.BaseRequest) -> web.Response:
        store = get_workflow_store(request)
        summaries = await run_limited(store.list_summaries)
        return web.json_response({"workflows": summaries}, headers={"Cache-Control": "no-store"})

    @server.routes.get(PREFIX + "/workflows/{id}")
    @endpoint()
    async def get_workflow(request: web.BaseRequest) -> web.Response:
        workflow_id = validate_workflow_id(request.match_info.get("id", ""))
        store = get_workflow_store(request)
        pkg = await run_limited(store.get, workflow_id)
        return web.json_response(pkg, headers={"Cache-Control": "no-store"})

    @server.routes.post(PREFIX + "/workflows")
    @endpoint(expect_json=True, max_bytes=MAX_WORKFLOW_BYTES)
    async def save_workflow(request: web.BaseRequest) -> web.Response:
        data = await _read_bounded_json(request, MAX_WORKFLOW_BYTES)
        store = get_workflow_store(request)
        saved = await run_limited(store.save, data)
        return web.json_response(saved, headers={"Cache-Control": "no-store"})

    @server.routes.delete(PREFIX + "/workflows/{id}")
    @endpoint()
    async def delete_workflow(request: web.BaseRequest) -> web.Response:
        workflow_id = validate_workflow_id(request.match_info.get("id", ""))
        store = get_workflow_store(request)
        await run_limited(store.delete, workflow_id)
        return web.json_response({"ok": True, "id": workflow_id}, headers={"Cache-Control": "no-store"})

    @server.routes.post(PREFIX + "/preflight")
    @endpoint(expect_json=True, max_bytes=MAX_WORKFLOW_BYTES)
    async def preflight(request: web.BaseRequest) -> web.Response:
        data = await _read_bounded_json(request, MAX_WORKFLOW_BYTES)
        if not isinstance(data, dict) or not isinstance(data.get("requirements"), dict):
            raise ValueError("请求体必须包含 requirements 对象")
        raw_prompt = data.get("prompt")
        prompt_arg = raw_prompt if isinstance(raw_prompt, Mapping) else None
        result = await run_limited(run_preflight_sync, data["requirements"], prompt_arg)
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    @server.routes.get(PREFIX + "/output")
    @endpoint()
    async def get_output(request: web.BaseRequest) -> web.Response:
        filename = request.query.get("filename", "")
        subfolder = request.query.get("subfolder", "")
        folder_type = request.query.get("type", "temp")
        target_format = request.query.get("format", "png")

        if folder_type not in OUTPUT_FOLDER_TYPES:
            raise ValueError(f"不支持的输出目录类型: {folder_type}")
        if target_format != "raw" and target_format not in OUTPUT_FORMATS:
            raise ValueError(f"不支持的输出格式: {target_format}")

        folder_root = get_dir_by_type(folder_type)
        if not folder_root:
            raise ValueError("输出目录不可用")

        payload, content_type, width, height, resolved_format = await run_limited(
            PsBlobStore.read_output_image_with_format,
            folder_root,
            subfolder,
            filename,
            target_format,
        )

        headers = {
            HEADER_WIDTH: str(width),
            HEADER_HEIGHT: str(height),
            HEADER_FORMAT: resolved_format,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        }
        if resolved_format == "svg":
            headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
            return web.Response(
                body=payload,
                content_type=content_type,
                charset="utf-8",
                headers=headers,
            )
        return web.Response(
            body=payload,
            content_type=content_type,
            headers=headers,
        )
