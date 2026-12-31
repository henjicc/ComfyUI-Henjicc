import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

import {
    GRAPH_EXTRA_KEY,
    PROTOCOL_VERSION,
    WORKFLOW_ID_RE,
    analyzeComfyPrompt,
    assessPsCompatibility,
    canonicalContentHash,
    getNodeOutputRoleOverride,
    isNodeExposedOverride,
    isNodeLayerInputOverride,
    isUiWorkflowJson,
    readGraphOverrides,
    resolveExecutionNodeId,
    walkUiGraph,
    writeNodeOverride,
} from "../web/ps/graph-analyzer.js";
import { createPsBridgePanel, createTranslator, getCompatibilityMessageKey } from "../web/ps/publisher-ui.js";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function findPythonExecutable() {
    const candidates = [
        process.env.COMFYUI_PYTHON,
        process.env.PYTHON,
        "python",
        "python3",
    ].filter(Boolean);
    for (const candidate of candidates) {
        if (path.isAbsolute(candidate) && !existsSync(candidate)) continue;
        try {
            execFileSync(candidate, ["--version"], { stdio: "ignore" });
            return candidate;
        } catch {
            // Try next candidate
        }
    }
    return null;
}

function validatePackagesWithPython(packages) {
    const python = findPythonExecutable();
    assert.ok(python, "Python executable must be available for ps_bridge.protocol cross-validation");

    const script = [
        "import importlib.util, json, pathlib, sys",
        "repo = pathlib.Path(sys.argv[1])",
        "spec = importlib.util.spec_from_file_location('ps_protocol', repo / 'ps_bridge' / 'protocol.py')",
        "mod = importlib.util.module_from_spec(spec)",
        "spec.loader.exec_module(mod)",
        "pkgs = json.loads(sys.stdin.read())",
        "results = []",
        "for pkg in pkgs:",
        "    validated = mod.validate_workflow_package(pkg)",
        "    py_hash = mod.canonical_content_hash(validated['prompt'], validated['binding'])",
        "    results.append({'id': validated['id'], 'contentHash': validated['contentHash'], 'pyHash': py_hash, 'category': validated['category'], 'bindingSource': validated['bindingSource']})",
        "print(json.dumps(results))",
    ].join("\n");

    const stdout = execFileSync(python, ["-c", script, REPO_ROOT], {
        input: JSON.stringify(packages),
        encoding: "utf8",
    });
    return JSON.parse(stdout);
}

function buildFluxT2iPrompt() {
    return {
        "1": {
            class_type: "UNETLoader",
            inputs: { unet_name: "flux1-dev.safetensors", weight_dtype: "fp8_e4m3fn" },
        },
        "2": {
            class_type: "LoraLoaderModelOnly",
            inputs: { model: ["1", 0], lora_name: "film_grain.safetensors", strength_model: 0.75 },
        },
        "3": {
            class_type: "DualCLIPLoader",
            inputs: { clip_name1: "t5xxl_fp8.safetensors", clip_name2: "clip_l.safetensors", type: "flux" },
        },
        "4": {
            class_type: "PrimitiveStringMultiline",
            inputs: { value: "a sunlit mountain cabin" },
            _meta: { title: "Prompt" },
        },
        "5": {
            class_type: "CLIPTextEncode",
            inputs: { text: ["4", 0], clip: ["3", 0] },
        },
        "6": {
            class_type: "FluxGuidance",
            inputs: { conditioning: ["5", 0], guidance: ["15", 0] },
        },
        "7": {
            class_type: "BasicGuider",
            inputs: { model: ["2", 0], conditioning: ["6", 0] },
        },
        "8": {
            class_type: "EmptySD3LatentImage",
            inputs: { width: 1024, height: 1024, batch_size: 1 },
        },
        "9": {
            class_type: "RandomNoise",
            inputs: { noise_seed: 123456 },
        },
        "10": {
            class_type: "SamplerCustomAdvanced",
            inputs: {
                noise: ["9", 0],
                guider: ["7", 0],
                sampler: ["11", 0],
                sigmas: ["12", 0],
                latent_image: ["8", 0],
            },
        },
        "11": { class_type: "KSamplerSelect", inputs: { sampler_name: "euler" } },
        "12": {
            class_type: "BasicScheduler",
            inputs: { model: ["2", 0], scheduler: "simple", steps: 20, denoise: 1.0 },
        },
        "13": { class_type: "VAELoader", inputs: { vae_name: "ae.safetensors" } },
        "14": { class_type: "VAEDecode", inputs: { samples: ["10", 0], vae: ["13", 0] } },
        "15": { class_type: "PrimitiveFloat", inputs: { value: 3.5 }, _meta: { title: "Guidance" } },
        "16": { class_type: "PreviewImage", inputs: { images: ["14", 0] }, _meta: { title: "Debug Preview" } },
        "17": { class_type: "SaveImage", inputs: { images: ["14", 0], filename_prefix: "flux_out" } },
    };
}

function buildSdxlInpaintPrompt() {
    return {
        "1": { class_type: "CheckpointLoaderSimple", inputs: { ckpt_name: "sd_xl_base_1.0.safetensors" } },
        "2": { class_type: "CLIPTextEncode", inputs: { text: "a red fox", clip: ["1", 1] } },
        "3": { class_type: "CLIPTextEncode", inputs: { text: "blurry, artifacts", clip: ["1", 1] } },
        "4": { class_type: "LoadImage", inputs: { image: "canvas.png" } },
        "5": { class_type: "GrowMask", inputs: { mask: ["4", 1], expand: 8, tapered_corners: true } },
        "6": {
            class_type: "VAEEncodeForInpaint",
            inputs: { pixels: ["4", 0], vae: ["1", 2], mask: ["5", 0], grow_mask_by: 6 },
        },
        "7": {
            class_type: "KSampler",
            inputs: {
                model: ["1", 0],
                positive: ["2", 0],
                negative: ["3", 0],
                latent_image: ["6", 0],
                seed: 42,
                steps: 25,
                cfg: 7.0,
                sampler_name: "dpmpp_2m",
                scheduler: "karras",
                denoise: 0.8,
            },
        },
        "8": { class_type: "VAEDecode", inputs: { samples: ["7", 0], vae: ["1", 2] } },
        "9": { class_type: "SaveImage", inputs: { images: ["8", 0], filename_prefix: "inpaint" } },
    };
}

function buildQwenContractPrompt() {
    const compactMedia = JSON.stringify({
        version: 1,
        profile: "qwen",
        items: [{ id: "src", path: "hero.png" }],
        prompt: ["make it golden hour"],
        mask_path: "henjicc/ps/mask.png",
        invert_mask: false,
        _output_names: ["media", "prompt", "preset", "primary_image", "primary_mask"],
    });
    return {
        "1": {
            class_type: "HenjiccSuperLoader",
            inputs: { media: compactMedia },
        },
        "2": {
            class_type: "HenjiccResolutionBoard",
            inputs: {
                mode: "preset",
                profile: "qwen21",
                width: 1024,
                height: 1024,
                megapixels: 4.2,
                fit: true,
                preset: ["1", 2],
                alignment: "16",
            },
        },
        "2b": {
            class_type: "HenjiccQwenReferenceList",
            inputs: { media: ["1", 0], reference_megapixels: 1.0, alignment: "32" },
        },
        "3": {
            class_type: "TextEncodeQwenImageEditPlus",
            inputs: { prompt: ["1", 1], image1: ["1", 3], images: ["2b", 0] },
        },
        "4": {
            class_type: "KSampler",
            inputs: { positive: ["3", 0], seed: 99, denoise: 0.95 },
        },
        "5": {
            class_type: "HenjiccOutput",
            inputs: {
                images: ["4", 0],
                mask: ["1", 4],
                layer_name: "Qwen Edit Result",
                output_mode: "edit_result",
                "output_mode.post_process": "align_and_blend",
                "output_mode.blend_mode": "softLight",
                "output_mode.opacity": 85,
                "output_mode.save_to_disk": false,
            },
        },
    };
}

function buildUpscalePrompt() {
    return {
        "1": { class_type: "LoadImage", inputs: { image: "in.png" } },
        "2": { class_type: "UpscaleModelLoader", inputs: { model_name: "4x-UltraSharp.pth" } },
        "3": { class_type: "ImageUpscaleWithModel", inputs: { upscale_model: ["2", 0], image: ["1", 0] } },
        "4": { class_type: "SaveImage", inputs: { images: ["3", 0], filename_prefix: "upscaled" } },
    };
}

