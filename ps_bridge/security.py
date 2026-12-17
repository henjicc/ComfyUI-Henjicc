"""Request authentication, origin, and payload boundary checks for Henji Bridge."""

from __future__ import annotations

import hmac
import os
from urllib.parse import urlsplit

from aiohttp import web

from ..library.image_library import local_or_lan_address

TOKEN_ENV_VAR = "HENJICC_PS_TOKEN"


def _extract_bearer_token(auth_header: str | None) -> tuple[bool, str | None]:
    """Return (header_present, bearer_token_or_none)."""
    if auth_header is None:
        return False, None
    stripped = auth_header.strip()
    if not stripped:
        return True, None
    parts = stripped.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return True, None
    token = parts[1].strip()
    return True, (token or None)


def _is_local_host_header(host_header: str | None) -> bool:
    if not host_header or not isinstance(host_header, str):
        return False
    try:
        hostname = urlsplit("http://" + host_header).hostname
    except ValueError:
        return False
    if not hostname:
        return False
    return hostname.lower() == "localhost" or local_or_lan_address(hostname)


def _is_same_http_origin(origin: str, request: web.BaseRequest) -> bool:
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    if not parsed.scheme or not parsed.netloc:
        return False
    req_scheme = (getattr(request, "scheme", None) or "").lower()
    req_host = (getattr(request, "host", None) or "").lower()
    return parsed.scheme.lower() == req_scheme and parsed.netloc.lower() == req_host


def check_ps_request(
    request: web.BaseRequest,
    *,
    expect_json: bool = False,
    max_bytes: int | None = None,
) -> None:
    """Enforce peer/token auth, browser CSRF/Origin checks, size and media type limits."""
    configured_token = os.environ.get(TOKEN_ENV_VAR, "").strip()
    auth_present, provided_token = _extract_bearer_token(request.headers.get("Authorization"))
    has_valid_token = bool(
        configured_token
        and provided_token is not None
        and hmac.compare_digest(provided_token, configured_token)
    )

    # Browser CSRF defense: always block cross-site browser requests regardless of token.
    sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise web.HTTPForbidden(text="不允许跨站访问 Henji Bridge")

    # Determine peer locality from actual socket peer only; never trust X-Forwarded-For.
    is_local_peer = local_or_lan_address(getattr(request, "remote", None))

    if not is_local_peer:
        if not configured_token:
            raise web.HTTPForbidden(text="远程访问 Henji Bridge 需先在服务端配置 HENJICC_PS_TOKEN")
        if not has_valid_token:
            raise web.HTTPUnauthorized(
                text="缺少或无效的 Henji Bridge 访问令牌",
                headers={"WWW-Authenticate": 'Bearer realm="henjicc-ps"'},
            )
    else:
        # If a token is configured and the caller sent an Authorization header, reject invalid tokens.
        if configured_token and auth_present and not has_valid_token:
            raise web.HTTPUnauthorized(
                text="无效的 Henji Bridge 访问令牌",
                headers={"WWW-Authenticate": 'Bearer realm="henjicc-ps"'},
            )

        # Protect against DNS rebinding and unauthenticated local reverse-proxy forwarding.
        if not has_valid_token and not _is_local_host_header(getattr(request, "host", None)):
            if configured_token:
                raise web.HTTPUnauthorized(
                    text="通过外部域名访问 Henji Bridge 需要提供有效令牌",
                    headers={"WWW-Authenticate": 'Bearer realm="henjicc-ps"'},
                )
            raise web.HTTPForbidden(text="请使用 localhost 或局域网地址访问 Henji Bridge")

    # Origin validation:
    # - Browser HTTP(S) origins must be same-origin unless a valid Bearer token is presented.
    # - Sandboxed browser "null" origin is rejected unless a valid Bearer token is presented.
    # - Non-browser UXP clients with no Origin or non-HTTP(S) scheme (e.g. uxp://) are allowed
    #   on local/LAN (or remotely with a valid Bearer token).
    origin = request.headers.get("Origin")
    if origin is not None:
        origin_stripped = origin.strip()
        origin_lower = origin_stripped.lower()
        if origin_lower == "null":
            if not has_valid_token:
                raise web.HTTPForbidden(text="不允许 null 来源访问 Henji Bridge")
        elif origin_lower.startswith(("http://", "https://")):
            if not has_valid_token and not _is_same_http_origin(origin_stripped, request):
                raise web.HTTPForbidden(text="不允许跨源访问 Henji Bridge")

    # Enforce declared Content-Length limit upfront (chunked bodies are also bounded on read).
    if max_bytes is not None:
        try:
            content_length = request.content_length
        except ValueError as exc:
            raise web.HTTPBadRequest(text="无效的 Content-Length 请求头") from exc
        if content_length is not None and content_length > max_bytes:
            raise web.HTTPRequestEntityTooLarge(max_size=max_bytes, actual_size=content_length)

    if expect_json and getattr(request, "method", "").upper() in {"POST", "PUT", "PATCH"}:
        content_type = (getattr(request, "content_type", None) or "").lower()
        if content_type != "application/json":
            raise web.HTTPUnsupportedMediaType(text="需要 application/json 请求")
