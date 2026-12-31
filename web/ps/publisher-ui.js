/**
 * Sidebar publisher panel for Henji Bridge (ComfyUI <-> Photoshop).
 * Pure vanilla DOM + safe textContent construction; no build step required.
 */

import {
    WORKFLOW_CATEGORIES,
    analyzeComfyPrompt,
    assessPsCompatibility,
    readGraphOverrides,
    writeNodeOverride,
} from "./graph-analyzer.js";

const ENGLISH_MESSAGES = {
    "痕迹 AI · PS 桥接": "Henji AI · PS Bridge",
    "痕迹 PS": "Henji PS",
    "同步到痕迹AI (PS)": "Sync to Henji AI (PS)",
    "一键同步当前工作流到 PS": "Sync Current Workflow to PS",
    "正在同步…": "Syncing…",
    "微调当前发布配置": "Customize Publish Settings",
    "工作流名称": "Workflow Name",
    "分类": "Category",
    "自动识别": "Auto",
    "编辑": "Edit",
    "生成": "Generate",
    "消除": "Erase",
    "放大": "Upscale",
    "扩图": "Outpaint",
    "图层分离": "Layer Decomposition",
    "工具": "Tool",
    "同步至 PS：创作（生成）": "PS Entry: Create (Generate)",
    "同步至 PS：创作（编辑）/ 智能扩图": "PS Entry: Create (Edit) / Smart Outpaint",
    "同步至 PS：创作（生成 / 编辑）/ 智能扩图": "PS Entry: Create (Generate / Edit) / Smart Outpaint",
    "同步至 PS：工具 → AI 放大": "PS Entry: Tools → AI Upscale",
    "同步至 PS：工具 → 智能扩图": "PS Entry: Tools → Smart Outpaint",
    "同步至 PS：工具 → 图像消除": "PS Entry: Tools → Image Erase",
    "同步至 PS：工具 → 图层分离": "PS Entry: Tools → Layer Decomposition",
    "同步至 PS：创作（通用工具）": "PS Entry: Create (General Tool)",
    "未检测到源图输入（请连接 LoadImage 或 SuperLoader）": "Missing source image input (connect LoadImage or SuperLoader)",
    "未检测到遮罩输入（请连接 LoadImage 透明通道 / LoadImageMask / SuperLoader）": "Missing mask input (connect LoadImage alpha, LoadImageMask, or SuperLoader)",
    "局部重绘裁切回贴": "Crop & Stitch",
    "同时支持生成与编辑": "Support Generate & Edit",
    "已识别输入与输出": "Detected Inputs & Outputs",
    "暴露给 PS 的参数": "Exposed Parameters",
    "暂无暴露参数": "No exposed parameters",
    "常用": "Primary",
    "高级": "Advanced",
    "上移": "Move Up",
    "下移": "Move Down",
    "最小": "Min",
    "最大": "Max",
    "步长": "Step",
    "参数名称": "Parameter Name",
    "提示词": "Prompt",
    "反向提示词": "Negative",
    "源图": "Source Image",
    "遮罩": "Mask",
    "参考图 ×{n}": "Refs ×{n}",
    "图层 ×{n}": "Layers ×{n}",
    "尺寸": "Size",
    "输出 ×{n}": "Outputs ×{n}",
    "未检测到可同步节点": "No syncable nodes detected",
    "已同步到 PS 的工作流": "Synced Workflows in PS",
    "刷新": "Refresh",
    "正在加载…": "Loading…",
    "暂无已同步的工作流": "No synced workflows yet",
    "当前": "Active",
    "在 ComfyUI 中打开编辑": "Open in ComfyUI",
    "删除": "Delete",
    "确认删除": "Confirm",
    "取消": "Cancel",
    "当前画布为空，无法同步": "Current workflow is empty",
    "当前画布为空": "Current canvas is empty",
    "当前工作流输出为视频，不支持同步到 Photoshop": "Current workflow outputs video and cannot be synced to Photoshop",
    "当前工作流输出为音频，不支持同步到 Photoshop": "Current workflow outputs audio and cannot be synced to Photoshop",
    "当前工作流输出为 3D 模型，不支持同步到 Photoshop": "Current workflow outputs 3D assets and cannot be synced to Photoshop",
    "当前工作流未包含图片或遮罩输出，不支持同步到 Photoshop": "Current workflow has no image or mask output for Photoshop",
    "已同步到 PS：{name} (v{revision})": "Synced to PS: {name} (v{revision})",
    "已保存并自动同步到 PS：{name} (v{revision})": "Saved and auto-synced to PS: {name} (v{revision})",
    "已保存工作流，但未同步到 PS：{reason}": "Workflow saved, not synced to PS: {reason}",
    "同步失败：{error}": "Sync failed: {error}",
    "加载工作流列表失败": "Failed to load synced workflows",
    "已在 ComfyUI 中打开：{name}": "Opened in ComfyUI: {name}",
    "该工作流不含画布数据，无法在 ComfyUI 中打开": "This workflow has no canvas data",
    "打开工作流失败": "Failed to open workflow",
    "已删除：{name}": "Deleted: {name}",
    "删除失败": "Failed to delete workflow",
    "在 PS 中显示参数": "Show Params in PS",
    "在 PS 中隐藏参数": "Hide Params in PS",
    "设为 PS 遮罩输出": "Set as PS Mask Output",
    "取消 PS 遮罩输出": "Unset PS Mask Output",
    "设为 PS 透明层输出": "Set as PS RGBA Cutout",
    "取消 PS 透明层输出": "Unset PS RGBA Cutout",
    "设为 PS 图层组输出": "Set as PS Layer Stack",
    "取消 PS 图层组输出": "Unset PS Layer Stack",
    "设为 PS 图层输入": "Set as PS Layer Input",
    "取消 PS 图层输入": "Unset PS Layer Input",
    "已设置节点在 PS 中显示参数": "Node params shown in PS",
    "已设置节点在 PS 中隐藏参数": "Node params hidden in PS",
    "已设为 PS 遮罩输出": "Marked as PS mask output",
    "已取消 PS 遮罩输出": "Cleared PS mask output",
    "已设为 PS 透明层输出": "Marked as PS RGBA cutout output",
    "已取消 PS 透明层输出": "Cleared PS RGBA cutout output",
    "已设为 PS 图层组输出": "Marked as PS layer stack output",
    "已取消 PS 图层组输出": "Cleared PS layer stack output",
    "已设为 PS 图层输入": "Marked as PS layer input",
    "已取消 PS 图层输入": "Cleared PS layer input",
    "编辑结果": "Edit Result",
    "生成图层": "Generated Layer",
    "透明图层": "RGBA Cutout",
    "PS 遮罩": "PS Mask",
    "PS 选区": "PS Selection",
    "图层组": "Layer Stack",
    "SVG 矢量": "SVG Vector",
    "痕继痕迹 (henjicc)": "henjicc",
    "官网": "Website",
    "GitHub": "GitHub",
    "B站": "Bilibili",
};

