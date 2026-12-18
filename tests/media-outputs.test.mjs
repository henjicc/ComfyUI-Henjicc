import test from "node:test";
import assert from "node:assert/strict";
import { SUPER_OUTPUTS, syncMediaOutputs, serializeMediaOutputs, restoreMediaOutputShape } from "../web/media/outputs.js";
import { translator } from "../web/picker/i18n.js";

function node(outputNames = ["media", "prompt", "has_images", "first_last", "preset", "primary_image", "primary_mask", "has_mask"]) {
    return { graph: {}, properties: {}, size: [610, 530],
        outputs: outputNames.map(name => ({ name, links: [] })),
        isOutputConnected(index) { return this.outputs[index].links.length > 0; },
        removeOutput(index) { assert.equal(this.outputs[index].links.length, 0); this.outputs.splice(index, 1); },
        addOutput(name, type) { this.outputs.push({ name, type, links: [] }); },
        setSize(size) { this.size = size; }, setDirtyCanvas() {},
    };
}
const names = node => node.outputs.map(output => output.name);

test("API serialization normalizes manual reference aliases without mutating the saved prompt", () => {
    const value = JSON.stringify({ version: 1, profile: "qwen", items: [{ id: "person", path: "a.png" }], prompt: ["将图片 1转成 < image 1 > 的风格"] });
    const exported = JSON.parse(serializeMediaOutputs(value, node()));
    assert.equal(exported.prompt.filter(part => typeof part === "object").length, 2);
    assert.ok(exported.prompt.filter(part => typeof part === "object").every(part => part.ref === "person"));
    assert.equal(JSON.parse(value).prompt.length, 1);
});
const t = text => text;

test("Fibo exposes the image-presence switch without unrelated MiniMax ports", () => {
    const n = node();
    syncMediaOutputs(n, {}, ["fibo2"], t);
    assert.deepEqual(names(n), ["media", "prompt", "has_images"]);
});

test("reopening compact slots keeps preset type before the host's index-based merge", () => {
    const n = node();
    const saved = [ {name:"media"}, {name:"prompt"}, {name:"preset",type:"HENJICC_PRESET",links:[10]} ];
    restoreMediaOutputShape(n, saved);
    const merged = saved.map((output, i) => ({ ...output, ...n.outputs[i] }));
    assert.deepEqual(merged[2], {name:"preset",type:"HENJICC_PRESET",links:[10]});
    assert.equal(n.outputs.length, 3);
});

test("V3 display name becomes the stable preset identity before compacting or exporting", () => {
    const n = node(); n.outputs[4].name = "Preset size"; n.outputs[4].links.push(10);
    assert.equal(JSON.parse(serializeMediaOutputs("{}", n))._output_names[4], "preset");
    syncMediaOutputs(n, { preset: { width: 2752, height: 1536 } }, ["qwen"], t);
    assert.deepEqual(names(n), ["media", "prompt", "preset"]);
    assert.deepEqual(n.outputs[2].links, [10]);
});

test("Qwen hides unused ports, preserves connected ports, and carries exact API mapping", () => {
    const n = node(); n.outputs[4].links.push(10);
    syncMediaOutputs(n, { preset: { name: "Text only" } }, ["qwen"], t);
    assert.deepEqual(names(n), ["media", "prompt", "preset"]);
    const input = JSON.stringify({ version: 1, prompt: ["unchanged"] });
    assert.deepEqual(JSON.parse(serializeMediaOutputs(input, n))._output_names, names(n));
    assert.equal(JSON.parse(input)._output_names, undefined);
    n.outputs[2].links = [];
    syncMediaOutputs(n, {}, ["qwen"], t);
    assert.deepEqual(names(n), ["media", "prompt"]);
});

test("model, size, show-all and reconnect changes retain connections and user dimensions", () => {
    const n = node(); syncMediaOutputs(n, {}, ["general"], t);
    syncMediaOutputs(n, { preset: { width: 2752, height: 1536 } }, ["qwen"], t);
    const sizePort = n.outputs[2]; sizePort.links.push(20);
    syncMediaOutputs(n, {}, ["minimax_reference"], t);
    assert.equal(n.outputs[2], sizePort);
    assert.deepEqual(names(n), ["media", "prompt", "preset", "first_last"]);
    n.outputs[3].links.push(21); n.properties.henjiccShowAllPorts = true;
    syncMediaOutputs(n, {}, ["qwen"], t);
    assert.equal(n.outputs.length, 8);
    assert.ok(names(n).includes("primary_image"));
    assert.ok(names(n).includes("primary_mask"));
    assert.ok(names(n).includes("has_mask"));
    n.properties.henjiccShowAllPorts = false; syncMediaOutputs(n, {}, ["qwen"], t);
    assert.deepEqual(names(n), ["media", "prompt", "preset", "first_last"]);
    assert.deepEqual(n.outputs[3].links, [21]);
    assert.deepEqual(n.size, [610, 530]);
});

