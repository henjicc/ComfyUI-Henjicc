/**
 * Top-level ComfyUI Nodes 2.0 extension entrypoint for Henji Bridge (PS <-> ComfyUI).
 * ComfyUI auto-loads top-level `web/*.js` files; uses official extension APIs only.
 */

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import {
    analyzeComfyPrompt,
    assessPsCompatibility,
    getNodeOutputRoleOverride,
    isLayerInputCandidateClass,
    isNodeExposedOverride,
    isNodeLayerInputOverride,
    isOutputNodeClass,
    readGraphOverrides,
    resolveExecutionNodeId,
    writeNodeOverride,
} from "./ps/graph-analyzer.js";
import { createPsBridgePanel, createTranslator, getCompatibilityMessageKey } from "./ps/publisher-ui.js";

const STYLE_ID = "henjicc-ps-bridge-style";
const SIDEBAR_TAB_ID = "henjicc-ps-bridge";

const CMD_SYNC = "Henjicc.PS.SyncCurrentWorkflow";
const CMD_TOGGLE_EXPOSE = "Henjicc.PS.ToggleExposeNode";
const CMD_MARK_MASK = "Henjicc.PS.MarkMaskOutput";
const CMD_MARK_RGBA = "Henjicc.PS.MarkRgbaOutput";
const CMD_MARK_LAYER_STACK = "Henjicc.PS.MarkLayerStackOutput";
const CMD_MARK_LAYER = "Henjicc.PS.MarkLayerInput";

