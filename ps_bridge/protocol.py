"""Shared protocol constants and strict validators for Henji Bridge v1."""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

PROTOCOL_VERSION = 1
BRIDGE_PROTOCOL = f"henji-bridge-v{PROTOCOL_VERSION}"

PREFIX = "/henjicc/ps"

HEADER_FORMAT = "X-Henjicc-Format"
HEADER_WIDTH = "X-Henjicc-Width"
HEADER_HEIGHT = "X-Henjicc-Height"
HEADER_SHA256 = "X-Henjicc-Sha256"
HEADER_INPUT_PATH = "X-Henjicc-Input-Path"

MAX_BLOB_BYTES = 64 * 1024 * 1024
MAX_SVG_BYTES = 16 * 1024 * 1024
MAX_WORKFLOW_BYTES = 2 * 1024 * 1024
MAX_IMAGE_EDGE = 16384
MAX_IMAGE_PIXELS = 32 * 1024 * 1024
MAX_WORKFLOW_COUNT = 200
MAX_PROMPT_ID_LENGTH = 128

RAW_FORMATS: dict[str, int] = {
    "raw-rgba8": 4,
    "raw-rgb8": 3,
    "raw-gray8": 1,
}

WORKFLOW_CATEGORIES = frozenset({
    "edit",
    "generate",
    "erase",
    "upscale",
    "outpaint",
    "layer_decomposition",
    "tool",
})

BINDING_SOURCES = frozenset({"auto", "custom", "contract_nodes"})

OUTPUT_ROLES = (
    "edit_result",
    "generated_layer",
    "rgba_cutout",
    "ps_mask",
    "ps_selection",
    "layer_stack",
    "svg_vector",
)
OUTPUT_ROLE_SET = frozenset(OUTPUT_ROLES)

LAYER_ORDER_MODES = (
    "bottom_to_top",
    "top_to_bottom",
)
LAYER_ORDER_SET = frozenset(LAYER_ORDER_MODES)

BLEND_MODES = (
    "normal",
    "multiply",
    "screen",
    "overlay",
    "softLight",
    "hardLight",
    "colorDodge",
    "linearDodge",
    "colorBurn",
    "linearBurn",
    "darken",
    "lighten",
    "difference",
    "exclusion",
    "hue",
    "saturation",
    "color",
    "luminosity",
)
BLEND_MODE_SET = frozenset(BLEND_MODES)

POST_PROCESS_MODES = (
    "auto",
    "align_and_blend",
    "pixel_exact",
    "raw",
)
POST_PROCESS_SET = frozenset(POST_PROCESS_MODES)

PARAM_TYPES = frozenset({"picker", "segments", "slider", "toggle", "textfield", "number", "lora_stack"})
LORA_STACK_FORMATS = frozenset({"comfy_group", "rgthree"})

WORKFLOW_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def validate_workflow_id(workflow_id: Any) -> str:
    if not isinstance(workflow_id, str) or not WORKFLOW_ID_RE.fullmatch(workflow_id):
        raise ValueError("工作流 ID 无效（仅允许字母、数字、下划线和连字符，长度 1-80）")
    return workflow_id


def validate_sha256(digest: Any) -> str:
    if not isinstance(digest, str):
        raise ValueError("SHA-256 摘要无效")
    lowered = digest.strip().lower()
    if not SHA256_RE.fullmatch(lowered):
        raise ValueError("SHA-256 摘要格式无效")
    return lowered


def validate_prompt_id(prompt_id: Any) -> str:
    if not isinstance(prompt_id, str) or not prompt_id or not prompt_id.strip():
        raise ValueError("任务 prompt_id 不能为空")
    if len(prompt_id) > MAX_PROMPT_ID_LENGTH:
        raise ValueError(f"任务 prompt_id 长度不能超过 {MAX_PROMPT_ID_LENGTH}")
    for ch in prompt_id:
        code = ord(ch)
        if ch in ("/", "\\") or code < 0x20 or 0x7F <= code <= 0x9F:
            raise ValueError("任务 prompt_id 包含非法控制字符或路径分隔符")
    return prompt_id


