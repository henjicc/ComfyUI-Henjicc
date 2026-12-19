"""Strict SVG extraction, sanitization, and dimension normalization for Henji Bridge."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from xml.parsers import expat

from .protocol import MAX_IMAGE_EDGE, MAX_SVG_BYTES

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XML_NS = "http://www.w3.org/XML/1998/namespace"

ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

MAX_SVG_ELEMENTS = 100_000
MAX_SVG_DEPTH = 128
DEFAULT_SVG_WIDTH = 1024
DEFAULT_SVG_HEIGHT = 1024

_ALLOWED_NAMESPACES = frozenset({"", SVG_NS, XLINK_NS, XML_NS})
_ALLOWED_XML_ATTRS = frozenset({"space", "lang", "id"})
_BLOCKED_XLINK_ATTRS = frozenset({"role", "arcrole"})

_BLOCKED_ELEMENTS = frozenset(
    {
        "script",
        "foreignobject",
        "iframe",
        "frame",
        "frameset",
        "object",
        "embed",
        "applet",
        "audio",
        "video",
        "source",
        "track",
        "link",
        "meta",
        "base",
        "form",
        "input",
        "button",
        "textarea",
        "select",
        "option",
        "canvas",
        "portal",
        "slot",
        "template",
        "handler",
        "listener",
        "metadata",
        "annotation-xml",
        "set",
        "animate",
        "animatecolor",
        "animatemotion",
        "animatetransform",
        "mpath",
        "discard",
        "feimage",
        "img",
        "picture",
        "math",
        "tref",
        "color-profile",
        "font-face-uri",
        "cursor",
    }
)

_URI_ATTRS = frozenset(
    {
        "href",
        "src",
        "srcset",
        "action",
        "formaction",
        "poster",
        "data",
        "codebase",
        "cite",
        "background",
        "ping",
    }
)

_URL_FUNC_ATTRS = frozenset(
    {
        "fill",
        "stroke",
        "filter",
        "clip-path",
        "mask",
        "marker",
        "marker-start",
        "marker-mid",
        "marker-end",
        "cursor",
    }
)

_FRAGMENT_RE = re.compile(r"^#[A-Za-z0-9_][A-Za-z0-9_.:-]{0,255}$")
_RASTER_DATA_URI_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$",
    re.IGNORECASE,
)
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_AT_DANGER_RE = re.compile(r"@\s*(?:import|charset|namespace)\b", re.IGNORECASE)
_CSS_DANGER_TOKENS_RE = re.compile(
    r"(?:expression\s*\(|-moz-binding\s*:|behavior\s*:|javascript\s*:|vbscript\s*:|livescript\s*:|file\s*:|(?:(?:-webkit-)?image-set|src)\s*\(|(?<![A-Za-z0-9_-])image\s*\()",
    re.IGNORECASE,
)
_CSS_URL_START_RE = re.compile(r"(?<![A-Za-z0-9_-])url\s*\(", re.IGNORECASE)
_SVG_OPEN_TAG_RE = re.compile(r"<(?:[A-Za-z_][A-Za-z0-9_.-]*:)?svg(?=[\s/>])", re.IGNORECASE)
_SVG_CLOSE_TAG_RE = re.compile(r"</(?:[A-Za-z_][A-Za-z0-9_.-]*:)?svg\s*>", re.IGNORECASE)
_CODE_FENCE_OPEN_RE = re.compile(r"^```[a-zA-Z0-9_-]*[ \t]*(?:\r?\n)?")
_XML_LENGTH_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(px|pt|pc|mm|cm|in|%)?\s*$",
    re.IGNORECASE,
)
_UNIT_TO_PX = {
    "": 1.0,
    "px": 1.0,
    "pt": 96.0 / 72.0,
    "pc": 16.0,
    "mm": 96.0 / 25.4,
    "cm": 96.0 / 2.54,
    "in": 96.0,
}


def _split_tag(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        end = tag.find("}")
        if end > 0:
            return tag[1:end], tag[end + 1 :]
    return "", tag


def _is_valid_xml_char(code: int) -> bool:
    return (
        code in (0x09, 0x0A, 0x0D)
        or (0x20 <= code <= 0xD7FF)
        or (0xE000 <= code <= 0xFFFD)
        or (0x10000 <= code <= 0x10FFFF)
    )


def _strip_illegal_xml_chars(text: str) -> str:
    if all(_is_valid_xml_char(ord(ch)) for ch in text):
        return text
    return "".join(ch for ch in text if _is_valid_xml_char(ord(ch)))


def _strip_css_comments_strict(raw: str) -> str | None:
    """Strip CSS comments to fixed point; reject unterminated comments or backslash escapes."""
    text = raw
    for _ in range(8):
        next_text = _CSS_COMMENT_RE.sub("", text)
        if next_text == text:
            break
        text = next_text
    if "/*" in text or "\\" in text:
        return None
    return _strip_illegal_xml_chars(text)


def _rewrite_css_urls_linear(css: str, *, strict_attr: bool) -> tuple[str | None, int, bool]:
    """Linear-time `url(...)` scanner (immune to ReDoS and EOF unclosed `url(`)."""
    out: list[str] = []
    pos = 0
    length = len(css)
    count = 0
    all_safe = True

    while pos < length:
        match = _CSS_URL_START_RE.search(css, pos)
        if not match:
            out.append(css[pos:])
            break
        out.append(css[pos : match.start()])
        i = match.end()
        while i < length and css[i] in " \t\r\n\f":
            i += 1
        if i >= length:
            return None, count, False

        inner = ""
        if css[i] in ("'", '"'):
            quote = css[i]
            i += 1
            start_str = i
            end_quote = css.find(quote, start_str)
            if end_quote == -1:
                return None, count, False
            inner = css[start_str:end_quote].strip()
            i = end_quote + 1
            while i < length and css[i] in " \t\r\n\f":
                i += 1
            if i >= length or css[i] != ")":
                return None, count, False
            end_paren = i
        else:
            end_paren = css.find(")", i)
            if end_paren == -1:
                return None, count, False
            inner = css[i:end_paren].strip()
            if any(ch in inner for ch in ("'", '"', "(")):
                return None, count, False

        count += 1
        if _FRAGMENT_RE.fullmatch(inner):
            out.append(f"url({inner})")
        else:
            all_safe = False
            if strict_attr:
                return None, count, False
            out.append("none")
        pos = end_paren + 1

    return "".join(out), count, all_safe


def _sanitize_css_text(raw: str) -> str:
    if not raw or not raw.strip():
        return ""
    cleaned = _strip_css_comments_strict(raw)
    if cleaned is None:
        return ""
    if _CSS_AT_DANGER_RE.search(cleaned) or _CSS_DANGER_TOKENS_RE.search(cleaned):
        return ""

    sanitized, _count, _all_safe = _rewrite_css_urls_linear(cleaned, strict_attr=False)
    if sanitized is None:
        return ""
    if _CSS_DANGER_TOKENS_RE.search(sanitized):
        return ""
    return sanitized.strip()


def _sanitize_url_attr_value(value: str) -> str | None:
    stripped = value.strip()
    if not stripped:
        return None
    normalized = _strip_css_comments_strict(stripped)
    if normalized is None:
        return None
    if _CSS_DANGER_TOKENS_RE.search(normalized):
        return None
    if not _CSS_URL_START_RE.search(normalized):
        return normalized.strip()

    rewritten, count, all_safe = _rewrite_css_urls_linear(normalized, strict_attr=True)
    if rewritten is None or not all_safe or count == 0:
        return None
    return rewritten.strip()


def _sanitize_uri(tag_local: str, raw_value: str) -> str | None:
    value = raw_value.strip()
    if not value:
        return None
    if _FRAGMENT_RE.fullmatch(value):
        return value
    if tag_local == "image" and value.lower().startswith("data:image/"):
        # Allow standard RFC 2045 line-wrapped base64 data URIs on <image>, then emit compact base64.
        compact = re.sub(r"[ \t\r\n]+", "", value)
        if _RASTER_DATA_URI_RE.fullmatch(compact):
            return compact
    return None


def _parse_svg_length(raw: str | None) -> float | None:
    if not isinstance(raw, str):
        return None
    match = _XML_LENGTH_RE.fullmatch(raw)
    if not match:
        return None
    unit = (match.group(2) or "").lower()
    if unit == "%":
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    px = value * _UNIT_TO_PX.get(unit, 1.0)
    return px if math.isfinite(px) and px > 0 else None


def _parse_viewbox(raw: str | None) -> tuple[float, float, float, float] | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    parts = [p for p in re.split(r"[\s,]+", raw.strip()) if p]
    if len(parts) != 4:
        return None
    try:
        min_x, min_y, vb_w, vb_h = (float(p) for p in parts)
    except ValueError:
        return None
    if not all(math.isfinite(v) for v in (min_x, min_y, vb_w, vb_h)):
        return None
    if vb_w <= 0 or vb_h <= 0:
        return None
    return min_x, min_y, vb_w, vb_h


def _format_num(value: float, *, positive: bool = False) -> str:
    if not math.isfinite(value):
        return "1" if positive else "0"
    if value == 0.0:
        return "0"
    if abs(value) < 1e-4:
        return f"{value:.6g}"
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    formatted = f"{value:.4f}".rstrip("0").rstrip(".")
    if positive and formatted in ("0", "-0", ""):
        return f"{value:.6g}"
    return formatted


def _clamp_dimensions(width_px: float, height_px: float) -> tuple[int, int]:
    if not (math.isfinite(width_px) and math.isfinite(height_px) and width_px > 0 and height_px > 0):
        return DEFAULT_SVG_WIDTH, DEFAULT_SVG_HEIGHT
    max_side = max(width_px, height_px)
    if max_side > MAX_IMAGE_EDGE:
        if width_px >= height_px:
            ratio = height_px / width_px
            int_w = MAX_IMAGE_EDGE
            int_h = max(1, min(MAX_IMAGE_EDGE, int(round(MAX_IMAGE_EDGE * ratio))))
        else:
            ratio = width_px / height_px
            int_h = MAX_IMAGE_EDGE
            int_w = max(1, min(MAX_IMAGE_EDGE, int(round(MAX_IMAGE_EDGE * ratio))))
        return int_w, int_h
    int_w = max(1, min(MAX_IMAGE_EDGE, int(round(width_px))))
    int_h = max(1, min(MAX_IMAGE_EDGE, int(round(height_px))))
    return int_w, int_h


def _normalize_dimensions(root: ET.Element) -> tuple[int, int]:
    width_px = _parse_svg_length(root.attrib.get("width"))
    height_px = _parse_svg_length(root.attrib.get("height"))
    viewbox = _parse_viewbox(root.attrib.get("viewBox"))

    if width_px is None and height_px is None:
        if viewbox is not None:
            width_px, height_px = viewbox[2], viewbox[3]
        else:
            width_px, height_px = float(DEFAULT_SVG_WIDTH), float(DEFAULT_SVG_HEIGHT)
    elif width_px is None and height_px is not None:
        if viewbox is not None:
            aspect = viewbox[2] / viewbox[3]
            if not math.isfinite(aspect) or aspect <= 0:
                aspect = 1.0
            scaled_h = min(height_px, float(MAX_IMAGE_EDGE))
            width_px = scaled_h * aspect if math.isfinite(scaled_h * aspect) else float(MAX_IMAGE_EDGE)
            height_px = scaled_h
        else:
            width_px = height_px
    elif height_px is None and width_px is not None:
        if viewbox is not None:
            inv_aspect = viewbox[3] / viewbox[2]
            if not math.isfinite(inv_aspect) or inv_aspect <= 0:
                inv_aspect = 1.0
            scaled_w = min(width_px, float(MAX_IMAGE_EDGE))
            height_px = scaled_w * inv_aspect if math.isfinite(scaled_w * inv_aspect) else float(MAX_IMAGE_EDGE)
            width_px = scaled_w
        else:
            height_px = width_px

    assert width_px is not None and height_px is not None
    int_w, int_h = _clamp_dimensions(width_px, height_px)

    if viewbox is None:
        vb_w = width_px if (math.isfinite(width_px) and width_px <= MAX_IMAGE_EDGE) else float(int_w)
        vb_h = height_px if (math.isfinite(height_px) and height_px <= MAX_IMAGE_EDGE) else float(int_h)
        root.set("viewBox", f"0 0 {_format_num(vb_w, positive=True)} {_format_num(vb_h, positive=True)}")
    else:
        root.set(
            "viewBox",
            f"{_format_num(viewbox[0])} {_format_num(viewbox[1])} {_format_num(viewbox[2], positive=True)} {_format_num(viewbox[3], positive=True)}",
        )

    root.set("width", str(int_w))
    root.set("height", str(int_h))
    return int_w, int_h


def _parse_xml_strict(text: str, *, allow_xlink_retry: bool = True) -> ET.Element:
    builder = ET.TreeBuilder()
    # Explicitly force UTF-8 so `<?xml encoding="ISO-8859-1"?>` cannot corrupt already-decoded UTF-8 text.
    parser = expat.ParserCreate("utf-8", "}")
    parser.buffer_text = True
    element_count = 0
    depth = 0

    def _forbid_dtd(*_args, **_kwargs) -> None:
        raise ValueError("SVG 不允许包含 DOCTYPE、XML 实体或外部引用")

    def _check_pi(target: str, _data: str) -> None:
        if target.lower() == "xml-stylesheet":
            raise ValueError("SVG 不允许包含 <?xml-stylesheet?> 处理指令")

    def _fix_name(name: str) -> str:
        sep = name.find("}")
        if sep != -1:
            return "{" + name[:sep] + "}" + name[sep + 1 :]
        return name

    def _start(name: str, attrs: dict[str, str]) -> None:
        nonlocal element_count, depth
        depth += 1
        if depth > MAX_SVG_DEPTH + 1:
            raise ValueError(f"SVG 嵌套深度超过上限（{MAX_SVG_DEPTH}）")
        element_count += 1
        if element_count > MAX_SVG_ELEMENTS:
            raise ValueError(f"SVG 元素数量超过上限（{MAX_SVG_ELEMENTS}）")
        fixed_attrs = {_fix_name(k): v for k, v in attrs.items()}
        builder.start(_fix_name(name), fixed_attrs)

    def _end(name: str) -> None:
        nonlocal depth
        depth = max(0, depth - 1)
        builder.end(_fix_name(name))

    parser.StartDoctypeDeclHandler = _forbid_dtd
    parser.EntityDeclHandler = _forbid_dtd
    parser.UnparsedEntityDeclHandler = _forbid_dtd
    parser.NotationDeclHandler = _forbid_dtd
    parser.ExternalEntityRefHandler = lambda *_a, **_kw: (_forbid_dtd() or 0)
    parser.SkippedEntityHandler = _forbid_dtd
    parser.ProcessingInstructionHandler = _check_pi
    parser.StartElementHandler = _start
    parser.EndElementHandler = _end
    parser.CharacterDataHandler = builder.data

    try:
        parser.Parse(text.encode("utf-8"), True)
        root = builder.close()
    except ValueError:
        raise
    except expat.ExpatError as exc:
        if (
            allow_xlink_retry
            and "unbound prefix" in str(exc).lower()
            and "xlink:" in text
            and "xmlns:xlink" not in text
        ):
            open_match = _SVG_OPEN_TAG_RE.search(text)
            if open_match:
                patched = (
                    text[: open_match.end()]
                    + f' xmlns:xlink="{XLINK_NS}"'
                    + text[open_match.end() :]
                )
                return _parse_xml_strict(patched, allow_xlink_retry=False)
        raise ValueError(f"SVG XML 语法无效: {exc}") from exc
    if root is None:
        raise ValueError("SVG 根节点无效")
    return root


def _validate_use_expansion_budget(root: ET.Element) -> None:
    """Reject cyclic or exponential `<use href="#id">` DAG bombs iteratively in O(V+E) time without recursion overflow."""
    id_map: dict[str, ET.Element] = {}
    for elem in root.iter():
        el_id = elem.attrib.get("id") or elem.attrib.get(f"{{{XML_NS}}}id")
        if el_id and el_id not in id_map:
            id_map[el_id] = elem

    memo: dict[int, int] = {}
    visiting: set[int] = set()
    # Explicit post-order DFS stack: (element, expanded_flag)
    stack: list[tuple[ET.Element, bool]] = [(root, False)]

    while stack:
        elem, done = stack.pop()
        key = id(elem)
        if not done:
            if key in memo:
                continue
            if key in visiting:
                raise ValueError("SVG 包含循环 <use> 引用")
            visiting.add(key)
            stack.append((elem, True))
            for child in reversed(list(elem)):
                if id(child) in visiting:
                    raise ValueError("SVG 包含循环 <use> 引用")
                if id(child) not in memo:
                    stack.append((child, False))
            _ns, local = _split_tag(elem.tag)
            if local.lower() == "use":
                ref = elem.attrib.get("href") or elem.attrib.get(f"{{{XLINK_NS}}}href")
                if ref and ref.startswith("#"):
                    target = id_map.get(ref[1:])
                    if target is not None:
                        if id(target) in visiting:
                            raise ValueError("SVG 包含循环 <use> 引用")
                        if id(target) not in memo:
                            stack.append((target, False))
        else:
            visiting.discard(key)
            if key in memo:
                continue
            total = 1
            for child in elem:
                total += memo.get(id(child), 1)
                if total > MAX_SVG_ELEMENTS:
                    raise ValueError(f"SVG <use> 展开节点数量超过上限（{MAX_SVG_ELEMENTS}）")
            _ns, local = _split_tag(elem.tag)
            if local.lower() == "use":
                ref = elem.attrib.get("href") or elem.attrib.get(f"{{{XLINK_NS}}}href")
                if ref and ref.startswith("#"):
                    target = id_map.get(ref[1:])
                    if target is not None:
                        total += memo.get(id(target), 1)
                        if total > MAX_SVG_ELEMENTS:
                            raise ValueError(f"SVG <use> 展开节点数量超过上限（{MAX_SVG_ELEMENTS}）")
            memo[key] = total


def extract_svg_from_text(text: str) -> str:
    """Extract a single `<svg>...</svg>` document from raw text or fenced markdown in linear time."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("SVG 文本内容为空")
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = _CODE_FENCE_OPEN_RE.sub("", candidate, count=1)
        if candidate.endswith("```"):
            candidate = candidate[:-3].rstrip()
        candidate = candidate.strip()
    open_match = _SVG_OPEN_TAG_RE.search(candidate)
    if not open_match:
        raise ValueError("未找到有效的 <svg>...</svg> 内容")
    close_end = -1
    for close_match in _SVG_CLOSE_TAG_RE.finditer(candidate, open_match.start()):
        close_end = close_match.end()
    if close_end <= open_match.start():
        raise ValueError("未找到有效的 <svg>...</svg> 内容")
    return candidate[open_match.start() : close_end]


