/**
 * Pure ESM ComfyUI graph analyzer & override helper for Henji Bridge (PS <-> ComfyUI).
 * Zero browser globals required — runs identically in ComfyUI browser and Node.js tests.
 */

export const PROTOCOL_VERSION = 1;
export const GRAPH_EXTRA_KEY = "henjicc_ps";

export const WORKFLOW_CATEGORIES = Object.freeze([
    "edit",
    "generate",
    "erase",
    "upscale",
    "outpaint",
    "layer_decomposition",
    "tool",
]);

export const OUTPUT_ROLES = Object.freeze([
    "edit_result",
    "generated_layer",
    "rgba_cutout",
    "ps_mask",
    "ps_selection",
    "layer_stack",
    "svg_vector",
]);

export const BLEND_MODES = Object.freeze([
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
]);

export const POST_PROCESS_MODES = Object.freeze([
    "auto",
    "align_and_blend",
    "pixel_exact",
    "raw",
]);

export const PARAM_TYPES = Object.freeze([
    "picker",
    "segments",
    "slider",
    "toggle",
    "textfield",
    "number",
    "lora_stack",
]);

export const WORKFLOW_ID_RE = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/;

const VALID_CATEGORIES = new Set(WORKFLOW_CATEGORIES);
const VALID_OUTPUT_ROLES = new Set(OUTPUT_ROLES);
const VALID_BLEND_MODES = new Set(BLEND_MODES);
const VALID_POST_PROCESS_MODES = new Set(POST_PROCESS_MODES);

const SUPER_OUTPUT_NAMES = [
    "media",
    "prompt",
    "has_images",
    "first_last",
    "preset",
    "primary_image",
    "primary_mask",
    "has_mask",
];

const SUPER_OUTPUT_ALIASES = {
    "Preset size": "preset",
    "Primary image": "primary_image",
    "Primary mask": "primary_mask",
    "Has mask": "has_mask",
};

const MODEL_LOADER_FIELDS = new Set([
    "ckpt_name",
    "unet_name",
    "clip_name",
    "clip_name1",
    "clip_name2",
    "clip_name3",
    "vae_name",
    "lora_name",
    "control_net_name",
    "model_name",
    "style_model_name",
    "clip_vision_name",
    "upscale_model_name",
    "ipadapter_file",
    "bbox_detector",
    "segm_detector",
]);

const INTERNAL_SKIP_PARAM_FIELDS = new Set([
    "filename_prefix",
    "media",
    "upload",
    "control_after_generate",
    "output_mode",
    "layer_name",
    "layer_names",
    "layer_order",
    "svg_text",
    "role_name",
    "save_to_disk",
    "vram_auto",
    "min_megapixels",
]);

const SAMPLER_OR_GUIDER_CLASSES = new Set([
    "KSampler",
    "KSamplerAdvanced",
    "SamplerCustom",
    "SamplerCustomAdvanced",
    "CFGGuider",
    "BasicGuider",
    "DualCFGGuider",
    "FluxGuidance",
    "TextEncodeQwenImageEdit",
    "TextEncodeQwenImageEditPlus",
    "TextEncodeQwenImage21",
    "TextEncodeFibo2",
    "TextEncodeMOSSImageEdit",
    "TextEncodeMingImageEdit",
    "MiniMaxH3ImageConditioning",
    "SenseNovaConditioning",
]);

const DIRECT_PROMPT_ENCODER_CLASSES = new Set([
    "TextEncodeQwenImageEdit",
    "TextEncodeQwenImageEditPlus",
    "TextEncodeQwenImage21",
    "TextEncodeFibo2",
    "TextEncodeMingImageEdit",
    "MiniMaxH3ImageConditioning",
]);

const EMPTY_LATENT_CLASSES = new Set([
    "EmptyLatentImage",
    "EmptySD3LatentImage",
    "EmptyFlux2LatentImage",
    "EmptyHiDreamO1LatentImage",
    "EmptyQwenImageLayeredLatentImage",
    "MiniMaxH3ImageConditioning",
    "EmptyHunyuanLatentVideo",
    "EmptyMochiLatentVideo",
    "EmptyLTXVLatentVideo",
    "EmptyCosmosLatentVideo",
    "EmptyChromaLatentImage",
    "SD3EmptyLatentImage",
]);

const SEED_NODE_FIELDS = {
    KSampler: ["seed"],
    KSamplerAdvanced: ["noise_seed"],
    SamplerCustom: ["noise_seed"],
    RandomNoise: ["noise_seed"],
    Ideogram46MagicPrompt: ["seed"],
    FaceDetailer: ["seed"],
    DetailerForEach: ["seed"],
    UltimateSDUpscale: ["seed"],
    UltimateSDUpscaleNoUpscale: ["seed"],
};

const DENOISE_NODE_CLASSES = new Set([
    "KSampler",
    "KSamplerAdvanced",
    "BasicScheduler",
    "UltimateSDUpscale",
    "UltimateSDUpscaleNoUpscale",
    "FaceDetailer",
    "DetailerForEach",
]);

const LORA_NODE_CLASSES = new Set([
    "LoraLoader",
    "LoraLoaderModelOnly",
]);

const COMFY_LORA_STACK_CLASSES = new Set([
    "LoadLoraModel",
    "LoadLoraTextEncoder",
]);

const RGTHREE_LORA_CLASS = "Power Lora Loader (rgthree)";
const COMFY_LORA_FIELD_RE = /^loras\.(\d+)\.(lora_name|strength|enabled)$/;
const RGTHREE_LORA_FIELD_RE = /^lora_(\d+)$/;

const SVG_SAVE_OUTPUT_CLASSES = new Set([
    "SaveSVGNode",
    "SaveSVG",
]);

const SVG_PREVIEW_OUTPUT_CLASSES = new Set([
    "PreviewSVG",
]);

const SVG_OUTPUT_CLASSES = new Set([
    ...SVG_SAVE_OUTPUT_CLASSES,
    ...SVG_PREVIEW_OUTPUT_CLASSES,
]);

const SAVE_OUTPUT_CLASSES = new Set([
    "SaveImage",
    "SaveImageAdvanced",
    "SaveImageWebsocket",
    "ImageSave",
    ...SVG_SAVE_OUTPUT_CLASSES,
]);

const PREVIEW_OUTPUT_CLASSES = new Set([
    "PreviewImage",
    "MaskPreview",
    ...SVG_PREVIEW_OUTPUT_CLASSES,
]);

const VIDEO_OUTPUT_CLASSES = new Set([
    "SaveVideo",
    "PreviewVideo",
    "SaveWEBM",
    "VHS_VideoCombine",
    "SaveAnimatedPNG",
    "SaveAnimatedWEBP",
    "ADE_AnimateDiffCombine",
    "HenjiccH3VideoOutput",
    "CreateVideo",
]);

const AUDIO_OUTPUT_CLASSES = new Set([
    "SaveAudio",
    "SaveAudioMP3",
    "SaveAudioOpus",
    "SaveAudioFLAC",
    "PreviewAudio",
    "VHS_AudioCombine",
    "HenjiccAudioMix",
]);

const MODEL3D_OUTPUT_CLASSES = new Set([
    "SaveGLB",
    "Save3D",
    "Preview3D",
    "PreviewUI3D",
    "PreviewUI3DAdvanced",
    "SaveMesh",
    "SaveVoxel",
    "SaveSplat",
]);

const VIDEO_OUTPUT_PATTERN =
    /(?:^|_)(?:(?:Save|Preview|Export|Write)(?:Video|Webm|Mp4|Gif|Animated|Movie)|VideoCombine|VideoOutput)(?:$|_)/i;
const AUDIO_OUTPUT_PATTERN =
    /(?:^|_)(?:(?:Save|Preview|Export|Write)(?:Audio|Sound|Music|Wav|Mp3|Flac|Opus)|AudioOutput)(?:$|_)/i;
const MODEL3D_OUTPUT_PATTERN =
    /(?:^|_)(?:(?:Save|Preview|Export|Write)(?:GLB|3D|Mesh|OBJ|PLY|Voxel|Splat)|PreviewUI3D)(?:$|_)/i;

const ALL_VANILLA_OUTPUT_CLASSES = new Set([
    ...SAVE_OUTPUT_CLASSES,
    ...PREVIEW_OUTPUT_CLASSES,
]);

const LAYER_INPUT_CANDIDATE_CLASSES = new Set([
    "LoadImage",
    "LoadImageOutput",
    "LoadImageMask",
]);

const MULTIPLE_OF_32_CLASSES = new Set([
    "Ideogram4Scheduler",
    "Ideogram46MagicPrompt",
    "Ideogram46Snapback",
    "MiniMaxH3ImageConditioning",
    "EmptyHiDreamO1LatentImage",
    "SenseNovaConditioning",
    "HiDreamO1ReferenceImages",
    "ReferenceMultiLatent",
    "TextEncodeFibo2",
    "TextEncodeMOSSImageEdit",
    "MOSSImageControl",
    "TextEncodeMingImageEdit",
    "TextEncodeQwenImage21",
]);

const MULTIPLE_OF_32_MODEL_PATTERN =
    /(?:ideogram[-_ ]?4|minimax[-_ ]?h3|h3[-_ ]?image|sensenova|hidream[-_ ]?o1|moss[-_ ]?image|ming[-_ ]?image|fibo[-_ ]?2|qwen[-_ ]?image[-_ ]?2\.?1|flux[-_ ]?3)/i;

const MULTIPLE_OF_16_CLASSES = new Set([
    "EmptySD3LatentImage",
    "EmptyFlux2LatentImage",
    "FluxGuidance",
    "ModelSamplingFlux",
    "ModelSamplingSD3",
    "ModelSamplingAuraFlow",
    "TextEncodeQwenImageEdit",
    "TextEncodeQwenImageEditPlus",
    "CLIPTextEncodeFlux",
    "CLIPTextEncodeSD3",
    "EmptyChromaLatentImage",
]);

const MULTIPLE_OF_16_MODEL_PATTERN =
    /(?:flux|sd3|qwen|aura|lumina|chroma|hidream|z[-_]?image|wan)/i;

const PRIMITIVE_CLASSES = new Set([
    "PrimitiveString",
    "PrimitiveStringMultiline",
    "PrimitiveInt",
    "PrimitiveFloat",
    "PrimitiveBoolean",
    "PrimitiveNode",
    "INTConstant",
    "FloatConstant",
    "BooleanConstant",
    "StringLiteral",
]);

const MASK_SINK_CLASSES = new Set([
    "SetLatentNoiseMask",
    "GrowMask",
    "FeatherMask",
    "InvertMask",
    "MaskComposite",
    "MaskPreview",
    "DifferentialDiffusion",
    "CropMask",
    "ThresholdMask",
]);

const INPAINT_CLASSES = new Set([
    "VAEEncodeForInpaint",
    "InpaintModelConditioning",
    "SetLatentNoiseMask",
]);

const UPSCALE_CLASSES = new Set([
    "ImageUpscaleWithModel",
    "UpscaleModelLoader",
    "UltimateSDUpscale",
    "UltimateSDUpscaleNoUpscale",
]);

const CUTOUT_OR_MATTING_PATTERN =
    /(?:rmbg|rembg|birefnet|inspyrenet|removebackground|imageremovebackground|joinimagewithalpha|segmentanything|\bsam\b|sam2|matting|cutout)/i;

const REF_IMAGE_CONSUMER_PATTERN =
    /(?:^ipadapter|^stylemodelapply|^controlnetapply|^clipvisionencode|redux)/i;

// FIPS 180-4 SHA-256 constants (pure JS so HTTP LAN & Node work identically)
const SHA256_K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
    0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
    0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
    0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function isPlainObject(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
}

function encodeUtf8(text) {
    const bytes = [];
    for (let i = 0; i < text.length; i += 1) {
        const code = text.charCodeAt(i);
        if (code < 0x80) {
            bytes.push(code);
        } else if (code < 0x800) {
            bytes.push(0xc0 | (code >> 6), 0x80 | (code & 0x3f));
        } else if (code >= 0xd800 && code <= 0xdbff) {
            const next = i + 1 < text.length ? text.charCodeAt(i + 1) : 0;
            if (next >= 0xdc00 && next <= 0xdfff) {
                const cp = 0x10000 + ((code - 0xd800) << 10) + (next - 0xdc00);
                bytes.push(
                    0xf0 | (cp >> 18),
                    0x80 | ((cp >> 12) & 0x3f),
                    0x80 | ((cp >> 6) & 0x3f),
                    0x80 | (cp & 0x3f),
                );
                i += 1;
            } else {
                bytes.push(0xef, 0xbf, 0xbd);
            }
        } else if (code >= 0xdc00 && code <= 0xdfff) {
            bytes.push(0xef, 0xbf, 0xbd);
        } else {
            bytes.push(
                0xe0 | (code >> 12),
                0x80 | ((code >> 6) & 0x3f),
                0x80 | (code & 0x3f),
            );
        }
    }
    return new Uint8Array(bytes);
}

export function sha256Hex(bytes) {
    const byteLen = bytes.byteLength;
    const paddedLen = Math.ceil((byteLen + 9) / 64) * 64;
    const padded = new Uint8Array(paddedLen);
    padded.set(bytes, 0);
    padded[byteLen] = 0x80;

    const bitLen = byteLen * 8;
    const highBits = Math.floor(bitLen / 0x100000000);
    const lowBits = bitLen >>> 0;
    padded[paddedLen - 8] = (highBits >>> 24) & 0xff;
    padded[paddedLen - 7] = (highBits >>> 16) & 0xff;
    padded[paddedLen - 6] = (highBits >>> 8) & 0xff;
    padded[paddedLen - 5] = highBits & 0xff;
    padded[paddedLen - 4] = (lowBits >>> 24) & 0xff;
    padded[paddedLen - 3] = (lowBits >>> 16) & 0xff;
    padded[paddedLen - 2] = (lowBits >>> 8) & 0xff;
    padded[paddedLen - 1] = lowBits & 0xff;

    let h0 = 0x6a09e667;
    let h1 = 0xbb67ae85;
    let h2 = 0x3c6ef372;
    let h3 = 0xa54ff53a;
    let h4 = 0x510e527f;
    let h5 = 0x9b05688c;
    let h6 = 0x1f83d9ab;
    let h7 = 0x5be0cd19;

    const w = new Uint32Array(64);
    for (let offset = 0; offset < paddedLen; offset += 64) {
        for (let i = 0; i < 16; i += 1) {
            const idx = offset + i * 4;
            w[i] = (
                (padded[idx] << 24) |
                (padded[idx + 1] << 16) |
                (padded[idx + 2] << 8) |
                padded[idx + 3]
            ) >>> 0;
        }
        for (let i = 16; i < 64; i += 1) {
            const w15 = w[i - 15];
            const w2 = w[i - 2];
            const s0 = ((w15 >>> 7) | (w15 << 25)) ^ ((w15 >>> 18) | (w15 << 14)) ^ (w15 >>> 3);
            const s1 = ((w2 >>> 17) | (w2 << 15)) ^ ((w2 >>> 19) | (w2 << 13)) ^ (w2 >>> 10);
            w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
        }

        let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
        for (let i = 0; i < 64; i += 1) {
            const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
            const ch = (e & f) ^ (~e & g);
            const temp1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
            const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
            const maj = (a & b) ^ (a & c) ^ (b & c);
            const temp2 = (S0 + maj) >>> 0;

            h = g; g = f; f = e;
            e = (d + temp1) >>> 0;
            d = c; c = b; b = a;
            a = (temp1 + temp2) >>> 0;
        }

        h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
        h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0;
    }

    return [h0, h1, h2, h3, h4, h5, h6, h7]
        .map(word => word.toString(16).padStart(8, "0"))
        .join("");
}