function buildRmbgPrompt() {
    return {
        "1": { class_type: "LoadImage", inputs: { image: "portrait.png" } },
        "2": { class_type: "RMBG", inputs: { image: ["1", 0], model: "RMBG-2.0" } },
        "3": { class_type: "SaveImage", inputs: { images: ["2", 0], filename_prefix: "cutout" } },
        "4": { class_type: "MaskPreview", inputs: { mask: ["2", 1] } },
    };
}

function buildLayerInputPrompt() {
    return {
        "1": { class_type: "HenjiccLayerInput", inputs: { image: "", role_name: "Foreground", required: true } },
        "2": { class_type: "HenjiccLayerInput", inputs: { image: "", role_name: "Background", required: false } },
        "3": { class_type: "LoadImage", inputs: { image: "style.png" } },
        "4": { class_type: "IPAdapterApply", inputs: { image: ["3", 0] } },
        "5": { class_type: "KSampler", inputs: { seed: 7, steps: 20, cfg: 6.5, denoise: 0.65 } },
        "6": { class_type: "SaveImage", inputs: { images: ["5", 0], filename_prefix: "comp" } },
    };
}

test("rejects ComfyUI UI workflow JSON format passed as prompt", () => {
    const uiWorkflow = {
        last_node_id: 5,
        last_link_id: 3,
        nodes: [{ id: 1, type: "KSampler" }],
        links: [[1, 1, 0, 2, 0, "LATENT"]],
    };
    assert.equal(isUiWorkflowJson(uiWorkflow), true);
    assert.throws(() => analyzeComfyPrompt(uiWorkflow), /API format/i);
});

test("analyzes vanilla Flux T2I workflow (multipleOf 16, Primitive*, LoRA, debug PreviewImage exclusion)", () => {
    const pkg = analyzeComfyPrompt(buildFluxT2iPrompt(), { name: "Flux Dev T2I" });

    assert.equal(pkg.schemaVersion, PROTOCOL_VERSION);
    assert.match(pkg.id, WORKFLOW_ID_RE);
    assert.equal(pkg.category, "generate");
    assert.equal(pkg.bindingSource, "auto");
    assert.deepEqual(pkg.binding.inputs.prompt, { nodeId: "4", field: "value", kind: "text" });
    assert.deepEqual(pkg.binding.inputs.size, {
        widthTarget: { nodeId: "8", field: "width" },
        heightTarget: { nodeId: "8", field: "height" },
        multipleOf: 16,
    });
    assert.deepEqual(pkg.binding.inputs.seeds, [{ nodeId: "9", field: "noise_seed", mode: "randomize" }]);
    assert.deepEqual(pkg.binding.outputs, [{ nodeId: "17", role: "generated_layer", postProcess: "auto" }]);
    assert.equal(pkg.binding.cropStitch.enabled, false);

    const paramIds = pkg.binding.params.map(p => p.id);
    assert.ok(paramIds.includes("node_12_denoise"));
    assert.ok(paramIds.includes("node_2_lora_name"));
    assert.ok(paramIds.includes("node_2_strength_model"));
    assert.ok(paramIds.includes("node_15_value"));
    assert.ok(!paramIds.includes("node_4_value"));
    assert.equal(pkg.binding.params.find(p => p.id === "node_12_denoise").placement, "advanced");
    assert.deepEqual(pkg.binding.params.find(p => p.id === "node_2_lora_name").dynamicEnum, {
        classType: "LoraLoaderModelOnly",
        inputName: "lora_name",
    });

    assert.ok(pkg.requirements.nodeClasses.includes("FluxGuidance"));
    assert.deepEqual(pkg.requirements.modelRefs, [
        { classType: "DualCLIPLoader", field: "clip_name1", value: "t5xxl_fp8.safetensors" },
        { classType: "DualCLIPLoader", field: "clip_name2", value: "clip_l.safetensors" },
        { classType: "LoraLoaderModelOnly", field: "lora_name", value: "film_grain.safetensors" },
        { classType: "UNETLoader", field: "unet_name", value: "flux1-dev.safetensors" },
        { classType: "VAELoader", field: "vae_name", value: "ae.safetensors" },
    ]);
    assert.equal(pkg.contentHash, canonicalContentHash(pkg.prompt, pkg.binding));
});

test("analyzes vanilla SDXL Inpaint workflow (positive/negative, alpha mask, primary denoise, cropStitch 0.35)", () => {
    const pkg = analyzeComfyPrompt(buildSdxlInpaintPrompt(), { name: "SDXL Inpaint" });

    assert.equal(pkg.category, "edit");
    assert.deepEqual(pkg.binding.inputs.prompt, { nodeId: "2", field: "text", kind: "text" });
    assert.deepEqual(pkg.binding.inputs.negativePrompt, { nodeId: "3", field: "text" });
    assert.deepEqual(pkg.binding.inputs.sourceImage, { nodeId: "4", field: "image", kind: "load_image" });
    assert.deepEqual(pkg.binding.inputs.mask, { nodeId: "4", field: "image", kind: "load_image_alpha" });
    assert.deepEqual(pkg.binding.inputs.seeds, [{ nodeId: "7", field: "seed", mode: "randomize" }]);
    assert.deepEqual(pkg.binding.outputs, [{ nodeId: "9", role: "edit_result", postProcess: "auto" }]);
    assert.deepEqual(pkg.binding.cropStitch, {
        enabled: true,
        contextPaddingRatio: 0.35,
        minPaddingPx: 64,
    });

    const denoise = pkg.binding.params.find(p => p.field === "denoise");
    assert.deepEqual(denoise, {
        id: "node_7_denoise",
        nodeId: "7",
        field: "denoise",
        label: "Denoise",
        placement: "primary",
        type: "slider",
        defaultValue: 0.8,
        min: 0,
        max: 1,
        step: 0.05,
    });
});

test("analyzes Qwen Edit contract workflow (HenjiccSuperLoader compact slots + HenjiccResolutionBoard + HenjiccOutput V3 DynamicCombo)", () => {
    const pkg = analyzeComfyPrompt(buildQwenContractPrompt(), { name: "Qwen Edit Contract" });

    assert.equal(pkg.bindingSource, "contract_nodes");
    assert.equal(pkg.category, "edit");
    assert.deepEqual(pkg.binding.inputs.prompt, { nodeId: "1", field: "media", kind: "super_loader" });
    assert.deepEqual(pkg.binding.inputs.sourceImage, { nodeId: "1", field: "media", kind: "super_loader" });
    assert.deepEqual(pkg.binding.inputs.mask, { nodeId: "1", field: "media", kind: "super_loader" });
    assert.deepEqual(pkg.binding.inputs.referenceImages, [
        { nodeId: "1", field: "media", kind: "super_loader", maxCount: 10 },
    ]);
    assert.deepEqual(pkg.binding.inputs.size, {
        superLoaderNodeId: "1",
        resolutionBoardNodeId: "2",
        widthTarget: { nodeId: "2", field: "width" },
        heightTarget: { nodeId: "2", field: "height" },
        referenceSizeTarget: { nodeId: "2b", field: "reference_megapixels", kind: "megapixels" },
        multipleOf: 32,
        megapixels: 4.2,
    });
    assert.deepEqual(pkg.binding.outputs, [
        {
            nodeId: "5",
            role: "edit_result",
            layerName: "Qwen Edit Result",
            blendMode: "softLight",
            opacity: 85,
            postProcess: "align_and_blend",
        },
    ]);
    assert.equal(pkg.binding.cropStitch.enabled, true);

    // Prompt-only HenjiccSuperLoader (only slot 1 prompt + slot 4 preset connected) infers generate without sourceImage
    const t2iContract = analyzeComfyPrompt({
        "1": {
            class_type: "HenjiccSuperLoader",
            inputs: { media: JSON.stringify({ version: 1, profile: "general", items: [], prompt: ["sky"] }) },
        },
        "2": { class_type: "CLIPTextEncode", inputs: { text: ["1", 1] } },
        "3": { class_type: "HenjiccResolutionBoard", inputs: { width: 1024, height: 1024, alignment: "16", preset: ["1", 4] } },
        "4": { class_type: "KSampler", inputs: { positive: ["2", 0], seed: 1, denoise: 1 } },
        "5": { class_type: "HenjiccOutput", inputs: { images: ["4", 0], output_mode: "generated_layer" } },
    }, { name: "Contract T2I" });
    assert.equal(t2iContract.category, "generate");
    assert.deepEqual(t2iContract.binding.inputs.prompt, { nodeId: "1", field: "media", kind: "super_loader" });
    assert.equal(t2iContract.binding.inputs.sourceImage, undefined);
    assert.equal(t2iContract.binding.inputs.referenceImages, undefined);
});