const CATEGORY_LABELS = {
    edit: "编辑",
    generate: "生成",
    erase: "消除",
    upscale: "放大",
    outpaint: "扩图",
    layer_decomposition: "图层分离",
    tool: "工具",
};

function getCategoryRouteMessageKey(pkg) {
    const modes = Array.isArray(pkg.supportedModes) && pkg.supportedModes.length > 0
        ? pkg.supportedModes
        : [pkg.category];
    if (modes.includes("edit") && modes.includes("generate")) {
        return "同步至 PS：创作（生成 / 编辑）/ 智能扩图";
    }
    switch (pkg.category) {
        case "generate":
            return "同步至 PS：创作（生成）";
        case "edit":
            return "同步至 PS：创作（编辑）/ 智能扩图";
        case "upscale":
            return "同步至 PS：工具 → AI 放大";
        case "outpaint":
            return "同步至 PS：工具 → 智能扩图";
        case "erase":
            return "同步至 PS：工具 → 图像消除";
        case "layer_decomposition":
            return "同步至 PS：工具 → 图层分离";
        default:
            return "同步至 PS：创作（通用工具）";
    }
}

function getCategoryMissingInputMessageKey(pkg) {
    const { inputs } = pkg.binding;
    if (
        (pkg.category === "upscale" ||
            pkg.category === "outpaint" ||
            pkg.category === "erase" ||
            pkg.category === "layer_decomposition") &&
        !inputs.sourceImage
    ) {
        return "未检测到源图输入（请连接 LoadImage 或 SuperLoader）";
    }
    if (pkg.category === "erase" && !inputs.mask) {
        return "未检测到遮罩输入（请连接 LoadImage 透明通道 / LoadImageMask / SuperLoader）";
    }
    return "";
}

const OUTPUT_ROLE_LABELS = {
    edit_result: "编辑结果",
    generated_layer: "生成图层",
    rgba_cutout: "透明图层",
    ps_mask: "PS 遮罩",
    ps_selection: "PS 选区",
    layer_stack: "图层组",
    svg_vector: "SVG 矢量",
};

const FOOTER_LINKS = [
    { label: "官网", href: "https://henjihenji.com/t/henji-ai-ps/#comfyui" },
    { label: "GitHub", href: "https://github.com/henjicc/ComfyUI-Henjicc" },
    { label: "B站", href: "https://space.bilibili.com/39337803" },
];

const BRAND_LOGO_PATH =
    "M140.0000,662.0101 L217.9899,740.0000 L535.1472,740.0000 L455.1472,660.0000 L251.1270,660.0000 L220.0000,628.8730 L220.0000,251.1270 L251.1270,220.0000 L455.1472,220.0000 L535.1472,140.0000 L217.9899,140.0000 L140.0000,217.9899 Z M160.0000,880.0000 L760.0000,880.0000 L680.0000,800.0000 L193.1371,800.0000 L80.0000,686.8629 L80.0000,193.1371 L193.1371,80.0000 L680.0000,80.0000 L760.0000,0.0000 L160.0000,0.0000 L0.0000,160.0000 L0.0000,720.0000 Z M620.0000,740.0000 L733.1371,740.0000 L433.1371,440.0000 L733.1371,140.0000 L620.0000,140.0000 L320.0000,440.0000 Z";

const INCOMPAT_REASON_MESSAGES = {
    empty: "当前画布为空",
    video_output: "当前工作流输出为视频，不支持同步到 Photoshop",
    audio_output: "当前工作流输出为音频，不支持同步到 Photoshop",
    "3d_output": "当前工作流输出为 3D 模型，不支持同步到 Photoshop",
    no_image_output: "当前工作流未包含图片或遮罩输出，不支持同步到 Photoshop",
};

export function getCompatibilityMessageKey(compatibility) {
    if (!compatibility || compatibility.compatible) return "";
    return INCOMPAT_REASON_MESSAGES[compatibility.reason] ?? INCOMPAT_REASON_MESSAGES.no_image_output;
}