/**
 * Deterministic canonical JSON matching Python's
 * `json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`.
 */
export function canonicalJsonStringify(value) {
    if (value === null || value === undefined) return "null";
    const type = typeof value;
    if (type === "boolean") return value ? "true" : "false";
    if (type === "number") {
        if (!Number.isFinite(value)) return "null";
        return Object.is(value, -0) ? "0" : JSON.stringify(value);
    }
    if (type === "string") return JSON.stringify(value);
    if (Array.isArray(value)) {
        return `[${value.map(item => canonicalJsonStringify(item)).join(",")}]`;
    }
    if (type === "object") {
        const keys = Object.keys(value)
            .filter(key => value[key] !== undefined)
            .sort();
        return `{${keys.map(key => `${JSON.stringify(key)}:${canonicalJsonStringify(value[key])}`).join(",")}}`;
    }
    return "null";
}

export function canonicalContentHash(prompt, binding) {
    return sha256Hex(encodeUtf8(canonicalJsonStringify({ prompt, binding })));
}

export function isUiWorkflowJson(data) {
    return isPlainObject(data) && Array.isArray(data.nodes) && Array.isArray(data.links);
}

export function isComfyApiPrompt(data) {
    if (!isPlainObject(data) || isUiWorkflowJson(data)) return false;
    const entries = Object.entries(data);
    if (entries.length === 0) return false;
    return entries.every(([, node]) => (
        isPlainObject(node) &&
        typeof node.class_type === "string" &&
        node.class_type.trim().length > 0 &&
        isPlainObject(node.inputs)
    ));
}

export function isOutputNodeClass(classType) {
    return classType === "HenjiccOutput" || ALL_VANILLA_OUTPUT_CLASSES.has(classType);
}

export function isLayerInputCandidateClass(classType) {
    return LAYER_INPUT_CANDIDATE_CLASSES.has(classType);
}

function normalizeNodeId(nodeId) {
    return nodeId === null || nodeId === undefined ? "" : String(nodeId).trim();
}

function isFiniteNumber(value) {
    return typeof value === "number" && Number.isFinite(value);
}

function isRichShowEntry(entry) {
    return Boolean(
        entry.field ||
        entry.label ||
        entry.placement ||
        entry.order !== undefined ||
        entry.min !== undefined ||
        entry.max !== undefined ||
        entry.step !== undefined,
    );
}

function normalizeShowEntry(entry) {
    if (typeof entry === "string" || typeof entry === "number") {
        const nodeId = normalizeNodeId(entry);
        return nodeId ? { nodeId } : null;
    }
    if (isPlainObject(entry)) {
        const nodeId = normalizeNodeId(entry.nodeId);
        if (!nodeId) return null;
        let min = isFiniteNumber(entry.min) ? entry.min : undefined;
        let max = isFiniteNumber(entry.max) ? entry.max : undefined;
        if (min !== undefined && max !== undefined && min >= max) {
            min = undefined;
            max = undefined;
        }
        const step = isFiniteNumber(entry.step) && entry.step > 0 ? entry.step : undefined;
        const order = isFiniteNumber(entry.order) ? entry.order : undefined;
        return {
            nodeId,
            ...(typeof entry.field === "string" && entry.field.trim() ? { field: entry.field.trim() } : {}),
            ...(typeof entry.label === "string" && entry.label.trim() ? { label: entry.label.trim() } : {}),
            ...(entry.placement === "primary" || entry.placement === "advanced" ? { placement: entry.placement } : {}),
            ...(order !== undefined ? { order } : {}),
            ...(min !== undefined ? { min } : {}),
            ...(max !== undefined ? { max } : {}),
            ...(step !== undefined ? { step } : {}),
        };
    }
    return null;
}

function normalizeHideEntry(entry) {
    if (typeof entry === "string" || typeof entry === "number") {
        const nodeId = normalizeNodeId(entry);
        return nodeId ? { nodeId } : null;
    }
    if (isPlainObject(entry)) {
        const nodeId = normalizeNodeId(entry.nodeId);
        if (!nodeId) return null;
        return {
            nodeId,
            ...(typeof entry.field === "string" && entry.field.trim() ? { field: entry.field.trim() } : {}),
        };
    }
    return null;
}

function normalizeOutputRoleOverride(value) {
    if (typeof value === "string" && VALID_OUTPUT_ROLES.has(value)) {
        return { role: value };
    }
    if (!isPlainObject(value) || !VALID_OUTPUT_ROLES.has(value.role)) {
        return null;
    }
    return {
        role: value.role,
        ...(typeof value.layerName === "string" && value.layerName.trim() ? { layerName: value.layerName.trim() } : {}),
        ...(typeof value.blendMode === "string" && VALID_BLEND_MODES.has(value.blendMode) ? { blendMode: value.blendMode } : {}),
        ...(typeof value.opacity === "number" && Number.isFinite(value.opacity)
            ? { opacity: Math.max(0, Math.min(100, Math.round(value.opacity))) }
            : {}),
        ...(typeof value.postProcess === "string" && VALID_POST_PROCESS_MODES.has(value.postProcess)
            ? { postProcess: value.postProcess }
            : {}),
    };
}

function normalizeLayerInputEntry(nodeId, value) {
    const id = normalizeNodeId(nodeId);
    if (!id) return null;
    if (value === true) {
        return { field: "image", required: true };
    }
    if (typeof value === "string" && value.trim()) {
        return { label: value.trim(), field: "image", required: true };
    }
    if (!isPlainObject(value)) return null;
    return {
        ...(typeof value.id === "string" && value.id.trim() ? { id: value.id.trim() } : {}),
        ...(typeof value.label === "string" && value.label.trim() ? { label: value.label.trim() } : {}),
        field: typeof value.field === "string" && value.field.trim() ? value.field.trim() : "image",
        required: typeof value.required === "boolean" ? value.required : true,
    };
}

function normalizeSupportedModes(raw) {
    if (!Array.isArray(raw)) return undefined;
    const seen = new Set();
    const modes = [];
    for (const item of raw) {
        if (typeof item === "string" && VALID_CATEGORIES.has(item) && !seen.has(item)) {
            seen.add(item);
            modes.push(item);
        }
    }
    return modes.length > 0 ? modes : undefined;
}

function normalizeCropStitch(raw) {
    if (!isPlainObject(raw) || typeof raw.enabled !== "boolean") return undefined;
    return {
        enabled: raw.enabled,
        contextPaddingRatio:
            typeof raw.contextPaddingRatio === "number" && Number.isFinite(raw.contextPaddingRatio) && raw.contextPaddingRatio >= 0
                ? raw.contextPaddingRatio
                : 0.35,
        minPaddingPx:
            typeof raw.minPaddingPx === "number" && Number.isFinite(raw.minPaddingPx) && raw.minPaddingPx >= 0
                ? Math.round(raw.minPaddingPx)
                : 64,
    };
}

function createEmptyOverrides() {
    return {
        version: PROTOCOL_VERSION,
        showNodes: [],
        hideNodes: [],
        outputRoles: {},
        layerInputs: {},
    };
}

/**
 * Reads and normalizes `extra.henjicc_ps` from a ComfyUI UI workflow or live LiteGraph.
 */
export function readGraphOverrides(uiWorkflow) {
    const base = createEmptyOverrides();
    const raw = isPlainObject(uiWorkflow?.extra?.[GRAPH_EXTRA_KEY])
        ? uiWorkflow.extra[GRAPH_EXTRA_KEY]
        : null;
    if (!raw) return base;

    if (typeof raw.workflowId === "string" && WORKFLOW_ID_RE.test(raw.workflowId.trim())) {
        base.workflowId = raw.workflowId.trim();
    }
    if (typeof raw.name === "string" && raw.name.trim()) {
        base.name = raw.name.trim().slice(0, 120);
    }
    if (typeof raw.category === "string" && VALID_CATEGORIES.has(raw.category)) {
        base.category = raw.category;
    }
    const supportedModes = normalizeSupportedModes(raw.supportedModes);
    if (supportedModes) {
        base.supportedModes = supportedModes;
    }

    if (Array.isArray(raw.showNodes)) {
        const seen = new Set();
        for (const item of raw.showNodes) {
            const norm = normalizeShowEntry(item);
            if (!norm) continue;
            const key = `${norm.nodeId}:${norm.field ?? "*"}`;
            if (seen.has(key)) continue;
            seen.add(key);
            base.showNodes.push(isRichShowEntry(norm) ? norm : norm.nodeId);
        }
    }

    if (Array.isArray(raw.hideNodes)) {
        const seen = new Set();
        for (const item of raw.hideNodes) {
            const norm = normalizeHideEntry(item);
            if (!norm) continue;
            const key = `${norm.nodeId}:${norm.field ?? "*"}`;
            if (seen.has(key)) continue;
            seen.add(key);
            base.hideNodes.push(norm.field ? norm : norm.nodeId);
        }
    }

    if (isPlainObject(raw.outputRoles)) {
        for (const [nodeId, spec] of Object.entries(raw.outputRoles)) {
            const id = normalizeNodeId(nodeId);
            const norm = normalizeOutputRoleOverride(spec);
            if (id && norm) base.outputRoles[id] = norm;
        }
    }

    if (isPlainObject(raw.layerInputs)) {
        for (const [nodeId, spec] of Object.entries(raw.layerInputs)) {
            const id = normalizeNodeId(nodeId);
            const norm = normalizeLayerInputEntry(id, spec);
            if (id && norm) base.layerInputs[id] = norm;
        }
    } else if (Array.isArray(raw.layerInputs)) {
        for (const spec of raw.layerInputs) {
            if (!isPlainObject(spec)) continue;
            const id = normalizeNodeId(spec.nodeId);
            const norm = normalizeLayerInputEntry(id, spec);
            if (id && norm) base.layerInputs[id] = norm;
        }
    }

    const cropStitch = normalizeCropStitch(raw.cropStitch);
    if (cropStitch) base.cropStitch = cropStitch;

    if (isPlainObject(raw.size)) {
        base.size = { ...raw.size };
    }
    if (typeof raw.templateVersion === "number" && Number.isInteger(raw.templateVersion) && raw.templateVersion > 0) {
        base.templateVersion = raw.templateVersion;
    }

    return base;
}

function matchEntryNode(entry, nodeId, field) {
    if (typeof entry === "string" || typeof entry === "number") {
        return normalizeNodeId(entry) === nodeId && field === undefined;
    }
    if (isPlainObject(entry)) {
        if (normalizeNodeId(entry.nodeId) !== nodeId) return false;
        if (field === undefined) return true;
        return entry.field === field;
    }
    return false;
}

function removeNodeEntries(list, nodeId, field) {
    return list.filter(entry => {
        if (field === undefined) {
            const entryNodeId = isPlainObject(entry) ? normalizeNodeId(entry.nodeId) : normalizeNodeId(entry);
            return entryNodeId !== nodeId;
        }
        return !matchEntryNode(entry, nodeId, field);
    });
}

/**
 * Mutates `graph.extra.henjicc_ps` cleanly without touching node titles or unrelated graph metadata.
 * Accepts either a node-scoped patch (`nodeId` non-null) or workflow-level patch (`nodeId` null/undefined).
 */
export function writeNodeOverride(graph, nodeId, patch) {
    if (!isPlainObject(graph)) {
        throw new TypeError("graph must be an object");
    }
    const next = readGraphOverrides(graph);
    const id = normalizeNodeId(nodeId);
    const p = isPlainObject(patch) ? patch : {};

    // Workflow-level metadata updates
    if ("workflowId" in p) {
        if (typeof p.workflowId === "string" && WORKFLOW_ID_RE.test(p.workflowId.trim())) {
            next.workflowId = p.workflowId.trim();
        } else {
            delete next.workflowId;
        }
    }
    if ("name" in p) {
        if (typeof p.name === "string" && p.name.trim()) {
            next.name = p.name.trim().slice(0, 120);
        } else {
            delete next.name;
        }
    }
    if ("category" in p) {
        if (typeof p.category === "string" && VALID_CATEGORIES.has(p.category)) {
            next.category = p.category;
        } else {
            delete next.category;
        }
    }
    if ("supportedModes" in p) {
        const normalizedModes = normalizeSupportedModes(p.supportedModes);
        if (normalizedModes) {
            next.supportedModes = normalizedModes;
        } else {
            delete next.supportedModes;
        }
    }
    if ("cropStitch" in p) {
        const normalizedCrop = normalizeCropStitch(p.cropStitch);
        if (normalizedCrop) {
            next.cropStitch = normalizedCrop;
        } else {
            delete next.cropStitch;
        }
    }
    if ("size" in p) {
        if (isPlainObject(p.size)) {
            next.size = { ...p.size };
        } else {
            delete next.size;
        }
    }

    // Node-level overrides
    if (id) {
        const field = typeof p.field === "string" && p.field.trim() ? p.field.trim() : undefined;

        if ("expose" in p) {
            if (p.expose === true) {
                next.hideNodes = removeNodeEntries(next.hideNodes, id, field);
                next.showNodes = removeNodeEntries(next.showNodes, id, field);
                const norm = normalizeShowEntry({
                    nodeId: id,
                    ...(field ? { field } : {}),
                    ...("label" in p ? { label: p.label } : {}),
                    ...("placement" in p ? { placement: p.placement } : {}),
                    ...("order" in p ? { order: p.order } : {}),
                    ...("min" in p ? { min: p.min } : {}),
                    ...("max" in p ? { max: p.max } : {}),
                    ...("step" in p ? { step: p.step } : {}),
                });
                if (norm) {
                    next.showNodes.push(isRichShowEntry(norm) ? norm : norm.nodeId);
                }
            } else if (p.expose === false) {
                next.showNodes = removeNodeEntries(next.showNodes, id, field);
                next.hideNodes = removeNodeEntries(next.hideNodes, id, field);
                next.hideNodes.push(field ? { nodeId: id, field } : id);
            } else if (p.expose === null) {
                next.showNodes = removeNodeEntries(next.showNodes, id, field);
                next.hideNodes = removeNodeEntries(next.hideNodes, id, field);
            }
        } else if (
            "label" in p ||
            "placement" in p ||
            "order" in p ||
            "min" in p ||
            "max" in p ||
            "step" in p
        ) {
            const existingRaw = next.showNodes.find(entry => matchEntryNode(entry, id, field));
            const existing = existingRaw
                ? normalizeShowEntry(existingRaw)
                : { nodeId: id, ...(field ? { field } : {}) };
            const merged = { ...existing };
            for (const key of ["label", "placement", "order", "min", "max", "step"]) {
                if (key in p) {
                    if (p[key] === null || p[key] === undefined || p[key] === "") {
                        delete merged[key];
                    } else {
                        merged[key] = p[key];
                    }
                }
            }
            const norm = normalizeShowEntry(merged);
            next.hideNodes = removeNodeEntries(next.hideNodes, id, field);
            next.showNodes = removeNodeEntries(next.showNodes, id, field);
            if (norm) {
                next.showNodes.push(isRichShowEntry(norm) ? norm : norm.nodeId);
            }
        }

        if ("outputRole" in p) {
            if (p.outputRole === null || p.outputRole === false || p.outputRole === "") {
                delete next.outputRoles[id];
            } else {
                const norm = normalizeOutputRoleOverride(p.outputRole);
                if (norm) next.outputRoles[id] = norm;
            }
        }

        if ("layerInput" in p) {
            if (p.layerInput === null || p.layerInput === false) {
                delete next.layerInputs[id];
            } else {
                const norm = normalizeLayerInputEntry(id, p.layerInput);
                if (norm) next.layerInputs[id] = norm;
            }
        }
    } else {
        if (Array.isArray(p.showNodes)) {
            const seen = new Set();
            next.showNodes = [];
            for (const item of p.showNodes) {
                const entry = normalizeShowEntry(item);
                if (!entry) continue;
                const key = `${entry.nodeId}:${entry.field ?? "*"}`;
                if (seen.has(key)) continue;
                seen.add(key);
                next.showNodes.push(isRichShowEntry(entry) ? entry : entry.nodeId);
            }
        }
        if (Array.isArray(p.hideNodes)) {
            next.hideNodes = p.hideNodes
                .map(normalizeHideEntry)
                .filter(Boolean)
                .map(entry => (entry.field ? entry : entry.nodeId));
        }
        if (isPlainObject(p.outputRoles)) {
            next.outputRoles = {};
            for (const [key, spec] of Object.entries(p.outputRoles)) {
                const norm = normalizeOutputRoleOverride(spec);
                if (norm) next.outputRoles[normalizeNodeId(key)] = norm;
            }
        }
        if (isPlainObject(p.layerInputs)) {
            next.layerInputs = {};
            for (const [key, spec] of Object.entries(p.layerInputs)) {
                const norm = normalizeLayerInputEntry(key, spec);
                if (norm) next.layerInputs[normalizeNodeId(key)] = norm;
            }
        }
    }

    if (!isPlainObject(graph.extra)) {
        graph.extra = {};
    }
    graph.extra[GRAPH_EXTRA_KEY] = next;
    return next;
}