const DEFAULT_AUTO_EXPOSED_CLASSES = new Set([
    "KSampler",
    "KSamplerAdvanced",
    "BasicScheduler",
    "UltimateSDUpscale",
    "UltimateSDUpscaleNoUpscale",
    "FaceDetailer",
    "DetailerForEach",
    "LoraLoader",
    "LoraLoaderModelOnly",
    "LoadLoraModel",
    "LoadLoraTextEncoder",
    "Power Lora Loader (rgthree)",
    "HenjiccPSOption",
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

if (typeof document !== "undefined" && !document.getElementById(STYLE_ID)) {
    const link = document.createElement("link");
    link.id = STYLE_ID;
    link.rel = "stylesheet";
    link.href = new URL("./ps/ps-bridge.css", import.meta.url).href;
    document.head.append(link);
}

let activePanel = null;
let lastToolboxNode = null;
let isSyncing = false;
let draftRefreshTimer = null;
let autoSyncSaveTimer = null;
let saveHookInstalled = false;
let deepLinkHandled = false;
const objectInfoCache = new Map();

function extractDeepLinkWorkflowId(search) {
    if (typeof search !== "string" || !search) return "";
    try {
        const params = new URLSearchParams(search);
        const raw = (params.get("henjicc_open") || "").trim();
        return /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/.test(raw) ? raw : "";
    } catch {
        return "";
    }
}

function extractDeepLinkWorkflowPath(search) {
    if (typeof search !== "string" || !search) return "";
    try {
        const params = new URLSearchParams(search);
        const raw = (params.get("henjicc_open_path") || "").trim().replace(/\\/g, "/");
        if (!raw || raw.includes("..") || raw.startsWith("/")) return "";
        if (!/^workflows\/痕迹AI\/[^/\\]+\.json$/i.test(raw)) return "";
        return raw;
    } catch {
        return "";
    }
}

// Capture deep-link query params immediately at module load time so a router
// rewrite during ComfyUI bootstrap cannot drop them.
const INITIAL_DEEP_LINK_WORKFLOW_ID =
    typeof window !== "undefined" ? extractDeepLinkWorkflowId(window.location?.search ?? "") : "";
const INITIAL_DEEP_LINK_WORKFLOW_PATH =
    typeof window !== "undefined" ? extractDeepLinkWorkflowPath(window.location?.search ?? "") : "";

function sanitizeWorkflowFilename(name) {
    const trimmed = typeof name === "string" ? name.trim() : "";
    if (!trimmed) return "workflow";
    const cleaned = trimmed.replace(/[\\/:*?"<>|]/g, "_").replace(/^[. ]+|[. ]+$/g, "");
    return cleaned || "workflow";
}

async function waitForComfyStartupRestore(timeoutMs = 15000) {
    const start = Date.now();
    const deadline = start + timeoutMs;
    const isStartupSettled = () => {
        const wfStore = app?.extensionManager?.workflow;
        const hasTabsRestored = typeof wfStore?.tabsRestored === "boolean";
        const hasSpinner = typeof app?.extensionManager?.spinner === "boolean";
        if (hasTabsRestored && wfStore.tabsRestored !== true) return false;
        if (hasSpinner && app.extensionManager.spinner !== false) return false;
        if (wfStore?.isBusy === true) return false;
        // When many saved tabs are restoring on startup, wait briefly until ComfyUI
        // finishes activating its restored tab before taking focus.
        if (!wfStore?.activeWorkflow && Date.now() - start < 2200) return false;
        return true;
    };

    while (Date.now() < deadline) {
        if (isStartupSettled()) {
            // Yield briefly so trailing startup-restore microtasks finish before
            // we activate our target workflow tab.
            await new Promise(resolve => setTimeout(resolve, 180));
            if (isStartupSettled()) return;
        }
        await new Promise(resolve => setTimeout(resolve, 100));
    }
}

async function resolvePersistedHenjiWorkflow(nameOrId) {
    const wfStore = app?.extensionManager?.workflow;
    if (!wfStore) return null;
    try {
        await wfStore.syncWorkflows?.();
    } catch {
        // Non-fatal: fall back to direct graph load if listing fails.
    }
    const safeName = sanitizeWorkflowFilename(nameOrId);
    const candidates = [`workflows/痕迹AI/${safeName}.json`, `痕迹AI/${safeName}.json`];
    if (typeof wfStore.getWorkflowByPath === "function") {
        for (const candidate of candidates) {
            const match = wfStore.getWorkflowByPath(candidate);
            if (match) return match;
        }
    }
    if (Array.isArray(wfStore.workflows)) {
        const suffix = `/痕迹AI/${safeName}.json`;
        return (
            wfStore.workflows.find(
                item =>
                    typeof item?.path === "string" &&
                    (item.path.endsWith(suffix) || item.path === `痕迹AI/${safeName}.json`),
            ) ?? null
        );
    }
    return null;
}

async function openPersistedWorkflowObject(workflowObj, fallbackGraphData, fallbackName) {
    const expectedPath = typeof workflowObj?.path === "string" ? workflowObj.path : "";
    const loadOnce = async () => {
        if (workflowObj && typeof workflowObj.load === "function") {
            try {
                await workflowObj.load({ force: true });
                const raw = workflowObj.content ?? workflowObj.originalContent;
                const parsed = typeof raw === "string" ? JSON.parse(raw) : raw;
                if (parsed && typeof parsed === "object" && typeof app?.loadGraphData === "function") {
                    await app.loadGraphData(parsed, true, true, workflowObj);
                    return true;
                }
            } catch {
                // Fall back to supplied graph data below.
            }
        }
        if (fallbackGraphData && typeof app?.loadGraphData === "function") {
            await app.loadGraphData(fallbackGraphData, true, true, workflowObj ?? fallbackName);
            return true;
        }
        return false;
    };

    const ok = await loadOnce();
    // Guard against late startup multi-tab restoration stealing focus right after open.
    if (ok && expectedPath) {
        setTimeout(() => {
            const curPath = app?.extensionManager?.workflow?.activeWorkflow?.path ?? "";
            if (curPath && curPath !== expectedPath) {
                void loadOnce();
            }
        }, 450);
    }
    return ok;
}

async function openDeepLinkWorkflowIfPresent() {
    if (deepLinkHandled || typeof window === "undefined") return;
    const workflowPath =
        INITIAL_DEEP_LINK_WORKFLOW_PATH || extractDeepLinkWorkflowPath(window.location?.search ?? "");
    const workflowId =
        INITIAL_DEEP_LINK_WORKFLOW_ID || extractDeepLinkWorkflowId(window.location?.search ?? "");
    if (!workflowPath && !workflowId) return;
    deepLinkHandled = true;

    const cleanupUrlParams = () => {
        try {
            const nextUrl = new URL(window.location.href);
            nextUrl.searchParams.delete("henjicc_open");
            nextUrl.searchParams.delete("henjicc_open_path");
            window.history?.replaceState?.(null, "", nextUrl.toString());
        } catch {
            // Ignore restricted history state updates.
        }
    };

    try {
        // Wait for ComfyUI's own `bootstrap/workflow-restore` (which restores the
        // user's previous tabs after `app.setup()`) so our graph is not immediately
        // overwritten by the previously active workflow.
        await waitForComfyStartupRestore();

        // Mode 1: Standalone preview file (`?henjicc_open_path=workflows/痕迹AI/<Name> (官方新版).json`),
        // used when previewing an updated official template without touching the user's PS workflow.
        if (workflowPath) {
            const wfStore = app?.extensionManager?.workflow;
            try {
                await wfStore?.syncWorkflows?.();
            } catch {
                // Non-fatal.
            }
            let targetObj = wfStore?.getWorkflowByPath?.(workflowPath) ?? null;
            if (!targetObj && Array.isArray(wfStore?.workflows)) {
                targetObj = wfStore.workflows.find(item => item?.path === workflowPath) ?? null;
            }
            const displayName = workflowPath.split("/").pop()?.replace(/\.json$/i, "") || workflowPath;
            const opened = await openPersistedWorkflowObject(targetObj, null, displayName);
            cleanupUrlParams();
            if (opened) {
                showToast("success", t("已在 ComfyUI 中打开：{name}", { name: displayName }));
            } else {
                showToast("warn", t("打开工作流失败"));
            }
            return;
        }

        // Mode 2: PS-bound workflow (`?henjicc_open=<workflow_id>`). Prefer the local
        // persisted file under `workflows/痕迹AI/` so user edits in ComfyUI are preserved.
        const response = await api.fetchApi(`/henjicc/ps/workflows/${encodeURIComponent(workflowId)}`, {
            method: "GET",
        });
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const pkg = await response.json();
        const uiWorkflow = pkg?.uiWorkflow;
        const displayName = pkg?.name || workflowId;
        const persistedWorkflow = await resolvePersistedHenjiWorkflow(displayName);
        const opened = await openPersistedWorkflowObject(persistedWorkflow, uiWorkflow, displayName);
        if (!opened) {
            showToast("warn", t("该工作流不含画布数据，无法在 ComfyUI 中打开"));
            return;
        }
        cleanupUrlParams();
        showToast("success", t("已在 ComfyUI 中打开：{name}", { name: displayName }));
    } catch (error) {
        showToast(
            "error",
            `${t("打开工作流失败")}: ${error instanceof Error ? error.message : String(error)}`,
        );
    }
}

function readSavedWorkflowIdFromPayload(data) {
    try {
        const obj = typeof data === "string" ? JSON.parse(data) : data;
        const wid = obj?.extra?.henjicc_ps?.workflowId;
        return typeof wid === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/.test(wid.trim())
            ? wid.trim()
            : "";
    } catch {
        return "";
    }
}

function installSaveAutoSyncHook() {
    if (saveHookInstalled || typeof api?.storeUserData !== "function") return;
    saveHookInstalled = true;
    const originalStoreUserData = api.storeUserData.bind(api);
    api.storeUserData = async function wrappedHenjiStoreUserData(file, data, options) {
        const response = await originalStoreUserData(file, data, options);
        try {
            if (response?.ok && typeof file === "string" && /^workflows\/.+\.json$/i.test(file)) {
                const savedWid = readSavedWorkflowIdFromPayload(data);
                const activePath = app?.extensionManager?.workflow?.activeWorkflow?.path ?? "";
                const graphWid = readGraphOverrides(app?.graph)?.workflowId ?? "";
                const targetWid = savedWid || (activePath === file ? graphWid : "");
                if (targetWid && (!activePath || activePath === file)) {
                    if (autoSyncSaveTimer !== null) {
                        clearTimeout(autoSyncSaveTimer);
                    }
                    autoSyncSaveTimer = setTimeout(() => {
                        autoSyncSaveTimer = null;
                        void syncCurrentWorkflow({ autoOnSave: true });
                    }, 180);
                }
            }
        } catch {
            // Never disrupt ComfyUI's own save pipeline.
        }
        return response;
    };
}

function scheduleDraftRefresh(delayMs = 250) {
    if (!activePanel || !activePanel.isMounted?.()) return;
    if (draftRefreshTimer !== null) {
        clearTimeout(draftRefreshTimer);
    }
    draftRefreshTimer = setTimeout(() => {
        draftRefreshTimer = null;
        if (!activePanel?.isMounted?.()) return;
        void activePanel.refreshDraft?.();
    }, delayMs);
}

function handleWorkflowSwitch() {
    if (!activePanel?.isMounted?.()) return;
    activePanel.onWorkflowChanged?.();
    scheduleDraftRefresh(30);
}

function getLocale() {
    return (
        app?.ui?.settings?.getSettingValue?.("Comfy.Locale") ??
        (typeof document !== "undefined" ? document.documentElement?.lang : "") ??
        "en"
    );
}

function t(message, values) {
    return createTranslator(getLocale())(message, values);
}

function showToast(severity, summary, detail = "") {
    const toast = app?.extensionManager?.toast;
    if (typeof toast?.add === "function") {
        toast.add({
            severity,
            summary,
            detail,
            life: severity === "error" ? 5000 : 3200,
        });
    }
}

function isGraphNode(item) {
    if (!item || typeof item !== "object") return false;
    if (item.id === undefined || item.id === null) return false;
    if (item.isGroup || item.constructor?.name === "LGraphGroup") return false;
    return typeof item.comfyClass === "string" || typeof item.type === "string";
}

function getNodeClass(node) {
    return node?.comfyClass || node?.type || "";
}

function isNodeOutputCandidate(node) {
    const cls = getNodeClass(node);
    if (isOutputNodeClass(cls)) return true;
    return Boolean(node?.constructor?.nodeData?.output_node);
}

function getSelectedNodes() {
    const selected = Object.values(app?.canvas?.selected_nodes ?? {}).filter(isGraphNode);
    if (selected.length > 0) return selected;
    if (isGraphNode(lastToolboxNode)) return [lastToolboxNode];
    return [];
}

function getPrimarySelectedNode() {
    const nodes = getSelectedNodes();
    return nodes.length > 0 ? nodes[0] : null;
}

function getNodeExecId(node) {
    const rootGraph = node?.graph?.rootGraph ?? app?.graph;
    return resolveExecutionNodeId(node, rootGraph);
}

function isNodeAutoExposed(node) {
    return DEFAULT_AUTO_EXPOSED_CLASSES.has(getNodeClass(node));
}

function isNodeCurrentlyExposed(node) {
    const rootGraph = app?.graph;
    if (!node || !rootGraph) return false;
    const overrides = readGraphOverrides(rootGraph);
    const id = getNodeExecId(node);
    const explicit = isNodeExposedOverride(overrides, id);
    if (explicit !== null) return explicit;
    return isNodeAutoExposed(node);
}

function mutateRootOverrides(nodeId, patch) {
    const graph = app?.graph;
    if (!graph) return null;
    app.canvas?.emitBeforeChange?.();
    graph.beforeChange?.();
    let updated = null;
    try {
        updated = writeNodeOverride(graph, nodeId, patch);
    } finally {
        graph.afterChange?.();
        app.canvas?.emitAfterChange?.();
    }
    graph.setDirtyCanvas?.(true, true);
    activePanel?.refreshDraft?.();
    return updated;
}

function readActiveWorkflowName() {
    const raw =
        app?.extensionManager?.workflow?.activeWorkflow?.filename ??
        app?.extensionManager?.workflow?.activeWorkflow?.key ??
        "";
    if (typeof raw !== "string" || !raw.trim()) return "";
    return raw.trim().replace(/\.json$/i, "");
}

async function fetchRelevantObjectInfo(prompt, overrides) {
    const classesToFetch = new Set();
    const showNodeIds = new Set(
        (overrides?.showNodes ?? []).map(entry =>
            typeof entry === "string" || typeof entry === "number" ? String(entry) : String(entry?.nodeId ?? ""),
        ),
    );

    // Collect terminal nodes (zero outgoing links) so unknown third-party video/audio/3D
    // output nodes can be identified via their `/object_info` output_node & input types.
    const referencedSources = new Set();
    for (const node of Object.values(prompt)) {
        if (!node?.inputs) continue;
        for (const val of Object.values(node.inputs)) {
            if (Array.isArray(val) && val.length === 2 && (typeof val[0] === "string" || typeof val[0] === "number")) {
                referencedSources.add(String(val[0]));
            }
        }
    }

    for (const [nodeId, node] of Object.entries(prompt)) {
        const cls = node?.class_type;
        if (!cls) continue;
        if (!referencedSources.has(nodeId) && !isOutputNodeClass(cls)) {
            classesToFetch.add(cls);
        }
        if (cls === "LoraLoader" || cls === "LoraLoaderModelOnly" || showNodeIds.has(nodeId)) {
            classesToFetch.add(cls);
        }
        // For Primitive* nodes, fetch the target node's class_type for accurate min/max/combo spec.
        if (/^Primitive|Constant$|Literal$/i.test(cls)) {
            for (const other of Object.values(prompt)) {
                if (!other?.inputs) continue;
                const linksToPrimitive = Object.values(other.inputs).some(
                    val => Array.isArray(val) && val.length === 2 && String(val[0]) === nodeId,
                );
                if (linksToPrimitive && other.class_type) {
                    classesToFetch.add(other.class_type);
                }
            }
        }
    }

    const result = {};
    const pending = [];

    for (const cls of classesToFetch) {
        if (objectInfoCache.has(cls)) {
            const cached = objectInfoCache.get(cls);
            if (cached) result[cls] = cached;
            continue;
        }
        pending.push(
            api.fetchApi(`/object_info/${encodeURIComponent(cls)}`, { method: "GET" })
                .then(resp => (resp.ok ? resp.json() : null))
                .then(data => {
                    const def = data && typeof data === "object" ? (data[cls] ?? null) : null;
                    objectInfoCache.set(cls, def);
                    if (def) result[cls] = def;
                })
                .catch(() => {
                    objectInfoCache.set(cls, null);
                }),
        );
    }

    if (pending.length > 0) {
        await Promise.allSettled(pending);
    }
    return result;
}

async function syncCurrentWorkflow(options = {}) {
    const autoOnSave = Boolean(options?.autoOnSave);
    if (isSyncing) return null;
    const graph = app?.graph;
    if (!graph) {
        if (!autoOnSave) {
            const msg = t("当前画布为空，无法同步");
            showToast("warn", msg);
            activePanel?.setStatus(msg, true);
        }
        return null;
    }

    isSyncing = true;
    activePanel?.setSyncing(true);
    activePanel?.setStatus("");

    try {
        const { output } = await app.graphToPrompt(graph);
        if (!output || typeof output !== "object" || Object.keys(output).length === 0) {
            if (!autoOnSave) {
                const msg = t("当前画布为空，无法同步");
                showToast("warn", msg);
                activePanel?.setStatus(msg, true);
            }
            return null;
        }

        const uiWorkflow = typeof graph.serialize === "function" ? graph.serialize() : null;
        const overrides = readGraphOverrides(uiWorkflow ?? graph);
        const objectInfo = await fetchRelevantObjectInfo(output, overrides);

        const compatibility = assessPsCompatibility(output, {
            uiWorkflow,
            overrides,
            objectInfo,
        });
        if (!compatibility.compatible) {
            const reason = t(getCompatibilityMessageKey(compatibility));
            const msg = autoOnSave ? t("已保存工作流，但未同步到 PS：{reason}", { reason }) : reason;
            showToast("warn", msg);
            activePanel?.setStatus(msg, true);
            await activePanel?.refreshDraft?.();
            return null;
        }

        const fallbackName = readActiveWorkflowName() || "ComfyUI Workflow";

        const pkg = analyzeComfyPrompt(output, {
            uiWorkflow,
            name: fallbackName,
            objectInfo,
        });

        const response = await api.fetchApi("/henjicc/ps/workflows", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(pkg),
        });

        let responseBody = null;
        try {
            responseBody = await response.json();
        } catch {
            responseBody = null;
        }

        if (!response.ok) {
            const detail =
                (responseBody && typeof responseBody.error === "string" && responseBody.error) ||
                `HTTP ${response.status}`;
            throw new Error(detail);
        }

        const saved = responseBody ?? pkg;
        // Avoid mutating graph overrides when the bound workflowId is unchanged,
        // otherwise auto-syncing right after Ctrl+S would mark the saved tab dirty again.
        if (saved?.id && overrides?.workflowId !== saved.id) {
            writeNodeOverride(graph, null, { workflowId: saved.id });
        }

        const okMsg = t(
            autoOnSave ? "已保存并自动同步到 PS：{name} (v{revision})" : "已同步到 PS：{name} (v{revision})",
            {
                name: saved.name ?? pkg.name,
                revision: saved.revision ?? 1,
            },
        );
        showToast("success", okMsg);
        activePanel?.setStatus(okMsg, false);
        await activePanel?.refreshWorkflows();
        await activePanel?.refreshDraft();
        return saved;
    } catch (error) {
        const errMsg = t("同步失败：{error}", {
            error: error instanceof Error ? error.message : String(error),
        });
        showToast("error", errMsg);
        activePanel?.setStatus(errMsg, true);
        return null;
    } finally {
        isSyncing = false;
        activePanel?.setSyncing(false);
    }
}

function toggleExposeNodes(nodes) {
    if (!Array.isArray(nodes) || nodes.length === 0) return;

    const currentlyExposed = isNodeCurrentlyExposed(nodes[0]);
    const targetExpose = !currentlyExposed;

    for (const node of nodes) {
        const id = getNodeExecId(node);
        const autoExposed = isNodeAutoExposed(node);
        if (targetExpose) {
            mutateRootOverrides(id, { expose: autoExposed ? null : true });
        } else {
            mutateRootOverrides(id, { expose: autoExposed ? false : null });
        }
    }

    showToast(
        "info",
        t(targetExpose ? "已设置节点在 PS 中显示参数" : "已设置节点在 PS 中隐藏参数"),
    );
}

function toggleExposeSelectedNodes() {
    toggleExposeNodes(getSelectedNodes());
}

function toggleOutputRoleOnSelected(role, setMsg, clearMsg) {
    const nodes = getSelectedNodes().filter(isNodeOutputCandidate);
    if (nodes.length === 0) return;

    const overrides = readGraphOverrides(app?.graph);
    const firstId = getNodeExecId(nodes[0]);
    const alreadySet = getNodeOutputRoleOverride(overrides, firstId) === role;

    for (const node of nodes) {
        const id = getNodeExecId(node);
        mutateRootOverrides(id, {
            outputRole: alreadySet ? null : { role, postProcess: "pixel_exact" },
        });
    }

    showToast("info", t(alreadySet ? clearMsg : setMsg));
}

function toggleLayerInputOnSelected() {
    const nodes = getSelectedNodes().filter(node => isLayerInputCandidateClass(getNodeClass(node)));
    if (nodes.length === 0) return;

    const overrides = readGraphOverrides(app?.graph);
    const firstId = getNodeExecId(nodes[0]);
    const alreadySet = isNodeLayerInputOverride(overrides, firstId);

    for (const node of nodes) {
        const id = getNodeExecId(node);
        const label = (typeof node.title === "string" && node.title.trim()) || `Layer ${id}`;
        mutateRootOverrides(id, {
            layerInput: alreadySet ? null : { label, field: "image", required: true },
        });
    }

    showToast("info", t(alreadySet ? "已取消 PS 图层输入" : "已设为 PS 图层输入"));
}

app.registerExtension({
    name: "Henjicc.PhotoshopBridge",

    commands: [
        {
            id: CMD_SYNC,
            icon: "icon-[lucide--upload]",
            label: () => t("同步到痕迹AI (PS)"),
            menubarLabel: () => t("同步到痕迹AI (PS)"),
            function: () => syncCurrentWorkflow(),
        },
        {
            id: CMD_TOGGLE_EXPOSE,
            icon: () => {
                const node = getPrimarySelectedNode();
                return node && isNodeCurrentlyExposed(node)
                    ? "icon-[lucide--eye-off]"
                    : "icon-[lucide--eye]";
            },
            label: () => {
                const node = getPrimarySelectedNode();
                return t(node && isNodeCurrentlyExposed(node) ? "在 PS 中隐藏参数" : "在 PS 中显示参数");
            },
            function: () => toggleExposeSelectedNodes(),
        },
        {
            id: CMD_MARK_MASK,
            icon: "icon-[lucide--scan]",
            label: () => {
                const node = getPrimarySelectedNode();
                const active = node && getNodeOutputRoleOverride(readGraphOverrides(app?.graph), getNodeExecId(node)) === "ps_mask";
                return t(active ? "取消 PS 遮罩输出" : "设为 PS 遮罩输出");
            },
            function: () => toggleOutputRoleOnSelected("ps_mask", "已设为 PS 遮罩输出", "已取消 PS 遮罩输出"),
        },
        {
            id: CMD_MARK_RGBA,
            icon: "icon-[lucide--grid-2x2]",
            label: () => {
                const node = getPrimarySelectedNode();
                const active = node && getNodeOutputRoleOverride(readGraphOverrides(app?.graph), getNodeExecId(node)) === "rgba_cutout";
                return t(active ? "取消 PS 透明层输出" : "设为 PS 透明层输出");
            },
            function: () => toggleOutputRoleOnSelected("rgba_cutout", "已设为 PS 透明层输出", "已取消 PS 透明层输出"),
        },
        {
            id: CMD_MARK_LAYER_STACK,
            icon: "icon-[lucide--layers-3]",
            label: () => {
                const node = getPrimarySelectedNode();
                const active = node && getNodeOutputRoleOverride(readGraphOverrides(app?.graph), getNodeExecId(node)) === "layer_stack";
                return t(active ? "取消 PS 图层组输出" : "设为 PS 图层组输出");
            },
            function: () => toggleOutputRoleOnSelected("layer_stack", "已设为 PS 图层组输出", "已取消 PS 图层组输出"),
        },
        {
            id: CMD_MARK_LAYER,
            icon: "icon-[lucide--layers]",
            label: () => {
                const node = getPrimarySelectedNode();
                const active = node && isNodeLayerInputOverride(readGraphOverrides(app?.graph), getNodeExecId(node));
                return t(active ? "取消 PS 图层输入" : "设为 PS 图层输入");
            },
            function: () => toggleLayerInputOnSelected(),
        },
    ],

    menuCommands: [
        {
            path: ["Henjicc"],
            commands: [CMD_SYNC],
        },
    ],

    keybindings: [
        {
            combo: { key: "s", ctrl: true, alt: true },
            commandId: CMD_SYNC,
        },
    ],

    getSelectionToolboxCommands(selectedItem) {
        if (!isGraphNode(selectedItem)) return [];
        lastToolboxNode = selectedItem;
        const commands = [CMD_TOGGLE_EXPOSE];
        if (isNodeOutputCandidate(selectedItem)) {
            commands.push(CMD_MARK_MASK, CMD_MARK_RGBA, CMD_MARK_LAYER_STACK);
        }
        if (isLayerInputCandidateClass(getNodeClass(selectedItem))) {
            commands.push(CMD_MARK_LAYER);
        }
        return commands;
    },

    getNodeMenuItems(node) {
        if (!isGraphNode(node)) return [];
        const exposed = isNodeCurrentlyExposed(node);
        return [
            {
                content: t(exposed ? "在 PS 中隐藏参数" : "在 PS 中显示参数"),
                callback: () => {
                    const selected = getSelectedNodes();
                    const targets = selected.includes(node) ? selected : [node];
                    toggleExposeNodes(targets);
                },
            },
        ];
    },

    setup() {
        app?.canvas?.canvas?.addEventListener?.("litegraph:canvas", event => {
            if (event?.detail?.subType === "after-change") {
                scheduleDraftRefresh(250);
            }
        });
        app?.canvas?.canvas?.addEventListener?.("subgraph-opened", () => {
            scheduleDraftRefresh(150);
        });
        app?.canvas?.canvas?.addEventListener?.("subgraph-closed", () => {
            scheduleDraftRefresh(150);
        });

        app?.extensionManager?.registerSidebarTab?.({
            id: SIDEBAR_TAB_ID,
            icon: "henjicc-brand-icon",
            title: t("痕迹 PS"),
            tooltip: t("痕迹 AI · PS 桥接"),
            type: "custom",
            render(container) {
                if (!container) return;
                if (activePanel && activePanel.container === container && activePanel.isMounted?.()) {
                    handleWorkflowSwitch();
                    return;
                }
                activePanel?.dispose();
                activePanel = createPsBridgePanel({
                    container,
                    app,
                    api,
                    onSync: syncCurrentWorkflow,
                    onNotify: showToast,
                    fetchObjectInfo: fetchRelevantObjectInfo,
                });
            },
            destroy() {
                if (draftRefreshTimer !== null) {
                    clearTimeout(draftRefreshTimer);
                    draftRefreshTimer = null;
                }
                activePanel?.dispose();
                activePanel = null;
            },
        });

        // Auto-sync PS-bound workflows back to Photoshop whenever the user saves in ComfyUI (Ctrl+S).
        installSaveAutoSyncHook();

        // Support deep-link `?henjicc_open=<workflow_id>` / `?henjicc_open_path=...`
        // from the desktop installer after ComfyUI completes its startup tab restoration.
        void openDeepLinkWorkflowIfPresent();
    },

    afterConfigureGraph() {
        handleWorkflowSwitch();
    },

    // ComfyUI 0.49+ retained tab switching swaps live LGraph instances without
    // re-running afterConfigureGraph, emitting afterLoadGraph instead.
    afterLoadGraph() {
        handleWorkflowSwitch();
    },
});
