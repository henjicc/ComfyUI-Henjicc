"""Comprehensive unit and HTTP route tests for ComfyUI-Henjicc ps_bridge."""

from __future__ import annotations

import hashlib
import importlib
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, UnidentifiedImageError

_PACKAGE_NAME = "henjicc_ps_bridge_test"
if _PACKAGE_NAME not in sys.modules:
    _pkg = ModuleType(_PACKAGE_NAME)
    _pkg.__path__ = [str(Path(__file__).parents[1])]
    sys.modules[_PACKAGE_NAME] = _pkg

protocol = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.protocol")
security = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.security")
blob_store_mod = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.blob_store")
workflow_store_mod = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.workflow_store")
preflight_mod = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.preflight")
routes_mod = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.routes")
runtime_inspect_mod = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.runtime_inspect")
svg_sanitize_mod = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.svg_sanitize")
telemetry_mod = importlib.import_module(_PACKAGE_NAME + ".ps_bridge.telemetry")
vram_budget_mod = importlib.import_module(_PACKAGE_NAME + ".image.vram_budget")


def _sample_workflow(
    workflow_id: str = "wf_edit_1",
    *,
    name: str = "Test Edit Workflow",
    revision: int = 1,
    updated_at: str = "2026-12-17T10:00:00Z",
    category: str = "edit",
) -> dict:
    return {
        "schemaVersion": protocol.PROTOCOL_VERSION,
        "id": workflow_id,
        "name": name,
        "revision": revision,
        "updatedAt": updated_at,
        "category": category,
        "bindingSource": "auto",
        "prompt": {
            "1": {"class_type": "LoadImage", "inputs": {"image": "input.png"}},
            "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}},
        },
        "uiWorkflow": {"nodes": []},
        "binding": {
            "inputs": {"image": {"nodeId": "1", "field": "image"}},
            "params": [
                {
                    "id": "steps",
                    "type": "slider",
                    "placement": "primary",
                    "label": "Steps",
                }
            ],
            "outputs": [
                {
                    "nodeId": "2",
                    "role": "edit_result",
                    "blendMode": "normal",
                    "postProcess": "auto",
                }
            ],
        },
        "requirements": {
            "nodeClasses": ["LoadImage", "SaveImage"],
            "modelRefs": [],
        },
    }


def _png_bytes(width: int, height: int, color=(10, 20, 30, 255), mode: str = "RGBA") -> bytes:
    buf = BytesIO()
    Image.new(mode, (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


class TestSharedBridgeContract(unittest.TestCase):
    """The same fixture is tested in henji-ai-ps against its own client."""

    contract = json.loads(
        (Path(__file__).parent / "fixtures" / "bridge-contract-v1.json").read_text(encoding="utf-8")
    )

    def test_protocol_constants(self):
        contract = self.contract
        self.assertEqual(protocol.PROTOCOL_VERSION, contract["protocolVersion"])
        self.assertEqual(protocol.PREFIX, contract["routePrefix"])
        self.assertEqual(
            [
                protocol.HEADER_FORMAT,
                protocol.HEADER_WIDTH,
                protocol.HEADER_HEIGHT,
                protocol.HEADER_SHA256,
                protocol.HEADER_INPUT_PATH,
            ],
            contract["headers"],
        )
        self.assertEqual(protocol.WORKFLOW_CATEGORIES, set(contract["workflowCategories"]))
        self.assertEqual(protocol.OUTPUT_ROLE_SET, set(contract["outputRoles"]))
        self.assertEqual(protocol.BLEND_MODE_SET, set(contract["blendModes"]))
        self.assertEqual(protocol.POST_PROCESS_SET, set(contract["postProcessModes"]))

    def test_content_hashes(self):
        for case in self.contract["cases"]:
            if case["expected"] is None:
                continue
            with self.subTest(case["name"]):
                self.assertEqual(
                    protocol.canonical_content_hash(case["prompt"], case["expected"]["binding"]),
                    case["expected"]["contentHash"],
                )
                pkg = {
                    "schemaVersion": protocol.PROTOCOL_VERSION,
                    "id": "wf_contract_check",
                    "name": case["name"],
                    "revision": 1,
                    "updatedAt": "2026-12-23T00:00:00Z",
                    "category": case["expected"]["category"],
                    "bindingSource": case["expected"]["bindingSource"],
                    "prompt": case["prompt"],
                    "binding": case["expected"]["binding"],
                    "requirements": case["expected"]["requirements"],
                }
                validated = protocol.validate_workflow_package(pkg)
                self.assertEqual(validated["contentHash"], case["expected"]["contentHash"])

    def test_protocol_validates_lora_stack_and_numeric_bounds(self):
        valid_wf = _sample_workflow("wf_lora_stack")
        valid_wf["binding"]["params"] = [
            {
                "id": "node_5_loras",
                "nodeId": "5",
                "field": "loras",
                "label": "LoRA",
                "placement": "primary",
                "type": "lora_stack",
                "format": "comfy_group",
                "defaultValue": json.dumps([{"name": r"styles\a.safetensors", "strength": 0.8, "enabled": True}]),
                "min": -2,
                "max": 2,
                "step": 0.05,
                "maxItems": 20,
            }
        ]
        validated = protocol.validate_workflow_package(valid_wf)
        self.assertEqual(validated["binding"]["params"][0]["type"], "lora_stack")

        for bad_param in (
            {"id": "p", "type": "lora_stack", "placement": "primary", "format": "unknown"},
            {"id": "p", "type": "lora_stack", "placement": "primary", "format": "rgthree", "defaultValue": "not-json"},
            {"id": "p", "type": "lora_stack", "placement": "primary", "format": "rgthree", "defaultValue": json.dumps([{"name": "a", "strength": "bad", "enabled": True}])},
            {"id": "p", "type": "lora_stack", "placement": "primary", "format": "comfy_group", "maxItems": 0},
            {"id": "p", "type": "slider", "placement": "primary", "min": 5, "max": 2},
            {"id": "p", "type": "slider", "placement": "primary", "min": 0, "max": 1, "step": 0},
        ):
            bad_wf = _sample_workflow("wf_bad_param")
            bad_wf["binding"]["params"] = [bad_param]
            with self.subTest(bad_param=bad_param), self.assertRaises(ValueError):
                protocol.validate_workflow_package(bad_wf)


class TestPsBridgeSecurity(unittest.TestCase):
    def _req(self, **overrides):
        defaults = dict(
            remote="127.0.0.1",
            host="127.0.0.1:8188",
            scheme="http",
            headers={},
            method="GET",
            content_type="application/json",
            content_length=None,
        )
        defaults.update(overrides)
        return SimpleNamespace(**defaults)

    def test_localhost_uxp_without_origin_and_with_uxp_origin(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HENJICC_PS_TOKEN", None)
            security.check_ps_request(self._req())
            security.check_ps_request(self._req(headers={"Origin": "uxp://photoshop.henjicc"}))
            security.check_ps_request(self._req(remote="::1", host="localhost:8188"))

    def test_localhost_browser_same_origin_allowed_even_when_token_configured(self):
        with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "topsecret"}):
            security.check_ps_request(
                self._req(
                    method="POST",
                    headers={
                        "Origin": "http://127.0.0.1:8188",
                        "Sec-Fetch-Site": "same-origin",
                    },
                ),
                expect_json=True,
            )

    def test_localhost_browser_cross_site_csrf_always_blocked(self):
        with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "topsecret"}):
            with self.assertRaises(web.HTTPForbidden):
                security.check_ps_request(
                    self._req(
                        headers={
                            "Origin": "https://evil.example",
                            "Sec-Fetch-Site": "cross-site",
                        }
                    )
                )
            # Even with valid Bearer token, Sec-Fetch-Site: cross-site must be blocked.
            with self.assertRaises(web.HTTPForbidden):
                security.check_ps_request(
                    self._req(
                        headers={
                            "Authorization": "Bearer topsecret",
                            "Origin": "https://evil.example",
                            "Sec-Fetch-Site": "cross-site",
                        }
                    )
                )

    def test_localhost_cross_origin_http_requires_valid_token(self):
        with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "topsecret"}):
            for origin in ("http://127.0.0.1:3000", "https://127.0.0.1:8188", "http://evil.example", "null"):
                with self.subTest(origin=origin), self.assertRaises(web.HTTPForbidden):
                    security.check_ps_request(self._req(headers={"Origin": origin}))
            # Non-cross-site request with valid Bearer token is allowed across ports.
            security.check_ps_request(
                self._req(
                    headers={
                        "Origin": "http://127.0.0.1:3000",
                        "Sec-Fetch-Site": "same-site",
                        "Authorization": "Bearer topsecret",
                    }
                )
            )

    def test_localhost_wrong_token_rejected_with_401(self):
        with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "topsecret"}):
            with self.assertRaises(web.HTTPUnauthorized):
                security.check_ps_request(self._req(headers={"Authorization": "Bearer wrong"}))
            with self.assertRaises(web.HTTPUnauthorized):
                security.check_ps_request(self._req(headers={"Authorization": "Basic abc123"}))

    def test_lan_clients_allowed(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HENJICC_PS_TOKEN", None)
            for remote, host in [
                ("192.168.1.10", "192.168.1.20:8188"),
                ("10.1.2.3", "10.1.2.4:8188"),
                ("172.16.2.3", "172.16.2.4:8188"),
                ("::ffff:192.168.1.10", "192.168.1.20:8188"),
                ("fd00::2", "[fd00::1]:8188"),
                ("fe80::2", "[fe80::1]:8188"),
            ]:
                with self.subTest(remote=remote):
                    security.check_ps_request(self._req(remote=remote, host=host))
                    security.check_ps_request(
                        self._req(
                            remote=remote,
                            host=host,
                            headers={"Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin"},
                        )
                    )

    def test_dns_rebinding_and_local_proxy_host_rejected_without_token(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HENJICC_PS_TOKEN", None)
            for host in ("evil.example:8188", "8.8.8.8:8188", "[invalid:8188"):
                with self.subTest(host=host), self.assertRaises(web.HTTPForbidden):
                    security.check_ps_request(self._req(host=host))
        with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "topsecret"}):
            with self.assertRaises(web.HTTPUnauthorized):
                security.check_ps_request(self._req(host="comfy.mydomain.example"))
            security.check_ps_request(
                self._req(
                    host="comfy.mydomain.example",
                    headers={"Authorization": "Bearer topsecret"},
                )
            )

    def test_remote_without_env_token_is_forbidden_403_ignoring_xff(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HENJICC_PS_TOKEN", None)
            for remote in ("8.8.8.8", "2001:4860:4860::8888", "100.64.0.2", None):
                with self.subTest(remote=remote), self.assertRaises(web.HTTPForbidden):
                    security.check_ps_request(
                        self._req(
                            remote=remote,
                            host="comfy.example.com",
                            headers={"X-Forwarded-For": "127.0.0.1"},
                        )
                    )

    def test_remote_with_token_requires_exact_bearer_match(self):
        with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "s3cr3t-token"}):
            with self.assertRaises(web.HTTPUnauthorized):
                security.check_ps_request(self._req(remote="8.8.8.8", host="comfy.example.com"))
            with self.assertRaises(web.HTTPUnauthorized):
                security.check_ps_request(
                    self._req(
                        remote="8.8.8.8",
                        host="comfy.example.com",
                        headers={"Authorization": "Bearer wrong-token"},
                    )
                )
            # Valid token succeeds.
            security.check_ps_request(
                self._req(
                    remote="8.8.8.8",
                    host="comfy.example.com",
                    headers={"Authorization": "Bearer s3cr3t-token"},
                )
            )
            # Cross-site CSRF still blocked even with valid remote token.
            with self.assertRaises(web.HTTPForbidden):
                security.check_ps_request(
                    self._req(
                        remote="8.8.8.8",
                        host="comfy.example.com",
                        headers={
                            "Authorization": "Bearer s3cr3t-token",
                            "Sec-Fetch-Site": "cross-site",
                        },
                    )
                )

    def test_size_and_content_type_checks(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HENJICC_PS_TOKEN", None)
            security.check_ps_request(self._req(content_length=100), max_bytes=100)
            with self.assertRaises(web.HTTPRequestEntityTooLarge):
                security.check_ps_request(self._req(content_length=101), max_bytes=100)
            with self.assertRaises(web.HTTPUnsupportedMediaType):
                security.check_ps_request(
                    self._req(method="POST", content_type="text/plain"),
                    expect_json=True,
                )
            security.check_ps_request(
                self._req(method="POST", content_type="application/json"),
                expect_json=True,
            )

    def test_runtime_inspect_security_strict_loopback_and_bearer(self):
        import json

        # 1. Loopback peer + loopback/localhost Host allowed without token.
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HENJICC_PS_TOKEN", None)
            security.check_runtime_inspect_request(self._req(remote="127.0.0.1", host="127.0.0.1:8188"))
            security.check_runtime_inspect_request(self._req(remote="::1", host="localhost:8188"))
            security.check_runtime_inspect_request(self._req(remote="::1", host="[::1]:8188"))
            security.check_runtime_inspect_request(self._req(remote="::ffff:127.0.0.1", host="127.0.0.1:8188"))
            security.check_runtime_inspect_request(
                self._req(
                    remote="127.0.0.1",
                    host="127.0.0.1:8188",
                    headers={"Origin": "http://127.0.0.1:8188", "Sec-Fetch-Site": "same-origin"},
                )
            )

            # 2. Unauthenticated LAN and remote callers MUST be rejected with 403 JSON error.
            for remote, host in [
                ("192.168.1.50", "192.168.1.20:8188"),
                ("192.168.1.50", "127.0.0.1:8188"),
                ("10.0.0.5", "10.0.0.2:8188"),
                ("172.16.2.3", "172.16.2.4:8188"),
                ("::ffff:192.168.1.50", "192.168.1.20:8188"),
                ("fd00::2", "[fd00::1]:8188"),
                ("fe80::2", "[fe80::1]:8188"),
                ("8.8.8.8", "comfy.example.com"),
                (None, "127.0.0.1:8188"),
            ]:
                with self.subTest(remote=remote, host=host):
                    with self.assertRaises(web.HTTPForbidden) as ctx:
                        security.check_runtime_inspect_request(
                            self._req(
                                remote=remote,
                                host=host,
                                headers={"X-Forwarded-For": "127.0.0.1"},
                            )
                        )
                    self.assertEqual(ctx.exception.content_type, "application/json")
                    self.assertEqual(
                        json.loads(ctx.exception.text),
                        {"error": security.RUNTIME_INSPECT_AUTH_ERROR},
                    )

            # 3. DNS rebinding / non-loopback Host from loopback peer rejected without token.
            for bad_host in ("evil.example:8188", "192.168.1.20:8188", "8.8.8.8:8188", "[invalid:8188", ""):
                with self.subTest(bad_host=bad_host), self.assertRaises(web.HTTPForbidden) as ctx:
                    security.check_runtime_inspect_request(self._req(remote="127.0.0.1", host=bad_host))
                self.assertEqual(ctx.exception.content_type, "application/json")

            # 4. Cross-site / cross-origin / null origin rejected with 403 JSON.
            for bad_headers in [
                {"Sec-Fetch-Site": "cross-site"},
                {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
                {"Origin": "https://evil.example"},
                {"Origin": "http://127.0.0.1:3000"},
                {"Origin": "null"},
            ]:
                with self.subTest(bad_headers=bad_headers), self.assertRaises(web.HTTPForbidden) as ctx:
                    security.check_runtime_inspect_request(self._req(headers=bad_headers))
                self.assertEqual(ctx.exception.content_type, "application/json")

        # 5. With HENJICC_PS_TOKEN configured: LAN/remote without token -> 401 JSON; valid Bearer -> allowed.
        with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "runtime-secret"}):
            for remote, host in [
                ("192.168.1.50", "192.168.1.20:8188"),
                ("8.8.8.8", "comfy.example.com"),
                ("127.0.0.1", "comfy.example.com"),
            ]:
                with self.subTest(unauth_remote=remote, unauth_host=host):
                    with self.assertRaises(web.HTTPUnauthorized) as ctx:
                        security.check_runtime_inspect_request(self._req(remote=remote, host=host))
                    self.assertEqual(ctx.exception.content_type, "application/json")
                    self.assertEqual(
                        json.loads(ctx.exception.text),
                        {"error": security.RUNTIME_INSPECT_AUTH_ERROR},
                    )
                    self.assertIn("Bearer", ctx.exception.headers.get("WWW-Authenticate", ""))

                    # Valid Bearer token succeeds from LAN or remote.
                    security.check_runtime_inspect_request(
                        self._req(
                            remote=remote,
                            host=host,
                            headers={"Authorization": "Bearer runtime-secret"},
                        )
                    )

            # Wrong Bearer token rejected with 401 even on loopback.
            with self.assertRaises(web.HTTPUnauthorized):
                security.check_runtime_inspect_request(
                    self._req(remote="127.0.0.1", headers={"Authorization": "Bearer wrong"})
                )

            # Cross-site CSRF still blocked even with valid Bearer token.
            with self.assertRaises(web.HTTPForbidden):
                security.check_runtime_inspect_request(
                    self._req(
                        remote="192.168.1.50",
                        host="192.168.1.20:8188",
                        headers={
                            "Authorization": "Bearer runtime-secret",
                            "Sec-Fetch-Site": "cross-site",
                        },
                    )
                )