/**
 * Recursively walks a LiteGraph or serialized ComfyUI UI workflow, including Subgraphs.
 * Supports live `node.subgraph`, `graph.subgraphs` (Map/Object), and serialized `definitions.subgraphs`.
 */
export function walkUiGraph(graph, visitor) {
    if (!isPlainObject(graph) || typeof visitor !== "function") return;

    const subgraphDefs = new Map();
    const registerSubgraphMap = source => {
        if (!source) return;
        if (source instanceof Map) {
            for (const [key, sub] of source.entries()) {
                if (isPlainObject(sub)) subgraphDefs.set(String(key), sub);
            }
        } else if (Array.isArray(source)) {
            for (const sub of source) {
                if (isPlainObject(sub) && sub.id != null) {
                    subgraphDefs.set(String(sub.id), sub);
                }
            }
        } else if (isPlainObject(source)) {
            for (const [key, sub] of Object.entries(source)) {
                if (isPlainObject(sub)) subgraphDefs.set(String(key), sub);
            }
        }
    };

    registerSubgraphMap(graph.subgraphs);
    registerSubgraphMap(graph.definitions?.subgraphs);

    const activeStack = new Set();

    const visitGraph = (currentGraph, parentPath, depth) => {
        if (!isPlainObject(currentGraph) || activeStack.has(currentGraph)) return;
        activeStack.add(currentGraph);
        try {
            const nodes = Array.isArray(currentGraph.nodes)
                ? currentGraph.nodes
                : Array.isArray(currentGraph._nodes)
                    ? currentGraph._nodes
                    : [];

            for (const node of nodes) {
                if (!isPlainObject(node)) continue;
                const localId = node.id != null ? String(node.id) : "";
                const path = localId ? [...parentPath, localId] : [...parentPath];
                const executionId = path.join(":");

                visitor(node, {
                    graph: currentGraph,
                    depth,
                    path,
                    executionId,
                });

                const nested = isPlainObject(node.subgraph)
                    ? node.subgraph
                    : typeof node.type === "string" && subgraphDefs.has(node.type)
                        ? subgraphDefs.get(node.type)
                        : null;

                if (nested) {
                    visitGraph(nested, path, depth + 1);
                }
            }
        } finally {
            activeStack.delete(currentGraph);
        }
    };

    visitGraph(graph, [], 0);
}

/**
 * Resolves a live LiteGraph node's execution ID relative to `rootGraph` (e.g. `"5"` or `"12:5"`).
 */
export function resolveExecutionNodeId(node, rootGraph) {
    if (!node || node.id == null) return "";
    if (!rootGraph || node.graph === rootGraph) {
        return String(node.id);
    }
    let found = "";
    walkUiGraph(rootGraph, (candidate, ctx) => {
        if (!found && candidate === node) {
            found = ctx.executionId;
        }
    });
    return found || String(node.id);
}

export function getNodeOutputRoleOverride(overrides, nodeId) {
    const id = normalizeNodeId(nodeId);
    if (!id || !isPlainObject(overrides?.outputRoles)) return null;
    const raw = overrides.outputRoles[id];
    const norm = normalizeOutputRoleOverride(raw);
    return norm ? norm.role : null;
}

export function isNodeLayerInputOverride(overrides, nodeId) {
    const id = normalizeNodeId(nodeId);
    if (!id || !isPlainObject(overrides?.layerInputs)) return false;
    return Object.hasOwn(overrides.layerInputs, id);
}

export function isNodeExposedOverride(overrides, nodeId) {
    const id = normalizeNodeId(nodeId);
    if (!id || !isPlainObject(overrides)) return null;
    const isHidden = (overrides.hideNodes ?? []).some(entry => {
        if (typeof entry === "string" || typeof entry === "number") {
            return normalizeNodeId(entry) === id;
        }
        return isPlainObject(entry) && normalizeNodeId(entry.nodeId) === id && !entry.field;
    });
    if (isHidden) return false;
    const isShown = (overrides.showNodes ?? []).some(entry => {
        if (typeof entry === "string" || typeof entry === "number") {
            return normalizeNodeId(entry) === id;
        }
        return isPlainObject(entry) && normalizeNodeId(entry.nodeId) === id;
    });
    if (isShown) return true;
    return null;
}

function compareNodeIds(a, b) {
    const numA = Number(a);
    const numB = Number(b);
    const aIsNum = Number.isFinite(numA) && String(numA) === a;
    const bIsNum = Number.isFinite(numB) && String(numB) === b;
    if (aIsNum && bIsNum) return numA - numB;
    if (aIsNum) return -1;
    if (bIsNum) return 1;
    return a < b ? -1 : a > b ? 1 : 0;
}

function parseLink(value) {
    if (!Array.isArray(value) || value.length !== 2) return null;
    const [rawNodeId, rawSlot] = value;
    if (
        (typeof rawNodeId !== "string" && typeof rawNodeId !== "number") ||
        typeof rawSlot !== "number" ||
        !Number.isInteger(rawSlot) ||
        rawSlot < 0
    ) {
        return null;
    }
    return { sourceNodeId: String(rawNodeId), slot: rawSlot };
}

function buildGraphIndex(prompt) {
    const sortedNodeIds = Object.keys(prompt).sort(compareNodeIds);
    const incoming = new Map();
    const outgoing = new Map();

    for (const nodeId of sortedNodeIds) {
        incoming.set(nodeId, []);
        outgoing.set(nodeId, []);
    }

    for (const targetNodeId of sortedNodeIds) {
        const node = prompt[targetNodeId];
        const inputEntries = Object.entries(node.inputs).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
        for (const [inputField, value] of inputEntries) {
            const link = parseLink(value);
            if (!link || !prompt[link.sourceNodeId]) continue;
            incoming.get(targetNodeId).push({
                inputField,
                sourceNodeId: link.sourceNodeId,
                sourceSlot: link.slot,
            });
            outgoing.get(link.sourceNodeId).push({
                sourceSlot: link.slot,
                targetNodeId,
                targetField: inputField,
            });
        }
    }

    return { prompt, sortedNodeIds, incoming, outgoing };
}

/**
 * Parses a ComfyUI `/object_info` input spec (supports both legacy `[string[], cfg]`
 * and ComfyUI V3 `["COMBO", { options: string[] }]` formats).
 */
export function extractObjectInfoFieldSpec(objectInfo, classType, inputName) {
    if (!isPlainObject(objectInfo)) return null;
    const nodeDef = objectInfo[classType];
    if (!isPlainObject(nodeDef) || !isPlainObject(nodeDef.input)) return null;
    const required = isPlainObject(nodeDef.input.required) ? nodeDef.input.required : undefined;
    const optional = isPlainObject(nodeDef.input.optional) ? nodeDef.input.optional : undefined;
    const spec = required?.[inputName] ?? optional?.[inputName];
    if (!Array.isArray(spec) || spec.length === 0) return null;

    const first = spec[0];
    const cfg = isPlainObject(spec[1]) ? spec[1] : undefined;

    if (Array.isArray(first)) {
        const options = first
            .filter(item => typeof item === "string" || typeof item === "number")
            .map(item => String(item));
        return { kind: "combo", options };
    }

    if (first === "COMBO") {
        const rawOptions = Array.isArray(cfg?.options) ? cfg.options : [];
        const options = rawOptions
            .filter(item => typeof item === "string" || typeof item === "number")
            .map(item => String(item));
        return { kind: "combo", options };
    }

    const min = typeof cfg?.min === "number" && Number.isFinite(cfg.min) ? cfg.min : undefined;
    const max = typeof cfg?.max === "number" && Number.isFinite(cfg.max) ? cfg.max : undefined;
    const step = typeof cfg?.step === "number" && Number.isFinite(cfg.step) ? cfg.step : undefined;

    if (first === "INT") return { kind: "int", min, max, step };
    if (first === "FLOAT") return { kind: "float", min, max, step };
    if (first === "BOOLEAN") return { kind: "boolean" };
    if (first === "STRING") return { kind: "string" };
    return null;
}

function fieldKey(nodeId, field) {
    return `${nodeId}:${field}`;
}

// Quantity/batch-count fields are driven by the Photoshop panel's own draw slider.
const EXCLUDED_BATCH_COUNT_FIELD_PATTERN = /^(batch_size|batch_count|num_images|image_count)$/i;

function sanitizeParamId(nodeId, field) {
    const safeNode = String(nodeId).replace(/[^a-zA-Z0-9_-]/g, "_");
    const safeField = String(field).replace(/[^a-zA-Z0-9_-]/g, "_");
    return `node_${safeNode}_${safeField}`;
}

function slugify(value, fallback) {
    const cleaned = String(value ?? "")
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9_\u4e00-\u9fff]+/g, "_")
        .replace(/^_+|_+$/g, "");
    return cleaned || fallback;
}

function isStringPassThroughNode(classType) {
    return (
        /^PrimitiveString/i.test(classType) ||
        /^StringConcat/i.test(classType) ||
        /^StringReplace/i.test(classType) ||
        /^StringFunction/i.test(classType) ||
        classType === "PrimitiveNode" ||
        classType === "StringLiteral" ||
        classType === "Text Multiline" ||
        classType === "Ideogram46MagicPrompt" ||
        classType === "Flux3LayoutPrompt" ||
        classType === "MOSSImageLayoutPrompt" ||
        classType === "BuildJsonPromptIdeogram" ||
        classType === "ComfySwitchNode" ||
        /^ShowText/i.test(classType)
    );
}

function readPsOptionControlKind(node) {
    if (!node || node.class_type !== "HenjiccPSOption") return "";
    const raw = node.inputs?.control;
    if (typeof raw === "string") return raw;
    if (isPlainObject(raw) && typeof raw.control === "string") return raw.control;
    return "";
}

function readPsOptionControlField(node, subField) {
    const flatKey = `control.${subField}`;
    if (flatKey in node.inputs) return node.inputs[flatKey];
    if (isPlainObject(node.inputs.control) && subField in node.inputs.control) {
        return node.inputs.control[subField];
    }
    return undefined;
}

function traceUpstreamStringLiteral(graph, startNodeId, visited = new Set()) {
    if (visited.has(startNodeId)) return null;
    visited.add(startNodeId);
    const node = graph.prompt[startNodeId];
    if (!node) return null;

    if (node.class_type === "HenjiccPSOption") {
        if (readPsOptionControlKind(node) === "text") {
            const val = readPsOptionControlField(node, "value");
            if (typeof val === "string") {
                return { nodeId: startNodeId, field: "control.value" };
            }
        }
        return null;
    }

    const candidateFields = node.class_type === "ComfySwitchNode"
        ? ["on_true", "on_false"]
        : [
            "prompt", "text", "value", "string", "string_a",
            "text_a", "t5xxl", "clip_l", "text_g", "text_l",
        ];

    for (const field of candidateFields) {
        if (!(field in node.inputs)) continue;
        const val = node.inputs[field];
        if (typeof val === "string") {
            return { nodeId: startNodeId, field };
        }
        const link = parseLink(val);
        if (link && graph.prompt[link.sourceNodeId]) {
            const upstream = graph.prompt[link.sourceNodeId];
            if (
                isStringPassThroughNode(upstream.class_type) ||
                (upstream.class_type === "HenjiccPSOption" && readPsOptionControlKind(upstream) === "text")
            ) {
                const found = traceUpstreamStringLiteral(graph, link.sourceNodeId, visited);
                if (found) return found;
            }
        }
    }
    return null;
}

function traceUpstreamNumericLiteral(graph, nodeId, field, visited = new Set()) {
    const node = graph.prompt[nodeId];
    if (!node || !(field in node.inputs)) return null;
    const val = node.inputs[field];
    if (typeof val === "number" && Number.isFinite(val)) {
        return { nodeId, field };
    }
    const link = parseLink(val);
    if (!link || visited.has(link.sourceNodeId)) return null;
    visited.add(link.sourceNodeId);
    const upstream = graph.prompt[link.sourceNodeId];
    if (!upstream) return null;

    if (upstream.class_type === "HenjiccPSOption") {
        const optVal = readPsOptionControlField(upstream, "value");
        if (typeof optVal === "number" && Number.isFinite(optVal)) {
            return { nodeId: link.sourceNodeId, field: "control.value" };
        }
        return null;
    }

    const candidates = isSwitchClass(upstream.class_type)
        ? ["on_false", "on_true"]
        : ["value", "seed", "noise_seed", "int", "number", "width", "height"];
    for (const candidate of candidates) {
        if (!(candidate in upstream.inputs)) continue;
        const found = traceUpstreamNumericLiteral(graph, link.sourceNodeId, candidate, visited);
        if (found) return found;
    }
    return null;
}

function isTextEncoderClass(classType) {
    return (
        DIRECT_PROMPT_ENCODER_CLASSES.has(classType) ||
        /TextEncode/i.test(classType) ||
        classType === "CLIPTextEncode" ||
        classType === "MiniMaxH3ImageConditioning"
    );
}

