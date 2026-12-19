"""Preflight validator for Henji Bridge workflow nodes and model references."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import re
from typing import Any

from ..image.vram_budget import estimate_prompt_vram_budget

_MODEL_TOKEN_RE = re.compile(r"[a-z0-9]+")
_ALPHA_NUM_SPLIT_RE = re.compile(r"[a-z]+|\d+")
_DOTTED_VERSION_RE = re.compile(r"\d+(?:\.\d+)+")
_PARAM_SCALE_RE = re.compile(r"^\d+b$")
_GENERIC_MODEL_TOKENS = frozenset({"safetensors", "ckpt", "pt", "pth", "bin", "gguf", "onnx", "model"})
_ARCH_GUARD_TOKENS = frozenset({"vl", "small", "layered", "lora", "vae", "magic", "audio", "video"})
_MAX_AVAILABLE_OPTIONS = 50


def _extract_combo_options_from_v1_inputs(input_types: Any) -> dict[str, list[str]]:
    """Extract combo option lists from V1 INPUT_TYPES() or object_info['input']."""
    if not isinstance(input_types, Mapping):
        return {}
    combo_map: dict[str, list[str]] = {}
    for section_name in ("required", "optional"):
        section = input_types.get(section_name)
        if not isinstance(section, Mapping):
            continue
        for field_name, spec in section.items():
            if not isinstance(field_name, str):
                continue
            if not isinstance(spec, (list, tuple)) or len(spec) == 0:
                continue
            first = spec[0]
            if isinstance(first, (list, tuple)):
                combo_map[field_name] = [opt for opt in first if isinstance(opt, str)]
                continue
            if len(spec) >= 2 and isinstance(spec[1], Mapping):
                raw_opts = spec[1].get("options")
                if isinstance(raw_opts, (list, tuple)):
                    combo_map[field_name] = [opt for opt in raw_opts if isinstance(opt, str)]
    return combo_map


def _extract_combo_options_from_v3_schema(schema: Any) -> dict[str, list[str]]:
    """Extract combo option lists from a V3 io.Schema returned by define_schema()."""
    if schema is None:
        return {}
    inputs = getattr(schema, "inputs", None)
    if inputs is None and isinstance(schema, Mapping):
        inputs = schema.get("inputs")
    if not isinstance(inputs, (list, tuple)):
        return {}

    combo_map: dict[str, list[str]] = {}
    for inp in inputs:
        if isinstance(inp, Mapping):
            field_id = inp.get("id")
            raw_opts = inp.get("options")
        else:
            field_id = getattr(inp, "id", None)
            raw_opts = getattr(inp, "options", None)
            if raw_opts is None and callable(getattr(inp, "as_dict", None)):
                try:
                    inp_dict = inp.as_dict()
                    if isinstance(inp_dict, Mapping):
                        raw_opts = inp_dict.get("options")
                except Exception:
                    raw_opts = None

        if not isinstance(field_id, str) or not field_id:
            continue
        if isinstance(raw_opts, (list, tuple)):
            combo_map[field_id] = [opt for opt in raw_opts if isinstance(opt, str)]
    return combo_map


def _extract_combo_options_for_node(
    class_type: str,
    *,
    object_info_provider: Callable[[str], Any] | Mapping[str, Any] | None,
    node_mappings: Mapping[str, Any],
) -> dict[str, list[str]] | None:
    """Return mapping of field -> combo options for a node class, or None if class unknown."""
    if object_info_provider is not None:
        info = (
            object_info_provider(class_type)
            if callable(object_info_provider)
            else object_info_provider.get(class_type)
        )
        if isinstance(info, Mapping):
            input_block = info.get("input", info)
            return _extract_combo_options_from_v1_inputs(input_block)

    if class_type not in node_mappings:
        return None

    obj_class = node_mappings[class_type]
    if isinstance(obj_class, Mapping):
        return _extract_combo_options_from_v1_inputs(obj_class.get("input", obj_class))

    # V3 io.ComfyNode: inspect define_schema() first.
    define_schema = getattr(obj_class, "define_schema", None)
    if callable(define_schema):
        try:
            schema = define_schema()
            return _extract_combo_options_from_v3_schema(schema)
        except NotImplementedError:
            pass

    # V3 fallback via GET_NODE_INFO_V1().
    get_node_info = getattr(obj_class, "GET_NODE_INFO_V1", None)
    if callable(get_node_info):
        info = get_node_info()
        if isinstance(info, Mapping):
            return _extract_combo_options_from_v1_inputs(info.get("input", info))

    # Legacy V1 node class: INPUT_TYPES().
    input_types_fn = getattr(obj_class, "INPUT_TYPES", None)
    if callable(input_types_fn):
        return _extract_combo_options_from_v1_inputs(input_types_fn())

    return {}


def _normalize_sep(path_value: str) -> str:
    return path_value.replace("\\", "/")


def _basename(path_value: str) -> str:
    return _normalize_sep(path_value).rsplit("/", 1)[-1]


def _model_tokens(path_value: str) -> list[str]:
    base = _basename(path_value).lower()
    stem = base.rsplit(".", 1)[0] if "." in base else base
    tokens: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        if tok and tok not in _GENERIC_MODEL_TOKENS and tok not in seen:
            seen.add(tok)
            tokens.append(tok)

    for ver in _DOTTED_VERSION_RE.findall(stem):
        _add(ver)
    for tok in _MODEL_TOKEN_RE.findall(stem):
        _add(tok)
        parts = _ALPHA_NUM_SPLIT_RE.findall(tok)
        if len(parts) > 1:
            for p in parts:
                _add(p)
            for idx in range(len(parts) - 1):
                _add(parts[idx] + parts[idx + 1])
    return tokens


def _rank_model_options(
    requested: str,
    options: list[str],
    limit: int = _MAX_AVAILABLE_OPTIONS,
) -> list[str]:
    """Sort available loader options by architecture-safe token similarity to `requested`."""
    req_tokens = _model_tokens(requested)
    req_set = set(req_tokens)
    lead_token = req_tokens[0] if req_tokens else ""
    req_ext = _basename(requested).lower().rsplit(".", 1)[-1] if "." in _basename(requested) else ""
    req_scales = {t for t in req_set if _PARAM_SCALE_RE.match(t)}
    req_guards = req_set & _ARCH_GUARD_TOKENS

    deduped = list(dict.fromkeys(opt for opt in options if isinstance(opt, str) and opt))

    def _score(opt: str) -> tuple[int, str]:
        opt_tokens = _model_tokens(opt)
        opt_set = set(opt_tokens)
        overlap = len(req_set & opt_set)
        score = overlap * 10
        if lead_token and lead_token in opt_set:
            score += 20
        # Heavily penalize cross-architecture traps (e.g. qwen3vl vs qwen_3_4b, 4b vs 8b, flux2-vae vs flux2-vae_small).
        opt_guards = opt_set & _ARCH_GUARD_TOKENS
        if req_guards != opt_guards:
            score -= 60 * len(req_guards ^ opt_guards)
        opt_scales = {t for t in opt_set if _PARAM_SCALE_RE.match(t)}
        if req_scales and opt_scales and req_scales != opt_scales:
            score -= 80
        opt_base = _basename(opt).lower()
        opt_ext = opt_base.rsplit(".", 1)[-1] if "." in opt_base else ""
        if req_ext and opt_ext == req_ext:
            score += 2
        return (-score, opt.lower())

    deduped.sort(key=_score)
    return deduped[:limit]


def _resolve_model_option(value: str, options: list[str]) -> tuple[bool, str | None]:
    """Return (matched, remapped_option_or_none)."""
    if value in options:
        return True, None

    norm_requested = _normalize_sep(value)
    sep_matches = [opt for opt in options if _normalize_sep(opt) == norm_requested]
    if sep_matches:
        return True, sep_matches[0]

    req_base = _basename(value)
    base_matches = [opt for opt in options if _basename(opt) == req_base]
    if len(base_matches) == 1:
        return True, base_matches[0]

    return False, None


def run_preflight(
    requirements: Mapping[str, Any] | None,
    *,
    prompt: Mapping[str, Any] | None = None,
    object_info_provider: Callable[[str], Any] | Mapping[str, Any] | None = None,
    node_mappings: Mapping[str, Any] | None = None,
    vram_info: Mapping[str, int] | None = None,
    file_size_resolver: Callable[[str, str, str], int] | None = None,
) -> dict[str, Any]:
    """Validate workflow node classes and model references against installed ComfyUI nodes."""
    if requirements is None:
        requirements = {}
    if not isinstance(requirements, Mapping):
        raise ValueError("requirements 必须是对象")

    node_classes = requirements.get("nodeClasses", [])
    model_refs = requirements.get("modelRefs", [])
    if not isinstance(node_classes, list) or not all(isinstance(c, str) for c in node_classes):
        raise ValueError("requirements.nodeClasses 必须是字符串数组")
    if not isinstance(model_refs, list):
        raise ValueError("requirements.modelRefs 必须是数组")

    if node_mappings is None:
        if isinstance(object_info_provider, Mapping):
            resolved_mappings: Mapping[str, Any] = object_info_provider
        else:
            import nodes

            resolved_mappings = nodes.NODE_CLASS_MAPPINGS
    else:
        resolved_mappings = node_mappings

    missing_nodes: list[str] = []
    seen_missing_nodes: set[str] = set()

    def _is_known_node(cls_name: str) -> bool:
        if cls_name in resolved_mappings:
            return True
        if object_info_provider is not None:
            info = (
                object_info_provider(cls_name)
                if callable(object_info_provider)
                else object_info_provider.get(cls_name)
            )
            if isinstance(info, Mapping):
                return True
        return False

    for cls_name in node_classes:
        if not cls_name:
            continue
        if not _is_known_node(cls_name) and cls_name not in seen_missing_nodes:
            seen_missing_nodes.add(cls_name)
            missing_nodes.append(cls_name)

    combo_cache: dict[str, dict[str, list[str]] | None] = {}
    missing_models: list[dict[str, Any]] = []
    seen_missing_models: set[tuple[str, str, str]] = set()
    path_remaps: dict[str, str] = {}

    for ref in model_refs:
        if not isinstance(ref, Mapping):
            raise ValueError("requirements.modelRefs 条目必须是对象")
        class_type = ref.get("classType")
        field = ref.get("field")
        value = ref.get("value")
        if not isinstance(class_type, str) or not class_type:
            raise ValueError("modelRefs 条目缺少 classType")
        if not isinstance(field, str) or not field:
            raise ValueError("modelRefs 条目缺少 field")
        if not isinstance(value, str) or not value:
            continue

        if class_type not in combo_cache:
            combo_cache[class_type] = _extract_combo_options_for_node(
                class_type,
                object_info_provider=object_info_provider,
                node_mappings=resolved_mappings,
            )

        combo_map = combo_cache[class_type]
        if combo_map is None:
            if class_type not in seen_missing_nodes:
                seen_missing_nodes.add(class_type)
                missing_nodes.append(class_type)
            continue

        if field not in combo_map:
            # Non-combo field (e.g. free-form STRING); cannot validate against a fixed option list.
            continue

        options = combo_map[field]
        matched, remapped = _resolve_model_option(value, options)
        if matched:
            if remapped is not None:
                path_remaps[value] = remapped
        else:
            missing_key = (class_type, field, value)
            if missing_key not in seen_missing_models:
                seen_missing_models.add(missing_key)
                missing_models.append(
                    {
                        "classType": class_type,
                        "field": field,
                        "requested": value,
                        "normalizedMatch": None,
                        "availableOptions": _rank_model_options(value, options),
                    }
                )

    resolved_model_refs: list[dict[str, str]] = []
    for ref in model_refs:
        if not isinstance(ref, Mapping):
            continue
        cls_t = ref.get("classType")
        fld = ref.get("field")
        val = ref.get("value")
        if isinstance(cls_t, str) and isinstance(fld, str) and isinstance(val, str) and val:
            resolved_model_refs.append({
                "classType": cls_t,
                "field": fld,
                "value": path_remaps.get(val, val),
            })

    raw_hints = requirements.get("vramHints")
    vram_hints = raw_hints if isinstance(raw_hints, Mapping) else None
    vram_budget = estimate_prompt_vram_budget(
        prompt=prompt if isinstance(prompt, Mapping) else None,
        model_refs=resolved_model_refs,
        node_classes=node_classes,
        hints=vram_hints,
        vram_info=vram_info,
        file_size_resolver=file_size_resolver,
    )

    return {
        "ok": (not missing_nodes) and (not missing_models),
        "missingNodes": missing_nodes,
        "missingModels": missing_models,
        "pathRemaps": path_remaps,
        "vramBudget": vram_budget,
    }