def sanitize_svg_bytes(raw: bytes | bytearray | memoryview) -> tuple[bytes, int, int]:
    """Validate and sanitize SVG bytes, returning `(sanitized_utf8, width, height)`."""
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ValueError("SVG 数据必须是字节流")
    data = bytes(raw) if not isinstance(raw, bytes) else raw
    if not data:
        raise ValueError("SVG 数据为空")
    if len(data) > MAX_SVG_BYTES:
        raise ValueError(f"SVG 体积超出上限（{MAX_SVG_BYTES // (1024 * 1024)} MB）")
    if b"\x00" in data:
        raise ValueError("SVG 包含非法空字节")

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("SVG 必须是有效的 UTF-8 文本") from exc

    if text.startswith("\ufeff"):
        text = text[1:]
    text = text.strip()
    if not text:
        raise ValueError("SVG 数据为空")

    root = _parse_xml_strict(text)
    root_ns, root_local = _split_tag(root.tag)
    if root_local.lower() != "svg" or root_ns not in {"", SVG_NS}:
        raise ValueError("SVG 根节点必须是 <svg>")

    element_count = 0

    def _sanitize_element(elem: ET.Element, depth: int) -> ET.Element | None:
        nonlocal element_count
        if depth > MAX_SVG_DEPTH:
            raise ValueError(f"SVG 嵌套深度超过上限（{MAX_SVG_DEPTH}）")
        element_count += 1
        if element_count > MAX_SVG_ELEMENTS:
            raise ValueError(f"SVG 元素数量超过上限（{MAX_SVG_ELEMENTS}）")

        ns, local = _split_tag(elem.tag)
        local_lower = local.lower()
        if ns not in {"", SVG_NS}:
            return None
        if local_lower in _BLOCKED_ELEMENTS:
            return None

        # Normalize SVG namespace so serialized output always carries clean default xmlns.
        elem.tag = f"{{{SVG_NS}}}{local}"

        # Filter & sanitize attributes.
        cleaned_attrs: dict[str, str] = {}
        for attr_key, attr_val in list(elem.attrib.items()):
            attr_ns, attr_local = _split_tag(attr_key)
            attr_lower = attr_local.lower()
            if attr_ns not in _ALLOWED_NAMESPACES:
                continue
            if attr_ns == XML_NS and attr_lower not in _ALLOWED_XML_ATTRS:
                continue
            if attr_ns == XLINK_NS and attr_lower in _BLOCKED_XLINK_ATTRS:
                continue
            if attr_lower.startswith("on"):
                continue
            if attr_lower in _URI_ATTRS:
                safe_uri = _sanitize_uri(local_lower, attr_val)
                if safe_uri is None:
                    continue
                canonical_key = f"{{{XLINK_NS}}}href" if (attr_ns == XLINK_NS and attr_lower == "href") else attr_key
                cleaned_attrs[canonical_key] = safe_uri
                continue
            if attr_lower == "style":
                safe_style = _sanitize_css_text(attr_val)
                if safe_style:
                    cleaned_attrs[attr_key] = safe_style
                continue
            if attr_lower in _URL_FUNC_ATTRS:
                safe_val = _sanitize_url_attr_value(attr_val)
                if safe_val is not None:
                    cleaned_attrs[attr_key] = safe_val
                continue
            cleaned_attrs[attr_key] = _strip_illegal_xml_chars(attr_val)

        elem.attrib.clear()
        elem.attrib.update(cleaned_attrs)

        if local_lower == "style":
            safe_css = _sanitize_css_text("".join(elem.itertext()))
            elem.clear()
            elem.attrib.update(cleaned_attrs)
            if not safe_css:
                return None
            elem.text = safe_css
            return elem

        if elem.text:
            elem.text = _strip_illegal_xml_chars(elem.text)

        kept_children: list[ET.Element] = []
        for child in list(elem):
            sanitized_child = _sanitize_element(child, depth + 1)
            if sanitized_child is not None:
                if sanitized_child.tail:
                    sanitized_child.tail = _strip_illegal_xml_chars(sanitized_child.tail)
                kept_children.append(sanitized_child)
        elem[:] = kept_children
        return elem

    sanitized_root = _sanitize_element(root, 0)
    if sanitized_root is None:
        raise ValueError("SVG 根节点无效")

    _validate_use_expansion_budget(sanitized_root)
    width, height = _normalize_dimensions(sanitized_root)
    serialized = ET.tostring(sanitized_root, encoding="utf-8", xml_declaration=False)
    if len(serialized) > MAX_SVG_BYTES:
        raise ValueError(f"净化后的 SVG 体积超出上限（{MAX_SVG_BYTES // (1024 * 1024)} MB）")
    return serialized, width, height