function isConditioningPassThrough(classType) {
    return (
        /^Conditioning/i.test(classType) ||
        classType === "FluxGuidance" ||
        classType === "InpaintModelConditioning" ||
        /^ControlNetApply/i.test(classType) ||
        classType === "ReferenceLatent" ||
        classType === "ReferenceMultiLatent" ||
        classType === "HiDreamO1ReferenceImages" ||
        classType === "MOSSImageControl" ||
        classType === "SenseNovaConditioning" ||
        classType === "FluxKontextMultiReferenceLatentMethod" ||
        classType === "StyleModelApply" ||
        classType === "DifferentialDiffusion"
    );
}

function traceConditioningToPrompt(graph, startNodeId, branch, visited = new Set()) {
    if (visited.has(startNodeId)) return null;
    visited.add(startNodeId);
    const node = graph.prompt[startNodeId];
    if (!node) return null;

    if (isTextEncoderClass(node.class_type)) {
        return traceUpstreamStringLiteral(graph, startNodeId);
    }
    if (isStringPassThroughNode(node.class_type)) {
        return traceUpstreamStringLiteral(graph, startNodeId);
    }
    if (!isConditioningPassThrough(node.class_type)) {
        return null;
    }

    const fieldsToFollow = [];
    if (branch in node.inputs) {
        fieldsToFollow.push(branch);
    } else {
        for (const candidate of [
            "conditioning", "conditioning_1", "conditioning_2",
            "conditioning_to", "conditioning_from", "cond",
        ]) {
            if (candidate in node.inputs) fieldsToFollow.push(candidate);
        }
    }

    for (const field of fieldsToFollow) {
        const link = parseLink(node.inputs[field]);
        if (!link) continue;
        const found = traceConditioningToPrompt(graph, link.sourceNodeId, branch, visited);
        if (found) return found;
    }
    return null;
}

function inferPrompts(graph, existingPrompt, existingNegative) {
    let promptBinding = existingPrompt;
    let negativeBinding = existingNegative;

    if (promptBinding && negativeBinding) {
        return { prompt: promptBinding, negativePrompt: negativeBinding };
    }

    for (const nodeId of graph.sortedNodeIds) {
        const node = graph.prompt[nodeId];
        if (!DIRECT_PROMPT_ENCODER_CLASSES.has(node.class_type)) continue;
        if (!promptBinding) {
            const target = traceUpstreamStringLiteral(graph, nodeId);
            if (target) promptBinding = { ...target, kind: "text" };
        }
        if (!negativeBinding && "negative_prompt" in node.inputs) {
            const rawNeg = node.inputs.negative_prompt;
            if (typeof rawNeg === "string") {
                negativeBinding = { nodeId, field: "negative_prompt" };
            } else {
                const negLink = parseLink(rawNeg);
                if (negLink && graph.prompt[negLink.sourceNodeId] && isStringPassThroughNode(graph.prompt[negLink.sourceNodeId].class_type)) {
                    const negTarget = traceUpstreamStringLiteral(graph, negLink.sourceNodeId);
                    if (negTarget && (!promptBinding || fieldKey(negTarget.nodeId, negTarget.field) !== fieldKey(promptBinding.nodeId, promptBinding.field))) {
                        negativeBinding = negTarget;
                    }
                }
            }
        }
    }

    const entryNodes = graph.sortedNodeIds.filter(id =>
        SAMPLER_OR_GUIDER_CLASSES.has(graph.prompt[id].class_type),
    );

    for (const nodeId of entryNodes) {
        const node = graph.prompt[nodeId];

        if (node.class_type === "SamplerCustomAdvanced") {
            const guiderLink = parseLink(node.inputs.guider);
            if (guiderLink && graph.prompt[guiderLink.sourceNodeId]) {
                const guider = graph.prompt[guiderLink.sourceNodeId];
                if (!promptBinding) {
                    const posLink = parseLink(guider.inputs.positive) ?? parseLink(guider.inputs.conditioning);
                    if (posLink) {
                        const target = traceConditioningToPrompt(graph, posLink.sourceNodeId, "positive");
                        if (target) promptBinding = { ...target, kind: "text" };
                    }
                }
                if (!negativeBinding) {
                    const negLink = parseLink(guider.inputs.negative);
                    if (negLink) {
                        const target = traceConditioningToPrompt(graph, negLink.sourceNodeId, "negative");
                        if (
                            target &&
                            (!promptBinding || fieldKey(target.nodeId, target.field) !== fieldKey(promptBinding.nodeId, promptBinding.field))
                        ) {
                            negativeBinding = target;
                        }
                    }
                }
            }
            continue;
        }

        const followEdges = [];
        if ("positive" in node.inputs) {
            followEdges.push({ field: "positive", branch: "positive" });
        } else if (
            (node.class_type === "BasicGuider" || node.class_type === "FluxGuidance") &&
            "conditioning" in node.inputs
        ) {
            followEdges.push({ field: "conditioning", branch: "positive" });
        }
        if ("negative" in node.inputs) {
            followEdges.push({ field: "negative", branch: "negative" });
        }

        for (const edge of followEdges) {
            const link = parseLink(node.inputs[edge.field]);
            if (!link) continue;
            if (edge.branch === "positive" && !promptBinding) {
                const target = traceConditioningToPrompt(graph, link.sourceNodeId, "positive");
                if (target) promptBinding = { ...target, kind: "text" };
            } else if (edge.branch === "negative" && !negativeBinding) {
                const target = traceConditioningToPrompt(graph, link.sourceNodeId, "negative");
                if (
                    target &&
                    (!promptBinding || fieldKey(target.nodeId, target.field) !== fieldKey(promptBinding.nodeId, promptBinding.field))
                ) {
                    negativeBinding = target;
                }
            }
        }
    }

    if (!promptBinding) {
        const encoders = graph.sortedNodeIds.filter(id => isTextEncoderClass(graph.prompt[id].class_type));
        for (const encoderId of encoders) {
            const title = graph.prompt[encoderId]._meta?.title?.toLowerCase() ?? "";
            const target = traceUpstreamStringLiteral(graph, encoderId);
            if (!target) continue;
            if (/\bneg(?:ative)?\b|反向|负面/.test(title)) {
                if (!negativeBinding) negativeBinding = target;
            } else if (!promptBinding) {
                promptBinding = { ...target, kind: "text" };
            } else if (
                !negativeBinding &&
                fieldKey(target.nodeId, target.field) !== fieldKey(promptBinding.nodeId, promptBinding.field)
            ) {
                negativeBinding = target;
            }
        }
    }

    return { prompt: promptBinding, negativePrompt: negativeBinding };
}

function collectDownstreamHits(graph, startNodeId, startSlot) {
    const hits = [];
    const queue = [{
        nodeId: startNodeId,
        slotFilter: startSlot,
        viaMaskTransform: false,
        viaVaeEncode: false,
    }];
    const visited = new Set();

    while (queue.length > 0) {
        const current = queue.shift();
        const visitKey = `${current.nodeId}:${current.slotFilter ?? "*"}:${current.viaMaskTransform ? 1 : 0}:${current.viaVaeEncode ? 1 : 0}`;
        if (visited.has(visitKey)) continue;
        visited.add(visitKey);

        for (const edge of graph.outgoing.get(current.nodeId) ?? []) {
            if (current.slotFilter !== null && edge.sourceSlot !== current.slotFilter) continue;
            const target = graph.prompt[edge.targetNodeId];
            if (!target) continue;

            const nextViaMask =
                current.viaMaskTransform ||
                target.class_type === "ImageToMask" ||
                MASK_SINK_CLASSES.has(target.class_type);
            const nextViaVae = current.viaVaeEncode || target.class_type === "VAEEncode";

            hits.push({
                targetNodeId: edge.targetNodeId,
                targetClass: target.class_type,
                targetField: edge.targetField,
                viaMaskTransform: nextViaMask,
                viaVaeEncode: nextViaVae,
            });

            if (!isOutputNodeClass(target.class_type)) {
                queue.push({
                    nodeId: edge.targetNodeId,
                    slotFilter: null,
                    viaMaskTransform: nextViaMask,
                    viaVaeEncode: nextViaVae,
                });
            }
        }
    }

    return hits;
}

function isMaskHit(hit) {
    if (MASK_SINK_CLASSES.has(hit.targetClass)) return true;
    if (
        (hit.targetClass === "InpaintModelConditioning" || hit.targetClass === "VAEEncodeForInpaint") &&
        hit.targetField === "mask"
    ) {
        return true;
    }
    return hit.targetField === "mask" || hit.targetField === "noise_mask";
}

function scoreSourceImageCandidate(hits, graph) {
    let sourceScore = 0;
    let isReference = false;
    let hitsVaeEncode = false;
    let hitsSamplerLatent = false;
    let hitsReferenceLatent = false;

    for (const hit of hits) {
        const cls = hit.targetClass;
        const field = hit.targetField;

        if ((cls === "VAEEncodeForInpaint" || cls === "InpaintModelConditioning") && field === "pixels") {
            sourceScore = Math.max(sourceScore, 100);
        } else if (cls === "VAEEncode" && field === "pixels") {
            hitsVaeEncode = true;
        } else if (
            hit.viaVaeEncode &&
            (SAMPLER_OR_GUIDER_CLASSES.has(cls) || cls === "SetLatentNoiseMask") &&
            (field === "latent_image" || field === "samples")
        ) {
            hitsSamplerLatent = true;
        } else if (cls === "ReferenceLatent") {
            hitsReferenceLatent = true;
            isReference = true;
        } else if (cls === "ReferenceMultiLatent") {
            if (field === "images.image0" || field === "images.image_0") {
                sourceScore = Math.max(sourceScore, 85);
            } else if (/^images\.image_?[1-9]\d*$|^images$/i.test(field)) {
                isReference = true;
            }
        } else if (cls === "MiniMaxH3ImageConditioning" || cls === "TextEncodeMOSSImageEdit") {
            if (field === "images.image_0" || field === "images.image0") {
                sourceScore = Math.max(sourceScore, 85);
            } else if (/^images\.image_?[1-9]\d*$/i.test(field)) {
                isReference = true;
            }
        } else if (
            DIRECT_PROMPT_ENCODER_CLASSES.has(cls) ||
            cls === "HiDreamO1ReferenceImages" ||
            cls === "Ideogram46MagicPrompt"
        ) {
            if (field === "image" || field === "image1" || field === "images.image_1" || field === "images.image1") {
                sourceScore = Math.max(sourceScore, 85);
            } else if (/^(?:images\.)?image_?[2-9]\d*$|^ref_image/i.test(field)) {
                isReference = true;
            }
        } else if (cls === "Ideogram46Snapback" && field === "reference") {
            sourceScore = Math.max(sourceScore, 70);
        } else if (cls === "AnimaLLLiteApply" && field === "image") {
            const targetNode = graph?.prompt?.[hit.targetNodeId];
            if (targetNode && parseLink(targetNode.inputs?.mask)) {
                sourceScore = Math.max(sourceScore, 85);
            } else {
                isReference = true;
            }
        } else if (cls === "MOSSImageControl" && (field === "color_map" || field === "depth_map")) {
            isReference = true;
        } else if (cls === "ImageUpscaleWithModel" && field === "image") {
            sourceScore = Math.max(sourceScore, 80);
        } else if (CUTOUT_OR_MATTING_PATTERN.test(cls) && (field === "image" || field === "images")) {
            sourceScore = Math.max(sourceScore, 75);
        } else if (REF_IMAGE_CONSUMER_PATTERN.test(cls) || /^(?:images\.)?image_?[2-9]\d*$|^ref_image/i.test(field)) {
            isReference = true;
        }
    }

    if (hitsVaeEncode) {
        sourceScore = Math.max(sourceScore, hitsSamplerLatent || !hitsReferenceLatent ? 90 : 50);
    }

    return { sourceScore, isReference };
}

function inferImagesAndMasks(graph, layerNodeIds, existing) {
    let sourceImage = existing.sourceImage;
    let mask = existing.mask;
    const referenceImages = existing.referenceImages ? [...existing.referenceImages] : [];

    const loadCandidates = graph.sortedNodeIds.filter(id => {
        if (layerNodeIds.has(id)) return false;
        return LAYER_INPUT_CANDIDATE_CLASSES.has(graph.prompt[id].class_type);
    });

    const sourceCandidates = [];
    const refCandidates = [];

    for (const nodeId of loadCandidates) {
        const node = graph.prompt[nodeId];
        if (node.class_type === "LoadImageMask") {
            if (!mask) mask = { nodeId, field: "image", kind: "load_image_mask" };
            continue;
        }

        const imageHits = collectDownstreamHits(graph, nodeId, 0);
        const maskSlotHits = collectDownstreamHits(graph, nodeId, 1);

        const slot1FeedsMask = maskSlotHits.some(isMaskHit);
        if (slot1FeedsMask && !mask) {
            mask = { nodeId, field: "image", kind: "load_image_alpha" };
        }

        const { sourceScore, isReference } = scoreSourceImageCandidate(imageHits, graph);
        if (sourceScore > 0) {
            sourceCandidates.push({ nodeId, score: sourceScore, isReference });
        } else if (isReference) {
            refCandidates.push(nodeId);
        } else if (!slot1FeedsMask && imageHits.some(h => h.viaMaskTransform && isMaskHit(h))) {
            if (!mask) mask = { nodeId, field: "image", kind: "load_image_mask" };
        } else if (imageHits.length > 0 && !slot1FeedsMask) {
            sourceCandidates.push({ nodeId, score: 30, isReference: false });
        }
    }

    if (!sourceImage && sourceCandidates.length > 0) {
        sourceCandidates.sort((a, b) => (b.score !== a.score ? b.score - a.score : compareNodeIds(a.nodeId, b.nodeId)));
        const winner = sourceCandidates[0];
        sourceImage = { nodeId: winner.nodeId, field: "image", kind: "load_image" };
        for (let i = 1; i < sourceCandidates.length; i += 1) {
            if (sourceCandidates[i].isReference) refCandidates.push(sourceCandidates[i].nodeId);
        }
    }

    for (const refNodeId of refCandidates) {
        if (sourceImage && refNodeId === sourceImage.nodeId) continue;
        if (referenceImages.some(item => item.nodeId === refNodeId)) continue;
        referenceImages.push({ nodeId: refNodeId, field: "image", kind: "load_image", maxCount: 1 });
    }

    return {
        sourceImage,
        mask,
        referenceImages: referenceImages.length > 0 ? referenceImages : undefined,
    };
}

function inferMultipleOf(graph, requirements) {
    for (const cls of requirements.nodeClasses) {
        if (MULTIPLE_OF_32_CLASSES.has(cls)) return 32;
    }
    for (const ref of requirements.modelRefs) {
        if (MULTIPLE_OF_32_MODEL_PATTERN.test(ref.value)) return 32;
    }
    for (const cls of requirements.nodeClasses) {
        if (MULTIPLE_OF_16_CLASSES.has(cls)) return 16;
    }
    for (const ref of requirements.modelRefs) {
        if (MULTIPLE_OF_16_MODEL_PATTERN.test(ref.value)) return 16;
    }
    for (const nodeId of graph.sortedNodeIds) {
        const node = graph.prompt[nodeId];
        if (node.class_type === "DualCLIPLoader" || node.class_type === "CLIPLoader") {
            const typeStr = String(node.inputs.type ?? "");
            if (MULTIPLE_OF_32_MODEL_PATTERN.test(typeStr)) return 32;
            if (MULTIPLE_OF_16_MODEL_PATTERN.test(typeStr)) return 16;
        }
    }
    return 8;
}