test("analyzes upscale-only and RMBG mask/cutout workflows", () => {
    const upscale = analyzeComfyPrompt(buildUpscalePrompt(), { name: "4x UltraSharp" });
    assert.equal(upscale.category, "upscale");
    assert.equal(upscale.binding.inputs.prompt, undefined);
    assert.deepEqual(upscale.binding.inputs.sourceImage, { nodeId: "1", field: "image", kind: "load_image" });
    assert.deepEqual(upscale.binding.outputs, [
        { nodeId: "4", role: "generated_layer", postProcess: "pixel_exact" },
    ]);
    assert.equal(upscale.binding.cropStitch.enabled, false);

    const rmbg = analyzeComfyPrompt(buildRmbgPrompt(), { name: "RMBG Cutout" });
    assert.deepEqual(rmbg.binding.inputs.sourceImage, { nodeId: "1", field: "image", kind: "load_image" });
    assert.deepEqual(rmbg.binding.outputs, [
        { nodeId: "3", role: "rgba_cutout", postProcess: "pixel_exact" },
        { nodeId: "4", role: "ps_mask", postProcess: "pixel_exact" },
    ]);
});

test("extracts HenjiccLayerInput nodes and applies extra.henjicc_ps overrides cleanly without mutating node titles", () => {
    const uiGraph = {
        nodes: [
            { id: 3, type: "LoadImage", title: "Lighting Ref" },
            { id: 5, type: "KSampler", title: "Main Sampler" },
            { id: 6, type: "SaveImage", title: "Final Output" },
        ],
        links: [],
        extra: { existingKey: "kept" },
    };

    writeNodeOverride(uiGraph, null, {
        workflowId: "wf_relight_main",
        name: "Multi Layer Relight",
        category: "edit",
    });
    writeNodeOverride(uiGraph, 5, { field: "cfg", expose: true, label: "CFG Scale", placement: "primary" });
    writeNodeOverride(uiGraph, 5, { field: "denoise", expose: false });
    writeNodeOverride(uiGraph, 6, {
        outputRole: { role: "layer_stack", layerName: "Relit Composite", blendMode: "screen", opacity: 90 },
    });
    writeNodeOverride(uiGraph, 3, { layerInput: { label: "Lighting Layer", required: true } });

    // Original node titles and unrelated extra keys remain untouched.
    assert.equal(uiGraph.nodes[0].title, "Lighting Ref");
    assert.equal(uiGraph.nodes[1].title, "Main Sampler");
    assert.equal(uiGraph.extra.existingKey, "kept");
    assert.equal(uiGraph.extra[GRAPH_EXTRA_KEY].version, 1);

    const overrides = readGraphOverrides(uiGraph);
    assert.equal(overrides.workflowId, "wf_relight_main");
    assert.equal(getNodeOutputRoleOverride(overrides, "6"), "layer_stack");
    assert.equal(isNodeLayerInputOverride(overrides, "3"), true);
    assert.equal(isNodeExposedOverride(overrides, "5"), true);

    const pkg = analyzeComfyPrompt(buildLayerInputPrompt(), {
        uiWorkflow: uiGraph,
        objectInfo: {
            KSampler: {
                input: {
                    required: {
                        cfg: ["FLOAT", { min: 1, max: 20, step: 0.5 }],
                    },
                },
            },
        },
    });

    assert.equal(pkg.id, "wf_relight_main");
    assert.equal(pkg.name, "Multi Layer Relight");
    assert.equal(pkg.bindingSource, "custom");
    assert.deepEqual(pkg.binding.inputs.layers, [
        { id: "foreground", nodeId: "1", field: "image", label: "Foreground", required: true },
        { id: "background", nodeId: "2", field: "image", label: "Background", required: false },
        { id: "lighting_layer", nodeId: "3", field: "image", label: "Lighting Layer", required: true },
    ]);
    assert.equal(pkg.binding.inputs.referenceImages, undefined);
    assert.equal(pkg.binding.params.find(p => p.field === "denoise"), undefined);
    assert.deepEqual(pkg.binding.params.find(p => p.field === "cfg"), {
        id: "node_5_cfg",
        nodeId: "5",
        field: "cfg",
        label: "CFG Scale",
        placement: "primary",
        type: "slider",
        defaultValue: 6.5,
        min: 1,
        max: 20,
        step: 0.5,
    });
    assert.deepEqual(pkg.binding.outputs, [
        {
            nodeId: "6",
            role: "layer_stack",
            layerName: "Relit Composite",
            blendMode: "screen",
            opacity: 90,
        },
    ]);

    // Whole-node Selection Toolbox showNodes/hideNodes strings also work seamlessly
    const wholeGraph = { extra: {} };
    writeNodeOverride(wholeGraph, "5", { expose: true });
    const shownPkg = analyzeComfyPrompt(buildLayerInputPrompt(), { uiWorkflow: wholeGraph });
    const exposedFields = shownPkg.binding.params.filter(p => p.nodeId === "5").map(p => p.field);
    assert.ok(exposedFields.includes("steps"));
    assert.ok(exposedFields.includes("cfg"));
    assert.ok(exposedFields.includes("denoise"));
    assert.ok(!exposedFields.includes("seed"));

    writeNodeOverride(wholeGraph, "5", { expose: false });
    const hiddenPkg = analyzeComfyPrompt(buildLayerInputPrompt(), { uiWorkflow: wholeGraph });
    assert.equal(hiddenPkg.binding.params.filter(p => p.nodeId === "5").length, 0);
});

test("walkUiGraph traverses live nested subgraphs, serialized definitions.subgraphs, and resists cycles", () => {
    const innerLeaf = { id: 9, type: "KSampler" };
    const midSub = { nodes: [innerLeaf] };
    const outerSubNode = { id: 4, type: "sub_mid", subgraph: midSub };
    const outerSub = { nodes: [outerSubNode] };
    const rootGraph = {
        nodes: [
            { id: 1, type: "LoadImage" },
            { id: 2, type: "sub_outer", subgraph: outerSub },
        ],
    };

    const visited = [];
    walkUiGraph(rootGraph, (node, ctx) => {
        visited.push({ id: node.id, type: node.type, depth: ctx.depth, executionId: ctx.executionId });
    });

    assert.deepEqual(visited, [
        { id: 1, type: "LoadImage", depth: 0, executionId: "1" },
        { id: 2, type: "sub_outer", depth: 0, executionId: "2" },
        { id: 4, type: "sub_mid", depth: 1, executionId: "2:4" },
        { id: 9, type: "KSampler", depth: 2, executionId: "2:4:9" },
    ]);
    assert.equal(resolveExecutionNodeId(innerLeaf, rootGraph), "2:4:9");

    // Serialized definitions.subgraphs (ComfyUI 2026 Subgraph format)
    const serialized = {
        nodes: [{ id: 10, type: "uuid-sub-1" }],
        definitions: {
            subgraphs: [
                { id: "uuid-sub-1", nodes: [{ id: 3, type: "SaveImage" }] },
            ],
        },
    };
    const serializedIds = [];
    walkUiGraph(serialized, (_node, ctx) => serializedIds.push(ctx.executionId));
    assert.deepEqual(serializedIds, ["10", "10:3"]);

    // Cycle protection
    const cyclic = { nodes: [] };
    cyclic.nodes.push({ id: 1, type: "self", subgraph: cyclic });
    const cycleCount = [];
    walkUiGraph(cyclic, (_node, ctx) => cycleCount.push(ctx.executionId));
    assert.deepEqual(cycleCount, ["1"]);
});