class TestPsBlobStore(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.input_root = Path(self.temp.name) / "input"
        self.input_root.mkdir()
        self.store = blob_store_mod.PsBlobStore(self.input_root)

    def test_put_raw_rgba8_rgb8_gray8_and_dedup(self):
        # 2x2 RGBA
        rgba = bytes([
            255, 0, 0, 255, 0, 255, 0, 128,
            0, 0, 255, 64, 255, 255, 255, 0,
        ])
        expected_sha = hashlib.sha256(rgba).hexdigest()
        self.assertFalse(self.store.has_blob(expected_sha))

        sha, rel = self.store.put_raw_blob(rgba, "raw-rgba8", 2, 2, expected_sha256=expected_sha)
        self.assertEqual(sha, expected_sha)
        self.assertEqual(rel, f"henjicc/ps_cache/{expected_sha}.png")
        self.assertTrue(self.store.has_blob(sha))

        saved_path = self.input_root / rel
        with Image.open(saved_path) as img:
            self.assertEqual(img.mode, "RGBA")
            self.assertEqual(img.size, (2, 2))
            self.assertEqual(img.tobytes(), rgba)

        # Dedup hit preserves file without error.
        sha2, rel2 = self.store.put_raw_blob(rgba, "raw-rgba8", 2, 2)
        self.assertEqual((sha2, rel2), (sha, rel))

        # 2x2 RGB
        rgb = bytes([10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120])
        sha_rgb, rel_rgb = self.store.put_raw_blob(rgb, "raw-rgb8", 2, 2)
        with Image.open(self.input_root / rel_rgb) as img:
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.tobytes(), rgb)

        # 3x2 Gray8
        gray = bytes([0, 50, 100, 150, 200, 255])
        sha_g, rel_g = self.store.put_raw_blob(gray, "raw-gray8", 3, 2)
        with Image.open(self.input_root / rel_g) as img:
            self.assertEqual(img.mode, "L")
            self.assertEqual(img.size, (3, 2))
            self.assertEqual(img.tobytes(), gray)

    def test_put_encoded_blob_and_rejections(self):
        buf = BytesIO()
        Image.new("RGB", (8, 6), (12, 34, 56)).save(buf, format="JPEG", quality=95)
        jpg_bytes = buf.getvalue()
        sha, rel = self.store.put_encoded_blob(jpg_bytes)
        self.assertEqual(sha, hashlib.sha256(jpg_bytes).hexdigest())
        with Image.open(self.input_root / rel) as img:
            self.assertEqual(img.format, "PNG")
            self.assertEqual(img.size, (8, 6))

        # Corrupt bytes rejected
        with self.assertRaises(UnidentifiedImageError):
            self.store.put_encoded_blob(b"not a valid image")

        # SHA mismatch rejected
        with self.assertRaises(ValueError):
            self.store.put_encoded_blob(jpg_bytes, expected_sha256="0" * 64)

        # Raw size mismatch / bad format / bad dimensions rejected
        with self.assertRaises(ValueError):
            self.store.put_raw_blob(b"\x00" * 15, "raw-rgba8", 2, 2)
        with self.assertRaises(ValueError):
            self.store.put_raw_blob(b"\x00" * 16, "raw-cmyk", 2, 2)
        with self.assertRaises(ValueError):
            self.store.put_raw_blob(b"", "raw-gray8", 0, 1)
        with self.assertRaises(ValueError):
            self.store.put_raw_blob(b"\x00", "raw-gray8", True, 1)
        with self.assertRaises(ValueError):
            self.store.has_blob("../escape")

        # Decompression bomb / pixel limit enforcement
        with mock.patch.object(blob_store_mod, "MAX_IMAGE_PIXELS", 16):
            with self.assertRaises((ValueError, Image.DecompressionBombError)):
                self.store.put_encoded_blob(_png_bytes(8, 8))

        # No stray .tmp files left in cache_dir
        self.assertEqual(list(self.store.cache_dir.glob("*.tmp")), [])

    def test_lru_eviction_by_count_and_bytes(self):
        small_store = blob_store_mod.PsBlobStore(self.input_root, max_files=2)
        sha1, _ = small_store.put_raw_blob(bytes([1, 2, 3, 4]), "raw-rgba8", 1, 1)
        sha2, _ = small_store.put_raw_blob(bytes([5, 6, 7, 8]), "raw-rgba8", 1, 1)
        # Touch sha1 so sha2 becomes the LRU victim.
        self.assertTrue(small_store.has_blob(sha1))
        sha3, _ = small_store.put_raw_blob(bytes([9, 10, 11, 12]), "raw-rgba8", 1, 1)

        self.assertTrue(small_store.peek_blob(sha1))
        self.assertFalse(small_store.peek_blob(sha2))
        self.assertTrue(small_store.peek_blob(sha3))

        # Byte-budget eviction
        byte_root = Path(self.temp.name) / "input_bytes"
        byte_root.mkdir()
        first_store = blob_store_mod.PsBlobStore(byte_root, max_bytes=1024 * 1024, max_files=10)
        b1 = bytes(range(256)) * 4  # 16x16 RGBA
        b2 = bytes(reversed(range(256))) * 4
        s1, r1 = first_store.put_raw_blob(b1, "raw-rgba8", 16, 16)
        size_of_one = (byte_root / r1).stat().st_size
        tight_store = blob_store_mod.PsBlobStore(byte_root, max_bytes=size_of_one + 10, max_files=10)
        s2, _ = tight_store.put_raw_blob(b2, "raw-rgba8", 16, 16)
        self.assertFalse(tight_store.peek_blob(s1))
        self.assertTrue(tight_store.peek_blob(s2))

    def test_read_output_image_formats_and_path_safety(self):
        out_root = Path(self.temp.name) / "output"
        (out_root / "sub").mkdir(parents=True)
        rgba_img = Image.new("RGBA", (4, 3), (200, 100, 50, 180))
        png_path = out_root / "sub" / "render.png"
        rgba_img.save(png_path, format="PNG")
        original_png_bytes = png_path.read_bytes()

        # PNG passthrough
        data, ct, w, h = blob_store_mod.PsBlobStore.read_output_image(out_root, "sub", "render.png", "png")
        self.assertEqual((ct, w, h), ("image/png", 4, 3))
        self.assertEqual(data, original_png_bytes)

        # Raw conversions
        raw_rgba, ct, w, h = blob_store_mod.PsBlobStore.read_output_image(out_root, "sub", "render.png", "raw-rgba8")
        self.assertEqual((ct, w, h), ("application/octet-stream", 4, 3))
        self.assertEqual(len(raw_rgba), 4 * 3 * 4)
        self.assertEqual(raw_rgba[:4], bytes([200, 100, 50, 180]))

        raw_rgb, ct, w, h = blob_store_mod.PsBlobStore.read_output_image(out_root, "sub", "render.png", "raw-rgb8")
        self.assertEqual((ct, w, h), ("application/octet-stream", 4, 3))
        self.assertEqual(raw_rgb[:3], bytes([200, 100, 50]))

        raw_gray, ct, w, h = blob_store_mod.PsBlobStore.read_output_image(out_root, "sub", "render.png", "raw-gray8")
        self.assertEqual((ct, w, h), ("application/octet-stream", 4, 3))
        self.assertEqual(len(raw_gray), 4 * 3)

        # JPEG -> PNG conversion
        jpg_path = out_root / "photo.jpg"
        Image.new("RGB", (5, 4), (10, 20, 30)).save(jpg_path, format="JPEG")
        converted_png, ct, w, h = blob_store_mod.PsBlobStore.read_output_image(out_root, "", "photo.jpg", "png")
        self.assertEqual((ct, w, h), ("image/png", 5, 4))
        with Image.open(BytesIO(converted_png)) as decoded:
            self.assertEqual(decoded.format, "PNG")
            self.assertEqual(decoded.size, (5, 4))

        # Traversal & invalid paths
        for sub, fname in [
            ("..", "render.png"),
            ("sub\\nested", "render.png"),
            ("C:/temp", "render.png"),
            (".hidden", "render.png"),
            ("", "../render.png"),
            ("", "sub/render.png"),
            ("", ".secret.png"),
            ("", "a\x00.png"),
        ]:
            with self.subTest(sub=sub, fname=fname), self.assertRaises(ValueError):
                blob_store_mod.PsBlobStore.read_output_image(out_root, sub, fname, "png")

        with self.assertRaises(FileNotFoundError):
            blob_store_mod.PsBlobStore.read_output_image(out_root, "", "missing.png", "png")

        # Symlink escaping output root must be blocked
        outside = Path(self.temp.name) / "outside.png"
        Image.new("RGB", (4, 4), (1, 2, 3)).save(outside, format="PNG")
        escape_link = out_root / "escape.png"
        try:
            escape_link.symlink_to(outside)
        except OSError:
            pass
        else:
            with self.assertRaises(ValueError):
                blob_store_mod.PsBlobStore.read_output_image(out_root, "", "escape.png", "png")