function inferSize(graph, requirements, existing, sizeOverride) {
    const multipleOf = sizeOverride?.multipleOf ?? existing?.multipleOf ?? inferMultipleOf(graph, requirements);
    let size = existing ? { ...existing, multipleOf } : undefined;

    if (!size || (!size.widthTarget && !size.heightTarget && !size.superLoaderNodeId && !size.resolutionBoardNodeId)) {
        for (const nodeId of graph.sortedNodeIds) {
            const node = graph.prompt[nodeId];
            if (!EMPTY_LATENT_CLASSES.has(node.class_type)) continue;
            const widthTarget = traceUpstreamNumericLiteral(graph, nodeId, "width");
            const heightTarget = traceUpstreamNumericLiteral(graph, nodeId, "height");
            if (widthTarget || heightTarget) {
                size = {
                    ...(size ?? {}),
                    ...(widthTarget ? { widthTarget } : {}),
                    ...(heightTarget ? { heightTarget } : {}),
                    multipleOf,
                };
                break;
            }
        }
    }

    if (!size?.referenceSizeTarget) {
        let refTarget;
        const hasLayered = graph.sortedNodeIds.some(
            id => graph.prompt[id].class_type === "EmptyQwenImageLayeredLatentImage",
        );
        for (const nodeId of graph.sortedNodeIds) {
            const node = graph.prompt[nodeId];
            if (
                node.class_type === "HenjiccQwenReferenceList" &&
                typeof node.inputs.reference_megapixels === "number" &&
                node.inputs.reference_megapixels > 0
            ) {
                refTarget = { nodeId, field: "reference_megapixels", kind: "megapixels" };
                break;
            }
            if (
                hasLayered &&
                node.class_type === "ImageScaleToMaxDimension" &&
                typeof node.inputs.largest_size === "number"
            ) {
                refTarget = { nodeId, field: "largest_size", kind: "largest_size" };
                break;
            }
            if (
                node.class_type === "TextEncodeQwenImage21" &&
                typeof node.inputs.resolution === "number" &&
                node.inputs.resolution > 0
            ) {
                refTarget = { nodeId, field: "resolution", kind: "resolution_edge" };
                break;
            }
        }
        if (refTarget) {
            size = { ...(size ?? { multipleOf }), referenceSizeTarget: refTarget };
        }
    }

    if (isPlainObject(sizeOverride)) {
        size = {
            ...(size ?? { multipleOf }),
            ...sizeOverride,
            multipleOf: sizeOverride.multipleOf ?? size?.multipleOf ?? multipleOf,
        };
    }

    return size;
}

function inferSeeds(graph) {
    const seeds = [];
    const seen = new Set();

    for (const nodeId of graph.sortedNodeIds) {
        const node = graph.prompt[nodeId];
        const fields = SEED_NODE_FIELDS[node.class_type];
        if (!fields) continue;
        for (const field of fields) {
            if (!(field in node.inputs)) continue;
            const target = traceUpstreamNumericLiteral(graph, nodeId, field);
            if (!target) continue;
            const key = fieldKey(target.nodeId, target.field);
            if (seen.has(key)) continue;
            seen.add(key);
            seeds.push({ nodeId: target.nodeId, field: target.field, mode: "randomize" });
        }
    }

    return seeds.length > 0 ? seeds : undefined;
}

function extractRequirements(graph) {
    const classSet = new Set();
    const modelRefs = [];
    const refSeen = new Set();

    const addRef = (classType, field, value) => {
        if (typeof value !== "string" || value.trim().length === 0) return;
        const key = `${classType}\0${field}\0${value}`;
        if (refSeen.has(key)) return;
        refSeen.add(key);
        modelRefs.push({ classType, field, value });
    };

    for (const nodeId of graph.sortedNodeIds) {
        const node = graph.prompt[nodeId];
        classSet.add(node.class_type);

        if (node.class_type === RGTHREE_LORA_CLASS) {
            for (const [field, value] of Object.entries(node.inputs)) {
                if (!RGTHREE_LORA_FIELD_RE.test(field)) continue;
                if (!isPlainObject(value) || value.on !== true) continue;
                const strength = value.strength;
                const strengthTwo = value.strengthTwo;
                if (strength === 0 && (strengthTwo === undefined || strengthTwo === null || strengthTwo === 0)) {
                    continue;
                }
                if (typeof value.lora !== "string" || !value.lora.trim() || value.lora === "None") continue;
                addRef(node.class_type, `${field}.lora`, value.lora);
            }
            continue;
        }

        if (COMFY_LORA_STACK_CLASSES.has(node.class_type)) {
            for (const [field, value] of Object.entries(node.inputs)) {
                const match = /^loras\.(\d+)\.lora_name$/.exec(field);
                if (!match) continue;
                const idx = match[1];
                if (node.inputs[`loras.${idx}.enabled`] === false) continue;
                if (node.inputs[`loras.${idx}.strength`] === 0) continue;
                addRef(node.class_type, field, value);
            }
            continue;
        }

        for (const [field, value] of Object.entries(node.inputs)) {
            if (LORA_NODE_CLASSES.has(node.class_type) && field === "lora_name") {
                const sm = node.inputs.strength_model;
                const sc = node.class_type === "LoraLoader" ? node.inputs.strength_clip : 0;
                if (sm === 0 && (node.class_type === "LoraLoaderModelOnly" || sc === 0 || sc === undefined)) {
                    continue;
                }
            }
            const isModelField =
                MODEL_LOADER_FIELDS.has(field) ||
                (node.class_type === "ModelPatchLoader" && field === "name") ||
                /^loras\.\d+\.lora_name$/.test(field);
            if (!isModelField) continue;
            addRef(node.class_type, field, value);
        }
    }

    const nodeClasses = Array.from(classSet).sort();
    modelRefs.sort((a, b) => {
        if (a.classType !== b.classType) return a.classType < b.classType ? -1 : 1;
        if (a.field !== b.field) return a.field < b.field ? -1 : 1;
        return a.value < b.value ? -1 : a.value > b.value ? 1 : 0;
    });

    return { nodeClasses, modelRefs };
}

function collectUpstreamNodes(graph, startNodeId) {
    const result = [];
    const visited = new Set([startNodeId]);
    const queue = [{ nodeId: startNodeId, depth: 0 }];

    while (queue.length > 0) {
        const { nodeId, depth } = queue.shift();
        for (const edge of graph.incoming.get(nodeId) ?? []) {
            if (visited.has(edge.sourceNodeId)) continue;
            visited.add(edge.sourceNodeId);
            const source = graph.prompt[edge.sourceNodeId];
            if (!source) continue;
            result.push({ nodeId: edge.sourceNodeId, classType: source.class_type, depth: depth + 1 });
            queue.push({ nodeId: edge.sourceNodeId, depth: depth + 1 });
        }
    }

    return result;
}

function canReachAnyTarget(graph, startNodeId, targets, excludeNodeId) {
    const visited = new Set([startNodeId]);
    const queue = [startNodeId];
    while (queue.length > 0) {
        const current = queue.shift();
        for (const edge of graph.outgoing.get(current) ?? []) {
            if (edge.targetNodeId === excludeNodeId) continue;
            if (targets.has(edge.targetNodeId)) return true;
            if (!visited.has(edge.targetNodeId)) {
                visited.add(edge.targetNodeId);
                queue.push(edge.targetNodeId);
            }
        }
    }
    return false;
}

function hasLayerStackOutputBinding(graph, outputRoles) {
    if (isPlainObject(outputRoles)) {
        for (const [nodeId, spec] of Object.entries(outputRoles)) {
            if (graph.prompt[nodeId] && spec?.role === "layer_stack") {
                return true;
            }
        }
    }
    for (const nodeId of graph.sortedNodeIds) {
        const node = graph.prompt[nodeId];
        if (node.class_type !== "HenjiccOutput") continue;
        const modeInput = node.inputs.output_mode;
        const rawRole = (isPlainObject(modeInput) ? modeInput.output_mode : modeInput) ?? node.inputs.role;
        if (rawRole === "layer_stack") return true;
    }
    return false;
}

function inferCategory(graph, inputs, superLoaderNode, categoryOverride, outputRoles) {
    if (categoryOverride && VALID_CATEGORIES.has(categoryOverride)) {
        return categoryOverride;
    }
    const rawSuperCategory = superLoaderNode?.inputs?.category;
    if (typeof rawSuperCategory === "string" && VALID_CATEGORIES.has(rawSuperCategory)) {
        return rawSuperCategory;
    }

    const hasPrompt = Boolean(inputs.prompt);
    const hasSourceImage = Boolean(inputs.sourceImage);
    const hasMask = Boolean(inputs.mask);

    let hasUpscale = false;
    let hasInpaint = false;
    let hasLayeredLatent = false;
    for (const nodeId of graph.sortedNodeIds) {
        const cls = graph.prompt[nodeId].class_type;
        if (UPSCALE_CLASSES.has(cls)) hasUpscale = true;
        if (INPAINT_CLASSES.has(cls) || /inpaint|lama/i.test(cls)) hasInpaint = true;
        if (cls === "EmptyQwenImageLayeredLatentImage") hasLayeredLatent = true;
    }

    if (hasSourceImage && (hasLayeredLatent || hasLayerStackOutputBinding(graph, outputRoles))) {
        return "layer_decomposition";
    }
    if (hasUpscale && !hasPrompt) return "upscale";
    if (hasMask && hasInpaint && !hasPrompt) return "erase";
    if (hasSourceImage) return "edit";
    return "generate";
}

function parseContractOutputNode(nodeId, node, fallbackRole, override) {
    const modeInput = node.inputs.output_mode;
    const nestedMode = isPlainObject(modeInput) ? modeInput : null;
    const rawRole = override?.role ?? (nestedMode ? nestedMode.output_mode : modeInput) ?? node.inputs.role;
    const role = typeof rawRole === "string" && VALID_OUTPUT_ROLES.has(rawRole) ? rawRole : fallbackRole;

    const rawLayerName = override?.layerName ?? node.inputs.layer_name;
    const layerName = typeof rawLayerName === "string" && rawLayerName.trim().length > 0
        ? rawLayerName.trim()
        : undefined;

    const rawBlend = override?.blendMode ?? node.inputs["output_mode.blend_mode"] ?? nestedMode?.blend_mode ?? node.inputs.blend_mode;
    const blendMode = typeof rawBlend === "string" && VALID_BLEND_MODES.has(rawBlend)
        ? rawBlend
        : undefined;

    const rawOpacity = override?.opacity ?? node.inputs["output_mode.opacity"] ?? nestedMode?.opacity ?? node.inputs.opacity;
    const opacity = typeof rawOpacity === "number" && Number.isFinite(rawOpacity)
        ? Math.max(0, Math.min(100, Math.round(rawOpacity)))
        : undefined;

    const rawPost = override?.postProcess ?? node.inputs["output_mode.post_process"] ?? nestedMode?.post_process ?? node.inputs.post_process;
    const postProcess = typeof rawPost === "string" && VALID_POST_PROCESS_MODES.has(rawPost)
        ? rawPost
        : undefined;

    return {
        nodeId,
        role,
        ...(layerName ? { layerName } : {}),
        ...(blendMode ? { blendMode } : {}),
        ...(opacity !== undefined ? { opacity } : {}),
        ...(postProcess ? { postProcess } : {}),
    };
}

function inferVanillaOutputs(graph, category, outputRoles) {
    const allOutputIds = graph.sortedNodeIds.filter(id =>
        ALL_VANILLA_OUTPUT_CLASSES.has(graph.prompt[id].class_type),
    );
    if (allOutputIds.length === 0) return [];

    const saveIds = new Set(allOutputIds.filter(id => SAVE_OUTPUT_CLASSES.has(graph.prompt[id].class_type)));
    const allOutputSet = new Set(allOutputIds);

    const selectedIds = allOutputIds.filter(id => {
        // Explicit user output role override always preserves the output node.
        if (outputRoles?.[id]) return true;
        if (canReachAnyTarget(graph, id, allOutputSet, id)) return false;
        const cls = graph.prompt[id].class_type;
        if (cls === "PreviewImage" && saveIds.size > 0) {
            const incomingEdges = graph.incoming.get(id) ?? [];
            const isDebugTap = incomingEdges.some(edge => canReachAnyTarget(graph, edge.sourceNodeId, saveIds, id));
            if (isDebugTap) return false;
        }
        return true;
    });

    const finalIds = selectedIds.length > 0 ? selectedIds : allOutputIds;

    return finalIds.map(nodeId => {
        const node = graph.prompt[nodeId];
        const override = normalizeOutputRoleOverride(outputRoles?.[nodeId]);
        if (override) {
            return {
                nodeId,
                role: override.role,
                ...(override.layerName ? { layerName: override.layerName } : {}),
                ...(override.blendMode ? { blendMode: override.blendMode } : {}),
                ...(override.opacity !== undefined ? { opacity: override.opacity } : {}),
                ...(override.postProcess ? { postProcess: override.postProcess } : {}),
            };
        }

        if (SVG_OUTPUT_CLASSES.has(node.class_type)) {
            return { nodeId, role: "svg_vector", postProcess: "pixel_exact" };
        }
        if (node.class_type === "MaskPreview") {
            return { nodeId, role: "ps_mask", postProcess: "pixel_exact" };
        }

        const upstream = collectUpstreamNodes(graph, nodeId);
        const samplerDepth = upstream.find(u => SAMPLER_OR_GUIDER_CLASSES.has(u.classType))?.depth;
        const maskToImageHit = upstream.find(u => u.classType === "MaskToImage");
        const cutoutHit = upstream.find(u => CUTOUT_OR_MATTING_PATTERN.test(u.classType));

        if (maskToImageHit && (samplerDepth === undefined || maskToImageHit.depth < samplerDepth)) {
            return { nodeId, role: "ps_mask", postProcess: "pixel_exact" };
        }
        if (cutoutHit && (samplerDepth === undefined || cutoutHit.depth < samplerDepth)) {
            return { nodeId, role: "rgba_cutout", postProcess: "pixel_exact" };
        }
        if (category === "layer_decomposition") {
            return { nodeId, role: "layer_stack", postProcess: "pixel_exact" };
        }
        if (category === "upscale") {
            return { nodeId, role: "generated_layer", postProcess: "pixel_exact" };
        }
        if (category === "edit" || category === "erase" || category === "outpaint") {
            return { nodeId, role: "edit_result", postProcess: "auto" };
        }
        return { nodeId, role: "generated_layer", postProcess: "auto" };
    });
}