function createBrandLogoIcon(className = "") {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 880 880");
    svg.setAttribute("fill", "currentColor");
    svg.setAttribute("aria-hidden", "true");
    if (className) svg.setAttribute("class", className);
    const group = document.createElementNS("http://www.w3.org/2000/svg", "g");
    group.setAttribute("transform", "translate(60 0)");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", BRAND_LOGO_PATH);
    group.append(path);
    svg.append(group);
    return svg;
}

const ICON_PATHS = {
    layers: "M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5",
    upload: "M12 16V3M7 8l5-5 5 5M4 15v6h16v-6",
    refresh: "M3 12a9 9 0 0 1 15.5-6.4L21 8M21 3v5h-5M21 12a9 9 0 0 1-15.5 6.4L3 16M3 21v-5h5",
    chevron: "M9 6l6 6-6 6",
    open: "M14 3h7v7M10 14L21 3M21 14v7H3V3h7",
    trash: "M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6",
    arrowUp: "M12 19V5M6 11l6-6 6 6",
    arrowDown: "M12 5v14M6 13l6 6 6-6",
};

export function createTranslator(locale) {
    const chinese = /^zh(?:[-_]|$)/i.test(locale ?? "");
    return (message, values = {}) => {
        const template = chinese ? message : (ENGLISH_MESSAGES[message] ?? message);
        return template.replace(/\{(\w+)\}/g, (match, key) => String(values[key] ?? match));
    };
}

function getLocale(app) {
    return (
        app?.ui?.settings?.getSettingValue?.("Comfy.Locale") ??
        (typeof document !== "undefined" ? document.documentElement?.lang : "") ??
        "en"
    );
}

function createSvgIcon(name, className = "") {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.8");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    if (className) svg.setAttribute("class", className);
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", ICON_PATHS[name] ?? ICON_PATHS.layers);
    svg.append(path);
    return svg;
}

function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

function readActiveWorkflowKey(app) {
    const wf = app?.extensionManager?.workflow?.activeWorkflow;
    if (!wf || typeof wf !== "object") return "";
    return String(wf.instanceId ?? wf.path ?? wf.key ?? wf.filename ?? "");
}

function readActiveWorkflowName(app) {
    const raw =
        app?.extensionManager?.workflow?.activeWorkflow?.filename ??
        app?.extensionManager?.workflow?.activeWorkflow?.key ??
        "";
    if (typeof raw !== "string" || !raw.trim()) return "";
    return raw.trim().replace(/\.json$/i, "");
}

function mutateGraphOverrides(app, nodeId, patch) {
    const graph = app?.graph;
    if (!graph) return;
    app.canvas?.emitBeforeChange?.();
    graph.beforeChange?.();
    try {
        writeNodeOverride(graph, nodeId, patch);
    } finally {
        graph.afterChange?.();
        app.canvas?.emitAfterChange?.();
    }
    graph.setDirtyCanvas?.(true, true);
}

function buildReorderedShowNodes(overrides, exposedParams, fromIdx, toIdx) {
    const reordered = [...exposedParams];
    const [moved] = reordered.splice(fromIdx, 1);
    reordered.splice(toIdx, 0, moved);

    const reorderedKeys = new Set(reordered.map(p => `${p.nodeId}:${p.field}`));
    const existingByKey = new Map();
    const preserved = [];

    for (const raw of overrides?.showNodes ?? []) {
        if (typeof raw === "object" && raw !== null && raw.nodeId != null && raw.field) {
            const key = `${String(raw.nodeId)}:${raw.field}`;
            if (reorderedKeys.has(key)) {
                existingByKey.set(key, raw);
                continue;
            }
        }
        preserved.push(raw);
    }

    const orderedEntries = reordered.map((param, idx) => {
        const key = `${param.nodeId}:${param.field}`;
        const prev = existingByKey.get(key);
        return {
            ...(prev ?? {}),
            nodeId: param.nodeId,
            field: param.field,
            order: idx,
        };
    });

    return [...preserved, ...orderedEntries];
}

function findInputByFocusKey(root, focusKey) {
    if (!focusKey) return null;
    if (typeof root.querySelectorAll === "function") {
        for (const elNode of root.querySelectorAll("input[data-focus-key]")) {
            if (elNode.dataset?.focusKey === focusKey) return elNode;
        }
        return null;
    }
    const stack = [root];
    while (stack.length > 0) {
        const cur = stack.pop();
        if (cur?.tagName === "INPUT" && cur.dataset?.focusKey === focusKey) return cur;
        if (Array.isArray(cur?.children)) {
            for (const child of cur.children) stack.push(child);
        }
    }
    return null;
}

