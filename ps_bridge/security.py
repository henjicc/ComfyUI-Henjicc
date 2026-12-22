"""Request authentication, origin, and payload boundary checks for Henji Bridge."""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from ..library.image_library import local_or_lan_address

TOKEN_ENV_VAR = "HENJICC_PS_TOKEN"
RUNTIME_INSPECT_AUTH_ERROR = "Runtime inspection requires localhost or Bearer token"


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


def _extract_hostname(host_header: str | None) -> str | None:
    if not host_header or not isinstance(host_header, str):
        return None
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in host_header):
        return None
    try:
        hostname = urlsplit("http://" + host_header).hostname
    except ValueError:
        return None
    return hostname or None


def _is_loopback_address(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    address = getattr(address, "ipv4_mapped", None) or address
    return bool(address.is_loopback)


def _is_local_host_header(host_header: str | None) -> bool:
    hostname = _extract_hostname(host_header)
    if not hostname:
        return False
    return hostname.lower() == "localhost" or local_or_lan_address(hostname)


def _is_loopback_host_header(host_header: str | None) -> bool:
    hostname = _extract_hostname(host_header)
    if not hostname:
        return False
    return hostname.lower() == "localhost" or _is_loopback_address(hostname)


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


def _json_http_error(
    exc_cls: type[web.HTTPClientError],
    message: str,
    *,
    headers: dict[str, str] | None = None,
) -> web.HTTPClientError:
    merged_headers = {"Cache-Control": "no-store"}
    if headers:
        merged_headers.update(headers)
    return exc_cls(
        text=json.dumps({"error": message}, ensure_ascii=False),
        content_type="application/json",
        headers=merged_headers,
    )


def _check_origin_header(
    request: web.BaseRequest,
    *,
    has_valid_token: bool,
    json_errors: bool = False,
) -> None:
    # Origin validation:
    # - Browser HTTP(S) origins must be same-origin unless a valid Bearer token is presented.
    # - Sandboxed browser "null" origin is rejected unless a valid Bearer token is presented.
    # - Non-browser UXP clients with no Origin or non-HTTP(S) scheme (e.g. uxp://) are allowed
    #   when peer/host/token checks pass.
    origin = request.headers.get("Origin")
    if origin is None:
        return
    origin_stripped = origin.strip()
    origin_lower = origin_stripped.lower()
    if origin_lower == "null":
        if not has_valid_token:
            if json_errors:
                raise _json_http_error(web.HTTPForbidden, "Null origin is forbidden")
            raise web.HTTPForbidden(text="不允许 null 来源访问 Henji Bridge")
    elif origin_lower.startswith(("http://", "https://")):
        if not has_valid_token and not _is_same_http_origin(origin_stripped, request):
            if json_errors:
                raise _json_http_error(web.HTTPForbidden, "Cross-origin access is forbidden")
            raise web.HTTPForbidden(text="不允许跨源访问 Henji Bridge")


def _check_payload_limits(
    request: web.BaseRequest,
    *,
    expect_json: bool = False,
    max_bytes: int | None = None,
) -> None:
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

    _check_origin_header(request, has_valid_token=has_valid_token, json_errors=False)
    _check_payload_limits(request, expect_json=expect_json, max_bytes=max_bytes)


def check_runtime_inspect_request(
    request: web.BaseRequest,
    *,
    expect_json: bool = False,
    max_bytes: int | None = None,
) -> None:
    """Enforce stricter loopback-only or Bearer-token auth for runtime path inspection."""
    configured_token = os.environ.get(TOKEN_ENV_VAR, "").strip()
    auth_present, provided_token = _extract_bearer_token(request.headers.get("Authorization"))
    has_valid_token = bool(
        configured_token
        and provided_token is not None
        and hmac.compare_digest(provided_token, configured_token)
    )

    # Browser CSRF defense: always block cross-site requests even with a valid Bearer token.
    sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise _json_http_error(web.HTTPForbidden, "Cross-site access is forbidden")

    host_header = getattr(request, "host", None)
    if _extract_hostname(host_header) is None:
        raise _json_http_error(web.HTTPForbidden, "Invalid Host header")

    _check_origin_header(request, has_valid_token=has_valid_token, json_errors=True)

    if not has_valid_token:
        # Reject explicitly invalid credentials when a token is configured.
        if configured_token and auth_present:
            raise _json_http_error(
                web.HTTPUnauthorized,
                RUNTIME_INSPECT_AUTH_ERROR,
                headers={"WWW-Authenticate": 'Bearer realm="henjicc-ps"'},
            )

        # Without a valid Bearer token, require BOTH strict loopback peer AND localhost/loopback Host.
        is_loopback_peer = _is_loopback_address(getattr(request, "remote", None))
        is_loopback_host = _is_loopback_host_header(host_header)
        if not (is_loopback_peer and is_loopback_host):
            if configured_token:
                raise _json_http_error(
                    web.HTTPUnauthorized,
                    RUNTIME_INSPECT_AUTH_ERROR,
                    headers={"WWW-Authenticate": 'Bearer realm="henjicc-ps"'},
                )
            raise _json_http_error(web.HTTPForbidden, RUNTIME_INSPECT_AUTH_ERROR)

    _check_payload_limits(request, expect_json=expect_json, max_bytes=max_bytes)