function buildParamFromNodeField(nodeId, node, field, placement, label, objectInfo, dynamicTarget) {
    const raw = node.inputs[field];
    if (parseLink(raw)) return null;
    if (typeof raw !== "string" && typeof raw !== "number" && typeof raw !== "boolean") {
        return null;
    }

    const targetClass = dynamicTarget?.classType ?? node.class_type;
    const targetInput = dynamicTarget?.inputName ?? field;
    const spec = extractObjectInfoFieldSpec(objectInfo, targetClass, targetInput);

    let type;
    const min = spec?.min;
    const max = spec?.max;
    let step = spec?.step;
    let options;
    let dynamicEnum;

    if (typeof raw === "boolean" || spec?.kind === "boolean") {
        type = "toggle";
    } else if (spec?.kind === "combo") {
        type = "picker";
        dynamicEnum = { classType: targetClass, inputName: targetInput };
        const optionValues = new Set(spec.options ?? []);
        if (typeof raw === "string" && raw.length > 0) optionValues.add(raw);
        options = Array.from(optionValues).map(value => ({ value, label: value }));
    } else if (typeof raw === "number") {
        if (min !== undefined && max !== undefined) {
            type = "slider";
            step = step ?? (spec?.kind === "int" ? 1 : 0.05);
        } else {
            type = "number";
        }
    } else {
        type = "textfield";
    }

    return {
        id: sanitizeParamId(nodeId, field),
        nodeId,
        field,
        label,
        placement,
        type,
        defaultValue: raw,
        ...(min !== undefined ? { min } : {}),
        ...(max !== undefined ? { max } : {}),
        ...(step !== undefined ? { step } : {}),
        ...(options ? { options } : {}),
        ...(dynamicEnum ? { dynamicEnum } : {}),
    };
}

function collectExposableNodeFields(nodeId, node, boundSpecialFields) {
    if (
        COMFY_LORA_STACK_CLASSES.has(node.class_type) ||
        node.class_type === RGTHREE_LORA_CLASS ||
        node.class_type === "HenjiccPSOption"
    ) {
        return [];
    }
    const fields = [];
    for (const [field, value] of Object.entries(node.inputs)) {
        if (parseLink(value)) continue;
        if (typeof value !== "string" && typeof value !== "number" && typeof value !== "boolean") continue;
        if (boundSpecialFields.has(fieldKey(nodeId, field))) continue;
        if (MODEL_LOADER_FIELDS.has(field)) continue;
        if (INTERNAL_SKIP_PARAM_FIELDS.has(field) || field.startsWith("output_mode.")) continue;
        if (LAYER_INPUT_CANDIDATE_CLASSES.has(node.class_type) && field === "image") continue;
        fields.push(field);
    }
    return fields;
}

function computeLoraStrengthRange(strengths) {
    let min = -2;
    let max = 2;
    for (const s of strengths) {
        if (isFiniteNumber(s)) {
            if (s < min) min = s;
            if (s > max) max = s;
        }
    }
    return { min, max, step: 0.05 };
}

function parseComfyGroupLoraRows(node) {
    if (parseLink(node.inputs.loras)) return null;
    const rowsByIdx = new Map();
    for (const [field, value] of Object.entries(node.inputs)) {
        const match = COMFY_LORA_FIELD_RE.exec(field);
        if (!match) continue;
        if (parseLink(value)) return null;
        const idx = Number(match[1]);
        const prop = match[2];
        if (!rowsByIdx.has(idx)) rowsByIdx.set(idx, {});
        rowsByIdx.get(idx)[prop] = value;
    }
    const sortedIndices = Array.from(rowsByIdx.keys()).sort((a, b) => a - b);
    const items = [];
    for (const idx of sortedIndices) {
        const row = rowsByIdx.get(idx);
        const name = typeof row.lora_name === "string" ? row.lora_name : "";
        if (!name.trim()) continue;
        items.push({
            name,
            strength: isFiniteNumber(row.strength) ? row.strength : 1,
            enabled: typeof row.enabled === "boolean" ? row.enabled : true,
        });
    }
    return items;
}

function parseRgthreeLoraRows(node) {
    const entries = [];
    for (const [field, value] of Object.entries(node.inputs)) {
        const match = RGTHREE_LORA_FIELD_RE.exec(field);
        if (!match) continue;
        if (parseLink(value)) return null;
        if (!isPlainObject(value) || typeof value.lora !== "string") continue;
        entries.push({ idx: Number(match[1]), value });
    }
    entries.sort((a, b) => a.idx - b.idx);
    const items = [];
    for (const { value } of entries) {
        if (!value.lora.trim() || value.lora === "None") continue;
        items.push({
            name: value.lora,
            strength: isFiniteNumber(value.strength) ? value.strength : 1,
            enabled: Boolean(value.on),
        });
    }
    return items;
}

function parseOptionChoices(raw) {
    if (typeof raw !== "string") return [];
    const options = [];
    const seenValues = new Set();
    for (const line of raw.split(/\r?\n/)) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        const eqIdx = trimmed.indexOf("=");
        let optLabel;
        let optValue;
        if (eqIdx >= 0) {
            const lhs = trimmed.slice(0, eqIdx).trim();
            const rhs = trimmed.slice(eqIdx + 1).trim();
            if (rhs) {
                optLabel = lhs || rhs;
                optValue = rhs;
            } else if (lhs) {
                optLabel = lhs;
                optValue = lhs;
            } else {
                continue;
            }
        } else {
            optLabel = trimmed;
            optValue = trimmed;
        }
        if (seenValues.has(optValue)) continue;
        seenValues.add(optValue);
        options.push({ value: optValue, label: optLabel });
    }
    return options;
}

function buildParamFromPsOptionNode(nodeId, node) {
    const kind = readPsOptionControlKind(node);
    const rawValue = readPsOptionControlField(node, "value");
    if (parseLink(rawValue)) return null;

    const rawLabel = typeof node.inputs.label === "string" ? node.inputs.label.trim() : "";
    const label = rawLabel || node._meta?.title?.trim() || `Option ${nodeId}`;
    const placement = node.inputs.placement === "advanced" ? "advanced" : "primary";
    const field = "control.value";
    const id = sanitizeParamId(nodeId, field);

    if (kind === "dropdown") {
        const choicesRaw = readPsOptionControlField(node, "choices");
        const options = parseOptionChoices(choicesRaw);
        const rawStr = typeof rawValue === "string" ? rawValue : "";
        const defaultValue = rawStr.length > 0 ? rawStr : (options[0]?.value ?? "");
        if (defaultValue && !options.some(opt => opt.value === defaultValue)) {
            options.push({ value: defaultValue, label: defaultValue });
        }
        return {
            id,
            nodeId,
            field,
            label,
            placement,
            type: "picker",
            defaultValue,
            options,
        };
    }

    if (kind === "slider") {
        const isInteger = Boolean(readPsOptionControlField(node, "integer"));
        const rawMin = readPsOptionControlField(node, "min");
        const rawMax = readPsOptionControlField(node, "max");
        const rawStep = readPsOptionControlField(node, "step");
        const min = isFiniteNumber(rawMin) ? rawMin : 0;
        const max = isFiniteNumber(rawMax) ? rawMax : 1;
        const baseStep = isFiniteNumber(rawStep) && rawStep > 0 ? rawStep : (isInteger ? 1 : 0.05);
        const step = isInteger ? Math.max(1, Math.round(baseStep)) : baseStep;
        const baseVal = isFiniteNumber(rawValue) ? rawValue : min;
        const defaultValue = isInteger ? Math.round(baseVal) : baseVal;
        if (min < max) {
            return {
                id,
                nodeId,
                field,
                label,
                placement,
                type: "slider",
                defaultValue,
                min,
                max,
                step,
            };
        }
        return {
            id,
            nodeId,
            field,
            label,
            placement,
            type: "number",
            defaultValue,
        };
    }

    if (kind === "toggle") {
        return {
            id,
            nodeId,
            field,
            label,
            placement,
            type: "toggle",
            defaultValue: Boolean(rawValue),
        };
    }

    if (kind === "text") {
        return {
            id,
            nodeId,
            field,
            label,
            placement,
            type: "textfield",
            defaultValue: typeof rawValue === "string" ? rawValue : "",
        };
    }

    return null;
}

function applyShowRuleToParam(param, rule) {
    const next = {
        ...param,
        ...(rule.label ? { label: rule.label } : {}),
        ...(rule.placement ? { placement: rule.placement } : {}),
    };

    const isNumeric = next.type === "slider" || next.type === "number";
    if (isNumeric) {
        const candMin = rule.min !== undefined ? rule.min : next.min;
        const candMax = rule.max !== undefined ? rule.max : next.max;
        const rangeValid = candMin === undefined || candMax === undefined || candMin < candMax;
        if (rangeValid) {
            if (rule.min !== undefined) next.min = rule.min;
            if (rule.max !== undefined) next.max = rule.max;
        }
        if (rule.step !== undefined && rule.step > 0) {
            next.step = rule.step;
        }
        if (next.type === "number" && next.min !== undefined && next.max !== undefined && next.min < next.max) {
            next.type = "slider";
            if (next.step === undefined) {
                next.step = Number.isInteger(next.defaultValue) && Number.isInteger(next.min) && Number.isInteger(next.max)
                    ? 1
                    : 0.05;
            }
        }
    }

    return next;
}

function inferCuratedParams(graph, category, boundSpecialFields, overrides, objectInfo) {
    const params = [];
    const seen = new Set();

    const addParam = param => {
        if (EXCLUDED_BATCH_COUNT_FIELD_PATTERN.test(param.field)) return;
        const key = fieldKey(param.nodeId, param.field);
        if (seen.has(key)) return;
        seen.add(key);
        params.push(param);
    };

    // 1. Denoise slider on samplers/schedulers
    const denoiseNodes = graph.sortedNodeIds.filter(id => {
        const node = graph.prompt[id];
        return (
            DENOISE_NODE_CLASSES.has(node.class_type) &&
            typeof node.inputs.denoise === "number" &&
            Number.isFinite(node.inputs.denoise)
        );
    });

    for (const nodeId of denoiseNodes) {
        const node = graph.prompt[nodeId];
        const clamped = Math.max(0, Math.min(1, Number(node.inputs.denoise)));
        const label = denoiseNodes.length > 1
            ? `${node._meta?.title || node.class_type} Denoise`
            : "Denoise";
        addParam({
            id: sanitizeParamId(nodeId, "denoise"),
            nodeId,
            field: "denoise",
            label,
            placement: category === "edit" || category === "erase" || category === "outpaint" ? "primary" : "advanced",
            type: "slider",
            defaultValue: clamped,
            min: 0,
            max: 1,
            step: 0.05,
        });
    }

    // 2. LoRA nodes: standard LoraLoader/LoraLoaderModelOnly + ComfyUI stack + rgthree Power Lora Loader
    const loraEntries = [];
    for (const nodeId of graph.sortedNodeIds) {
        const node = graph.prompt[nodeId];
        if (LORA_NODE_CLASSES.has(node.class_type)) {
            const hasName = typeof node.inputs.lora_name === "string";
            const hasStrength = isFiniteNumber(node.inputs.strength_model);
            if (hasName || hasStrength) {
                loraEntries.push({ nodeId, node, kind: "single" });
            }
        } else if (COMFY_LORA_STACK_CLASSES.has(node.class_type)) {
            const rows = parseComfyGroupLoraRows(node);
            if (rows !== null) {
                loraEntries.push({ nodeId, node, kind: "comfy_group", rows });
            }
        } else if (node.class_type === RGTHREE_LORA_CLASS) {
            const rows = parseRgthreeLoraRows(node);
            if (rows !== null) {
                loraEntries.push({ nodeId, node, kind: "rgthree", rows });
            }
        }
    }

    const loraTitleCounts = new Map();
    if (loraEntries.length > 1) {
        for (const entry of loraEntries) {
            const baseTitle = entry.node._meta?.title?.trim() || "LoRA";
            loraTitleCounts.set(baseTitle, (loraTitleCounts.get(baseTitle) ?? 0) + 1);
        }
    }
    const loraTitleSeq = new Map();

    for (const entry of loraEntries) {
        const { nodeId, node, kind } = entry;
        let prefix = "LoRA";
        if (loraEntries.length > 1) {
            const baseTitle = node._meta?.title?.trim() || "LoRA";
            if ((loraTitleCounts.get(baseTitle) ?? 0) > 1) {
                const seq = (loraTitleSeq.get(baseTitle) ?? 0) + 1;
                loraTitleSeq.set(baseTitle, seq);
                prefix = `${baseTitle} ${seq}`;
            } else {
                prefix = baseTitle;
            }
        }

        if (kind === "single") {
            if (typeof node.inputs.lora_name === "string") {
                const spec = extractObjectInfoFieldSpec(objectInfo, node.class_type, "lora_name");
                const optionValues = new Set(spec?.options ?? []);
                if (node.inputs.lora_name.length > 0) optionValues.add(node.inputs.lora_name);
                addParam({
                    id: sanitizeParamId(nodeId, "lora_name"),
                    nodeId,
                    field: "lora_name",
                    label: prefix,
                    placement: "primary",
                    type: "picker",
                    defaultValue: node.inputs.lora_name,
                    options: Array.from(optionValues).map(value => ({ value, label: value })),
                    dynamicEnum: { classType: node.class_type, inputName: "lora_name" },
                });
            }

            if (isFiniteNumber(node.inputs.strength_model)) {
                const range = computeLoraStrengthRange([node.inputs.strength_model]);
                addParam({
                    id: sanitizeParamId(nodeId, "strength_model"),
                    nodeId,
                    field: "strength_model",
                    label: loraEntries.length > 1 ? `${prefix} Strength` : "LoRA Strength",
                    placement: "primary",
                    type: "slider",
                    defaultValue: node.inputs.strength_model,
                    min: range.min,
                    max: range.max,
                    step: range.step,
                });
            }
        } else {
            const range = computeLoraStrengthRange(entry.rows.map(r => r.strength));
            addParam({
                id: sanitizeParamId(nodeId, "loras"),
                nodeId,
                field: "loras",
                label: prefix,
                placement: "primary",
                type: "lora_stack",
                format: kind,
                defaultValue: JSON.stringify(entry.rows),
                min: range.min,
                max: range.max,
                step: range.step,
                ...(kind === "comfy_group" ? { maxItems: 20 } : {}),
                dynamicEnum: { classType: "LoraLoaderModelOnly", inputName: "lora_name" },
            });
        }
    }

    // 3. Explicit HenjiccPSOption nodes (skip if already bound as prompt/seed/size source)
    for (const nodeId of graph.sortedNodeIds) {
        const node = graph.prompt[nodeId];
        if (node.class_type !== "HenjiccPSOption") continue;
        if (boundSpecialFields.has(fieldKey(nodeId, "control.value"))) continue;
        const param = buildParamFromPsOptionNode(nodeId, node);
        if (param) addParam(param);
    }

    // 4. Primitive* nodes connected to non-prompt / non-size / non-seed slots
    // Skip internal Primitive constants nested inside Subgraphs unless explicitly shown via overrides.
    for (const nodeId of graph.sortedNodeIds) {
        if (nodeId.includes(":")) continue;
        const node = graph.prompt[nodeId];
        if (!PRIMITIVE_CLASSES.has(node.class_type)) continue;
        const outEdges = graph.outgoing.get(nodeId) ?? [];
        if (outEdges.length === 0) continue;

        const valueField = "value" in node.inputs
            ? "value"
            : "string" in node.inputs
                ? "string"
                : "text" in node.inputs
                    ? "text"
                    : undefined;
        if (!valueField) continue;
        if (boundSpecialFields.has(fieldKey(nodeId, valueField))) continue;
        if (outEdges.some(edge => EXCLUDED_BATCH_COUNT_FIELD_PATTERN.test(edge.targetField))) continue;

        const firstTarget = outEdges[0];
        const targetNode = graph.prompt[firstTarget.targetNodeId];
        const label = node._meta?.title?.trim() || firstTarget.targetField;
        const param = buildParamFromNodeField(
            nodeId,
            node,
            valueField,
            "advanced",
            label,
            objectInfo,
            targetNode ? { classType: targetNode.class_type, inputName: firstTarget.targetField } : undefined,
        );
        if (param) addParam(param);
    }

    // 5. Apply user hideNodes overrides (supports both node ID strings and { nodeId, field })
    const hideRules = (overrides?.hideNodes ?? []).map(normalizeHideEntry).filter(Boolean);
    const filtered = params.filter(param => !hideRules.some(rule => (
        rule.nodeId === param.nodeId && (rule.field === undefined || rule.field === param.field)
    )));

    // 6. Apply user showNodes overrides (supports label, placement, order, min, max, step)
    const showRules = (overrides?.showNodes ?? []).map(normalizeShowEntry).filter(Boolean);
    const paramOrders = new Map();

    for (const rule of showRules) {
        const node = graph.prompt[rule.nodeId];
        if (!node) continue;

        if (rule.field) {
            const existingIdx = filtered.findIndex(p => p.nodeId === rule.nodeId && p.field === rule.field);
            if (existingIdx >= 0) {
                filtered[existingIdx] = applyShowRuleToParam(filtered[existingIdx], rule);
                if (rule.order !== undefined) {
                    paramOrders.set(fieldKey(rule.nodeId, rule.field), rule.order);
                }
                continue;
            }
            if (!(rule.field in node.inputs)) continue;
            const label = rule.label || `${node._meta?.title?.trim() || node.class_type}: ${rule.field}`;
            const created = buildParamFromNodeField(
                rule.nodeId,
                node,
                rule.field,
                rule.placement ?? "advanced",
                label,
                objectInfo,
            );
            if (created) {
                filtered.push(applyShowRuleToParam(created, rule));
                if (rule.order !== undefined) {
                    paramOrders.set(fieldKey(rule.nodeId, rule.field), rule.order);
                }
            }
        } else {
            // Whole-node show: update existing params if any, and expose eligible scalar widget fields.
            let matchedExisting = false;
            for (let i = 0; i < filtered.length; i += 1) {
                if (filtered[i].nodeId !== rule.nodeId) continue;
                matchedExisting = true;
                if (rule.placement || rule.order !== undefined) {
                    filtered[i] = applyShowRuleToParam(filtered[i], {
                        ...rule,
                        label: undefined,
                    });
                    if (rule.order !== undefined) {
                        paramOrders.set(fieldKey(filtered[i].nodeId, filtered[i].field), rule.order);
                    }
                }
            }
            const fields = collectExposableNodeFields(rule.nodeId, node, boundSpecialFields);
            for (const field of fields) {
                if (hideRules.some(h => h.nodeId === rule.nodeId && h.field === field)) continue;
                if (filtered.some(p => p.nodeId === rule.nodeId && p.field === field)) continue;
                const label = `${node._meta?.title?.trim() || node.class_type}: ${field}`;
                const created = buildParamFromNodeField(
                    rule.nodeId,
                    node,
                    field,
                    rule.placement ?? "advanced",
                    label,
                    objectInfo,
                );
                if (created) {
                    filtered.push(applyShowRuleToParam(created, { ...rule, label: undefined }));
                    if (rule.order !== undefined) {
                        paramOrders.set(fieldKey(rule.nodeId, field), rule.order);
                    }
                }
            }
            if (!matchedExisting && fields.length === 0) continue;
        }
    }

    // 7. Sort params: ordered entries come first ascending by order; unordered keep original order.
    if (paramOrders.size > 0) {
        filtered.sort((a, b) => {
            const ordA = paramOrders.get(fieldKey(a.nodeId, a.field));
            const ordB = paramOrders.get(fieldKey(b.nodeId, b.field));
            const hasA = ordA !== undefined;
            const hasB = ordB !== undefined;
            if (hasA && hasB) return ordA - ordB;
            if (hasA) return -1;
            if (hasB) return 1;
            return 0;
        });
    }

    return filtered;
}