test("appended primary_image, primary_mask, and has_mask outputs keep indices 5..7, normalize V3 names, and retain legacy 5/7-output compatibility", () => {
    assert.deepEqual(SUPER_OUTPUTS.map(entry => entry[0]), [
        "media", "prompt", "has_images", "first_last", "preset", "primary_image", "primary_mask", "has_mask",
    ]);
    assert.equal(SUPER_OUTPUTS[5][1], "IMAGE");
    assert.equal(SUPER_OUTPUTS[6][1], "MASK");
    assert.equal(SUPER_OUTPUTS[7][1], "BOOLEAN");

    // Legacy 5-output node still restores cleanly
    const legacy = node(["media", "prompt", "has_images", "first_last", "preset"]);
    restoreMediaOutputShape(legacy, [
        { name: "media" }, { name: "prompt" }, { name: "has_images" }, { name: "first_last" }, { name: "preset" },
    ]);
    assert.deepEqual(names(legacy), ["media", "prompt", "has_images", "first_last", "preset"]);

    // Legacy 7-output node still restores cleanly
    const legacy7 = node(["media", "prompt", "has_images", "first_last", "preset", "primary_image", "primary_mask"]);
    restoreMediaOutputShape(legacy7, [
        { name: "media" }, { name: "prompt" }, { name: "has_images" }, { name: "first_last" }, { name: "preset" }, { name: "primary_image" }, { name: "primary_mask" },
    ]);
    assert.deepEqual(names(legacy7), ["media", "prompt", "has_images", "first_last", "preset", "primary_image", "primary_mask"]);

    // Compact saved shape with Primary image / Primary mask / Has mask restores exact types
    const compact = node();
    const saved = [
        { name: "media" }, { name: "prompt" },
        { name: "Primary image", type: "IMAGE", links: [30] },
        { name: "Primary mask", type: "MASK", links: [31] },
        { name: "Has mask", type: "BOOLEAN", links: [32] },
    ];
    restoreMediaOutputShape(compact, saved);
    assert.deepEqual(compact.outputs, [
        { name: "media", type: "HENJICC_MEDIA" },
        { name: "prompt", type: "STRING" },
        { name: "primary_image", type: "IMAGE" },
        { name: "primary_mask", type: "MASK" },
        { name: "has_mask", type: "BOOLEAN" },
    ]);

    // V3 display names normalize before serialization & compacting; connected primary/has_mask ports stay visible
    const fresh = node(["media", "prompt", "has_images", "first_last", "Preset size", "Primary image", "Primary mask", "Has mask"]);
    fresh.outputs[5].links.push(40);
    fresh.outputs[6].links.push(41);
    fresh.outputs[7].links.push(42);
    assert.deepEqual(
        JSON.parse(serializeMediaOutputs("{}", fresh))._output_names,
        ["media", "prompt", "has_images", "first_last", "preset", "primary_image", "primary_mask", "has_mask"],
    );
    syncMediaOutputs(fresh, {}, ["general"], translator("en"));
    assert.deepEqual(names(fresh), ["media", "prompt", "primary_image", "primary_mask", "has_mask"]);
    assert.equal(fresh.outputs[2].label, "Primary image");
    assert.equal(fresh.outputs[3].label, "Primary mask");
    assert.equal(fresh.outputs[4].label, "Has mask");

    syncMediaOutputs(fresh, {}, ["general"], translator("zh"));
    assert.equal(fresh.outputs[2].label, "主图像");
    assert.equal(fresh.outputs[3].label, "主遮罩");
    assert.equal(fresh.outputs[4].label, "含有遮罩");

    // MiniMax H3 Image does NOT expose video-only first_last port
    const imgOnly = node();
    syncMediaOutputs(imgOnly, {}, ["minimax_image"], t);
    assert.deepEqual(names(imgOnly), ["media", "prompt"]);
});