class TestPsWorkflowStore(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = workflow_store_mod.PsWorkflowStore(Path(self.temp.name) / "ps_workflows")

    def test_crud_sorting_and_revision_auto_increment(self):
        self.assertEqual(self.store.list_summaries(), [])

        wf1 = _sample_workflow("wf_alpha", name="Alpha", revision=1, updated_at="2026-12-17T09:00:00Z")
        wf2 = _sample_workflow("wf_beta", name="Beta", revision=1, updated_at="2026-12-17T11:00:00Z")
        saved1 = self.store.save(wf1)
        saved2 = self.store.save(wf2)
        self.assertEqual(saved1["revision"], 1)
        self.assertEqual(saved2["revision"], 1)

        summaries = self.store.list_summaries()
        self.assertEqual([s["id"] for s in summaries], ["wf_beta", "wf_alpha"])

        loaded = self.store.get("wf_alpha")
        self.assertEqual(loaded["name"], "Alpha")

        # Overwrite with incoming revision <= existing auto-increments revision.
        wf1_update = _sample_workflow("wf_alpha", name="Alpha v2", revision=1, updated_at="2026-12-17T12:00:00Z")
        saved1_v2 = self.store.save(wf1_update)
        self.assertEqual(saved1_v2["revision"], 2)
        self.assertEqual(self.store.get("wf_alpha")["revision"], 2)

        # Overwrite with higher revision keeps incoming revision.
        wf1_v5 = _sample_workflow("wf_alpha", name="Alpha v5", revision=5, updated_at="2026-12-17T13:00:00Z")
        self.assertEqual(self.store.save(wf1_v5)["revision"], 5)

        self.store.delete("wf_alpha")
        with self.assertRaises(FileNotFoundError):
            self.store.get("wf_alpha")
        with self.assertRaises(FileNotFoundError):
            self.store.delete("wf_alpha")

    def test_rejects_invalid_schema_path_traversal_and_max_count(self):
        bad = _sample_workflow("wf_bad")
        bad["schemaVersion"] = 999
        with self.assertRaises(ValueError):
            self.store.save(bad)

        for bad_id in ("../escape", "a/b", "a\\b", ".hidden", ""):
            with self.subTest(bad_id=bad_id):
                with self.assertRaises(ValueError):
                    self.store.get(bad_id)
                with self.assertRaises(ValueError):
                    self.store.delete(bad_id)

        with mock.patch.object(workflow_store_mod, "MAX_WORKFLOW_COUNT", 2):
            self.store.save(_sample_workflow("wf_1"))
            self.store.save(_sample_workflow("wf_2"))
            # Updating existing still allowed at cap.
            updated = self.store.save(_sample_workflow("wf_2", name="Updated"))
            self.assertEqual(updated["revision"], 2)
            # Creating a 3rd distinct ID rejected.
            with self.assertRaises(ValueError):
                self.store.save(_sample_workflow("wf_3"))


class TestPreflight(unittest.TestCase):
    def test_v1_and_v3_nodes_remaps_and_missing(self):
        from comfy_api.latest import io

        class LegacyCheckpointLoader:
            @classmethod
            def INPUT_TYPES(cls):
                return {
                    "required": {
                        "ckpt_name": ([r"SDXL\base_v1.safetensors", "flux/dev.safetensors", "dup/shared.safetensors", "other/shared.safetensors"],),
                        "note": ("STRING", {"default": ""}),
                    },
                    "optional": {
                        "empty_combo": ([],),
                    },
                }

        class V3LoraLoader(io.ComfyNode):
            @classmethod
            def define_schema(cls):
                return io.Schema(
                    node_id="V3LoraLoader",
                    inputs=[
                        io.Combo.Input("lora_name", options=["styles/anime.safetensors", "detail/sharp_v2.safetensors"]),
                        io.String.Input("trigger", default=""),
                    ],
                    outputs=[],
                )

        node_mappings = {
            "LegacyCheckpointLoader": LegacyCheckpointLoader,
            "V3LoraLoader": V3LoraLoader,
        }

        # Exact match + slash remap + unique basename remap -> ok=True
        res_ok = preflight_mod.run_preflight(
            {
                "nodeClasses": ["LegacyCheckpointLoader", "V3LoraLoader"],
                "modelRefs": [
                    {"classType": "LegacyCheckpointLoader", "field": "ckpt_name", "value": "flux/dev.safetensors"},
                    {"classType": "LegacyCheckpointLoader", "field": "ckpt_name", "value": "SDXL/base_v1.safetensors"},
                    {"classType": "V3LoraLoader", "field": "lora_name", "value": "legacy_folder/sharp_v2.safetensors"},
                    {"classType": "V3LoraLoader", "field": "trigger", "value": "anything"},
                ],
            },
            node_mappings=node_mappings,
        )
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["missingNodes"], [])
        self.assertEqual(res_ok["missingModels"], [])
        self.assertEqual(
            res_ok["pathRemaps"],
            {
                "SDXL/base_v1.safetensors": r"SDXL\base_v1.safetensors",
                "legacy_folder/sharp_v2.safetensors": "detail/sharp_v2.safetensors",
            },
        )

        # Missing node + missing model + ambiguous basename + empty combo -> ok=False
        res_fail = preflight_mod.run_preflight(
            {
                "nodeClasses": ["LegacyCheckpointLoader", "UnknownCustomNode"],
                "modelRefs": [
                    {"classType": "LegacyCheckpointLoader", "field": "ckpt_name", "value": "nonexistent.safetensors"},
                    {"classType": "LegacyCheckpointLoader", "field": "ckpt_name", "value": "elsewhere/shared.safetensors"},
                    {"classType": "LegacyCheckpointLoader", "field": "empty_combo", "value": "any.safetensors"},
                ],
            },
            node_mappings=node_mappings,
        )
        self.assertFalse(res_fail["ok"])
        self.assertEqual(res_fail["missingNodes"], ["UnknownCustomNode"])
        self.assertEqual(len(res_fail["missingModels"]), 3)
        self.assertEqual(
            [m["requested"] for m in res_fail["missingModels"]],
            ["nonexistent.safetensors", "elsewhere/shared.safetensors", "any.safetensors"],
        )
        self.assertTrue(all(m["normalizedMatch"] is None for m in res_fail["missingModels"]))

    def test_object_info_provider_supported(self):
        info_map = {
            "VAELoader": {
                "input": {
                    "required": {
                        "vae_name": ("COMBO", {"options": ["ae.safetensors"]}),
                    }
                }
            }
        }
        res = preflight_mod.run_preflight(
            {
                "nodeClasses": ["VAELoader"],
                "modelRefs": [{"classType": "VAELoader", "field": "vae_name", "value": "ae.safetensors"}],
            },
            object_info_provider=info_map,
        )
        self.assertTrue(res["ok"])

        # Callable object_info_provider also works
        res_fn = preflight_mod.run_preflight(
            {
                "nodeClasses": ["VAELoader"],
                "modelRefs": [{"classType": "VAELoader", "field": "vae_name", "value": "missing.safetensors"}],
            },
            object_info_provider=lambda cls_name: info_map.get(cls_name),
            node_mappings={"VAELoader": object},
        )
        self.assertFalse(res_fn["ok"])
        self.assertEqual(len(res_fn["missingModels"]), 1)

    def test_lora_stack_and_rgthree_preflight_options_and_disabled_skip(self):
        from comfy_api.latest import io
        from comfy_api.latest._io import _DynamicGroup

        available_loras = [r"styles\film.safetensors", "char/hero.safetensors", "detail/sharp.safetensors"]

        class MockLoadLoraModel(io.ComfyNode):
            @classmethod
            def define_schema(cls):
                return io.Schema(
                    node_id="LoadLoraModel",
                    inputs=[
                        _DynamicGroup.Input(
                            "loras",
                            template=[
                                io.Combo.Input("lora_name", options=available_loras),
                                io.Float.Input("strength", default=1.0),
                                io.Boolean.Input("enabled", default=True),
                            ],
                            min=1,
                            max=20,
                        )
                    ],
                    outputs=[],
                )

        class MockLoraLoaderModelOnly:
            @classmethod
            def INPUT_TYPES(cls):
                return {"required": {"lora_name": (available_loras,)}}

        class MockRgthreePowerLoraLoader:
            @classmethod
            def INPUT_TYPES(cls):
                return {"required": {}, "optional": {"model": ("MODEL",)}}

        node_mappings = {
            "LoadLoraModel": MockLoadLoraModel,
            "LoraLoaderModelOnly": MockLoraLoaderModelOnly,
            "Power Lora Loader (rgthree)": MockRgthreePowerLoraLoader,
        }

        # Enabled missing LoRA in both LoadLoraModel & rgthree returns ranked availableOptions;
        # disabled rows in prompt are skipped and do NOT block preflight.
        prompt = {
            "1": {
                "class_type": "LoadLoraModel",
                "inputs": {
                    "loras.0.lora_name": "styles/film.safetensors",
                    "loras.0.strength": 0.8,
                    "loras.0.enabled": True,
                    "loras.1.lora_name": "missing_disabled.safetensors",
                    "loras.1.strength": 0.5,
                    "loras.1.enabled": False,
                },
            },
            "2": {
                "class_type": "Power Lora Loader (rgthree)",
                "inputs": {
                    "lora_1": {"on": True, "lora": "char\\hero.safetensors", "strength": 0.9},
                    "lora_2": {"on": False, "lora": "missing_rg_off.safetensors", "strength": 0.7},
                },
            },
        }
        res_ok = preflight_mod.run_preflight(
            {
                "nodeClasses": ["LoadLoraModel", "Power Lora Loader (rgthree)"],
                "modelRefs": [
                    {"classType": "LoadLoraModel", "field": "loras.0.lora_name", "value": "styles/film.safetensors"},
                    {"classType": "LoadLoraModel", "field": "loras.1.lora_name", "value": "missing_disabled.safetensors"},
                    {"classType": "Power Lora Loader (rgthree)", "field": "lora_1.lora", "value": r"char\hero.safetensors"},
                    {"classType": "Power Lora Loader (rgthree)", "field": "lora_2.lora", "value": "missing_rg_off.safetensors"},
                ],
            },
            prompt=prompt,
            node_mappings=node_mappings,
        )
        self.assertTrue(res_ok["ok"], f"Disabled LoRAs should not fail preflight: {res_ok}")
        self.assertEqual(
            res_ok["pathRemaps"],
            {
                "styles/film.safetensors": r"styles\film.safetensors",
                r"char\hero.safetensors": "char/hero.safetensors",
            },
        )

        # Enabled missing LoRAs report missingModels with availableOptions populated
        res_missing = preflight_mod.run_preflight(
            {
                "nodeClasses": ["LoadLoraModel", "Power Lora Loader (rgthree)"],
                "modelRefs": [
                    {"classType": "LoadLoraModel", "field": "loras.0.lora_name", "value": "missing_film.safetensors"},
                    {"classType": "Power Lora Loader (rgthree)", "field": "lora_1.lora", "value": "missing_hero.safetensors"},
                ],
            },
            node_mappings=node_mappings,
        )
        self.assertFalse(res_missing["ok"])
        self.assertEqual(len(res_missing["missingModels"]), 2)
        self.assertIn(r"styles\film.safetensors", res_missing["missingModels"][0]["availableOptions"])
        self.assertIn("char/hero.safetensors", res_missing["missingModels"][1]["availableOptions"])