function parseSuperLoaderMediaState(node) {
    const raw = node?.inputs?.media;
    if (typeof raw !== "string" || !raw.trim()) return null;
    try {
        const parsed = JSON.parse(raw);
        return isPlainObject(parsed) ? parsed : null;
    } catch {
        return null;
    }
}

function superLoaderSlotName(parsedMedia, slotIndex) {
    if (Array.isArray(parsedMedia?._output_names) && slotIndex < parsedMedia._output_names.length) {
        const raw = parsedMedia._output_names[slotIndex];
        return SUPER_OUTPUT_ALIASES[raw] ?? raw;
    }
    return SUPER_OUTPUT_NAMES[slotIndex] ?? "";
}

function mergeOverrides(uiOverrides, explicitOverrides) {
    const base = readGraphOverrides({ extra: { [GRAPH_EXTRA_KEY]: uiOverrides } });
    if (!isPlainObject(explicitOverrides)) return base;

    const merged = {
        ...base,
        showNodes: [...base.showNodes],
        hideNodes: [...base.hideNodes],
        outputRoles: { ...base.outputRoles },
        layerInputs: { ...base.layerInputs },
    };

    if (typeof explicitOverrides.workflowId === "string" && WORKFLOW_ID_RE.test(explicitOverrides.workflowId.trim())) {
        merged.workflowId = explicitOverrides.workflowId.trim();
    }
    if (typeof explicitOverrides.name === "string" && explicitOverrides.name.trim()) {
        merged.name = explicitOverrides.name.trim().slice(0, 120);
    }
    if (typeof explicitOverrides.category === "string" && VALID_CATEGORIES.has(explicitOverrides.category)) {
        merged.category = explicitOverrides.category;
    }
    const explicitModes = normalizeSupportedModes(explicitOverrides.supportedModes);
    if (explicitModes) {
        merged.supportedModes = explicitModes;
    }
    if (Array.isArray(explicitOverrides.showNodes)) {
        const seen = new Set();
        merged.showNodes = [];
        for (const item of explicitOverrides.showNodes) {
            const norm = normalizeShowEntry(item);
            if (!norm) continue;
            const key = `${norm.nodeId}:${norm.field ?? "*"}`;
            if (seen.has(key)) continue;
            seen.add(key);
            merged.showNodes.push(isRichShowEntry(norm) ? norm : norm.nodeId);
        }
    }
    if (Array.isArray(explicitOverrides.hideNodes)) {
        merged.hideNodes = explicitOverrides.hideNodes;
    }
    if (isPlainObject(explicitOverrides.outputRoles)) {
        for (const [nodeId, spec] of Object.entries(explicitOverrides.outputRoles)) {
            const norm = normalizeOutputRoleOverride(spec);
            if (norm) merged.outputRoles[normalizeNodeId(nodeId)] = norm;
        }
    }
    if (isPlainObject(explicitOverrides.layerInputs)) {
        for (const [nodeId, spec] of Object.entries(explicitOverrides.layerInputs)) {
            const norm = normalizeLayerInputEntry(nodeId, spec);
            if (norm) merged.layerInputs[normalizeNodeId(nodeId)] = norm;
        }
    } else if (Array.isArray(explicitOverrides.layerInputs)) {
        for (const spec of explicitOverrides.layerInputs) {
            if (!isPlainObject(spec)) continue;
            const id = normalizeNodeId(spec.nodeId);
            const norm = normalizeLayerInputEntry(id, spec);
            if (id && norm) merged.layerInputs[id] = norm;
        }
    }
    const crop = normalizeCropStitch(explicitOverrides.cropStitch);
    if (crop) merged.cropStitch = crop;
    if (isPlainObject(explicitOverrides.size)) {
        merged.size = { ...(merged.size ?? {}), ...explicitOverrides.size };
    }
    return merged;
}

function hasCustomOverrides(overrides) {
    if (!isPlainObject(overrides)) return false;
    return Boolean(
        overrides.category ||
        (Array.isArray(overrides.supportedModes) && overrides.supportedModes.length > 0) ||
        (Array.isArray(overrides.showNodes) && overrides.showNodes.length > 0) ||
        (Array.isArray(overrides.hideNodes) && overrides.hideNodes.length > 0) ||
        (isPlainObject(overrides.outputRoles) && Object.keys(overrides.outputRoles).length > 0) ||
        (isPlainObject(overrides.layerInputs) && Object.keys(overrides.layerInputs).length > 0) ||
        overrides.cropStitch ||
        overrides.size,
    );
}

function isSwitchClass(classType) {
    return classType === "ComfySwitchNode" || /switch/i.test(classType);
}

function inferSupportedModes(graph, inputs, category, superLoaderId, parsedSuperMedia, overrideModes) {
    if (Array.isArray(overrideModes) && overrideModes.length > 0) {
        return overrideModes;
    }
    if (category !== "edit" || !inputs.prompt || !inputs.sourceImage) {
        return undefined;
    }

    // Dual-mode workflow: SuperLoader's `has_images` (or ReferenceList's `text_mode`)
    // drives a switch node to route between T2I (Generate) and I2I (Edit).
    if (superLoaderId) {
        const superOut = graph.outgoing.get(superLoaderId) ?? [];
        for (const edge of superOut) {
            const slotName = superLoaderSlotName(parsedSuperMedia, edge.sourceSlot);
            const target = graph.prompt[edge.targetNodeId];
            if (!target) continue;
            if (slotName === "has_images" && isSwitchClass(target.class_type)) {
                return ["edit", "generate"];
            }
        }
    }

    for (const nodeId of graph.sortedNodeIds) {
        if (graph.prompt[nodeId].class_type !== "HenjiccQwenReferenceList") continue;
        for (const edge of graph.outgoing.get(nodeId) ?? []) {
            if (edge.sourceSlot !== 1) continue;
            const target = graph.prompt[edge.targetNodeId];
            if (target && isSwitchClass(target.class_type)) {
                return ["edit", "generate"];
            }
        }
    }

    return undefined;
}

/**
 * Deterministic ComfyUI API prompt analyzer producing a validated `HenjiWorkflowPackage`
 * matching `ps_bridge/protocol.py` (`validate_workflow_package`).
 */
