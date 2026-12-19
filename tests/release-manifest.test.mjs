import assert from "node:assert/strict";
import crypto from "node:crypto";
import test from "node:test";
import {
  UPDATER_KEY_ID,
  buildNodeSiteLatestScript,
  mergeNodeManifest,
  selectCnbReleasesToPrune,
  shouldAdvanceStableLatest,
  signManifestPayload,
  verifySignedManifest,
} from "../scripts/publish_node_manifest.mjs";

test("node manifest signs, verifies, rejects tampering, and escapes JSONP", () => {
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const privPem = privateKey.export({ type: "pkcs8", format: "pem" }).toString();
  const spki = publicKey.export({ type: "spki", format: "der" });
  const pubB64 = spki.subarray(spki.length - 32).toString("base64");

  const merged = mergeNodeManifest(
    null,
    {
      version: "0.2.0",
      tag: "v0.2.0",
      pubDate: "2026-12-20T00:00:00.000Z",
      prerelease: false,
      notes: "- </script>安全测试",
      releaseUrl: "https://github.com/henjicc/ComfyUI-Henjicc/releases/tag/v0.2.0",
      assets: {
        zip: {
          filename: "ComfyUI-Henjicc_0.2.0.zip",
          sizeBytes: 2048,
          sha256: "b".repeat(64),
          urls: [
            "https://cnb.cool/henjicc/ComfyUI-Henjicc/-/releases/download/v0.2.0/ComfyUI-Henjicc_0.2.0.zip",
            "https://github.com/henjicc/ComfyUI-Henjicc/releases/download/v0.2.0/ComfyUI-Henjicc_0.2.0.zip",
          ],
        },
      },
    },
    "2026-12-20T00:00:00.000Z",
  );
  const envelope = signManifestPayload(merged, privPem, UPDATER_KEY_ID);
  const verified = verifySignedManifest(envelope, pubB64, UPDATER_KEY_ID);
  assert.equal(verified.channels.stable.version, "0.2.0");

  assert.throws(
    () => verifySignedManifest({ ...envelope, payload: envelope.payload.replace("0.2.0", "9.9.9") }, pubB64, UPDATER_KEY_ID),
    /签名验证失败/,
  );

  const script = buildNodeSiteLatestScript(merged);
  assert.ok(script.includes("__henjiComfyLatestRelease"));
  assert.ok(!script.includes("</script>"));
});

test("stable latest guard and CNB pruning", () => {
  assert.equal(shouldAdvanceStableLatest("0.2.0-beta.1", "0.1.1"), false);
  assert.equal(shouldAdvanceStableLatest("0.1.0", "0.1.1"), false);
  assert.equal(shouldAdvanceStableLatest("0.1.2", "0.1.1"), true);

  const pruned = selectCnbReleasesToPrune(
    [
      { id: "1", tag_name: "update-manifest", prerelease: true },
      { id: "2", tag_name: "latest", prerelease: false },
      { id: "3", tag_name: "v0.1.0", prerelease: false },
      { id: "4", tag_name: "v0.1.1", prerelease: false },
      { id: "5", tag_name: "v0.2.0", prerelease: false },
    ],
    { channels: { stable: { tag: "v0.2.0" }, beta: null } },
    { keepStable: 2, keepBeta: 2 },
  );
  assert.deepEqual(pruned.map((r) => r.tag_name), ["v0.1.0"]);
});