test("all generated HenjiWorkflowPackages pass Python ps_bridge.protocol.validate_workflow_package", () => {
    const packages = [
        analyzeComfyPrompt(buildFluxT2iPrompt(), { name: "Flux Dev T2I" }),
        analyzeComfyPrompt(buildSdxlInpaintPrompt(), { name: "SDXL Inpaint" }),
        analyzeComfyPrompt(buildQwenContractPrompt(), { name: "Qwen Edit Contract" }),
        analyzeComfyPrompt(buildUpscalePrompt(), { name: "4x UltraSharp" }),
        analyzeComfyPrompt(buildRmbgPrompt(), { name: "RMBG Cutout" }),
        analyzeComfyPrompt(buildSdxlInpaintPrompt(), {
            name: "Dedicated Outpaint",
            overrides: { category: "outpaint" },
        }),
        analyzeComfyPrompt(
            {
                "1": { class_type: "LoadImage", inputs: { image: "scene.png" } },
                "2": { class_type: "EmptyQwenImageLayeredLatentImage", inputs: { width: 1024, height: 1024, layers: 4 } },
                "3": { class_type: "SaveImage", inputs: { images: ["2", 0] } },
            },
            { name: "Qwen Layered Split" },
        ),
        analyzeComfyPrompt(buildLayerInputPrompt(), {
            name: "Multi Layer Relight",
            overrides: {
                workflowId: "wf_custom_relight",
                showNodes: ["5"],
                outputRoles: { "6": { role: "ps_mask", postProcess: "pixel_exact" } },
                layerInputs: { "3": { label: "Style Layer", required: false } },
            },
        }),
    ];

    const validated = validatePackagesWithPython(packages);
    assert.equal(validated.length, packages.length);
    for (let i = 0; i < packages.length; i += 1) {
        assert.equal(validated[i].id, packages[i].id);
        assert.equal(validated[i].contentHash, packages[i].contentHash);
        assert.equal(validated[i].pyHash, packages[i].contentHash);
        assert.equal(validated[i].category, packages[i].category);
        assert.equal(validated[i].bindingSource, packages[i].bindingSource);
    }
});