export function analyzeComfyPrompt(prompt, options = {}) {
    if (isUiWorkflowJson(prompt)) {
        throw new Error(
            "ComfyUI UI workflow JSON detected (contains top-level nodes/links arrays). Please pass an API format prompt.",
        );
    }
    if (!isComfyApiPrompt(prompt)) {
        throw new Error(
            "Invalid ComfyUI API prompt: expected a non-empty map of node IDs to { class_type, inputs }.",
        );
    }

    const graph = buildGraphIndex(prompt);
    const requirements = extractRequirements(graph);
    const uiOverrides = options.uiWorkflow ? readGraphOverrides(options.uiWorkflow) : undefined;
    const overrides = mergeOverrides(uiOverrides, options.overrides);

    // --- Priority 1: Explicit contract nodes ---
    let hasContractNodes = false;
    let superLoaderId;
    let resolutionBoardId;
    const contractLayerIds = [];
    const contractOutputIds = [];

    for (const nodeId of graph.sortedNodeIds) {
        const cls = graph.prompt[nodeId].class_type;
        if (cls === "HenjiccSuperLoader" && !superLoaderId) {
            superLoaderId = nodeId;
            hasContractNodes = true;
        } else if (cls === "HenjiccResolutionBoard" && !resolutionBoardId) {
            resolutionBoardId = nodeId;
            hasContractNodes = true;
        } else if (cls === "HenjiccLayerInput") {
            contractLayerIds.push(nodeId);
            hasContractNodes = true;
        } else if (cls === "HenjiccOutput") {
            contractOutputIds.push(nodeId);
            hasContractNodes = true;
        } else if (cls === "HenjiccPSOption") {
            hasContractNodes = true;
        }
    }

    const inputs = {};
    const layerBindings = [];
    const layerNodeIds = new Set();
    const usedLayerIds = new Set();

    const registerLayer = (nodeId, field, label, required, explicitId) => {
        let baseId = explicitId ? slugify(explicitId, `layer_${nodeId}`) : slugify(label, `layer_${nodeId}`);
        if (usedLayerIds.has(baseId)) baseId = `${baseId}_${nodeId}`;
        usedLayerIds.add(baseId);
        layerNodeIds.add(nodeId);
        layerBindings.push({ id: baseId, nodeId, field, label, required });
    };

    // Contract: HenjiccSuperLoader (supports both real V3 `media` JSON schema and multi-field schema)
    const superLoaderNode = superLoaderId ? graph.prompt[superLoaderId] : undefined;
    let parsedSuperMedia = null;
    if (superLoaderId && superLoaderNode) {
        const hasMultiFieldSchema =
            "prompt" in superLoaderNode.inputs ||
            "source_image" in superLoaderNode.inputs ||
            "mask_image" in superLoaderNode.inputs;

        const superMultiple =
            typeof superLoaderNode.inputs.multiple_of === "number" && superLoaderNode.inputs.multiple_of > 0
                ? Math.round(superLoaderNode.inputs.multiple_of)
                : inferMultipleOf(graph, requirements);

        if (hasMultiFieldSchema) {
            inputs.prompt = { nodeId: superLoaderId, field: "prompt", kind: "super_loader" };
            if ("negative_prompt" in superLoaderNode.inputs) {
                inputs.negativePrompt = { nodeId: superLoaderId, field: "negative_prompt" };
            }
            inputs.sourceImage = {
                nodeId: superLoaderId,
                field: "source_image" in superLoaderNode.inputs ? "source_image" : "image",
                kind: "super_loader",
            };
            inputs.mask = {
                nodeId: superLoaderId,
                field: "mask_image" in superLoaderNode.inputs ? "mask_image" : "mask",
                kind: "super_loader",
            };
            const rawMaxRefs = superLoaderNode.inputs.max_reference_images;
            inputs.referenceImages = [{
                nodeId: superLoaderId,
                field: "reference_images" in superLoaderNode.inputs ? "reference_images" : "ref_images",
                kind: "super_loader",
                maxCount: typeof rawMaxRefs === "number" && rawMaxRefs > 0 ? Math.round(rawMaxRefs) : 8,
            }];
            inputs.size = {
                superLoaderNodeId: superLoaderId,
                ...("width" in superLoaderNode.inputs ? { widthTarget: { nodeId: superLoaderId, field: "width" } } : {}),
                ...("height" in superLoaderNode.inputs ? { heightTarget: { nodeId: superLoaderId, field: "height" } } : {}),
                multipleOf: superMultiple,
            };
        } else {
            // Native ComfyUI-Henjicc V3 schema (`inputs: { media: JSON }`, 8 outputs)
            parsedSuperMedia = parseSuperLoaderMediaState(superLoaderNode);
            const outgoing = graph.outgoing.get(superLoaderId) ?? [];
            const connectedSlots = new Set(outgoing.map(edge => superLoaderSlotName(parsedSuperMedia, edge.sourceSlot)));
            const hasConnections = connectedSlots.size > 0;
            const usesMedia = !hasConnections || connectedSlots.has("media");
            const usesPrompt = !hasConnections || connectedSlots.has("prompt") || usesMedia;
            const usesPrimaryImage = !hasConnections || connectedSlots.has("primary_image") || usesMedia;
            const usesPrimaryMask = !hasConnections || connectedSlots.has("primary_mask") || connectedSlots.has("has_mask") || Boolean(parsedSuperMedia?.mask_path);
            const usesPreset = !hasConnections || connectedSlots.has("preset");

            if (usesPrompt) {
                inputs.prompt = { nodeId: superLoaderId, field: "media", kind: "super_loader" };
            }
            if (usesPrimaryImage) {
                inputs.sourceImage = { nodeId: superLoaderId, field: "media", kind: "super_loader" };
            }
            if (usesPrimaryMask) {
                inputs.mask = {
                    nodeId: superLoaderId,
                    field: "media",
                    kind: "super_loader",
                    ...(parsedSuperMedia?.invert_mask === true ? { invert: true } : {}),
                };
            }
            if (usesMedia) {
                const profile = parsedSuperMedia?.profile;
                const maxRefs = profile === "qwen" ? 10 : profile === "general" ? 16 : 8;
                inputs.referenceImages = [{
                    nodeId: superLoaderId,
                    field: "media",
                    kind: "super_loader",
                    maxCount: maxRefs,
                }];
            }
            if (usesPreset || resolutionBoardId) {
                inputs.size = {
                    superLoaderNodeId: superLoaderId,
                    multipleOf: superMultiple,
                };
            }
        }
    }

    // Contract: HenjiccResolutionBoard
    if (resolutionBoardId) {
        const boardNode = graph.prompt[resolutionBoardId];
        const parsedAlignment = typeof boardNode.inputs.alignment === "string" && /^\d+$/.test(boardNode.inputs.alignment)
            ? Number(boardNode.inputs.alignment)
            : undefined;
        const profileGrid =
            boardNode.inputs.profile === "qwen21"
                ? 32
                : boardNode.inputs.profile === "general"
                    ? 8
                    : undefined;
        const boardMultiple =
            typeof boardNode.inputs.multiple_of === "number" && boardNode.inputs.multiple_of > 0
                ? Math.round(boardNode.inputs.multiple_of)
                : parsedAlignment && parsedAlignment > 0
                    ? Math.max(parsedAlignment, profileGrid === 32 ? 32 : parsedAlignment)
                    : profileGrid ?? inputs.size?.multipleOf ?? inferMultipleOf(graph, requirements);

        const widthField = "target_width" in boardNode.inputs
            ? "target_width"
            : "width" in boardNode.inputs
                ? "width"
                : undefined;
        const heightField = "target_height" in boardNode.inputs
            ? "target_height"
            : "height" in boardNode.inputs
                ? "height"
                : undefined;

        inputs.size = {
            ...(inputs.size ?? { multipleOf: boardMultiple }),
            resolutionBoardNodeId: resolutionBoardId,
            multipleOf: boardMultiple,
            ...(!inputs.size?.widthTarget && widthField ? { widthTarget: { nodeId: resolutionBoardId, field: widthField } } : {}),
            ...(!inputs.size?.heightTarget && heightField ? { heightTarget: { nodeId: resolutionBoardId, field: heightField } } : {}),
            ...(typeof boardNode.inputs.min_side === "number" ? { minSide: boardNode.inputs.min_side } : {}),
            ...(typeof boardNode.inputs.max_side === "number" ? { maxSide: boardNode.inputs.max_side } : {}),
            ...(typeof boardNode.inputs.min_megapixels === "number" && boardNode.inputs.min_megapixels > 0 ? { minMegapixels: boardNode.inputs.min_megapixels } : {}),
            ...(typeof boardNode.inputs.megapixels === "number" ? { megapixels: boardNode.inputs.megapixels } : {}),
        };
    }

    // Contract: HenjiccLayerInput
    for (const nodeId of contractLayerIds) {
        const node = graph.prompt[nodeId];
        const field = "layer_image" in node.inputs ? "layer_image" : "image";
        const label =
            (typeof node.inputs.role_name === "string" && node.inputs.role_name.trim()) ||
            (typeof node.inputs.label === "string" && node.inputs.label.trim()) ||
            node._meta?.title?.trim() ||
            `Layer ${nodeId}`;
        const required = typeof node.inputs.required === "boolean" ? node.inputs.required : false;
        registerLayer(nodeId, field, label, required);
    }

    // User layer input overrides (`extra.henjicc_ps.layerInputs`)
    for (const [overrideNodeId, spec] of Object.entries(overrides.layerInputs)) {
        const targetNode = graph.prompt[overrideNodeId];
        if (!targetNode || layerNodeIds.has(overrideNodeId)) continue;
        const label = spec.label || targetNode._meta?.title?.trim() || `Layer ${overrideNodeId}`;
        registerLayer(overrideNodeId, spec.field || "image", label, spec.required ?? true, spec.id);
    }

    if (layerBindings.length > 0) {
        inputs.layers = layerBindings;
    }

    // --- Priority 2: Zero-modification vanilla graph topology inference ---
    const inferredPrompts = inferPrompts(graph, inputs.prompt, inputs.negativePrompt);
    if (inferredPrompts.prompt) inputs.prompt = inferredPrompts.prompt;
    if (inferredPrompts.negativePrompt) inputs.negativePrompt = inferredPrompts.negativePrompt;

    const inferredImages = inferImagesAndMasks(graph, layerNodeIds, {
        sourceImage: inputs.sourceImage,
        mask: inputs.mask,
        referenceImages: inputs.referenceImages,
    });
    if (inferredImages.sourceImage) inputs.sourceImage = inferredImages.sourceImage;
    if (inferredImages.mask) inputs.mask = inferredImages.mask;
    if (inferredImages.referenceImages) inputs.referenceImages = inferredImages.referenceImages;

    const inferredSize = inferSize(graph, requirements, inputs.size, overrides.size);
    if (inferredSize) inputs.size = inferredSize;

    const inferredSeeds = inferSeeds(graph);
    if (inferredSeeds) inputs.seeds = inferredSeeds;

    // --- Category, supportedModes, outputs, curated params, cropStitch ---
    const category = inferCategory(graph, inputs, superLoaderNode, overrides.category, overrides.outputRoles);
    const supportedModes = inferSupportedModes(
        graph,
        inputs,
        category,
        superLoaderId,
        parsedSuperMedia,
        overrides.supportedModes,
    );
    const defaultContractRole = category === "layer_decomposition"
        ? "layer_stack"
        : category === "edit" || category === "erase" || category === "outpaint"
            ? "edit_result"
            : "generated_layer";

    const outputs = contractOutputIds.length > 0
        ? contractOutputIds.map(nodeId => parseContractOutputNode(
            nodeId,
            graph.prompt[nodeId],
            defaultContractRole,
            overrides.outputRoles[nodeId],
        ))
        : inferVanillaOutputs(graph, category, overrides.outputRoles);

    const boundSpecialFields = new Set();
    if (inputs.prompt) boundSpecialFields.add(fieldKey(inputs.prompt.nodeId, inputs.prompt.field));
    if (inputs.negativePrompt) boundSpecialFields.add(fieldKey(inputs.negativePrompt.nodeId, inputs.negativePrompt.field));
    if (inputs.size?.widthTarget) boundSpecialFields.add(fieldKey(inputs.size.widthTarget.nodeId, inputs.size.widthTarget.field));
    if (inputs.size?.heightTarget) boundSpecialFields.add(fieldKey(inputs.size.heightTarget.nodeId, inputs.size.heightTarget.field));
    for (const seed of inputs.seeds ?? []) {
        boundSpecialFields.add(fieldKey(seed.nodeId, seed.field));
    }

    const params = inferCuratedParams(graph, category, boundSpecialFields, overrides, options.objectInfo);

    const disableDefaultCropStitch =
        category === "layer_decomposition" ||
        category === "outpaint" ||
        (outputs.length > 0 && outputs.every(o => o.role === "svg_vector" || o.role === "layer_stack"));
    if (inputs.prompt) {
        const promptNode = graph.prompt[inputs.prompt.nodeId];
        const rawText = promptNode?.inputs?.[inputs.prompt.field];
        const isEmptyDefault = typeof rawText === "string" && rawText.trim().length === 0;
        const title = String(promptNode?._meta?.title ?? "");
        const titleOptional = /\boptional\b|可选/i.test(title);
        const allLayerStack = outputs.length > 0 && outputs.every(o => o.role === "layer_stack");
        if (isEmptyDefault && (titleOptional || allLayerStack || category === "layer_decomposition")) {
            inputs.prompt = { ...inputs.prompt, optional: true };
        }
    }
    const cropStitch = overrides.cropStitch ?? {
        enabled: !disableDefaultCropStitch && (category === "erase" || (category === "edit" && Boolean(inputs.mask || inputs.sourceImage))),
        contextPaddingRatio: 0.35,
        minPaddingPx: 64,
    };

    const binding = {
        inputs,
        params,
        outputs,
        cropStitch,
    };

    const bindingSource = hasCustomOverrides(overrides)
        ? "custom"
        : hasContractNodes
            ? "contract_nodes"
            : "auto";

    const contentHash = canonicalContentHash(prompt, binding);
    const explicitId = typeof options.id === "string" ? options.id.trim() : "";
    const id = WORKFLOW_ID_RE.test(explicitId)
        ? explicitId
        : overrides.workflowId && WORKFLOW_ID_RE.test(overrides.workflowId)
            ? overrides.workflowId
            : `wf_${contentHash.slice(0, 12)}`;

    const rawName =
        overrides.name ||
        (typeof options.name === "string" ? options.name.trim() : "") ||
        (typeof options.uiWorkflow?.extra?.workflow_name === "string" ? options.uiWorkflow.extra.workflow_name.trim() : "") ||
        "ComfyUI Workflow";
    const name = rawName.slice(0, 120) || "ComfyUI Workflow";

    const revision = Number.isInteger(options.revision) && options.revision >= 1 ? options.revision : 1;
    const updatedAt = typeof options.updatedAt === "string" && options.updatedAt.trim()
        ? options.updatedAt.trim()
        : new Date().toISOString();

    return {
        schemaVersion: PROTOCOL_VERSION,
        id,
        name,
        revision,
        updatedAt,
        contentHash,
        category,
        ...(supportedModes ? { supportedModes } : {}),
        bindingSource,
        prompt,
        uiWorkflow: options.uiWorkflow ?? null,
        binding,
        requirements,
    };
}

function classifyNonImageNodeByObjectInfo(classType, objectInfo) {
    if (!isPlainObject(objectInfo)) return null;
    const def = objectInfo[classType];
    if (!isPlainObject(def) || def.output_node !== true) return null;
    const inputBuckets = [def.input?.required, def.input?.optional].filter(isPlainObject);
    const seenTypes = new Set();
    for (const bucket of inputBuckets) {
        for (const spec of Object.values(bucket)) {
            if (!Array.isArray(spec) || spec.length === 0) continue;
            const rawType = typeof spec[0] === "string" ? spec[0].toUpperCase() : "";
            if (rawType) seenTypes.add(rawType);
        }
    }
    if (seenTypes.has("VIDEO")) return "video";
    if (seenTypes.has("AUDIO")) return "audio";
    if (
        seenTypes.has("MESH") ||
        seenTypes.has("VOXEL") ||
        seenTypes.has("SPLAT") ||
        seenTypes.has("FILE_3D") ||
        seenTypes.has("3D")
    ) {
        return "3d";
    }
    return null;
}

function classifyNonImageOutputNode(graph, nodeId, objectInfo) {
    const node = graph.prompt[nodeId];
    if (!node) return null;
    const cls = node.class_type;
    if (cls === "HenjiccOutput" || ALL_VANILLA_OUTPUT_CLASSES.has(cls)) return null;

    const hasOutgoing = (graph.outgoing.get(nodeId) ?? []).length > 0;

    // Nodes that produce VIDEO/AUDIO tensors (e.g. CreateVideo, HenjiccH3VideoOutput, HenjiccAudioMix)
    // count as non-image terminal outputs when nothing consumes them downstream.
    if (cls === "CreateVideo" || cls === "HenjiccH3VideoOutput") {
        return hasOutgoing ? null : "video";
    }
    if (cls === "HenjiccAudioMix") {
        return hasOutgoing ? null : "audio";
    }

    if (VIDEO_OUTPUT_CLASSES.has(cls) || VIDEO_OUTPUT_PATTERN.test(cls)) return "video";
    if (AUDIO_OUTPUT_CLASSES.has(cls) || AUDIO_OUTPUT_PATTERN.test(cls)) return "audio";
    if (MODEL3D_OUTPUT_CLASSES.has(cls) || MODEL3D_OUTPUT_PATTERN.test(cls)) return "3d";

    const byInfo = classifyNonImageNodeByObjectInfo(cls, objectInfo);
    if (byInfo) return byInfo;

    return null;
}

/**
 * Determines whether a ComfyUI API prompt produces Photoshop-compatible image/mask
 * outputs or should be blocked from syncing (e.g., video, audio, 3D, or no image output).
 */
export function assessPsCompatibility(prompt, options = {}) {
    if (!isPlainObject(prompt) || isUiWorkflowJson(prompt) || Object.keys(prompt).length === 0) {
        return {
            compatible: false,
            mediaKind: "none",
            reason: "empty",
            nonImageNodeIds: [],
            imageOutputCount: 0,
        };
    }

    const graph = buildGraphIndex(prompt);
    const uiOverrides = options.uiWorkflow ? readGraphOverrides(options.uiWorkflow) : undefined;
    const overrides = mergeOverrides(uiOverrides, options.overrides);
    const objectInfo = options.objectInfo;

    const contractOutputIds = graph.sortedNodeIds.filter(
        id => graph.prompt[id].class_type === "HenjiccOutput",
    );
    const explicitRoleIds = Object.keys(overrides.outputRoles ?? {}).filter(id => Boolean(graph.prompt[id]));

    // Explicit HenjiccOutput nodes or user PS output overrides always opt the workflow in.
    if (contractOutputIds.length > 0 || explicitRoleIds.length > 0) {
        return {
            compatible: true,
            mediaKind: "image",
            reason: null,
            nonImageNodeIds: [],
            imageOutputCount: Math.max(contractOutputIds.length, explicitRoleIds.length),
        };
    }

    const nonImageKinds = new Set();
    const nonImageNodeIds = [];
    for (const nodeId of graph.sortedNodeIds) {
        const kind = classifyNonImageOutputNode(graph, nodeId, objectInfo);
        if (kind) {
            nonImageKinds.add(kind);
            nonImageNodeIds.push(nodeId);
        }
    }

    if (nonImageKinds.size > 0) {
        const primaryKind = nonImageKinds.has("video")
            ? "video"
            : nonImageKinds.has("audio")
                ? "audio"
                : "3d";
        return {
            compatible: false,
            mediaKind: primaryKind,
            reason: `${primaryKind}_output`,
            nonImageNodeIds,
            imageOutputCount: 0,
        };
    }

    const vanillaOutputs = inferVanillaOutputs(graph, "generate", overrides.outputRoles);
    if (vanillaOutputs.length === 0) {
        return {
            compatible: false,
            mediaKind: "none",
            reason: "no_image_output",
            nonImageNodeIds: [],
            imageOutputCount: 0,
        };
    }

    return {
        compatible: true,
        mediaKind: "image",
        reason: null,
        nonImageNodeIds: [],
        imageOutputCount: vanillaOutputs.length,
    };
}

export const analyzeComfyApiPrompt = analyzeComfyPrompt;