export function createPsBridgePanel({ container, app, api, onSync, onNotify, fetchObjectInfo }) {
    const root = el("section", "henjicc-ps-panel");
    container.replaceChildren(root);

    let disposed = false;
    let syncing = false;
    let loadingList = false;
    let customizeOpen = false;
    let workflows = [];
    let listError = "";
    let statusMessage = "";
    let statusIsError = false;
    let confirmDeleteId = null;
    let busyWorkflowId = null;
    let listRevision = 0;
    let draftRevision = 0;
    let draftSnapshot = null;
    let initDraftTimer = null;
    let lastGraphRef = app?.graph ?? null;
    let lastWorkflowKey = readActiveWorkflowKey(app);

    const t = (msg, values) => createTranslator(getLocale(app))(msg, values);

    const notify = (severity, summary, detail = "") => {
        onNotify?.(severity, summary, detail);
    };

    const currentWorkflowId = () => readGraphOverrides(app?.graph).workflowId ?? "";

    const onWorkflowChanged = () => {
        if (disposed) return;
        const nextGraph = app?.graph ?? null;
        const nextKey = readActiveWorkflowKey(app);
        if (nextGraph !== lastGraphRef || nextKey !== lastWorkflowKey) {
            lastGraphRef = nextGraph;
            lastWorkflowKey = nextKey;
            statusMessage = "";
            statusIsError = false;
            confirmDeleteId = null;
        }
        render();
    };

    const refreshDraft = async () => {
        const graph = app?.graph ?? null;
        if (disposed || !graph) return;
        const rev = ++draftRevision;
        try {
            const { output } = await app.graphToPrompt(graph);
            if (disposed || rev !== draftRevision || app?.graph !== graph) return;
            if (!output || Object.keys(output).length === 0) {
                draftSnapshot = {
                    empty: true,
                    compatibility: {
                        compatible: false,
                        mediaKind: "none",
                        reason: "empty",
                        nonImageNodeIds: [],
                        imageOutputCount: 0,
                    },
                };
            } else {
                const overrides = readGraphOverrides(graph);
                const objectInfo = typeof fetchObjectInfo === "function"
                    ? await fetchObjectInfo(output, overrides)
                    : undefined;
                if (disposed || rev !== draftRevision || app?.graph !== graph) return;

                const compatibility = assessPsCompatibility(output, {
                    overrides,
                    objectInfo,
                });

                if (!compatibility.compatible) {
                    draftSnapshot = { empty: false, compatibility };
                } else if (!customizeOpen) {
                    draftSnapshot = { empty: false, compatibility, overrides, pkg: null, paramItems: null };
                } else {
                    const fallbackName = readActiveWorkflowName(app) || "ComfyUI Workflow";
                    const pkg = analyzeComfyPrompt(output, {
                        name: fallbackName,
                        overrides,
                        objectInfo,
                    });
                    // Analyze without hideNodes so hidden default params stay visible to toggle back on.
                    const baseline = analyzeComfyPrompt(output, {
                        name: fallbackName,
                        objectInfo,
                        overrides: { ...overrides, hideNodes: [] },
                    });
                    const exposedKeys = new Set(pkg.binding.params.map(p => `${p.nodeId}:${p.field}`));
                    const paramItems = [];
                    const seenKeys = new Set();
                    for (const param of [...pkg.binding.params, ...baseline.binding.params]) {
                        const key = `${param.nodeId}:${param.field}`;
                        if (seenKeys.has(key)) continue;
                        seenKeys.add(key);
                        paramItems.push({ param, exposed: exposedKeys.has(key) });
                    }
                    draftSnapshot = { empty: false, compatibility, pkg, overrides, paramItems };
                }
            }
        } catch {
            if (disposed || rev !== draftRevision) return;
            draftSnapshot = {
                empty: true,
                compatibility: {
                    compatible: false,
                    mediaKind: "none",
                    reason: "empty",
                    nonImageNodeIds: [],
                    imageOutputCount: 0,
                },
            };
        }
        render();
    };

    const refreshWorkflows = async () => {
        if (disposed) return;
        const rev = ++listRevision;
        loadingList = true;
        listError = "";
        render();
        try {
            const response = await api.fetchApi("/henjicc/ps/workflows", { method: "GET" });
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            const data = await response.json();
            if (disposed || rev !== listRevision) return;
            workflows = Array.isArray(data?.workflows) ? data.workflows : [];
        } catch {
            if (disposed || rev !== listRevision) return;
            listError = t("加载工作流列表失败");
        } finally {
            if (!disposed && rev === listRevision) {
                loadingList = false;
                render();
            }
        }
    };

    const openWorkflowInComfy = async (item) => {
        if (busyWorkflowId || disposed) return;
        busyWorkflowId = item.id;
        render();
        try {
            const response = await api.fetchApi(`/henjicc/ps/workflows/${encodeURIComponent(item.id)}`, {
                method: "GET",
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const pkg = await response.json();
            if (disposed) return;

            const uiWorkflow = pkg?.uiWorkflow;
            if (!uiWorkflow || typeof uiWorkflow !== "object" || !Array.isArray(uiWorkflow.nodes)) {
                const msg = t("该工作流不含画布数据，无法在 ComfyUI 中打开");
                statusMessage = msg;
                statusIsError = true;
                notify("warn", msg);
                return;
            }

            if (typeof app.loadGraphData !== "function") {
                throw new Error("loadGraphData unavailable");
            }
            await app.loadGraphData(uiWorkflow, true, true, pkg.name || item.name);
            if (app.graph) {
                writeNodeOverride(app.graph, null, {
                    workflowId: pkg.id || item.id,
                    name: pkg.name || item.name,
                });
            }
            const okMsg = t("已在 ComfyUI 中打开：{name}", { name: pkg.name || item.name });
            statusMessage = okMsg;
            statusIsError = false;
            notify("success", okMsg);
            await refreshDraft();
        } catch {
            if (disposed) return;
            const errMsg = t("打开工作流失败");
            statusMessage = errMsg;
            statusIsError = true;
            notify("error", errMsg);
        } finally {
            if (!disposed) {
                busyWorkflowId = null;
                render();
            }
        }
    };

    const deleteWorkflow = async (item) => {
        if (busyWorkflowId || disposed) return;
        busyWorkflowId = item.id;
        confirmDeleteId = null;
        render();
        try {
            const response = await api.fetchApi(`/henjicc/ps/workflows/${encodeURIComponent(item.id)}`, {
                method: "DELETE",
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            if (disposed) return;

            workflows = workflows.filter(w => w.id !== item.id);
            if (currentWorkflowId() === item.id && app?.graph) {
                writeNodeOverride(app.graph, null, { workflowId: "" });
            }
            const okMsg = t("已删除：{name}", { name: item.name });
            statusMessage = okMsg;
            statusIsError = false;
            notify("info", okMsg);
        } catch {
            if (disposed) return;
            const errMsg = t("删除失败");
            statusMessage = errMsg;
            statusIsError = true;
            notify("error", errMsg);
        } finally {
            if (!disposed) {
                busyWorkflowId = null;
                render();
            }
        }
    };

    const buildSummaryPills = (pkg) => {
        const pills = el("div", "ps-pills");
        const addPill = (text, accent = false) => {
            pills.append(el("span", accent ? "ps-pill ps-pill-accent" : "ps-pill", text));
        };
        const { inputs, outputs } = pkg.binding;
        if (inputs.prompt) addPill(t("提示词"), true);
        if (inputs.negativePrompt) addPill(t("反向提示词"));
        if (inputs.sourceImage) addPill(t("源图"), true);
        if (inputs.mask) addPill(t("遮罩"), true);
        if (inputs.referenceImages?.length) {
            addPill(t("参考图 ×{n}", { n: inputs.referenceImages.length }));
        }
        if (inputs.layers?.length) {
            addPill(t("图层 ×{n}", { n: inputs.layers.length }), true);
        }
        if (inputs.size) addPill(t("尺寸"));
        if (outputs.length) {
            addPill(t("输出 ×{n}", { n: outputs.length }), true);
            const uniqueRoles = [...new Set(outputs.map(o => o.role))];
            for (const role of uniqueRoles) {
                addPill(t(OUTPUT_ROLE_LABELS[role] ?? role));
            }
        }
        return pills;
    };

    const buildCustomizeSection = () => {
        const section = el("div", "ps-section");
        const toggleBtn = el("button", "ps-collapse-toggle");
        toggleBtn.type = "button";
        toggleBtn.setAttribute("aria-expanded", String(customizeOpen));
        toggleBtn.append(
            el("span", "", t("微调当前发布配置")),
            createSvgIcon("chevron", "ps-chevron"),
        );
        toggleBtn.addEventListener("click", () => {
            customizeOpen = !customizeOpen;
            render();
            if (customizeOpen) void refreshDraft();
        });
        section.append(toggleBtn);

        if (!customizeOpen) return section;

        const body = el("div", "ps-customize-body");
        if (!draftSnapshot) {
            body.append(el("p", "ps-empty", t("正在加载…")));
            section.append(body);
            return section;
        }
        if (draftSnapshot.empty) {
            body.append(el("p", "ps-empty", t("未检测到可同步节点")));
            section.append(body);
            return section;
        }
        if (!draftSnapshot.pkg) {
            body.append(el("p", "ps-empty", t("正在加载…")));
            section.append(body);
            return section;
        }

        const { pkg, overrides, paramItems } = draftSnapshot;

        // Display name
        const nameField = el("label", "ps-field");
        nameField.append(el("span", "ps-field-label", t("工作流名称")));
        const nameInput = document.createElement("input");
        nameInput.type = "text";
        nameInput.maxLength = 120;
        nameInput.dataset.focusKey = "workflow:name";
        nameInput.value = overrides.name ?? pkg.name;
        nameInput.addEventListener("change", () => {
            mutateGraphOverrides(app, null, { name: nameInput.value.trim() });
            void refreshDraft();
        });
        nameField.append(nameInput);
        body.append(nameField);

        // Category select
        const catField = el("label", "ps-field");
        catField.append(el("span", "ps-field-label", t("分类")));
        const catSelect = document.createElement("select");
        const autoOpt = document.createElement("option");
        autoOpt.value = "";
        autoOpt.textContent = `${t("自动识别")} (${t(CATEGORY_LABELS[pkg.category] ?? pkg.category)})`;
        catSelect.append(autoOpt);
        for (const cat of WORKFLOW_CATEGORIES) {
            const opt = document.createElement("option");
            opt.value = cat;
            opt.textContent = t(CATEGORY_LABELS[cat] ?? cat);
            catSelect.append(opt);
        }
        catSelect.value = overrides.category ?? "";
        catSelect.addEventListener("change", () => {
            mutateGraphOverrides(app, null, { category: catSelect.value || null });
            void refreshDraft();
        });
        catField.append(catSelect);
        catField.append(el("span", "ps-route-hint", t(getCategoryRouteMessageKey(pkg))));
        const missingInputKey = getCategoryMissingInputMessageKey(pkg);
        if (missingInputKey) {
            catField.append(el("span", "ps-route-warn", t(missingInputKey)));
        }
        body.append(catField);

        if (pkg.category === "edit" || pkg.category === "generate") {
            const dualRow = el("label", "ps-checkbox-row");
            const dualCheckbox = document.createElement("input");
            dualCheckbox.type = "checkbox";
            const modes = pkg.supportedModes ?? [pkg.category];
            dualCheckbox.checked = modes.includes("edit") && modes.includes("generate");
            dualCheckbox.addEventListener("change", () => {
                const nextModes = dualCheckbox.checked
                    ? (pkg.category === "generate" ? ["generate", "edit"] : ["edit", "generate"])
                    : [pkg.category];
                mutateGraphOverrides(app, null, { supportedModes: nextModes });
                void refreshDraft();
            });
            dualRow.append(dualCheckbox, el("span", "", t("同时支持生成与编辑")));
            body.append(dualRow);
        }

        // Detected inputs / outputs summary pills
        const summaryBlock = el("div", "ps-field");
        summaryBlock.append(el("span", "ps-field-label", t("已识别输入与输出")));
        summaryBlock.append(buildSummaryPills(pkg));
        body.append(summaryBlock);

        // Crop-Stitch toggle (relevant for edit / erase / general tool workflows)
        if (pkg.category === "edit" || pkg.category === "erase" || pkg.category === "tool") {
            const cropRow = el("label", "ps-checkbox-row");
            const cropCheckbox = document.createElement("input");
            cropCheckbox.type = "checkbox";
            cropCheckbox.checked = Boolean(pkg.binding.cropStitch?.enabled);
            cropCheckbox.addEventListener("change", () => {
                mutateGraphOverrides(app, null, {
                    cropStitch: {
                        enabled: cropCheckbox.checked,
                        contextPaddingRatio: pkg.binding.cropStitch?.contextPaddingRatio ?? 0.35,
                        minPaddingPx: pkg.binding.cropStitch?.minPaddingPx ?? 64,
                    },
                });
                void refreshDraft();
            });
            cropRow.append(cropCheckbox, el("span", "", t("局部重绘裁切回贴")));
            body.append(cropRow);
        }

        // Exposed parameters editor
        const paramsBlock = el("div", "ps-field");
        paramsBlock.append(el("span", "ps-field-label", t("暴露给 PS 的参数")));
        if (paramItems.length === 0) {
            paramsBlock.append(el("p", "ps-empty", t("暂无暴露参数")));
        } else {
            const exposedParams = paramItems.filter(item => item.exposed).map(item => item.param);
            const paramList = el("div", "ps-param-list");

            for (const { param, exposed } of paramItems) {
                const paramKey = `${param.nodeId}:${param.field}`;
                const exposedIdx = exposed
                    ? exposedParams.findIndex(p => p.nodeId === param.nodeId && p.field === param.field)
                    : -1;

                const row = el("div", "ps-param-item");
                row.dataset.exposed = String(exposed);

                const mainRow = el("div", "ps-param-main");

                const cb = document.createElement("input");
                cb.type = "checkbox";
                cb.className = "ps-param-check";
                cb.checked = exposed;
                cb.setAttribute("aria-label", param.label);
                cb.addEventListener("change", () => {
                    mutateGraphOverrides(app, param.nodeId, {
                        field: param.field,
                        expose: cb.checked,
                    });
                    void refreshDraft();
                });

                const labelInput = document.createElement("input");
                labelInput.type = "text";
                labelInput.className = "ps-param-label-input";
                labelInput.maxLength = 80;
                labelInput.disabled = !exposed;
                labelInput.dataset.focusKey = `param:${paramKey}:label`;
                labelInput.setAttribute("aria-label", t("参数名称"));
                labelInput.value = param.label;
                labelInput.addEventListener("keydown", event => {
                    if (event.key === "Enter") {
                        labelInput.blur();
                    }
                });
                labelInput.addEventListener("change", () => {
                    const nextLabel = labelInput.value.trim();
                    mutateGraphOverrides(app, param.nodeId, {
                        field: param.field,
                        label: nextLabel || null,
                    });
                    void refreshDraft();
                });

                const placementBtn = el(
                    "button",
                    "ps-param-placement",
                    t(param.placement === "primary" ? "常用" : "高级"),
                );
                placementBtn.type = "button";
                placementBtn.disabled = !exposed;
                placementBtn.dataset.placement = param.placement;
                placementBtn.addEventListener("click", () => {
                    const nextPlacement = param.placement === "primary" ? "advanced" : "primary";
                    mutateGraphOverrides(app, param.nodeId, {
                        field: param.field,
                        placement: nextPlacement,
                    });
                    void refreshDraft();
                });

                const orderBtns = el("div", "ps-param-order");
                const upBtn = el("button", "ps-param-move-btn");
                upBtn.type = "button";
                upBtn.disabled = !exposed || exposedIdx <= 0;
                upBtn.setAttribute("aria-label", t("上移"));
                upBtn.append(createSvgIcon("arrowUp"));
                upBtn.addEventListener("click", () => {
                    if (exposedIdx <= 0) return;
                    const nextShowNodes = buildReorderedShowNodes(
                        readGraphOverrides(app?.graph),
                        exposedParams,
                        exposedIdx,
                        exposedIdx - 1,
                    );
                    mutateGraphOverrides(app, null, { showNodes: nextShowNodes });
                    void refreshDraft();
                });

                const downBtn = el("button", "ps-param-move-btn");
                downBtn.type = "button";
                downBtn.disabled = !exposed || exposedIdx < 0 || exposedIdx >= exposedParams.length - 1;
                downBtn.setAttribute("aria-label", t("下移"));
                downBtn.append(createSvgIcon("arrowDown"));
                downBtn.addEventListener("click", () => {
                    if (exposedIdx < 0 || exposedIdx >= exposedParams.length - 1) return;
                    const nextShowNodes = buildReorderedShowNodes(
                        readGraphOverrides(app?.graph),
                        exposedParams,
                        exposedIdx,
                        exposedIdx + 1,
                    );
                    mutateGraphOverrides(app, null, { showNodes: nextShowNodes });
                    void refreshDraft();
                });

                orderBtns.append(upBtn, downBtn);
                mainRow.append(cb, labelInput, placementBtn, orderBtns);
                row.append(mainRow);

                if (param.type === "slider" || param.type === "number") {
                    const rangeRow = el("div", "ps-param-range");
                    const numericSpecs = [
                        { prop: "min", label: t("最小") },
                        { prop: "max", label: t("最大") },
                        { prop: "step", label: t("步长") },
                    ];
                    for (const { prop, label: numLabel } of numericSpecs) {
                        const cell = el("label", "ps-param-num");
                        cell.append(el("span", "", numLabel));
                        const numInput = document.createElement("input");
                        numInput.type = "text";
                        numInput.inputMode = "decimal";
                        numInput.disabled = !exposed;
                        numInput.dataset.focusKey = `param:${paramKey}:${prop}`;
                        numInput.value = param[prop] !== undefined ? String(param[prop]) : "";
                        numInput.addEventListener("keydown", event => {
                            if (event.key === "Enter") {
                                numInput.blur();
                            }
                        });
                        numInput.addEventListener("change", () => {
                            const raw = numInput.value.trim();
                            if (!raw) {
                                mutateGraphOverrides(app, param.nodeId, {
                                    field: param.field,
                                    [prop]: null,
                                });
                                void refreshDraft();
                                return;
                            }
                            const parsed = Number(raw);
                            const validStep = prop !== "step" || parsed > 0;
                            const validMin = prop !== "min" || param.max === undefined || parsed < param.max;
                            const validMax = prop !== "max" || param.min === undefined || parsed > param.min;
                            if (!Number.isFinite(parsed) || !validStep || !validMin || !validMax) {
                                numInput.value = param[prop] !== undefined ? String(param[prop]) : "";
                                return;
                            }
                            mutateGraphOverrides(app, param.nodeId, {
                                field: param.field,
                                [prop]: parsed,
                            });
                            void refreshDraft();
                        });
                        cell.append(numInput);
                        rangeRow.append(cell);
                    }
                    row.append(rangeRow);
                }

                paramList.append(row);
            }
            paramsBlock.append(paramList);
        }
        body.append(paramsBlock);

        section.append(body);
        return section;
    };

    const buildWorkflowListSection = () => {
        const section = el("div", "ps-section");
        const header = el("div", "ps-section-header");
        header.append(el("h4", "ps-section-title", t("已同步到 PS 的工作流")));
        section.append(header);

        if (listError) {
            const err = el("p", "ps-status", listError);
            err.dataset.state = "error";
            section.append(err);
        }

        if (loadingList && workflows.length === 0) {
            section.append(el("p", "ps-empty", t("正在加载…")));
            return section;
        }

        if (!loadingList && workflows.length === 0 && !listError) {
            section.append(el("p", "ps-empty", t("暂无已同步的工作流")));
            return section;
        }

        const list = el("div", "ps-workflow-list");
        const activeId = currentWorkflowId();

        for (const item of workflows) {
            const card = el("article", "ps-workflow-card");
            const isActive = Boolean(activeId && item.id === activeId);
            card.dataset.active = String(isActive);

            const top = el("div", "ps-card-top");
            top.append(el("div", "ps-card-name", item.name));

            const badges = el("div", "ps-card-badges");
            if (isActive) {
                badges.append(el("span", "ps-pill ps-pill-accent", t("当前")));
            }
            const cardModes = Array.isArray(item.supportedModes) && item.supportedModes.length > 1
                ? item.supportedModes.map(m => t(CATEGORY_LABELS[m] ?? m)).join(" / ")
                : t(CATEGORY_LABELS[item.category] ?? item.category);
            badges.append(el("span", "ps-pill", cardModes));
            badges.append(el("span", "ps-pill", `v${item.revision ?? 1}`));
            top.append(badges);
            card.append(top);

            const actions = el("div", "ps-card-actions");
            const isBusy = busyWorkflowId === item.id;

            const openBtn = el("button", "ps-card-open");
            openBtn.type = "button";
            openBtn.disabled = isBusy;
            openBtn.append(createSvgIcon("open"), el("span", "", t("在 ComfyUI 中打开编辑")));
            openBtn.addEventListener("click", () => {
                void openWorkflowInComfy(item);
            });
            actions.append(openBtn);

            if (confirmDeleteId === item.id) {
                const confirmBtn = el("button", "ps-danger-btn", t("确认删除"));
                confirmBtn.type = "button";
                confirmBtn.disabled = isBusy;
                confirmBtn.addEventListener("click", () => {
                    void deleteWorkflow(item);
                });
                const cancelBtn = el("button", "", t("取消"));
                cancelBtn.type = "button";
                cancelBtn.disabled = isBusy;
                cancelBtn.addEventListener("click", () => {
                    confirmDeleteId = null;
                    render();
                });
                actions.append(confirmBtn, cancelBtn);
            } else {
                const delBtn = el("button", "ps-danger-btn");
                delBtn.type = "button";
                delBtn.disabled = isBusy;
                delBtn.setAttribute("aria-label", `${t("删除")} ${item.name}`);
                delBtn.append(createSvgIcon("trash"), el("span", "", t("删除")));
                delBtn.addEventListener("click", () => {
                    confirmDeleteId = item.id;
                    render();
                });
                actions.append(delBtn);
            }

            card.append(actions);
            list.append(card);
        }

        section.append(list);
        return section;
    };

    const buildFooter = () => {
        const footer = el("footer", "ps-footer");
        footer.append(el("span", "ps-footer-author", t("痕继痕迹 (henjicc)")));

        const links = el("div", "ps-footer-links");
        FOOTER_LINKS.forEach((item, index) => {
            if (index > 0) {
                const sep = el("span", "ps-footer-sep", "·");
                sep.setAttribute("aria-hidden", "true");
                links.append(sep);
            }
            const anchor = el("a", "ps-footer-link", t(item.label));
            anchor.setAttribute("href", item.href);
            anchor.setAttribute("target", "_blank");
            anchor.setAttribute("rel", "noopener noreferrer");
            links.append(anchor);
        });
        footer.append(links);
        return footer;
    };

    const render = () => {
        if (disposed) return;

        // Preserve focus, in-progress value, and selection inside text inputs across re-renders
        const activeEl = typeof document !== "undefined" ? document.activeElement : null;
        const focusKey =
            activeEl instanceof HTMLInputElement &&
            root.contains(activeEl) &&
            typeof activeEl.dataset?.focusKey === "string"
                ? activeEl.dataset.focusKey
                : "";
        const draftInputValue = focusKey ? activeEl.value : null;
        const selectionStart = focusKey ? activeEl.selectionStart : null;
        const selectionEnd = focusKey ? activeEl.selectionEnd : null;

        const fragment = document.createDocumentFragment();

        // Header
        const header = el("header", "ps-header");
        const title = el("h3", "ps-title");
        title.append(createBrandLogoIcon(), el("span", "", t("痕迹 AI · PS 桥接")));
        const refreshBtn = el("button", "ps-icon-btn");
        refreshBtn.type = "button";
        refreshBtn.disabled = loadingList;
        refreshBtn.setAttribute("aria-label", t("刷新"));
        refreshBtn.title = t("刷新");
        refreshBtn.append(createSvgIcon("refresh"));
        refreshBtn.addEventListener("click", () => {
            void refreshWorkflows();
            void refreshDraft();
        });
        header.append(title, refreshBtn);
        fragment.append(header);

        const compat = draftSnapshot?.compatibility;
        const isBlocked = compat && !compat.compatible;

        if (isBlocked) {
            const noticeText = t(getCompatibilityMessageKey(compat));
            fragment.append(el("p", "ps-incompat-box", noticeText));
            if (statusMessage && statusMessage !== noticeText) {
                const status = el("p", "ps-status", statusMessage);
                if (statusIsError) status.dataset.state = "error";
                fragment.append(status);
            }
        } else if (compat?.compatible) {
            // Primary 1-Click Sync Button (only shown for Photoshop-compatible image/mask workflows)
            const syncBtn = el("button", "ps-sync-btn");
            syncBtn.type = "button";
            syncBtn.disabled = syncing;
            syncBtn.append(
                createSvgIcon("upload"),
                el("span", "", syncing ? t("正在同步…") : t("一键同步当前工作流到 PS")),
            );
            syncBtn.addEventListener("click", () => {
                void onSync?.();
            });
            fragment.append(syncBtn);

            if (statusMessage) {
                const status = el("p", "ps-status", statusMessage);
                if (statusIsError) status.dataset.state = "error";
                fragment.append(status);
            }

            fragment.append(buildCustomizeSection());
        } else {
            fragment.append(el("p", "ps-empty", t("正在加载…")));
        }

        fragment.append(buildWorkflowListSection());
        fragment.append(buildFooter());

        root.replaceChildren(fragment);

        if (focusKey) {
            const nextInput = findInputByFocusKey(root, focusKey);
            if (nextInput) {
                if (draftInputValue !== null) {
                    nextInput.value = draftInputValue;
                }
                nextInput.focus?.();
                if (selectionStart !== null && selectionEnd !== null && typeof nextInput.setSelectionRange === "function") {
                    try {
                        nextInput.setSelectionRange(selectionStart, selectionEnd);
                    } catch {
                        // Ignore inputs that do not support selection range.
                    }
                }
            }
        }
    };

    const onLocaleChange = () => render();
    app?.ui?.settings?.addEventListener?.("Comfy.Locale.change", onLocaleChange);

    render();
    void refreshWorkflows();
    // Defer initial graphToPrompt out of Vue's synchronous :ref callback to avoid
    // triggering reactive re-renders during ExtensionSlot mount.
    initDraftTimer = setTimeout(() => {
        initDraftTimer = null;
        void refreshDraft();
    }, 0);

    return {
        container,
        isMounted() {
            return !disposed && root.parentElement === container && root.isConnected;
        },
        render,
        onWorkflowChanged,
        refreshWorkflows,
        refreshDraft,
        setSyncing(next) {
            syncing = Boolean(next);
            render();
        },
        setStatus(message, isError = false) {
            statusMessage = message ? String(message) : "";
            statusIsError = Boolean(isError);
            render();
        },
        dispose() {
            disposed = true;
            if (initDraftTimer !== null) {
                clearTimeout(initDraftTimer);
                initDraftTimer = null;
            }
            app?.ui?.settings?.removeEventListener?.("Comfy.Locale.change", onLocaleChange);
            root.remove();
        },
    };
}