test("bilingual translator and extension files adhere to security and ComfyUI Nodes 2.0 standards", async () => {
    const zh = createTranslator("zh-CN");
    const en = createTranslator("en-US");
    assert.equal(zh("一键同步当前工作流到 PS"), "一键同步当前工作流到 PS");
    assert.equal(en("一键同步当前工作流到 PS"), "Sync Current Workflow to PS");
    assert.equal(en("已同步到 PS：{name} (v{revision})", { name: "Flux", revision: 2 }), "Synced to PS: Flux (v2)");

    const bridgeSrc = await readFile(path.join(REPO_ROOT, "web", "ps-bridge.js"), "utf8");
    const uiSrc = await readFile(path.join(REPO_ROOT, "web", "ps", "publisher-ui.js"), "utf8");
    const analyzerSrc = await readFile(path.join(REPO_ROOT, "web", "ps", "graph-analyzer.js"), "utf8");
    const cssSrc = await readFile(path.join(REPO_ROOT, "web", "ps", "ps-bridge.css"), "utf8");

    for (const [name, src] of [["ps-bridge.js", bridgeSrc], ["publisher-ui.js", uiSrc], ["graph-analyzer.js", analyzerSrc]]) {
        assert.ok(!/\beval\s*\(/.test(src), `${name} must not use eval`);
        assert.ok(!/\bnew\s+Function\b/.test(src), `${name} must not use new Function`);
        assert.ok(!/\.innerHTML\b/.test(src), `${name} must not assign innerHTML`);
    }
    assert.ok(bridgeSrc.includes('icon: "henjicc-brand-icon"'));
    assert.ok(cssSrc.includes(".henjicc-brand-icon"));
    assert.ok(cssSrc.includes("viewBox='0 0 880 880'") && uiSrc.includes('viewBox", "0 0 880 880"'));
    assert.ok(bridgeSrc.includes("registerSidebarTab"));
    assert.ok(bridgeSrc.includes("getSelectionToolboxCommands"));
    assert.ok(
        bridgeSrc.includes("activePanel.container === container"),
        "sidebar render(container) must be idempotent for Vue ExtensionSlot :ref re-invocations",
    );
    assert.ok(
        !uiSrc.includes("app.graph.serialize"),
        "refreshDraft must not deep-serialize the whole graph on every panel open/edit",
    );
});

test("assessPsCompatibility blocks video, audio, 3D, and no-output workflows while allowing image workflows", () => {
    // 1. Video workflow (including auxiliary PreviewImage on a reference branch)
    const videoPrompt = {
        "1": {
            class_type: "HenjiccSuperLoader",
            inputs: { media: JSON.stringify({ version: 1, profile: "minimax_reference", items: [], prompt: ["hello"] }) },
        },
        "2": { class_type: "PreviewImage", inputs: { images: ["1", 5] } },
        "3": { class_type: "HenjiccH3VideoOutput", inputs: { images: ["1", 5] } },
        "4": { class_type: "SaveVideo", inputs: { video: ["3", 0], filename_prefix: "video" } },
    };
    const videoCompat = assessPsCompatibility(videoPrompt);
    assert.equal(videoCompat.compatible, false);
    assert.equal(videoCompat.mediaKind, "video");
    assert.equal(videoCompat.reason, "video_output");
    assert.equal(getCompatibilityMessageKey(videoCompat), "当前工作流输出为视频，不支持同步到 Photoshop");

    // 2. Animated WEBP / VHS_VideoCombine
    const animatedCompat = assessPsCompatibility({
        "1": { class_type: "LoadImage", inputs: { image: "a.png" } },
        "2": { class_type: "SaveAnimatedWEBP", inputs: { images: ["1", 0] } },
    });
    assert.equal(animatedCompat.compatible, false);
    assert.equal(animatedCompat.mediaKind, "video");

    const vhsCompat = assessPsCompatibility({
        "1": { class_type: "LoadImage", inputs: { image: "a.png" } },
        "2": { class_type: "VHS_VideoCombine", inputs: { images: ["1", 0] } },
    });
    assert.equal(vhsCompat.compatible, false);
    assert.equal(vhsCompat.mediaKind, "video");

    // 3. Audio workflow
    const audioCompat = assessPsCompatibility({
        "1": { class_type: "HenjiccAudioMix", inputs: {} },
        "2": { class_type: "SaveAudioMP3", inputs: { audio: ["1", 0] } },
    });
    assert.equal(audioCompat.compatible, false);
    assert.equal(audioCompat.mediaKind, "audio");
    assert.equal(audioCompat.reason, "audio_output");

    // 4. 3D workflow
    const meshCompat = assessPsCompatibility({
        "1": { class_type: "SaveGLB", inputs: { mesh: ["0", 0] } },
    });
    assert.equal(meshCompat.compatible, false);
    assert.equal(meshCompat.mediaKind, "3d");
    assert.equal(meshCompat.reason, "3d_output");

    // 5. Unknown third-party video node detected dynamically via objectInfo
    const customVideoCompat = assessPsCompatibility(
        { "1": { class_type: "VendorCustomExporter", inputs: { stream: ["0", 0] } } },
        {
            objectInfo: {
                VendorCustomExporter: {
                    output_node: true,
                    input: { required: { stream: ["VIDEO"] } },
                },
            },
        },
    );
    assert.equal(customVideoCompat.compatible, false);
    assert.equal(customVideoCompat.mediaKind, "video");

    // 6. Workflow with no outputs at all
    const noOutCompat = assessPsCompatibility({
        "1": { class_type: "CheckpointLoaderSimple", inputs: { ckpt_name: "sdxl.safetensors" } },
    });
    assert.equal(noOutCompat.compatible, false);
    assert.equal(noOutCompat.reason, "no_image_output");

    // 7. Standard image workflows pass
    assert.equal(assessPsCompatibility(buildFluxT2iPrompt()).compatible, true);
    assert.equal(assessPsCompatibility(buildSdxlInpaintPrompt()).compatible, true);
    assert.equal(assessPsCompatibility(buildQwenContractPrompt()).compatible, true);
});

test("analyzes 2026 models (Ideogram 4.6, MiniMax H3 Image, MOSS Edit, Anima LLLite, Qwen 2.1) and dual-mode SuperLoader switches", () => {
    // 1. Ideogram 4.6 edit with MagicPrompt + ComfySwitchNode + ReferenceMultiLatent + Snapback
    const ideoPrompt = {
        "1": { class_type: "LoadImage", inputs: { image: "src.png" } },
        "2": { class_type: "LoadImage", inputs: { image: "ref.png" } },
        "3": { class_type: "Ideogram46MagicPrompt", inputs: { prompt: "Warm bookstore background", seed: 42, "images.image1": ["1", 0], "images.image2": ["2", 0] } },
        "4": { class_type: "ComfySwitchNode", inputs: { switch: true, on_true: ["3", 0], on_false: "fallback" } },
        "5": { class_type: "CLIPTextEncode", inputs: { text: ["4", 0], clip: ["10", 0] } },
        "6": { class_type: "ReferenceMultiLatent", inputs: { positive: ["5", 0], "images.image0": ["1", 0], "images.image1": ["2", 0] } },
        "7": { class_type: "EmptyFlux2LatentImage", inputs: { width: 1024, height: 1024, batch_size: 1 } },
        "8": { class_type: "Ideogram4Scheduler", inputs: { width: 1024, height: 1024 } },
        "9": { class_type: "SamplerCustomAdvanced", inputs: { guider: ["11", 0], sigmas: ["8", 0], latent_image: ["7", 0] } },
        "10": { class_type: "CLIPLoader", inputs: { clip_name: "qwen3vl_8b.safetensors", type: "ideogram4" } },
        "11": { class_type: "BasicGuider", inputs: { conditioning: ["6", 0] } },
        "12": { class_type: "Ideogram46Snapback", inputs: { image: ["9", 0], reference: ["1", 0], mask: ["1", 1] } },
        "13": { class_type: "SaveImage", inputs: { images: ["12", 0], filename_prefix: "ideo" } },
    };
    const ideoPkg = analyzeComfyPrompt(ideoPrompt, { name: "Ideogram 4.6 Edit" });
    assert.equal(ideoPkg.category, "edit");
    assert.deepEqual(ideoPkg.binding.inputs.prompt, { nodeId: "3", field: "prompt", kind: "text" });
    assert.deepEqual(ideoPkg.binding.inputs.sourceImage, { nodeId: "1", field: "image", kind: "load_image" });
    assert.deepEqual(ideoPkg.binding.inputs.mask, { nodeId: "1", field: "image", kind: "load_image_alpha" });
    assert.deepEqual(ideoPkg.binding.inputs.referenceImages, [{ nodeId: "2", field: "image", kind: "load_image", maxCount: 1 }]);
    assert.equal(ideoPkg.binding.inputs.size.multipleOf, 32);
    assert.deepEqual(ideoPkg.binding.inputs.seeds, [{ nodeId: "3", field: "seed", mode: "randomize" }]);

    // 2. Dual-mode SuperLoader workflow (has_images -> ComfySwitchNode) auto-detects supportedModes: ["edit", "generate"]
    const dualPrompt = {
        "1": {
            class_type: "HenjiccSuperLoader",
            inputs: { media: JSON.stringify({ version: 1, profile: "general", items: [], prompt: [] }) },
        },
        "2": { class_type: "ComfySwitchNode", inputs: { switch: ["1", 2], on_true: ["3", 0], on_false: ["4", 0] } },
        "2b": { class_type: "HenjiccQwenReferenceList", inputs: { media: ["1", 0], reference_megapixels: 1.0, alignment: "32" } },
        "3": { class_type: "EmptyFlux2LatentImage", inputs: { width: 1024, height: 1024 } },
        "4": { class_type: "EmptyFlux2LatentImage", inputs: { width: 1024, height: 1024 } },
        "5": { class_type: "TextEncodeQwenImage21", inputs: { prompt: ["1", 1], negative_prompt: "blurry", "images.image_1": ["1", 5], "images.image_2": ["2b", 0] } },
        "6": { class_type: "KSampler", inputs: { positive: ["5", 0], negative: ["5", 1], latent_image: ["2", 0], seed: 1, denoise: 1 } },
        "7": { class_type: "HenjiccOutput", inputs: { images: ["6", 0], output_mode: "edit_result" } },
    };
    const dualPkg = analyzeComfyPrompt(dualPrompt, { name: "Dual Mode Edit + T2I" });
    assert.equal(dualPkg.category, "edit");
    assert.deepEqual(dualPkg.supportedModes, ["edit", "generate"]);
    assert.equal(dualPkg.binding.inputs.size.multipleOf, 32);
    assert.deepEqual(dualPkg.binding.inputs.negativePrompt, { nodeId: "5", field: "negative_prompt" });
    assert.equal(dualPkg.binding.inputs.referenceImages[0].maxCount, 16);

    // 3. MOSS Edit positive & negative separation + ModelPatchLoader & LoadLoraModel extraction
    const mossPrompt = {
        "1": { class_type: "LoadImage", inputs: { image: "a.png" } },
        "2": { class_type: "TextEncodeMOSSImageEdit", inputs: { prompt: "worst quality", "images.image_0": ["1", 0] } },
        "3": { class_type: "TextEncodeMOSSImageEdit", inputs: { prompt: "change coat to black", "images.image_0": ["1", 0] } },
        "4": { class_type: "LoadLoraModel", inputs: { "loras.0.lora_name": "moss_edit.safetensors" } },
        "5": { class_type: "ModelPatchLoader", inputs: { name: "anima-lllite-depth-1.safetensors" } },
        "6": { class_type: "KSampler", inputs: { model: ["4", 0], positive: ["3", 0], negative: ["2", 0], seed: 7, denoise: 1 } },
        "7": { class_type: "SaveImage", inputs: { images: ["6", 0] } },
    };
    const mossPkg = analyzeComfyPrompt(mossPrompt, { name: "MOSS Edit" });
    assert.deepEqual(mossPkg.binding.inputs.prompt, { nodeId: "3", field: "prompt", kind: "text" });
    assert.deepEqual(mossPkg.binding.inputs.negativePrompt, { nodeId: "2", field: "prompt" });
    assert.ok(mossPkg.requirements.modelRefs.some(r => r.classType === "LoadLoraModel" && r.value === "moss_edit.safetensors"));
    assert.ok(mossPkg.requirements.modelRefs.some(r => r.classType === "ModelPatchLoader" && r.value === "anima-lllite-depth-1.safetensors"));

    // 4. Cross-validate dual-mode package with Python ps_bridge.protocol
    const validated = validatePackagesWithPython([ideoPkg, dualPkg, mossPkg]);
    assert.equal(validated.length, 3);
    assert.equal(validated[1].pyHash, dualPkg.contentHash);
});

test("recognizes SaveSVGNode and HenjiccOutput(svg_vector / layer_stack) and disables default cropStitch", () => {
    // 1. Vanilla SaveSVGNode text-to-vector workflow
    const t2svgPrompt = {
        "1": { class_type: "PrimitiveStringMultiline", inputs: { value: "minimalist fox logo" } },
        "2": { class_type: "RecraftV4TextToVectorNode", inputs: { prompt: ["1", 0] } },
        "3": { class_type: "SaveSVGNode", inputs: { svg: ["2", 0], filename_prefix: "svg/fox" } },
    };
    const compat = assessPsCompatibility(t2svgPrompt);
    assert.equal(compat.compatible, true);
    assert.equal(compat.imageOutputCount, 1);

    const t2svgPkg = analyzeComfyPrompt(t2svgPrompt, { name: "Text to SVG" });
    assert.equal(t2svgPkg.category, "generate");
    assert.deepEqual(t2svgPkg.binding.outputs, [{ nodeId: "3", role: "svg_vector", postProcess: "pixel_exact" }]);
    assert.equal(t2svgPkg.binding.cropStitch.enabled, false);

    // 2. Image-to-SVG vectorization with HenjiccOutput(svg_vector)
    const i2svgPrompt = {
        "1": { class_type: "LoadImage", inputs: { image: "logo.png" } },
        "2": { class_type: "RecraftVectorizeImageNode", inputs: { image: ["1", 0] } },
        "3": {
            class_type: "HenjiccOutput",
            inputs: {
                svg: ["2", 0],
                layer_name: "Vectorized",
                output_mode: "svg_vector",
                "output_mode.blend_mode": "normal",
                "output_mode.opacity": 100,
                "output_mode.save_to_disk": false,
            },
        },
    };
    const i2svgPkg = analyzeComfyPrompt(i2svgPrompt, { name: "Image to SVG" });
    assert.equal(i2svgPkg.category, "edit");
    assert.equal(i2svgPkg.binding.outputs[0].role, "svg_vector");
    assert.equal(i2svgPkg.binding.cropStitch.enabled, false);

    // 3. Layer decomposition workflow with HenjiccOutput(layer_stack) disables default cropStitch
    const layerSplitPrompt = {
        "1": { class_type: "LoadImage", inputs: { image: "scene.png" } },
        "2": { class_type: "QwenLayerSplit", inputs: { image: ["1", 0] } },
        "3": {
            class_type: "HenjiccOutput",
            inputs: {
                images: ["2", 0],
                layer_name: "Split",
                output_mode: "layer_stack",
                "output_mode.layer_order": "bottom_to_top",
                "output_mode.layer_names": "BG, FG",
                "output_mode.blend_mode": "normal",
                "output_mode.opacity": 100,
                "output_mode.save_to_disk": false,
            },
        },
    };
    const splitPkg = analyzeComfyPrompt(layerSplitPrompt, { name: "Layer Split" });
    assert.equal(splitPkg.binding.outputs[0].role, "layer_stack");
    assert.equal(splitPkg.binding.cropStitch.enabled, false);

    // 4. Cross-validate all SVG & layer_stack packages with Python protocol
    const validated = validatePackagesWithPython([t2svgPkg, i2svgPkg, splitPkg]);
    assert.equal(validated.length, 3);
    assert.equal(validated[0].pyHash, t2svgPkg.contentHash);
    assert.equal(validated[1].pyHash, i2svgPkg.contentHash);
    assert.equal(validated[2].pyHash, splitPkg.contentHash);
});

test("ps-bridge registers afterLoadGraph and panel updates immediately across compatible/incompatible switches", async () => {
    const entrySource = await readFile(path.join(REPO_ROOT, "web", "ps-bridge.js"), "utf8");
    assert.match(entrySource, /\bafterLoadGraph\s*\(\s*\)/, "must hook afterLoadGraph for retained tab switches");
    assert.match(entrySource, /\bafterConfigureGraph\s*\(\s*\)/, "must keep afterConfigureGraph for fresh loads");
    assert.ok(entrySource.includes("henjicc_open"), "must support ?henjicc_open=<id> deep-link loading");
    assert.ok(entrySource.includes("app.loadGraphData"), "must load uiWorkflow via app.loadGraphData");

    // Minimal DOM shim sufficient for createPsBridgePanel render assertions
    class FakeEl {
        constructor(tag) {
            this.tagName = tag.toUpperCase();
            this.className = "";
            this.textContent = "";
            this.children = [];
            this.attributes = {};
            this.dataset = {};
            this.parentElement = null;
            this.isConnected = true;
        }
        append(...nodes) {
            for (const n of nodes) {
                if (n && typeof n === "object" && n.tagName === "#FRAGMENT") {
                    this.append(...n.children);
                    continue;
                }
                if (n && typeof n === "object") {
                    n.parentElement = this;
                    this.children.push(n);
                }
            }
        }
        replaceChildren(...nodes) {
            this.children = [];
            this.append(...nodes);
        }
        setAttribute(k, v) { this.attributes[k] = String(v); }
        addEventListener() {}
        removeEventListener() {}
        contains() { return false; }
        querySelector() { return null; }
        remove() { this.parentElement = null; this.isConnected = false; }
        findByClass(cls) {
            if (this.className.split(/\s+/).includes(cls)) return this;
            for (const c of this.children) {
                const hit = c.findByClass?.(cls);
                if (hit) return hit;
            }
            return null;
        }
        findAllByClass(cls, out = []) {
            if (this.className.split(/\s+/).includes(cls)) out.push(this);
            for (const c of this.children) {
                c.findAllByClass?.(cls, out);
            }
            return out;
        }
    }

    const prevDocument = globalThis.document;
    const prevHTMLInputElement = globalThis.HTMLInputElement;
    globalThis.HTMLInputElement = class {};
    globalThis.document = {
        documentElement: { lang: "zh-CN" },
        activeElement: null,
        createElement: tag => new FakeEl(tag),
        createElementNS: (_ns, tag) => new FakeEl(tag),
        createDocumentFragment: () => new FakeEl("#fragment"),
    };

    try {
        const videoGraph = {
            id: "g-video",
            extra: {},
            _prompt: { "1": { class_type: "SaveVideo", inputs: {} } },
        };
        const imageGraph = {
            id: "g-image",
            extra: {},
            _prompt: {
                "1": { class_type: "CLIPTextEncode", inputs: { text: "cat" } },
                "2": { class_type: "SaveImage", inputs: { images: ["1", 0] } },
            },
        };

        let activeLocale = "zh-CN";
        const mockApp = {
            graph: videoGraph,
            extensionManager: { workflow: { activeWorkflow: { instanceId: "tab-video", filename: "video.json" } } },
            ui: { settings: { getSettingValue: () => activeLocale, addEventListener() {}, removeEventListener() {} } },
            async graphToPrompt(g) {
                return { output: g._prompt };
            },
        };
        const mockApi = {
            async fetchApi() {
                return { ok: true, async json() { return { workflows: [] }; } };
            },
        };

        const container = new FakeEl("div");
        const panel = createPsBridgePanel({
            container,
            app: mockApp,
            api: mockApi,
            onSync: async () => null,
            onNotify: () => {},
        });

        // 1. Starts on incompatible video workflow
        await panel.refreshDraft();
        assert.ok(container.findByClass("ps-incompat-box"), "expected incompatible notice on video workflow");
        assert.equal(container.findByClass("ps-sync-btn"), null);

        // 2. Switch to compatible image workflow
        mockApp.graph = imageGraph;
        mockApp.extensionManager.workflow.activeWorkflow = { instanceId: "tab-image", filename: "image.json" };
        panel.onWorkflowChanged();
        await panel.refreshDraft();
        assert.ok(container.findByClass("ps-sync-btn"), "expected sync button on compatible image workflow");
        assert.equal(container.findByClass("ps-incompat-box"), null);

        // 3. Switch BACK to retained incompatible video workflow (simulates afterLoadGraph)
        mockApp.graph = videoGraph;
        mockApp.extensionManager.workflow.activeWorkflow = { instanceId: "tab-video", filename: "video.json" };
        panel.onWorkflowChanged();
        await panel.refreshDraft();
        assert.ok(container.findByClass("ps-incompat-box"), "expected incompatible notice immediately after switching back");
        assert.equal(container.findByClass("ps-sync-btn"), null);

        // 4. Footer renders author & external links in zh-CN and en locales
        const zhFooter = container.findByClass("ps-footer");
        assert.ok(zhFooter, "expected .ps-footer at bottom of sidebar panel");
        assert.equal(zhFooter.findByClass("ps-footer-author")?.textContent, "痕继痕迹 (henjicc)");
        const zhLinks = zhFooter.findAllByClass("ps-footer-link");
        assert.deepEqual(
            zhLinks.map(a => ({
                text: a.textContent,
                href: a.attributes.href,
                target: a.attributes.target,
                rel: a.attributes.rel,
            })),
            [
                { text: "官网", href: "https://henjihenji.com/t/henji-ai-ps/#comfyui", target: "_blank", rel: "noopener noreferrer" },
                { text: "GitHub", href: "https://github.com/henjicc/ComfyUI-Henjicc", target: "_blank", rel: "noopener noreferrer" },
                { text: "B站", href: "https://space.bilibili.com/39337803", target: "_blank", rel: "noopener noreferrer" },
            ],
        );

        activeLocale = "en";
        panel.render();
        const enFooter = container.findByClass("ps-footer");
        assert.equal(enFooter.findByClass("ps-footer-author")?.textContent, "henjicc");
        assert.deepEqual(
            enFooter.findAllByClass("ps-footer-link").map(a => a.textContent),
            ["Website", "GitHub", "Bilibili"],
        );

        panel.dispose();
    } finally {
        globalThis.document = prevDocument;
        globalThis.HTMLInputElement = prevHTMLInputElement;
    }
});

test("lora_stack (comfy_group & rgthree), normal LoRA primary placement & title labels, and linked LoRA exclusion", () => {
    // 1. Multiple normal LoRAs: distinct titles -> no suffix; duplicate titles -> 1-based sequence, never (nodeId)
    const multiLoraPrompt = {
        "1": { class_type: "UNETLoader", inputs: { unet_name: "m.safetensors" } },
        "2": {
            class_type: "LoraLoaderModelOnly",
            inputs: { model: ["1", 0], lora_name: "sub\\style.safetensors", strength_model: 3.0 },
            _meta: { title: "Style" },
        },
        "3": {
            class_type: "LoraLoader",
            inputs: { model: ["2", 0], lora_name: "detail.safetensors", strength_model: 0, strength_clip: 0 },
            _meta: { title: "Style" },
        },
        "4": {
            class_type: "LoraLoaderModelOnly",
            inputs: { model: ["3", 0], lora_name: ["9", 0], strength_model: 0.5 },
            _meta: { title: "Linked Name" },
        },
        "5": {
            class_type: "LoadLoraModel",
            inputs: {
                model: ["4", 0],
                "loras.0.lora_name": ["9", 0],
                "loras.0.strength": 0.8,
                "loras.0.enabled": true,
            },
            _meta: { title: "Linked Stack" },
        },
        "6": {
            class_type: "LoadLoraTextEncoder",
            inputs: {
                "loras.0.lora_name": "clip\\a.safetensors",
                "loras.0.strength": -2.5,
                "loras.0.enabled": true,
                "loras.1.lora_name": "clip\\off.safetensors",
                "loras.1.strength": 0.5,
                "loras.1.enabled": false,
            },
            _meta: { title: "Text Stack" },
        },
        "7": {
            class_type: "Power Lora Loader (rgthree)",
            inputs: {
                model: ["5", 0],
                lora_1: { on: true, lora: "rg\\one.safetensors", strength: 0.9, strengthTwo: 0.4 },
                lora_2: { on: false, lora: "rg\\disabled.safetensors", strength: 0.8 },
            },
            _meta: { title: "Power Stack" },
        },
        "8": { class_type: "SaveImage", inputs: { images: ["7", 0] } },
        "9": { class_type: "PrimitiveString", inputs: { value: "dyn.safetensors" } },
    };

    const pkg = analyzeComfyPrompt(multiLoraPrompt, { name: "Multi LoRA" });
    const byId = Object.fromEntries(pkg.binding.params.map(p => [p.id, p]));

    // Normal LoRAs: primary placement, no "(2)" nodeId, duplicate "Style" gets 1 / 2, strength=3 expands max to 3
    assert.equal(byId.node_2_lora_name.placement, "primary");
    assert.equal(byId.node_2_lora_name.label, "Style 1");
    assert.equal(byId.node_2_strength_model.label, "Style 1 Strength");
    assert.equal(byId.node_2_strength_model.max, 3);
    assert.equal(byId.node_3_lora_name.label, "Style 2");
    assert.equal(byId.node_3_strength_model.label, "Style 2 Strength");

    // Linked lora_name on node 4 is NOT taken over, and linked stack on node 5 is NOT taken over
    assert.equal(byId.node_4_lora_name, undefined);
    assert.equal(byId.node_5_loras, undefined);

    // LoadLoraTextEncoder stack: min expanded to -2.5, backslash preserved, maxItems=20
    assert.equal(byId.node_6_loras.type, "lora_stack");
    assert.equal(byId.node_6_loras.format, "comfy_group");
    assert.equal(byId.node_6_loras.label, "Text Stack");
    assert.equal(byId.node_6_loras.placement, "primary");
    assert.equal(byId.node_6_loras.min, -2.5);
    assert.equal(byId.node_6_loras.max, 2);
    assert.equal(byId.node_6_loras.maxItems, 20);
    assert.deepEqual(JSON.parse(byId.node_6_loras.defaultValue), [
        { name: "clip\\a.safetensors", strength: -2.5, enabled: true },
        { name: "clip\\off.safetensors", strength: 0.5, enabled: false },
    ]);

    // rgthree stack: strengthTwo stripped from defaultValue, backslash preserved
    assert.equal(byId.node_7_loras.type, "lora_stack");
    assert.equal(byId.node_7_loras.format, "rgthree");
    assert.equal(byId.node_7_loras.label, "Power Stack");
    assert.deepEqual(JSON.parse(byId.node_7_loras.defaultValue), [
        { name: "rg\\one.safetensors", strength: 0.9, enabled: true },
        { name: "rg\\disabled.safetensors", strength: 0.8, enabled: false },
    ]);

    // Model dependency refs exclude zero-strength normal LoRA (node 3) and disabled stack rows (node 6 row 1, node 7 lora_2)
    const refValues = pkg.requirements.modelRefs.map(r => `${r.classType}:${r.field}=${r.value}`);
    assert.ok(refValues.includes("LoraLoaderModelOnly:lora_name=sub\\style.safetensors"));
    assert.ok(refValues.includes("LoadLoraTextEncoder:loras.0.lora_name=clip\\a.safetensors"));
    assert.ok(refValues.includes("Power Lora Loader (rgthree):lora_1.lora=rg\\one.safetensors"));
    assert.ok(!refValues.some(v => v.includes("detail.safetensors")));
    assert.ok(!refValues.some(v => v.includes("clip\\off.safetensors")));
    assert.ok(!refValues.some(v => v.includes("rg\\disabled.safetensors")));

    const validated = validatePackagesWithPython([pkg]);
    assert.equal(validated[0].pyHash, pkg.contentHash);
});

test("HenjiccPSOption deduplicates prompt/seed/size sources and showNodes preserves order/min/max/step across round-trips", () => {
    const prompt = {
        "1": {
            class_type: "HenjiccPSOption",
            inputs: { label: "Prompt", placement: "primary", control: "text", "control.value": "city" },
        },
        "2": { class_type: "CLIPTextEncode", inputs: { text: ["1", 0] } },
        "3": {
            class_type: "HenjiccPSOption",
            inputs: {
                label: "Seed",
                placement: "advanced",
                control: "slider",
                "control.value": 42,
                "control.min": 0,
                "control.max": 99999,
                "control.step": 1,
                "control.integer": true,
            },
        },
        "4": {
            class_type: "HenjiccPSOption",
            inputs: {
                label: "Width",
                placement: "advanced",
                control: "slider",
                "control.value": 1024,
                "control.min": 256,
                "control.max": 2048,
                "control.step": 64,
                "control.integer": true,
            },
        },
        "5": { class_type: "EmptyLatentImage", inputs: { width: ["4", 0], height: 1024, batch_size: 1 } },
        "6": {
            class_type: "HenjiccPSOption",
            inputs: {
                label: "Look",
                placement: "primary",
                control: "dropdown",
                "control.choices": "Soft=soft\nBold=bold",
                "control.value": "",
            },
        },
        "7": {
            class_type: "KSampler",
            inputs: { positive: ["2", 0], latent_image: ["5", 0], seed: ["3", 0], cfg: 7, denoise: 0.8 },
        },
        "8": { class_type: "SaveImage", inputs: { images: ["7", 0] } },
    };

    const uiGraph = { nodes: [], links: [], extra: {} };
    writeNodeOverride(uiGraph, "7", { field: "cfg", label: "CFG", placement: "primary", order: 0, min: 1, max: 15, step: 0.5 });
    // Invalid min/max on non-numeric dropdown should be ignored; valid order/label preserved
    writeNodeOverride(uiGraph, "6", { field: "control.value", label: "Look Mode", placement: "advanced", order: 1, min: 0, max: 5, step: 1 });
    // Invalid range (min >= max) and non-positive step ignored
    writeNodeOverride(uiGraph, "7", { field: "denoise", min: 5, max: 1, step: -0.5 });

    const roundTripped = readGraphOverrides(uiGraph);
    const cfgRule = roundTripped.showNodes.find(e => typeof e === "object" && e.nodeId === "7" && e.field === "cfg");
    assert.deepEqual(cfgRule, {
        nodeId: "7",
        field: "cfg",
        label: "CFG",
        placement: "primary",
        order: 0,
        min: 1,
        max: 15,
        step: 0.5,
    });

    const pkg = analyzeComfyPrompt(prompt, { uiWorkflow: uiGraph });
    assert.deepEqual(pkg.binding.inputs.prompt, { nodeId: "1", field: "control.value", kind: "text" });
    assert.deepEqual(pkg.binding.inputs.seeds, [{ nodeId: "3", field: "control.value", mode: "randomize" }]);
    assert.deepEqual(pkg.binding.inputs.size.widthTarget, { nodeId: "4", field: "control.value" });

    // Nodes 1, 3, 4 are bound to prompt/seed/size -> must NOT duplicate in params
    assert.deepEqual(pkg.binding.params.map(p => p.id), ["node_7_cfg", "node_6_control_value", "node_7_denoise"]);
    assert.equal(pkg.binding.params[0].type, "slider");
    assert.equal(pkg.binding.params[0].min, 1);
    assert.equal(pkg.binding.params[0].max, 15);
    assert.equal(pkg.binding.params[0].step, 0.5);
    assert.equal(pkg.binding.params[1].type, "picker");
    assert.equal(pkg.binding.params[1].defaultValue, "soft");
    assert.equal(pkg.binding.params[1].dynamicEnum, undefined);
    assert.equal(pkg.binding.params[1].min, undefined);
    assert.equal(pkg.binding.params[2].min, 0);
    assert.equal(pkg.binding.params[2].max, 1);
    assert.equal(pkg.binding.params[2].step, 0.05);

    const validated = validatePackagesWithPython([pkg]);
    assert.equal(validated[0].pyHash, pkg.contentHash);
});

test("sidebar parameter editor persists rename/placement/order/range into extra.henjicc_ps and preserves rename focus", async () => {
    class FakeEl {
        constructor(tag) {
            this.tagName = tag.toUpperCase();
            this.className = "";
            this.textContent = "";
            this.value = "";
            this.checked = false;
            this.disabled = false;
            this.type = "";
            this.children = [];
            this.attributes = {};
            this.dataset = {};
            this.listeners = {};
            this.parentElement = null;
            this.isConnected = true;
            this.selectionStart = 0;
            this.selectionEnd = 0;
            this.focused = false;
        }
        append(...nodes) {
            for (const n of nodes) {
                if (n && typeof n === "object" && n.tagName === "#FRAGMENT") {
                    this.append(...n.children);
                    continue;
                }
                if (n && typeof n === "object") {
                    n.parentElement = this;
                    this.children.push(n);
                }
            }
        }
        replaceChildren(...nodes) {
            this.children = [];
            this.append(...nodes);
        }
        setAttribute(k, v) { this.attributes[k] = String(v); }
        addEventListener(type, fn) { (this.listeners[type] ??= []).push(fn); }
        removeEventListener() {}
        dispatch(type, event = {}) {
            for (const fn of this.listeners[type] ?? []) fn(event);
        }
        contains(target) {
            if (target === this) return true;
            return this.children.some(c => c.contains?.(target));
        }
        focus() {
            this.focused = true;
            globalThis.document.activeElement = this;
        }
        blur() {
            this.focused = false;
            if (globalThis.document.activeElement === this) {
                globalThis.document.activeElement = null;
            }
        }
        setSelectionRange(start, end) {
            this.selectionStart = start;
            this.selectionEnd = end;
        }
        remove() {
            this.parentElement = null;
            this.isConnected = false;
        }
        findByClass(cls) {
            if (this.className.split(/\s+/).includes(cls)) return this;
            for (const c of this.children) {
                const hit = c.findByClass?.(cls);
                if (hit) return hit;
            }
            return null;
        }
        findAllByClass(cls, out = []) {
            if (this.className.split(/\s+/).includes(cls)) out.push(this);
            for (const c of this.children) c.findAllByClass?.(cls, out);
            return out;
        }
    }

    const prevDocument = globalThis.document;
    const prevHTMLInputElement = globalThis.HTMLInputElement;
    globalThis.HTMLInputElement = FakeEl;
    globalThis.document = {
        documentElement: { lang: "zh-CN" },
        activeElement: null,
        createElement: tag => new FakeEl(tag),
        createElementNS: (_ns, tag) => new FakeEl(tag),
        createDocumentFragment: () => new FakeEl("#fragment"),
    };

    try {
        const graph = {
            extra: {},
            _prompt: {
                "1": { class_type: "CLIPTextEncode", inputs: { text: "flower" } },
                "2": { class_type: "PrimitiveFloat", inputs: { value: 3.5 }, _meta: { title: "Guidance" } },
                "3": { class_type: "KSampler", inputs: { positive: ["1", 0], cfg: ["2", 0], seed: 1, denoise: 0.7 } },
                "4": { class_type: "SaveImage", inputs: { images: ["3", 0] } },
            },
        };
        const mockApp = {
            graph,
            extensionManager: { workflow: { activeWorkflow: { instanceId: "tab-1", filename: "wf.json" } } },
            ui: { settings: { getSettingValue: () => "zh-CN", addEventListener() {}, removeEventListener() {} } },
            async graphToPrompt(g) { return { output: g._prompt }; },
        };
        const mockApi = {
            async fetchApi() { return { ok: true, async json() { return { workflows: [] }; } }; },
        };

        const container = new FakeEl("div");
        const panel = createPsBridgePanel({ container, app: mockApp, api: mockApi, onSync: async () => null, onNotify: () => {} });
        await panel.refreshDraft();

        // Open customize section
        container.findByClass("ps-collapse-toggle").dispatch("click");
        await panel.refreshDraft();

        const rows = container.findAllByClass("ps-param-item");
        assert.equal(rows.length, 2);

        // Simulate typing into second param rename input, then an unrelated re-render fires mid-typing
        const secondLabelInput = rows[1].findByClass("ps-param-label-input");
        secondLabelInput.focus();
        secondLabelInput.value = "引导系";
        secondLabelInput.setSelectionRange(3, 3);
        panel.render();

        const restored = globalThis.document.activeElement;
        assert.equal(restored?.dataset?.focusKey, "param:2:value:label");
        assert.equal(restored?.value, "引导系");
        assert.equal(restored?.selectionStart, 3);
        assert.equal(restored?.selectionEnd, 3);

        // Commit rename -> writes into graph.extra.henjicc_ps
        restored.value = "引导强度";
        restored.blur();
        restored.dispatch("change");
        await panel.refreshDraft();

        // Move second item up -> swaps order in graph.extra.henjicc_ps
        const afterRenameRows = container.findAllByClass("ps-param-item");
        const moveButtons = afterRenameRows[1].findAllByClass("ps-param-move-btn");
        moveButtons[0].dispatch("click");
        await panel.refreshDraft();

        // Toggle placement on first item (now node 2 Guidance) to primary
        const afterMoveRows = container.findAllByClass("ps-param-item");
        assert.equal(afterMoveRows[0].findByClass("ps-param-label-input").value, "引导强度");
        afterMoveRows[0].findByClass("ps-param-placement").dispatch("click");
        await panel.refreshDraft();

        // Edit min/max/step on first item
        const rangeInputs = container.findAllByClass("ps-param-item")[0].findAllByClass("ps-param-num");
        const minInput = rangeInputs[0].children[1];
        minInput.value = "1";
        minInput.dispatch("change");
        await panel.refreshDraft();

        const savedOverrides = readGraphOverrides(graph);
        const guidanceEntry = savedOverrides.showNodes.find(e => typeof e === "object" && e.nodeId === "2" && e.field === "value");
        assert.equal(guidanceEntry.label, "引导强度");
        assert.equal(guidanceEntry.placement, "primary");
        assert.equal(guidanceEntry.order, 0);
        assert.equal(guidanceEntry.min, 1);

        panel.dispose();
    } finally {
        globalThis.document = prevDocument;
        globalThis.HTMLInputElement = prevHTMLInputElement;
    }
});

// The same fixture is tested in henji-ai-ps against its own analyzer.
const contract = JSON.parse(
    await readFile(path.join(REPO_ROOT, "tests/fixtures/bridge-contract-v1.json"), "utf8"),
);

test("shared bridge contract: protocol version", () => {
    assert.equal(PROTOCOL_VERSION, contract.protocolVersion);
});

for (const entry of contract.cases) {
    test(`shared bridge contract: ${entry.name}`, () => {
        const options = {
            ...(entry.objectInfo ? { objectInfo: entry.objectInfo } : {}),
            ...(entry.overrides ? { overrides: entry.overrides } : {}),
            ...(entry.uiWorkflow ? { uiWorkflow: entry.uiWorkflow } : {}),
        };
        assert.deepEqual(assessPsCompatibility(entry.prompt, options), entry.compatibility);
        if (!entry.expected) return;
        const pkg = analyzeComfyPrompt(entry.prompt, options);
        const actual = Object.fromEntries(Object.keys(entry.expected).map(key => [key, pkg[key]]));
        assert.deepEqual(JSON.parse(JSON.stringify(actual)), entry.expected);
    });
}