class TestPsBridgeRoutes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.input_dir = base / "input"
        self.output_dir = base / "output"
        self.temp_dir = base / "temp"
        self.user_dir = base / "user" / "default"
        for d in (self.input_dir, self.output_dir, self.temp_dir, self.user_dir):
            d.mkdir(parents=True, exist_ok=True)

        class FakeUserManager:
            def __init__(self, root: Path):
                self._root = root

            def get_request_user_filepath(self, request, rel_path: str):
                target = (self._root / rel_path).resolve()
                if not target.is_relative_to(self._root.resolve()):
                    return None
                target.parent.mkdir(parents=True, exist_ok=True)
                return str(target)

        class MockLoader:
            @classmethod
            def INPUT_TYPES(cls):
                return {"required": {"ckpt_name": ([r"SDXL\model.safetensors"],)}}

        self.fake_server = SimpleNamespace(
            routes=web.RouteTableDef(),
            user_manager=FakeUserManager(self.user_dir),
        )
        dir_map = {
            "input": str(self.input_dir),
            "output": str(self.output_dir),
            "temp": str(self.temp_dir),
        }
        routes_mod.register_ps_bridge_routes(
            self.fake_server,
            input_dir_provider=lambda: str(self.input_dir),
            dir_by_type_provider=lambda t: dir_map.get(t),
            node_mappings_provider=lambda: {"MockLoader": MockLoader},
        )
        self.app = web.Application()
        self.app.add_routes(self.fake_server.routes)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_capabilities_endpoint(self):
        resp = await self.client.get("/henjicc/ps/capabilities")
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertTrue(data["bridgeAvailable"])
        self.assertEqual(data["protocolVersion"], protocol.PROTOCOL_VERSION)
        self.assertTrue(data["rawBlobTransfer"])
        self.assertTrue(data["workflowSync"])
        self.assertTrue(data["preflight"])
        self.assertTrue(data["rawOutputTransfer"])
        self.assertTrue(data["svgOutput"])
        self.assertFalse(data["jobsApi"])
        self.assertTrue(data["jobCancel"])
        self.assertTrue(data["runtimeInspect"])
        self.assertIsInstance(data["comfyuiVersion"], str)
        self.assertTrue(len(data["comfyuiVersion"]) > 0)

        # Host with GET /api/jobs only (no cancel route) must still report jobsApi=False.
        get_only_server = SimpleNamespace(
            routes=web.RouteTableDef(),
            user_manager=self.fake_server.user_manager,
        )

        @get_only_server.routes.get("/api/jobs")
        async def _get_jobs(_request):
            return web.json_response({"jobs": []})

        routes_mod.register_ps_bridge_routes(
            get_only_server,
            input_dir_provider=lambda: str(self.input_dir),
            dir_by_type_provider=lambda _t: str(self.temp_dir),
        )
        get_only_app = web.Application()
        get_only_app.add_routes(get_only_server.routes)
        async with TestClient(TestServer(get_only_app)) as get_only_client:
            cap_get_only = await (await get_only_client.get("/henjicc/ps/capabilities")).json()
            self.assertFalse(cap_get_only["jobsApi"])
            self.assertTrue(cap_get_only["jobCancel"])

        # Host exposing POST /api/jobs/{job_id}/cancel reports jobsApi=True.
        modern_server = SimpleNamespace(
            routes=web.RouteTableDef(),
            user_manager=self.fake_server.user_manager,
        )

        @modern_server.routes.post("/api/jobs/{job_id}/cancel")
        async def _host_cancel(_request):
            return web.json_response({"cancelled": True})

        routes_mod.register_ps_bridge_routes(
            modern_server,
            input_dir_provider=lambda: str(self.input_dir),
            dir_by_type_provider=lambda _t: str(self.temp_dir),
        )
        modern_app = web.Application()
        modern_app.add_routes(modern_server.routes)
        async with TestClient(TestServer(modern_app)) as modern_client:
            cap_modern = await (await modern_client.get("/henjicc/ps/capabilities")).json()
            self.assertTrue(cap_modern["jobsApi"])
            self.assertTrue(cap_modern["jobCancel"])

    async def test_cancel_job_route_atomic_pending_running_not_found_and_validation(self):
        class ModernFakeQueue:
            def __init__(self):
                self.mutex = threading.RLock()
                self.queue = [
                    (1, "pending-keep", {}, {}, []),
                    (2, "pending-target", {}, {}, []),
                ]
                self.currently_running = {
                    0: (0, "running-other", {}, {}, []),
                }
                self.interrupted_ids: list[str] = []

            def delete_queue_item(self, predicate):
                with self.mutex:
                    for idx, item in enumerate(self.queue):
                        if predicate(item):
                            self.queue.pop(idx)
                            return True
                return False

            def interrupt_if_running(self, prompt_id):
                with self.mutex:
                    for item in self.currently_running.values():
                        if item[1] == prompt_id:
                            self.interrupted_ids.append(prompt_id)
                            return True
                return False

        modern_queue = ModernFakeQueue()
        self.fake_server.prompt_queue = modern_queue

        fake_nodes = ModuleType("nodes")
        fake_nodes.interrupt_processing = mock.Mock()

        with mock.patch.dict(sys.modules, {"nodes": fake_nodes}):
            # 1. Cancel pending prompt: removes only that pending item and never interrupts running job.
            r_pending = await self.client.post("/henjicc/ps/jobs/pending-target/cancel")
            self.assertEqual(r_pending.status, 200)
            self.assertEqual(r_pending.headers.get("Cache-Control"), "no-store")
            self.assertEqual(
                await r_pending.json(),
                {"cancelled": True, "state": "pending", "promptId": "pending-target"},
            )
            self.assertEqual([item[1] for item in modern_queue.queue], ["pending-keep"])
            self.assertEqual(modern_queue.interrupted_ids, [])
            fake_nodes.interrupt_processing.assert_not_called()

            # 2. Cancel unknown/already-finished prompt: idempotent not_found, never kills running job.
            r_missing = await self.client.post("/henjicc/ps/jobs/finished-job-999/cancel")
            self.assertEqual(r_missing.status, 200)
            self.assertEqual(
                await r_missing.json(),
                {"cancelled": False, "state": "not_found", "promptId": "finished-job-999"},
            )
            self.assertEqual([item[1] for item in modern_queue.queue], ["pending-keep"])
            self.assertEqual(modern_queue.interrupted_ids, [])
            fake_nodes.interrupt_processing.assert_not_called()

            # 3. Cancel currently running prompt: interrupts exact running prompt.
            r_running = await self.client.post("/henjicc/ps/jobs/running-other/cancel")
            self.assertEqual(r_running.status, 200)
            self.assertEqual(
                await r_running.json(),
                {"cancelled": True, "state": "running", "promptId": "running-other"},
            )
            self.assertEqual(modern_queue.interrupted_ids, ["running-other"])

            # 4. Legacy PromptQueue without interrupt_if_running falls back under mutex to nodes.interrupt_processing.
            lock_held_during_interrupt: list[bool] = []

            class TrackingLock:
                def __init__(self):
                    self._rlock = threading.RLock()
                    self.depth = 0

                def __enter__(self):
                    self._rlock.acquire()
                    self.depth += 1
                    return self

                def __exit__(self, exc_type, exc, tb):
                    self.depth -= 1
                    self._rlock.release()

            class LegacyFakeQueue:
                def __init__(self):
                    self.mutex = TrackingLock()
                    self.queue = [(3, "legacy-pending", {}, {}, [])]
                    self.currently_running = {0: (0, "legacy-running", {}, {}, [])}

                def delete_queue_item(self, predicate):
                    with self.mutex:
                        for idx, item in enumerate(self.queue):
                            if predicate(item):
                                self.queue.pop(idx)
                                return True
                    return False

            legacy_queue = LegacyFakeQueue()
            self.fake_server.prompt_queue = legacy_queue

            def _record_interrupt():
                lock_held_during_interrupt.append(legacy_queue.mutex.depth > 0)

            fake_nodes.interrupt_processing.side_effect = _record_interrupt

            # Legacy pending cancel -> does not interrupt
            r_leg_pending = await self.client.post("/henjicc/ps/jobs/legacy-pending/cancel")
            self.assertEqual(r_leg_pending.status, 200)
            self.assertEqual(
                await r_leg_pending.json(),
                {"cancelled": True, "state": "pending", "promptId": "legacy-pending"},
            )
            fake_nodes.interrupt_processing.assert_not_called()

            # Legacy unknown cancel -> does not interrupt legacy-running
            r_leg_miss = await self.client.post("/henjicc/ps/jobs/other-job/cancel")
            self.assertEqual(r_leg_miss.status, 200)
            self.assertEqual(
                await r_leg_miss.json(),
                {"cancelled": False, "state": "not_found", "promptId": "other-job"},
            )
            fake_nodes.interrupt_processing.assert_not_called()

            # Legacy running cancel -> interrupts atomically while holding prompt_queue.mutex
            r_leg_run = await self.client.post("/henjicc/ps/jobs/legacy-running/cancel")
            self.assertEqual(r_leg_run.status, 200)
            self.assertEqual(
                await r_leg_run.json(),
                {"cancelled": True, "state": "running", "promptId": "legacy-running"},
            )
            fake_nodes.interrupt_processing.assert_called_once_with()
            self.assertEqual(lock_held_during_interrupt, [True])

            # 5. Invalid prompt_id rejected with 400 (whitespace, separators, control chars, >128 chars)
            for bad_segment in (
                "%20",
                "bad%2Fid",
                "bad%5Cid",
                "bad%0Aid",
                "bad%00id",
                "x" * 129,
            ):
                with self.subTest(bad_segment=bad_segment):
                    r_bad = await self.client.post(f"/henjicc/ps/jobs/{bad_segment}/cancel")
                    self.assertEqual(r_bad.status, 400)

            # 6. Security middleware applies (CSRF / token enforcement)
            r_csrf = await self.client.post(
                "/henjicc/ps/jobs/legacy-running/cancel",
                headers={"Sec-Fetch-Site": "cross-site"},
            )
            self.assertEqual(r_csrf.status, 403)
            with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "bridge-secret"}):
                r_unauth = await self.client.post(
                    "/henjicc/ps/jobs/legacy-running/cancel",
                    headers={"Authorization": "Bearer wrong"},
                )
                self.assertEqual(r_unauth.status, 401)

    async def test_blob_head_and_post_raw_and_png(self):
        raw_rgba = bytes([255, 128, 64, 255] * 4)  # 2x2 RGBA
        digest = hashlib.sha256(raw_rgba).hexdigest()

        # Not yet cached -> 404
        r_head_miss = await self.client.head(f"/henjicc/ps/blob/{digest}")
        self.assertEqual(r_head_miss.status, 404)

        # Invalid sha256 -> 400
        r_head_bad = await self.client.head("/henjicc/ps/blob/not-a-sha")
        self.assertEqual(r_head_bad.status, 400)

        # Upload raw RGBA -> 200, cached=False
        r_post1 = await self.client.post(
            "/henjicc/ps/blob",
            data=raw_rgba,
            headers={
                "Content-Type": "application/octet-stream",
                protocol.HEADER_FORMAT: "raw-rgba8",
                protocol.HEADER_WIDTH: "2",
                protocol.HEADER_HEIGHT: "2",
                protocol.HEADER_SHA256: digest,
            },
        )
        self.assertEqual(r_post1.status, 200)
        expected_rel = f"henjicc/ps_cache/{digest}.png"
        self.assertEqual(r_post1.headers.get(protocol.HEADER_INPUT_PATH), expected_rel)
        body1 = await r_post1.json()
        self.assertEqual(body1, {"sha256": digest, "inputPath": expected_rel, "cached": False})

        # HEAD now returns 200 with X-Henjicc-Input-Path
        r_head_hit = await self.client.head(f"/henjicc/ps/blob/{digest}")
        self.assertEqual(r_head_hit.status, 200)
        self.assertEqual(r_head_hit.headers.get(protocol.HEADER_INPUT_PATH), expected_rel)

        # Re-upload same raw blob -> cached=True
        r_post2 = await self.client.post(
            "/henjicc/ps/blob",
            data=raw_rgba,
            headers={
                "Content-Type": "application/octet-stream",
                protocol.HEADER_FORMAT: "raw-rgba8",
                protocol.HEADER_WIDTH: "2",
                protocol.HEADER_HEIGHT: "2",
            },
        )
        self.assertEqual(r_post2.status, 200)
        self.assertTrue((await r_post2.json())["cached"])

        # Encoded PNG upload
        png = _png_bytes(4, 4, (1, 2, 3, 255))
        r_png = await self.client.post(
            "/henjicc/ps/blob",
            data=png,
            headers={"Content-Type": "image/png"},
        )
        self.assertEqual(r_png.status, 200)
        png_json = await r_png.json()
        self.assertEqual(png_json["sha256"], hashlib.sha256(png).hexdigest())
        self.assertTrue((self.input_dir / png_json["inputPath"]).is_file())

        # Unsupported content type -> 415
        r_415 = await self.client.post(
            "/henjicc/ps/blob",
            data=b"hello",
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(r_415.status, 415)

        # Missing dimensions -> 400
        r_400 = await self.client.post(
            "/henjicc/ps/blob",
            data=raw_rgba,
            headers={
                "Content-Type": "application/octet-stream",
                protocol.HEADER_FORMAT: "raw-rgba8",
            },
        )
        self.assertEqual(r_400.status, 400)

    async def test_workflow_crud_routes(self):
        r_empty = await self.client.get("/henjicc/ps/workflows")
        self.assertEqual(r_empty.status, 200)
        self.assertEqual(await r_empty.json(), {"workflows": []})

        wf = _sample_workflow("wf_demo")
        wf["supportedModes"] = ["edit", "generate"]
        r_save = await self.client.post("/henjicc/ps/workflows", json=wf)
        self.assertEqual(r_save.status, 200)
        saved = await r_save.json()
        self.assertEqual(saved["id"], "wf_demo")
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(saved["supportedModes"], ["edit", "generate"])

        r_list = await self.client.get("/henjicc/ps/workflows")
        self.assertEqual(r_list.status, 200)
        items = (await r_list.json())["workflows"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "wf_demo")
        self.assertEqual(items[0]["supportedModes"], ["edit", "generate"])

        r_get = await self.client.get("/henjicc/ps/workflows/wf_demo")
        self.assertEqual(r_get.status, 200)
        fetched = await r_get.json()
        self.assertEqual(fetched["name"], "Test Edit Workflow")
        self.assertEqual(fetched["supportedModes"], ["edit", "generate"])

        # Invalid supportedModes rejected with 400
        bad_modes = _sample_workflow("wf_bad_modes")
        bad_modes["supportedModes"] = ["edit", "bogus"]
        r_bad = await self.client.post("/henjicc/ps/workflows", json=bad_modes)
        self.assertEqual(r_bad.status, 400)

        # Revision bump on overwrite
        r_save2 = await self.client.post("/henjicc/ps/workflows", json=wf)
        self.assertEqual(r_save2.status, 200)
        self.assertEqual((await r_save2.json())["revision"], 2)

        # Delete
        r_del = await self.client.delete("/henjicc/ps/workflows/wf_demo")
        self.assertEqual(r_del.status, 200)
        self.assertEqual(await r_del.json(), {"ok": True, "id": "wf_demo"})

        # Missing after delete -> 404
        r_miss = await self.client.get("/henjicc/ps/workflows/wf_demo")
        self.assertEqual(r_miss.status, 404)

        # Non-JSON POST -> 415
        r_415 = await self.client.post(
            "/henjicc/ps/workflows",
            data="{}",
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(r_415.status, 415)

    async def test_preflight_route(self):
        r_ok = await self.client.post(
            "/henjicc/ps/preflight",
            json={
                "requirements": {
                    "nodeClasses": ["MockLoader"],
                    "modelRefs": [
                        {
                            "classType": "MockLoader",
                            "field": "ckpt_name",
                            "value": "SDXL/model.safetensors",
                        }
                    ],
                }
            },
        )
        self.assertEqual(r_ok.status, 200)
        data = await r_ok.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["pathRemaps"], {"SDXL/model.safetensors": r"SDXL\model.safetensors"})

        r_bad = await self.client.post("/henjicc/ps/preflight", json={"wrong": True})
        self.assertEqual(r_bad.status, 400)

        # Missing model should expose ranked availableOptions from the loader
        ranked = preflight_mod.run_preflight(
            {
                "nodeClasses": ["UNETLoader"],
                "modelRefs": [
                    {
                        "classType": "UNETLoader",
                        "field": "unet_name",
                        "value": "krea2_turbo_int8_convrot.safetensors",
                    }
                ],
            },
            object_info_provider={
                "UNETLoader": {
                    "input": {
                        "required": {
                            "unet_name": [
                                [
                                    "unrelated_sdxl.safetensors",
                                    "sub/krea2_turbo_fp8_e4m3fn.safetensors",
                                    "anima_base_v1.safetensors",
                                ]
                            ]
                        }
                    }
                }
            },
        )
        self.assertFalse(ranked["ok"])
        self.assertEqual(len(ranked["missingModels"]), 1)
        opts = ranked["missingModels"][0]["availableOptions"]
        self.assertEqual(opts[0], "sub/krea2_turbo_fp8_e4m3fn.safetensors")
        self.assertEqual(len(opts), 3)

        # Architecture guard: pure qwen_3_4b must rank qwen_3_4b.safetensors above qwen3vl_4b_int8_convrot.safetensors
        ranked_qwen = preflight_mod.run_preflight(
            {
                "nodeClasses": ["CLIPLoader"],
                "modelRefs": [
                    {
                        "classType": "CLIPLoader",
                        "field": "clip_name",
                        "value": "qwen_3_4b_fp8_mixed.safetensors",
                    }
                ],
            },
            object_info_provider={
                "CLIPLoader": {
                    "input": {
                        "required": {
                            "clip_name": [
                                [
                                    "qwen3vl_4b_int8_convrot.safetensors",
                                    "qwen_3_8b_fp8mixed.safetensors",
                                    "qwen_3_4b.safetensors",
                                ]
                            ]
                        }
                    }
                }
            },
        )
        qwen_opts = ranked_qwen["missingModels"][0]["availableOptions"]
        self.assertEqual(qwen_opts[0], "qwen_3_4b.safetensors")

    async def test_output_route_png_and_raw_and_errors(self):
        temp_img = self.temp_dir / "preview.png"
        Image.new("RGBA", (3, 2), (11, 22, 33, 240)).save(temp_img, format="PNG")

        out_sub = self.output_dir / "batch"
        out_sub.mkdir()
        Image.new("RGB", (2, 2), (99, 88, 77)).save(out_sub / "result.png", format="PNG")

        # Default type=temp, format=png
        r_png = await self.client.get("/henjicc/ps/output", params={"filename": "preview.png"})
        self.assertEqual(r_png.status, 200)
        self.assertEqual(r_png.content_type, "image/png")
        self.assertEqual(r_png.headers.get(protocol.HEADER_WIDTH), "3")
        self.assertEqual(r_png.headers.get(protocol.HEADER_HEIGHT), "2")
        self.assertEqual(r_png.headers.get(protocol.HEADER_FORMAT), "png")
        self.assertEqual(r_png.headers.get("Cache-Control"), "no-store")
        self.assertEqual(await r_png.read(), temp_img.read_bytes())

        # Raw RGBA8 from output/batch
        r_raw = await self.client.get(
            "/henjicc/ps/output",
            params={
                "filename": "result.png",
                "subfolder": "batch",
                "type": "output",
                "format": "raw-rgba8",
            },
        )
        self.assertEqual(r_raw.status, 200)
        self.assertEqual(r_raw.content_type, "application/octet-stream")
        self.assertEqual(r_raw.headers.get(protocol.HEADER_WIDTH), "2")
        self.assertEqual(r_raw.headers.get(protocol.HEADER_HEIGHT), "2")
        self.assertEqual(r_raw.headers.get(protocol.HEADER_FORMAT), "raw-rgba8")
        raw_bytes = await r_raw.read()
        self.assertEqual(raw_bytes, bytes([99, 88, 77, 255] * 4))

        # Traversal rejected -> 400
        r_trav = await self.client.get("/henjicc/ps/output", params={"filename": "../secret.png"})
        self.assertEqual(r_trav.status, 400)

        # Invalid type -> 400
        r_bad_type = await self.client.get(
            "/henjicc/ps/output", params={"filename": "preview.png", "type": "system"}
        )
        self.assertEqual(r_bad_type.status, 400)

        # Missing file -> 404
        r_404 = await self.client.get("/henjicc/ps/output", params={"filename": "missing.png"})
        self.assertEqual(r_404.status, 404)

    async def test_output_route_svg_sanitization_and_format_guards(self):
        dirty_svg = (
            '<svg viewBox="0 0 320 180">'
            "<script>alert(1)</script>"
            '<foreignObject width="10" height="10"><div>x</div></foreignObject>'
            '<defs><linearGradient id="g1"><stop offset="0%" stop-color="#f00"/></linearGradient></defs>'
            '<style>@import url("https://evil.example/x.css");</style>'
            '<rect width="320" height="180" fill="url(#g1)" onload="hack()"/>'
            '<image href="https://evil.example/ssrf.png" width="10" height="10"/>'
            '<image href="data:image/png;base64,iVBORw0KGgo=" width="10" height="10"/>'
            '<a href="javascript:alert(1)"><circle cx="50" cy="50" r="20"/></a>'
            "</svg>"
        )
        (self.output_dir / "vector.svg").write_text(dirty_svg, encoding="utf-8")
        Image.new("RGB", (4, 4), (1, 2, 3)).save(self.output_dir / "raster.png", format="PNG")

        r_svg = await self.client.get(
            "/henjicc/ps/output",
            params={"filename": "vector.svg", "type": "output", "format": "svg"},
        )
        self.assertEqual(r_svg.status, 200)
        self.assertEqual(r_svg.content_type, "image/svg+xml")
        self.assertEqual(r_svg.headers.get(protocol.HEADER_FORMAT), "svg")
        self.assertEqual(r_svg.headers.get(protocol.HEADER_WIDTH), "320")
        self.assertEqual(r_svg.headers.get(protocol.HEADER_HEIGHT), "180")
        self.assertEqual(r_svg.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("sandbox", r_svg.headers.get("Content-Security-Policy", ""))

        body = (await r_svg.read()).decode("utf-8")
        self.assertIn('xmlns="http://www.w3.org/2000/svg"', body)
        self.assertIn("url(#g1)", body)
        self.assertIn("data:image/png;base64,", body)
        self.assertNotIn("<script", body)
        self.assertNotIn("foreignObject", body)
        self.assertNotIn("onload", body)
        self.assertNotIn("javascript:", body)
        self.assertNotIn("https://evil.example", body)
        self.assertNotIn("@import", body)

        # Cross-format mismatches rejected cleanly with 400
        r_png_as_svg = await self.client.get(
            "/henjicc/ps/output",
            params={"filename": "raster.png", "type": "output", "format": "svg"},
        )
        self.assertEqual(r_png_as_svg.status, 400)

        r_svg_as_raw = await self.client.get(
            "/henjicc/ps/output",
            params={"filename": "vector.svg", "type": "output", "format": "raw-rgba8"},
        )
        self.assertEqual(r_svg_as_raw.status, 400)

    async def test_route_security_enforcement_over_http(self):
        r_csrf = await self.client.get(
            "/henjicc/ps/capabilities",
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(r_csrf.status, 403)

        r_origin = await self.client.get(
            "/henjicc/ps/capabilities",
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(r_origin.status, 403)

        with mock.patch.dict(os.environ, {"HENJICC_PS_TOKEN": "bridge-secret"}):
            r_bad_tok = await self.client.get(
                "/henjicc/ps/capabilities",
                headers={"Authorization": "Bearer nope"},
            )
            self.assertEqual(r_bad_tok.status, 401)

            r_ok_tok = await self.client.get(
                "/henjicc/ps/capabilities",
                headers={"Authorization": "Bearer bridge-secret"},
            )
            self.assertEqual(r_ok_tok.status, 200)

        # Oversized workflow payload returns 413 (both with Content-Length and chunked)
        oversized = b'{"x":"' + (b"a" * (protocol.MAX_WORKFLOW_BYTES + 128)) + b'"}'
        r_big = await self.client.post(
            "/henjicc/ps/workflows",
            data=BytesIO(oversized),
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(oversized)),
            },
        )
        self.assertEqual(r_big.status, 413)

        async def _chunked_big():
            chunk = b"a" * (256 * 1024)
            for _ in range(10):  # 2.5 MB > MAX_WORKFLOW_BYTES (2 MB)
                yield chunk

        r_chunked_big = await self.client.post(
            "/henjicc/ps/workflows",
            data=_chunked_big(),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(r_chunked_big.status, 413)

    async def test_telemetry_route_and_preflight_vram_budget(self):
        r_cap = await self.client.get("/henjicc/ps/capabilities")
        self.assertEqual(r_cap.status, 200)
        cap = await r_cap.json()
        self.assertTrue(cap["telemetry"])

        r_tel = await self.client.get("/henjicc/ps/telemetry")
        self.assertEqual(r_tel.status, 200)
        tel = await r_tel.json()
        self.assertIsInstance(tel, dict)

    async def test_runtime_endpoint_metadata_sanitization_and_http_guards(self):
        import json

        fake_base = Path(self.temp.name) / "fake_comfy"
        fake_models = fake_base / "models"
        fake_ckpts = fake_models / "checkpoints"
        fake_loras = fake_models / "loras"
        fake_extra_loras = Path(self.temp.name) / "shared_models" / "loras"
        fake_nodes_dir = fake_base / "custom_nodes"
        for d in (
            fake_ckpts,
            fake_loras,
            fake_extra_loras,
            fake_nodes_dir / "ComfyUI-Henjicc",
            fake_nodes_dir / "ComfyUI-Manager",
            fake_nodes_dir / ".hidden_pack",
            fake_nodes_dir / "__pycache__",
            fake_nodes_dir / "DisabledPack.disabled",
        ):
            d.mkdir(parents=True, exist_ok=True)
        (fake_nodes_dir / "not_a_dir.txt").write_text("demo", encoding="utf-8")

        folder_map = {
            "custom_nodes": [str(fake_nodes_dir), str(fake_nodes_dir)],
            "checkpoints": [str(fake_ckpts)],
            "loras": [str(fake_loras), str(fake_extra_loras), str(fake_loras)],
        }

        def _fake_get_folder_paths(category: str):
            if category not in folder_map:
                raise KeyError(category)
            return list(folder_map[category])

        fake_folder_paths = ModuleType("folder_paths")
        fake_folder_paths.base_path = str(fake_base)
        fake_folder_paths.models_dir = str(fake_models)
        fake_folder_paths.get_input_directory = lambda: str(self.input_dir)
        fake_folder_paths.get_output_directory = lambda: str(self.output_dir)
        fake_folder_paths.get_temp_directory = lambda: str(self.temp_dir)
        fake_folder_paths.get_user_directory = lambda: str(self.user_dir)
        fake_folder_paths.get_folder_paths = _fake_get_folder_paths

        fake_cm_global = ModuleType("cm_global")
        fake_cm_global.error_dict = {
            "broken_pack": {
                "name": "broken_pack",
                "path": "/fake/custom_nodes/broken_pack",
                "msg": "Traceback (most recent call last):\n  token=SECRET_DO_NOT_LEAK\nModuleNotFoundError: No module named 'demo_dep'",
            }
        }

        fake_env = {
            "DEMO_PRIVATE_API_KEY": "env-secret-value-must-not-leak",
            "HENJICC_PS_TOKEN": "bridge-runtime-token",
        }
        with (
            mock.patch.dict(os.environ, fake_env, clear=False),
            mock.patch.dict(
                sys.modules,
                {"folder_paths": fake_folder_paths, "cm_global": fake_cm_global},
            ),
        ):
            resp = await self.client.get("/henjicc/ps/runtime")
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
            data = await resp.json()

            self.assertEqual(data["bridgeProtocol"], protocol.BRIDGE_PROTOCOL)
            self.assertIsInstance(data["nodeVersion"], str)
            self.assertTrue(len(data["nodeVersion"]) > 0)
            self.assertIsInstance(data["comfyuiVersion"], str)
            self.assertEqual(data["os"], sys.platform)
            self.assertIsInstance(data["platform"], str)
            self.assertEqual(data["basePath"], os.path.normpath(str(fake_base)))
            self.assertEqual(data["modelsRoot"], os.path.normpath(str(fake_models)))
            self.assertEqual(data["inputDir"], os.path.normpath(str(self.input_dir)))
            self.assertEqual(data["outputDir"], os.path.normpath(str(self.output_dir)))
            self.assertEqual(data["tempDir"], os.path.normpath(str(self.temp_dir)))
            self.assertEqual(data["userDir"], os.path.normpath(str(self.user_dir)))
            self.assertEqual(data["customNodesDirs"], [os.path.normpath(str(fake_nodes_dir))])
            self.assertEqual(
                data["modelSearchPaths"],
                {
                    "checkpoints": [os.path.normpath(str(fake_ckpts))],
                    "loras": [
                        os.path.normpath(str(fake_loras)),
                        os.path.normpath(str(fake_extra_loras)),
                    ],
                },
            )
            self.assertEqual(data["pythonExecutable"], os.path.normpath(sys.executable))
            self.assertIsInstance(data["pythonVersion"], str)
            self.assertIsInstance(data["embeddedPython"], bool)
            self.assertIn(data["deviceType"], {"cuda", "mps", "xpu", "cpu", "privateuseone"})
            self.assertEqual(data["installedCustomNodes"], ["ComfyUI-Henjicc", "ComfyUI-Manager"])
            self.assertTrue(data["hasComfyManager"])
            self.assertEqual(
                data["importFailures"],
                [{"module": "broken_pack", "errorType": "ModuleNotFoundError"}],
            )

            # Ensure no env secrets, tokens, or raw tracebacks ever leak into response.
            raw_json = json.dumps(data)
            self.assertNotIn("env-secret-value-must-not-leak", raw_json)
            self.assertNotIn("bridge-runtime-token", raw_json)
            self.assertNotIn("SECRET_DO_NOT_LEAK", raw_json)
            self.assertNotIn("Traceback", raw_json)

            # Cross-site & bad Origin blocked over HTTP.
            r_csrf = await self.client.get(
                "/henjicc/ps/runtime",
                headers={"Sec-Fetch-Site": "cross-site"},
            )
            self.assertEqual(r_csrf.status, 403)
            self.assertEqual(r_csrf.content_type, "application/json")

            r_origin = await self.client.get(
                "/henjicc/ps/runtime",
                headers={"Origin": "https://evil.example"},
            )
            self.assertEqual(r_origin.status, 403)
            self.assertEqual(r_origin.content_type, "application/json")

            # Non-loopback Host without Bearer rejected with 401 JSON when token is configured.
            r_lan_unauth = await self.client.get(
                "/henjicc/ps/runtime",
                headers={"Host": "192.168.1.20:8188"},
            )
            self.assertEqual(r_lan_unauth.status, 401)
            self.assertEqual(
                await r_lan_unauth.json(),
                {"error": security.RUNTIME_INSPECT_AUTH_ERROR},
            )

            # Non-loopback Host WITH valid Bearer token succeeds.
            r_lan_auth = await self.client.get(
                "/henjicc/ps/runtime",
                headers={
                    "Host": "192.168.1.20:8188",
                    "Authorization": "Bearer bridge-runtime-token",
                },
            )
            self.assertEqual(r_lan_auth.status, 200)

        # Without HENJICC_PS_TOKEN, non-loopback Host is rejected with 403 JSON.
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HENJICC_PS_TOKEN", None)
            r_lan_no_tok = await self.client.get(
                "/henjicc/ps/runtime",
                headers={"Host": "192.168.1.20:8188"},
            )
            self.assertEqual(r_lan_no_tok.status, 403)
            self.assertEqual(
                await r_lan_no_tok.json(),
                {"error": security.RUNTIME_INSPECT_AUTH_ERROR},
            )

        # Manager route detection works even when ComfyUI-Manager folder is absent.
        mgr_server = SimpleNamespace(
            routes=web.RouteTableDef(),
            user_manager=self.fake_server.user_manager,
        )

        @mgr_server.routes.get("/manager/version")
        async def _mgr_ver(_request):
            return web.Response(text="3.0")

        self.assertTrue(runtime_inspect_mod.detect_manager_route(mgr_server))
        self.assertFalse(runtime_inspect_mod.detect_manager_route(self.fake_server))

    async def test_preflight_vram_budget_matrix(self):

        vram_mod = importlib.import_module(_PACKAGE_NAME + ".image.vram_budget")
        gib = 1024 ** 3
        # 24 GB VRAM + 64 GB RAM + Tiled VAE + 38 GB offloaded weights unlocks full 4K (16+ MP)
        tiled_4k_24g = vram_mod.compute_vram_resolution_budget(
            vram_total_bytes=24 * gib,
            ram_total_bytes=64 * gib,
            unet_bytes=int(12.2 * gib),
            clip_bytes=int(25.8 * gib),
            uses_cfg=False,
            is_multi_ref=True,
            uses_tiled_vae=True,
        )
        # 24 GB VRAM + 64 GB RAM with standard VAEDecode stays loose (~8 MP) yet blocks 16.8 MP freeze
        standard_24g = vram_mod.compute_vram_resolution_budget(
            vram_total_bytes=24 * gib,
            ram_total_bytes=64 * gib,
            unet_bytes=int(11.5 * gib),
            uses_cfg=False,
            uses_tiled_vae=False,
        )
        # Low-RAM 8 GB VRAM + 16 GB RAM with 38 GB weights dampens safely to avoid pagefile thrash
        low_pool_8g = vram_mod.compute_vram_resolution_budget(
            vram_total_bytes=8 * gib,
            ram_total_bytes=16 * gib,
            unet_bytes=int(12.2 * gib),
            clip_bytes=int(25.8 * gib),
            uses_tiled_vae=True,
        )
        self.assertGreaterEqual(tiled_4k_24g["safeMegapixels"], 16.0)
        self.assertGreaterEqual(standard_24g["safeMegapixels"], 7.0)
        self.assertLess(standard_24g["safeMegapixels"], 12.0)
        self.assertLessEqual(low_pool_8g["safeMegapixels"], 2.0)

        preflight_res = preflight_mod.run_preflight(
            {
                "nodeClasses": ["UNETLoader", "KSampler", "VAEDecodeTiled"],
                "modelRefs": [{"classType": "UNETLoader", "field": "unet_name", "value": "demo_int8.safetensors"}],
            },
            prompt={
                "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "demo_int8.safetensors"}},
                "2": {"class_type": "KSampler", "inputs": {"cfg": 1.0}},
                "3": {"class_type": "VAEDecodeTiled", "inputs": {}},
            },
            object_info_provider={
                "UNETLoader": {"input": {"required": {"unet_name": [["demo_int8.safetensors"]]}}},
                "KSampler": {"input": {}},
                "VAEDecodeTiled": {"input": {}},
            },
            vram_info={"vramTotalBytes": 24 * gib, "vramReservedBytes": 4 * gib, "ramTotalBytes": 64 * gib},
            file_size_resolver=lambda _c, _f, _v: int(12.2 * gib),
        )
        self.assertTrue(preflight_res["ok"])
        self.assertTrue(preflight_res["vramBudget"]["usesTiledVae"])
        self.assertEqual(preflight_res["vramBudget"]["ramTotalBytes"], 64 * gib)
        self.assertGreaterEqual(preflight_res["vramBudget"]["safeMegapixels"], 16.0)


class TestSvgSanitizerSecurity(unittest.TestCase):
    def test_rejects_doctype_xxe_and_billion_laughs(self):
        xxe = (
            b'<?xml version="1.0"?>'
            b'<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b'<svg width="10" height="10"><text>&xxe;</text></svg>'
        )
        with self.assertRaises(ValueError):
            svg_sanitize_mod.sanitize_svg_bytes(xxe)

        laughs = (
            b'<!DOCTYPE lolz [<!ENTITY a "1234567890"><!ENTITY b "&a;&a;&a;&a;">]>'
            b'<svg width="10" height="10"><text>&b;</text></svg>'
        )
        with self.assertRaises(ValueError):
            svg_sanitize_mod.sanitize_svg_bytes(laughs)

    def test_strips_css_escapes_smil_and_metadata(self):
        tricky = (
            b'<svg width="100%" height="100%" viewBox="0 0 128 64">'
            b"<metadata><![CDATA[{\"local_path\":\"C:/secret\"}]]></metadata>"
            b'<set attributeName="href" to="javascript:alert(1)"/>'
            b'<path d="M0 0 L10 10" style="fill: red; background: \\75 rl(https://evil.example/a.png)"/>'
            b'<rect width="10" height="10" fill="url(https://evil.example/f#x)"/>'
            b"</svg>"
        )
        clean_bytes, w, h = svg_sanitize_mod.sanitize_svg_bytes(tricky)
        text = clean_bytes.decode("utf-8")
        self.assertEqual((w, h), (128, 64))
        self.assertNotIn("metadata", text)
        self.assertNotIn("C:/secret", text)
        self.assertNotIn("<set", text)
        self.assertNotIn("evil.example", text)
        self.assertIn('width="128"', text)
        self.assertIn('height="64"', text)


class TestTelemetryAndUnifiedMemory(unittest.TestCase):
    def test_clean_gpu_name_strips_torch_prefix_and_allocator_suffix(self):
        self.assertEqual(
            telemetry_mod._clean_gpu_name("cuda:0 NVIDIA GeForce RTX 4090 : cudaMallocAsync"),
            "NVIDIA GeForce RTX 4090",
        )
        self.assertEqual(
            telemetry_mod._clean_gpu_name("cuda:1 NVIDIA GB10 : native"),
            "NVIDIA GB10",
        )
        self.assertEqual(
            telemetry_mod._clean_gpu_name("cuda:0 NVIDIA GB10 : "),
            "NVIDIA GB10",
        )
        self.assertEqual(
            telemetry_mod._clean_gpu_name(b"NVIDIA RTX 5090\x00"),
            "NVIDIA RTX 5090",
        )
        self.assertEqual(
            telemetry_mod._clean_gpu_name("xpu:0 Intel(R) Arc(TM) A770"),
            "Intel(R) Arc(TM) A770",
        )
        self.assertEqual(telemetry_mod._clean_gpu_name("mps"), "mps")
        self.assertIsNone(telemetry_mod._clean_gpu_name("   "))
        self.assertIsNone(telemetry_mod._clean_gpu_name(None))

    def test_nvml_per_metric_isolation_and_ctypes_fallback(self):
        class UmaFakeNvml:
            NVML_TEMPERATURE_GPU = 0

            def nvmlInit(self):
                pass

            def nvmlDeviceGetHandleByIndex(self, index):
                return f"handle-{index}"

            def nvmlDeviceGetName(self, _handle):
                return b"NVIDIA GB10"

            def nvmlDeviceGetMemoryInfo(self, _handle):
                raise RuntimeError("NVML_ERROR_NOT_SUPPORTED")

            def nvmlDeviceGetUtilizationRates(self, _handle):
                return SimpleNamespace(gpu=73, memory=0)

            def nvmlDeviceGetTemperature(self, _handle, _sensor):
                return 61

        with mock.patch.object(telemetry_mod, "_ensure_nvml", return_value=UmaFakeNvml()):
            metrics = telemetry_mod._collect_nvml_metrics(0)

        self.assertEqual(metrics["gpuName"], "NVIDIA GB10")
        self.assertEqual(metrics["gpuUtil"], 73)
        self.assertEqual(metrics["gpuTemp"], 61)
        self.assertNotIn("vramTotalBytes", metrics)
        self.assertNotIn("vramUsedBytes", metrics)

        # Verify _ensure_nvml falls back to zero-dep ctypes loader when pynvml is missing.
        fake_ctypes_nvml = UmaFakeNvml()
        with (
            mock.patch.object(telemetry_mod, "_NVML_STATE", "uninitialized"),
            mock.patch.object(telemetry_mod, "_NVML_BACKEND", None),
            mock.patch.dict(sys.modules, {"pynvml": None}),
            mock.patch.object(telemetry_mod, "_load_ctypes_nvml", return_value=fake_ctypes_nvml),
        ):
            backend = telemetry_mod._ensure_nvml()
            self.assertIs(backend, fake_ctypes_nvml)

    def test_dxgi_adapter_selection_and_vram_budget_prefers_dedicated(self):
        gib = 1024 ** 3
        sw_adapter = telemetry_mod.DxgiAdapterInfo(
            index=0,
            description="Microsoft Basic Render Driver",
            vendor_id=0x1414,
            device_id=0x8C,
            dedicated_video_memory=0,
            dedicated_system_memory=0,
            shared_system_memory=32 * gib,
            luid_high=0,
            luid_low=0x1111,
            flags=telemetry_mod._DXGI_ADAPTER_FLAG_SOFTWARE,
        )
        igpu = telemetry_mod.DxgiAdapterInfo(
            index=1,
            description="Intel(R) Graphics",
            vendor_id=0x8086,
            device_id=0x1,
            dedicated_video_memory=128 * 1024 * 1024,
            dedicated_system_memory=0,
            shared_system_memory=16 * gib,
            luid_high=0,
            luid_low=0x2222,
            flags=0,
        )
        uma_nv = telemetry_mod.DxgiAdapterInfo(
            index=2,
            description="NVIDIA GB10",
            vendor_id=0x10DE,
            device_id=0x2,
            dedicated_video_memory=32 * gib,
            dedicated_system_memory=0,
            shared_system_memory=int(15.4 * gib),
            luid_high=0,
            luid_low=0xABCD,
            flags=0,
        )

        # Skips software adapter and matches cleaned CUDA name.
        picked = telemetry_mod.select_primary_dxgi_adapter(
            [sw_adapter, igpu, uma_nv],
            preferred_name="cuda:0 NVIDIA GB10 : cudaMallocAsync",
            preferred_vendor_id=0x10DE,
        )
        self.assertEqual(picked, uma_nv)
        self.assertEqual(picked.luid_tag, "luid_0x00000000_0x0000ABCD")

        # Vendor fallback when name does not match directly.
        picked_vendor = telemetry_mod.select_primary_dxgi_adapter(
            [sw_adapter, igpu, uma_nv],
            preferred_name="Unknown GPU",
            preferred_vendor_id=0x10DE,
        )
        self.assertEqual(picked_vendor, uma_nv)

        # Software-only list returns None.
        self.assertIsNone(telemetry_mod.select_primary_dxgi_adapter([sw_adapter]))

        # detect_vram_info prefers DXGI DedicatedVideoMemory (32 GiB) over torch 46.6 GiB UMA total.
        fake_mm = SimpleNamespace(
            get_torch_device=lambda: SimpleNamespace(type="cuda", index=0),
            get_total_memory=lambda _dev: int(46.6 * gib),
            get_torch_device_name=lambda _dev: "cuda:0 NVIDIA GB10 : cudaMallocAsync",
            EXTRA_RESERVED_VRAM=2 * gib,
        )
        fake_psutil = SimpleNamespace(
            virtual_memory=lambda: SimpleNamespace(total=int(30.7 * gib)),
        )
        fake_comfy = SimpleNamespace(model_management=fake_mm)
        with (
            mock.patch.dict(
                sys.modules,
                {
                    "comfy": fake_comfy,
                    "comfy.model_management": fake_mm,
                    "psutil": fake_psutil,
                },
            ),
            mock.patch.object(telemetry_mod, "get_primary_dxgi_adapter", return_value=uma_nv),
        ):
            info = vram_budget_mod.detect_vram_info()

        self.assertEqual(info["vramTotalBytes"], 32 * gib)
        self.assertEqual(info["vramReservedBytes"], 2 * gib)
        self.assertEqual(info["ramTotalBytes"], int(30.7 * gib))

    def test_pdh_luid_filtering_engine_max_aggregation_and_nonblocking_prime(self):
        target_luid = "luid_0x00000000_0x00019086"
        engine_items = [
            # Other adapter (must be ignored even at 99%)
            ("pid_100_luid_0x00000000_0x0000FFFF_phys_0_eng_0_engtype_3D", 99.0),
            # Target adapter (lowercase hex to test case-insensitivity): two PIDs share 3D engine
            ("pid_200_luid_0x00000000_0x00019086_phys_0_eng_0_engtype_3D", 22.4),
            ("pid_300_luid_0x00000000_0x00019086_phys_0_eng_0_engtype_3D", 35.6),
            # Another engine on target adapter with lower total
            ("pid_300_luid_0x00000000_0x00019086_phys_0_eng_5_engtype_Compute_0", 41.2),
            # Invalid readings ignored
            ("pid_400_luid_0x00000000_0x00019086_phys_0_eng_1_engtype_Copy", float("nan")),
            ("pid_401_luid_0x00000000_0x00019086_phys_0_eng_1_engtype_Copy", -5.0),
        ]
        self.assertEqual(
            telemetry_mod.aggregate_pdh_engine_utilization(engine_items, target_luid),
            58,
        )
        # Clamps summed engine jitter > 100 to 100.
        clamped_items = [
            ("pid_1_luid_0x00000000_0x00019086_phys_0_eng_0_engtype_3D", 62.0),
            ("pid_2_luid_0x00000000_0x00019086_phys_0_eng_0_engtype_3D", 55.0),
        ]
        self.assertEqual(
            telemetry_mod.aggregate_pdh_engine_utilization(clamped_items, target_luid),
            100,
        )
        self.assertIsNone(
            telemetry_mod.aggregate_pdh_engine_utilization(engine_items, "luid_0x00000000_0x00000001")
        )

        mem_items = [
            ("luid_0x00000000_0x00019086_phys_0", 4_000_000_000),
            ("luid_0x00000000_0x00019086_phys_1", 500_000_000),
            ("luid_0x00000000_0x0000FFFF_phys_0", 9_999_999_999),
        ]
        self.assertEqual(
            telemetry_mod.aggregate_pdh_adapter_memory(mem_items, target_luid),
            4_500_000_000,
        )
        self.assertIsNone(
            telemetry_mod.aggregate_pdh_adapter_memory(mem_items, "luid_0x00000000_0x00000001")
        )

        # Persistent collector: first call primes only, enforces >=250ms interval, never sleeps.
        collector = telemetry_mod._PdhGpuCollector(min_interval_sec=0.25)
        collector._state = "ready"
        prime_calls = 0
        collect_calls = 0
        clock = [100.0]

        def fake_prime():
            nonlocal prime_calls
            prime_calls += 1
            return True

        def fake_collect():
            nonlocal collect_calls
            collect_calls += 1
            return (
                engine_items,
                [("luid_0x00000000_0x00019086_phys_0", 8_000_000_000)],
                [("luid_0x00000000_0x00019086_phys_0", 1_200_000_000)],
            )

        collector._prime_locked = fake_prime
        collector._collect_raw_locked = fake_collect

        # 1st call: prime only -> None
        self.assertIsNone(collector.sample(target_luid, monotonic_fn=lambda: clock[0]))
        self.assertEqual((prime_calls, collect_calls), (1, 0))

        # 2nd call < 250ms later -> still None, no collect
        clock[0] = 100.10
        self.assertIsNone(collector.sample(target_luid, monotonic_fn=lambda: clock[0]))
        self.assertEqual((prime_calls, collect_calls), (1, 0))

        # 3rd call >= 250ms later -> collects once and returns filtered metrics
        clock[0] = 100.30
        sample1 = collector.sample(target_luid, monotonic_fn=lambda: clock[0])
        self.assertEqual(
            sample1,
            {
                "gpuUtil": 58,
                "vramDedicatedUsedBytes": 8_000_000_000,
                "vramSharedUsedBytes": 1_200_000_000,
            },
        )
        self.assertEqual((prime_calls, collect_calls), (1, 1))

        # 4th call < 250ms after 3rd -> reuses cached snapshot without re-collecting
        clock[0] = 100.40
        sample2 = collector.sample(target_luid, monotonic_fn=lambda: clock[0])
        self.assertEqual(sample2, sample1)
        self.assertEqual((prime_calls, collect_calls), (1, 1))

    def test_unified_memory_detection_signals(self):
        gib = 1024 ** 3
        self.assertTrue(telemetry_mod.detect_unified_memory(device_type="mps"))
        self.assertTrue(telemetry_mod.detect_unified_memory(device_type="cuda", is_integrated=True))
        # 64 GiB physical RAM, 30.7 GiB OS RAM, 32 GiB carved-out dedicated VRAM -> UMA True
        self.assertTrue(
            telemetry_mod.detect_unified_memory(
                device_type="cuda",
                is_integrated=False,
                physical_ram_total_bytes=64 * gib,
                ram_total_bytes=int(30.7 * gib),
                dedicated_vram_total_bytes=32 * gib,
            )
        )
        # Discrete 24 GiB GPU on 64 GiB desktop (63.8 GiB OS RAM) -> UMA False
        self.assertFalse(
            telemetry_mod.detect_unified_memory(
                device_type="cuda",
                is_integrated=False,
                physical_ram_total_bytes=64 * gib,
                ram_total_bytes=int(63.8 * gib),
                dedicated_vram_total_bytes=24 * gib,
            )
        )

    def test_collect_system_telemetry_uma_and_backward_compat(self):
        gib = 1024 ** 3
        uma_adapter = telemetry_mod.DxgiAdapterInfo(
            index=0,
            description="NVIDIA GB10",
            vendor_id=0x10DE,
            device_id=0x1,
            dedicated_video_memory=32 * gib,
            dedicated_system_memory=0,
            shared_system_memory=int(15.4 * gib),
            luid_high=0,
            luid_low=0x1234,
        )
        fake_psutil = SimpleNamespace(
            virtual_memory=lambda: SimpleNamespace(total=int(30.7 * gib), available=int(18.7 * gib)),
            cpu_percent=lambda interval=None: 27.6,
        )
        fake_server = SimpleNamespace(
            prompt_queue=SimpleNamespace(get_current_queue=lambda: (["r1"], ["p1", "p2"]))
        )

        # Scenario A: Windows UMA where NVML lacks memory info & util, DXGI+PDH fills them.
        with (
            mock.patch.dict(sys.modules, {"psutil": fake_psutil}),
            mock.patch.object(
                telemetry_mod,
                "_probe_torch_device_info",
                return_value={
                    "device": SimpleNamespace(type="cuda", index=0),
                    "device_type": "cuda",
                    "device_index": 0,
                    "gpu_name": "NVIDIA GB10",
                    "is_integrated": False,
                    "vram_reserved_bytes": 2 * gib,
                },
            ),
            mock.patch.object(
                telemetry_mod,
                "_collect_nvml_metrics",
                return_value={"gpuName": "NVIDIA GB10", "gpuTemp": 54},
            ),
            mock.patch.object(telemetry_mod, "get_primary_dxgi_adapter", return_value=uma_adapter),
            mock.patch.object(
                telemetry_mod,
                "_sample_pdh_gpu",
                return_value={
                    "gpuUtil": 64,
                    "vramDedicatedUsedBytes": 14 * gib,
                    "vramSharedUsedBytes": 2 * gib,
                },
            ),
            mock.patch.object(telemetry_mod, "_get_physical_ram_total_bytes", return_value=64 * gib),
        ):
            data = telemetry_mod.collect_system_telemetry(fake_server)

        self.assertEqual(data["gpuName"], "NVIDIA GB10")
        self.assertEqual(data["gpuUtil"], 64)
        self.assertEqual(data["gpuTemp"], 54)
        self.assertEqual(data["vramTotalBytes"], 32 * gib)
        self.assertEqual(data["vramUsedBytes"], 14 * gib)
        self.assertEqual(data["vramDedicatedTotalBytes"], 32 * gib)
        self.assertEqual(data["vramDedicatedUsedBytes"], 14 * gib)
        self.assertEqual(data["vramSharedTotalBytes"], int(15.4 * gib))
        self.assertEqual(data["vramSharedUsedBytes"], 2 * gib)
        self.assertEqual(data["vramReservedBytes"], 2 * gib)
        self.assertEqual(data["ramTotalBytes"], int(30.7 * gib))
        self.assertEqual(data["ramUsedBytes"], int(30.7 * gib) - int(18.7 * gib))
        self.assertEqual(data["physicalRamTotalBytes"], 64 * gib)
        self.assertEqual(data["cpuUtil"], 28)
        self.assertTrue(data["unifiedMemory"])
        self.assertEqual(data["telemetrySource"], "nvml+dxgi+pdh")
        self.assertEqual(data["queueRunning"], 1)
        self.assertEqual(data["queuePending"], 2)

        # Scenario B: Non-Windows / MPS fallback (no NVML, no DXGI/PDH) stays backward-compatible.
        with (
            mock.patch.dict(sys.modules, {"psutil": fake_psutil}),
            mock.patch.object(
                telemetry_mod,
                "_probe_torch_device_info",
                return_value={
                    "device": SimpleNamespace(type="mps"),
                    "device_type": "mps",
                    "device_index": 0,
                    "gpu_name": "mps",
                },
            ),
            mock.patch.object(telemetry_mod, "_collect_nvml_metrics", return_value={}),
            mock.patch.object(telemetry_mod, "get_primary_dxgi_adapter", return_value=None),
            mock.patch.object(telemetry_mod, "_probe_torch_vram", return_value=(36 * gib, 9 * gib)),
            mock.patch.object(telemetry_mod, "_get_physical_ram_total_bytes", return_value=0),
        ):
            fallback = telemetry_mod.collect_system_telemetry()

        self.assertEqual(fallback["gpuName"], "mps")
        self.assertEqual(fallback["vramTotalBytes"], 36 * gib)
        self.assertEqual(fallback["vramUsedBytes"], 9 * gib)
        self.assertTrue(fallback["unifiedMemory"])
        self.assertEqual(fallback["telemetrySource"], "torch")
        self.assertNotIn("vramDedicatedTotalBytes", fallback)
        self.assertNotIn("physicalRamTotalBytes", fallback)

    def test_apple_silicon_mps_telemetry_and_unified_vram_budget(self):
        gib = 1024 ** 3
        fake_mm = SimpleNamespace(
            get_torch_device=lambda: SimpleNamespace(type="mps"),
            get_total_memory=lambda _dev: int(10.67 * gib),
            get_free_memory=lambda _dev: int(10.67 * gib),
            get_torch_device_name=lambda _dev: "mps",
            EXTRA_RESERVED_VRAM=0,
        )
        fake_torch = SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: False),
            backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
            mps=SimpleNamespace(
                recommended_max_memory=lambda: int(10.67 * gib),
                driver_allocated_memory=lambda: int(2.5 * gib),
            ),
        )
        fake_comfy = SimpleNamespace(model_management=fake_mm)
        fake_psutil = SimpleNamespace(
            virtual_memory=lambda: SimpleNamespace(total=16 * gib, available=9 * gib),
            cpu_percent=lambda interval=None: 15.0,
        )

        with (
            mock.patch.dict(
                sys.modules,
                {
                    "comfy": fake_comfy,
                    "comfy.model_management": fake_mm,
                    "torch": fake_torch,
                    "psutil": fake_psutil,
                },
            ),
            mock.patch.object(telemetry_mod, "_get_darwin_apple_chip_name", return_value="Apple M4"),
        ):
            dev_info = telemetry_mod._probe_torch_device_info()
            self.assertEqual(dev_info["device_type"], "mps")
            self.assertEqual(dev_info["gpu_name"], "Apple M4")
            self.assertEqual(
                telemetry_mod.infer_gpu_vendor_id(dev_info["device"], dev_info["gpu_name"]),
                telemetry_mod._VENDOR_APPLE,
            )

            # _probe_torch_vram falls back to torch.mps.driver_allocated_memory when mm reports free==total.
            v_total, v_used = telemetry_mod._probe_torch_vram(dev_info["device"])
            self.assertEqual(v_total, int(10.67 * gib))
            self.assertEqual(v_used, int(2.5 * gib))

            vram_info = vram_budget_mod.detect_vram_info()
            self.assertTrue(vram_info["unifiedMemory"])
            self.assertEqual(vram_info["vramTotalBytes"], int(10.67 * gib))
            self.assertEqual(vram_info["ramTotalBytes"], 16 * gib)

        # Unified memory budget must NOT double-count 10.67 GiB MPS + 16 GiB RAM as 17+ GiB.
        discrete_same_nums = vram_budget_mod.compute_vram_resolution_budget(
            vram_total_bytes=int(10.67 * gib),
            ram_total_bytes=16 * gib,
            unified_memory=False,
            unet_bytes=14 * gib,
            uses_tiled_vae=True,
        )
        mps_unified_16g = vram_budget_mod.compute_vram_resolution_budget(
            vram_total_bytes=int(10.67 * gib),
            ram_total_bytes=16 * gib,
            unified_memory=True,
            unet_bytes=14 * gib,
            uses_tiled_vae=True,
        )
        self.assertTrue(mps_unified_16g["unifiedMemory"])
        self.assertLess(mps_unified_16g["safeMegapixels"], discrete_same_nums["safeMegapixels"])

        # Live macOS host sysctl checks (runs cleanly without mocking on Darwin).
        if sys.platform == "darwin":
            self.assertGreater(telemetry_mod._get_physical_ram_total_bytes(), 0)
            self.assertTrue(bool(telemetry_mod._get_darwin_apple_chip_name()))


if __name__ == "__main__":
    unittest.main()