def canonical_content_hash(prompt: dict[str, Any], binding: dict[str, Any]) -> str:
    payload = json.dumps(
        {"prompt": prompt, "binding": binding},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def validate_workflow_package(data: Any) -> dict[str, Any]:
    """Validate and normalize a HenjiWorkflowPackage payload."""
    if not isinstance(data, dict):
        raise ValueError("工作流包必须是 JSON 对象")

    if data.get("schemaVersion") != PROTOCOL_VERSION:
        raise ValueError(f"不支持的协议版本: {data.get('schemaVersion')}")

    workflow_id = validate_workflow_id(data.get("id"))
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("工作流名称无效（1-120 字符）")

    category = data.get("category")
    if category not in WORKFLOW_CATEGORIES:
        raise ValueError(f"不支持的工作流分类: {category}")

    raw_supported_modes = data.get("supportedModes")
    supported_modes: list[str] | None = None
    if raw_supported_modes is not None:
        if (
            not isinstance(raw_supported_modes, list)
            or not all(isinstance(mode, str) and mode in WORKFLOW_CATEGORIES for mode in raw_supported_modes)
        ):
            raise ValueError("supportedModes 必须是由合法工作流分类组成的数组")
        deduped_modes = list(dict.fromkeys(raw_supported_modes))
        if deduped_modes:
            supported_modes = deduped_modes

    binding_source = data.get("bindingSource", "auto")
    if binding_source not in BINDING_SOURCES:
        raise ValueError(f"不支持的绑定来源: {binding_source}")

    prompt = data.get("prompt")
    if not isinstance(prompt, dict) or not prompt:
        raise ValueError("工作流 prompt 不能为空且必须是 API Prompt 对象")
    for node_id, node in prompt.items():
        if not isinstance(node_id, str) or not isinstance(node, dict):
            raise ValueError("prompt 节点结构无效")
        if not isinstance(node.get("class_type"), str) or not node["class_type"]:
            raise ValueError(f"节点 {node_id} 缺少 class_type")
        if not isinstance(node.get("inputs"), dict):
            raise ValueError(f"节点 {node_id} 缺少 inputs 对象")

    binding = data.get("binding")
    if not isinstance(binding, dict):
        raise ValueError("工作流缺少 binding 对象")
    if not isinstance(binding.get("inputs"), dict):
        raise ValueError("binding.inputs 必须是对象")
    params = binding.get("params")
    if not isinstance(params, list):
        raise ValueError("binding.params 必须是数组")
    for param in params:
        if not isinstance(param, dict):
            raise ValueError("binding.params 条目必须是对象")
        param_type = param.get("type")
        if param_type not in PARAM_TYPES:
            raise ValueError(f"不支持的参数控件类型: {param_type}")
        if param.get("placement") not in {"primary", "advanced"}:
            raise ValueError(f"不支持的参数位置: {param.get('placement')}")
        param_format = param.get("format")
        if param_type == "lora_stack":
            if param_format not in LORA_STACK_FORMATS:
                raise ValueError(f"不支持的 lora_stack 格式: {param_format}")
            default_val = param.get("defaultValue")
            if default_val is not None:
                if not isinstance(default_val, str):
                    raise ValueError("lora_stack 的 defaultValue 必须是 JSON 字符串")
                try:
                    parsed_items = json.loads(default_val)
                except json.JSONDecodeError as err:
                    raise ValueError(f"lora_stack 的 defaultValue 不是合法 JSON: {err}") from err
                if not isinstance(parsed_items, list):
                    raise ValueError("lora_stack 的 defaultValue 必须是 JSON 数组")
                for item in parsed_items:
                    if not isinstance(item, dict):
                        raise ValueError("lora_stack 数组项必须是对象")
                    if not isinstance(item.get("name"), str):
                        raise ValueError("lora_stack 数组项缺少字符串字段 name")
                    strength = item.get("strength")
                    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not math.isfinite(strength):
                        raise ValueError("lora_stack 数组项的 strength 必须是有限数值")
                    if type(item.get("enabled")) is not bool:
                        raise ValueError("lora_stack 数组项的 enabled 必须是布尔值")
        elif param_format is not None and param_format not in LORA_STACK_FORMATS:
            raise ValueError(f"不支持的参数格式: {param_format}")

        max_items = param.get("maxItems")
        if max_items is not None and (type(max_items) is not int or max_items < 1):
            raise ValueError("参数 maxItems 必须是正整数")

        min_val = param.get("min")
        max_val = param.get("max")
        step_val = param.get("step")
        if min_val is not None and (isinstance(min_val, bool) or not isinstance(min_val, (int, float)) or not math.isfinite(min_val)):
            raise ValueError("参数 min 必须是有限数值")
        if max_val is not None and (isinstance(max_val, bool) or not isinstance(max_val, (int, float)) or not math.isfinite(max_val)):
            raise ValueError("参数 max 必须是有限数值")
        if min_val is not None and max_val is not None and min_val >= max_val:
            raise ValueError("参数 min 必须小于 max")
        if step_val is not None and (isinstance(step_val, bool) or not isinstance(step_val, (int, float)) or not math.isfinite(step_val) or step_val <= 0):
            raise ValueError("参数 step 必须是正的有限数值")
    outputs = binding.get("outputs")
    if not isinstance(outputs, list):
        raise ValueError("binding.outputs 必须是数组")
    for out in outputs:
        if not isinstance(out, dict):
            raise ValueError("binding.outputs 条目必须是对象")
        if not isinstance(out.get("nodeId"), str) or not out["nodeId"]:
            raise ValueError("输出绑定缺少 nodeId")
        if out.get("role") not in OUTPUT_ROLE_SET:
            raise ValueError(f"不支持的输出角色: {out.get('role')}")
        if "blendMode" in out and out["blendMode"] is not None and out["blendMode"] not in BLEND_MODE_SET:
            raise ValueError(f"不支持的混合模式: {out['blendMode']}")
        if "postProcess" in out and out["postProcess"] is not None and out["postProcess"] not in POST_PROCESS_SET:
            raise ValueError(f"不支持的后处理模式: {out['postProcess']}")

    ui_workflow = data.get("uiWorkflow")
    if ui_workflow is not None and not isinstance(ui_workflow, dict):
        raise ValueError("uiWorkflow 必须是对象或 null")

    requirements = data.get("requirements")
    if not isinstance(requirements, dict):
        requirements = {"nodeClasses": [], "modelRefs": []}
    node_classes = requirements.get("nodeClasses", [])
    model_refs = requirements.get("modelRefs", [])
    if not isinstance(node_classes, list) or not all(isinstance(c, str) for c in node_classes):
        raise ValueError("requirements.nodeClasses 必须是字符串数组")
    if not isinstance(model_refs, list):
        raise ValueError("requirements.modelRefs 必须是数组")

    revision = data.get("revision", 1)
    if type(revision) is not int or revision < 1:
        raise ValueError("revision 必须是正整数")

    updated_at = data.get("updatedAt")
    if not isinstance(updated_at, str) or not updated_at:
        raise ValueError("updatedAt 必须是非空时间字符串")

    computed_hash = canonical_content_hash(prompt, binding)
    pkg: dict[str, Any] = {
        "schemaVersion": PROTOCOL_VERSION,
        "id": workflow_id,
        "name": name.strip(),
        "revision": revision,
        "updatedAt": updated_at,
        "contentHash": data.get("contentHash") if isinstance(data.get("contentHash"), str) and SHA256_RE.fullmatch(data["contentHash"]) else computed_hash,
        "category": category,
        "bindingSource": binding_source,
        "prompt": prompt,
        "uiWorkflow": ui_workflow,
        "binding": binding,
        "requirements": {
            "nodeClasses": sorted(set(node_classes)),
            "modelRefs": model_refs,
        },
    }
    if supported_modes is not None:
        pkg["supportedModes"] = supported_modes
    return pkg


def workflow_summary(pkg: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "id": pkg["id"],
        "name": pkg["name"],
        "revision": pkg["revision"],
        "updatedAt": pkg["updatedAt"],
        "contentHash": pkg["contentHash"],
        "category": pkg["category"],
        "bindingSource": pkg["bindingSource"],
    }
    if isinstance(pkg.get("supportedModes"), list) and pkg["supportedModes"]:
        summary["supportedModes"] = list(pkg["supportedModes"])
    return summary
