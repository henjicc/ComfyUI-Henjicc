// Use the host's exported graph: it resolves reroutes, virtual links and subgraphs.
export function connectedProfile(profile, prompt, nodeId, onAdapter) {
    const families = new Set(), pending = [[String(nodeId), 0]], visited = new Set();
    const qwen = new Set(["TextEncodeQwenImage21", "TextEncodeQwenImageEdit", "TextEncodeQwenImageEditPlus"]);
    const minimaxVideo = new Set(["HenjiccMiniMaxMedia", "HenjiccH3RoleInputs", "MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo"]);
    const moss = new Set(["TextEncodeMOSSImageEdit", "MOSSImageControl"]);
    const sensenova = new Set(["HiDreamO1ReferenceImages", "SenseNovaConditioning"]);
    let sawRefMultiLatent = false;
    while (pending.length) {
        const [sourceId, slot] = pending.pop(), key = `${sourceId}/${slot}`;
        if (visited.has(key)) continue;
        visited.add(key);
        for (const [id, node] of Object.entries(prompt)) {
            if (!Object.values(node.inputs ?? {}).some(link => Array.isArray(link) && link.length === 2
                && String(link[0]) === sourceId && (slot === null || link[1] === slot))) continue;
            if (["HenjiccMiniMaxMedia", "HenjiccH3RoleInputs"].includes(node.class_type)) onAdapter?.(node.class_type);
            if (qwen.has(node.class_type)) families.add("qwen");
            else if (node.class_type === "TextEncodeFibo2") families.add("fibo2");
            else if (node.class_type === "Ideogram46MagicPrompt") families.add("ideogram4");
            else if (node.class_type === "MiniMaxH3ImageConditioning") families.add("minimax_image");
            else if (moss.has(node.class_type)) families.add("moss_edit");
            else if (node.class_type === "TextEncodeMingImageEdit") families.add("ming");
            else if (node.class_type === "Flux3LayoutPrompt") families.add("flux3");
            else if (sensenova.has(node.class_type)) families.add("sensenova");
            else if (minimaxVideo.has(node.class_type)) families.add("minimax");
            else {
                if (node.class_type === "ReferenceMultiLatent") sawRefMultiLatent = true;
                pending.push([id, null]);
            }
        }
    }
    if (families.size === 0 && sawRefMultiLatent) {
        const allClasses = new Set(Object.values(prompt).map(node => node?.class_type));
        if (allClasses.has("Ideogram46MagicPrompt") || allClasses.has("Ideogram4Scheduler")) {
            families.add("ideogram4");
        } else if (allClasses.has("Flux3LayoutPrompt")) {
            families.add("flux3");
        }
    }
    if (families.size > 1) throw new Error("同时连接了不同模型，请分别使用超级输入节点");
    if (families.size === 0) return "general";
    const [family] = families;
    if (family === "minimax") return profile === "minimax_frames" ? profile : "minimax_reference";
    return family;
}

export function profilesForNode(profile, prompt, rootGraph, node, onAdapter) {
    const profiles = new Set();
    for (const [id, entry] of Object.entries(prompt)) {
        if (entry.class_type !== "HenjiccSuperLoader") continue;
        // Host execution IDs qualify nested nodes with their instance path.
        const path = id.split(":"), localId = path.pop();
        let graph = rootGraph;
        for (const parentId of path) graph = graph?.getNodeById(parentId)?.subgraph;
        if (graph?.getNodeById(localId) === node) profiles.add(connectedProfile(profile, prompt, id, onAdapter));
    }
    return [...profiles].sort();
}
