import crypto from "node:crypto";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

export const UPDATER_FORMAT_VERSION = 1;
export const UPDATER_KEY_ID = "henjicc-henji-ai-ps-updater-v1";
export const UPDATER_PUBLIC_KEY_BASE64 = "ykPnFEL2qvjeqHvFKhII6HRgRvvftvhm+mcjtt0DU6o=";

export const GITHUB_REPO = "henjicc/ComfyUI-Henjicc";
export const CNB_REPO = "henjicc/ComfyUI-Henjicc";
export const SITE_BASE_URL = "https://henjihenji.com/t/henji-ai-ps";

export const MANIFEST_TAG = "update-manifest";
export const MANIFEST_FILENAME = "comfyui-update.json";
export const SITE_LATEST_FILENAME = "comfyui-latest.js";
export const LATEST_TAG = "latest";
export const STABLE_ALIAS_ZIP = "ComfyUI-Henjicc.zip";

const CNB_API = "https://api.cnb.cool";
const SEMVER_RE = /^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$/;

export function parseSemver(version) {
  const match = SEMVER_RE.exec(String(version ?? "").trim());
  if (!match) throw new Error(`非法版本号：${version}`);
  const prerelease = match[4]
    ? match[4].split(".").map((p) => (/^\d+$/.test(p) ? Number(p) : p))
    : [];
  return { major: Number(match[1]), minor: Number(match[2]), patch: Number(match[3]), prerelease };
}

export function isPrerelease(version) {
  return parseSemver(version).prerelease.length > 0;
}

export function compareSemver(left, right) {
  const a = parseSemver(left);
  const b = parseSemver(right);
  for (const k of ["major", "minor", "patch"]) {
    if (a[k] !== b[k]) return a[k] < b[k] ? -1 : 1;
  }
  const ap = a.prerelease;
  const bp = b.prerelease;
  if (ap.length === 0 && bp.length === 0) return 0;
  if (ap.length === 0) return 1;
  if (bp.length === 0) return -1;
  const len = Math.max(ap.length, bp.length);
  for (let i = 0; i < len; i += 1) {
    if (i >= ap.length) return -1;
    if (i >= bp.length) return 1;
    if (ap[i] === bp[i]) continue;
    const aNum = typeof ap[i] === "number";
    const bNum = typeof bp[i] === "number";
    if (aNum && bNum) return ap[i] < bp[i] ? -1 : 1;
    if (aNum !== bNum) return aNum ? -1 : 1;
    return ap[i] < bp[i] ? -1 : 1;
  }
  return 0;
}

export function shouldAdvanceStableLatest(version, currentStableVersion = null) {
  if (isPrerelease(version)) return false;
  if (!currentStableVersion) return true;
  try {
    return compareSemver(version, currentStableVersion) >= 0;
  } catch {
    return true;
  }
}

export function buildNodeAssetUrls({
  tag,
  filename,
  includeCnb = true,
  githubRepo = GITHUB_REPO,
  cnbRepo = CNB_REPO,
}) {
  const encodedTag = encodeURIComponent(tag);
  const encodedFile = encodeURIComponent(filename);
  const urls = [];
  if (includeCnb) {
    urls.push(`https://cnb.cool/${cnbRepo}/-/releases/download/${encodedTag}/${encodedFile}`);
  }
  urls.push(`https://github.com/${githubRepo}/releases/download/${encodedTag}/${encodedFile}`);
  return urls;
}

export function mergeNodeManifest(previousPayload, releaseEntry, generatedAt = new Date().toISOString()) {
  const prevChannels =
    previousPayload?.channels && typeof previousPayload.channels === "object"
      ? previousPayload.channels
      : {};
  const nextChannels = {
    stable: prevChannels.stable ?? null,
    beta: prevChannels.beta ?? null,
  };

  if (releaseEntry.prerelease) {
    nextChannels.beta = releaseEntry;
  } else {
    if (!nextChannels.stable || compareSemver(releaseEntry.version, nextChannels.stable.version) >= 0) {
      nextChannels.stable = releaseEntry;
    }
    if (!nextChannels.beta || compareSemver(releaseEntry.version, nextChannels.beta.version) >= 0) {
      nextChannels.beta = releaseEntry;
    }
  }

  return {
    formatVersion: UPDATER_FORMAT_VERSION,
    component: "comfyui-henjicc",
    generatedAt,
    channels: nextChannels,
  };
}

export function signManifestPayload(payloadObject, privateKeyPem, keyId = UPDATER_KEY_ID) {
  const payload = JSON.stringify(payloadObject);
  const signature = crypto
    .sign(null, Buffer.from(payload, "utf8"), crypto.createPrivateKey(privateKeyPem))
    .toString("base64");
  return {
    formatVersion: UPDATER_FORMAT_VERSION,
    keyId,
    payload,
    signature,
  };
}

export function verifySignedManifest(
  envelope,
  publicKeyBase64 = UPDATER_PUBLIC_KEY_BASE64,
  expectedKeyId = UPDATER_KEY_ID,
) {
  if (!envelope || typeof envelope !== "object") throw new Error("节点更新清单格式无效");
  if (envelope.formatVersion !== UPDATER_FORMAT_VERSION) {
    throw new Error(`不支持的节点更新清单版本：${envelope.formatVersion}`);
  }
  if (envelope.keyId !== expectedKeyId) {
    throw new Error(`不受信任的签名密钥：${envelope.keyId}`);
  }
  if (typeof envelope.payload !== "string" || typeof envelope.signature !== "string") {
    throw new Error("节点更新清单缺少正文或签名");
  }
  const spkiPrefix = Buffer.from("302a300506032b6570032100", "hex");
  const rawPub = Buffer.from(publicKeyBase64, "base64");
  if (rawPub.length !== 32) throw new Error("Ed25519 公钥长度无效");
  const publicKey = crypto.createPublicKey({
    key: Buffer.concat([spkiPrefix, rawPub]),
    format: "der",
    type: "spki",
  });
  const ok = crypto.verify(
    null,
    Buffer.from(envelope.payload, "utf8"),
    publicKey,
    Buffer.from(envelope.signature, "base64"),
  );
  if (!ok) throw new Error("节点更新清单签名验证失败");
  const parsed = JSON.parse(envelope.payload);
  if (!parsed || typeof parsed !== "object" || parsed.formatVersion !== UPDATER_FORMAT_VERSION) {
    throw new Error(`不支持的节点更新清单正文版本：${parsed?.formatVersion}`);
  }
  return parsed;
}

export function buildNodeSiteLatestScript(
  manifestPayload,
  { githubRepo = GITHUB_REPO, cnbRepo = CNB_REPO } = {},
) {
  const stable = manifestPayload?.channels?.stable;
  const zipAsset = stable?.assets?.zip;
  if (!stable?.version || !zipAsset) return null;
  const urls = Array.isArray(zipAsset.urls) ? zipAsset.urls : [];
  const cnbUrl =
    urls.find((u) => typeof u === "string" && u.startsWith(`https://cnb.cool/${cnbRepo}/-/releases/download/`)) ||
    null;
  const githubUrl =
    urls.find((u) => typeof u === "string" && u.startsWith(`https://github.com/${githubRepo}/releases/download/`)) ||
    `https://github.com/${githubRepo}/releases/latest/download/${STABLE_ALIAS_ZIP}`;
  const payload = {
    version: stable.version,
    pubDate: stable.pubDate || null,
    zip: {
      primaryUrl: cnbUrl || githubUrl,
      cnbUrl,
      githubUrl,
      sha256: zipAsset.sha256 || null,
    },
  };
  const json = JSON.stringify(payload).replace(/</g, "\\u003c");
  return `window.__henjiComfyLatestRelease&&window.__henjiComfyLatestRelease(${json});\n`;
}

export function selectCnbReleasesToPrune(releases, manifestPayload, { keepStable = 2, keepBeta = 2 } = {}) {
  const protectedTags = new Set([MANIFEST_TAG, LATEST_TAG]);
  if (manifestPayload?.channels?.stable?.tag) protectedTags.add(manifestPayload.channels.stable.tag);
  if (manifestPayload?.channels?.beta?.tag) protectedTags.add(manifestPayload.channels.beta.tag);

  const versioned = [];
  for (const rel of releases) {
    const tag = String(rel.tag_name ?? "");
    if (!tag || tag === MANIFEST_TAG || tag === LATEST_TAG) continue;
    const match = /^v(.+)$/.exec(tag);
    if (!match) continue;
    try {
      parseSemver(match[1]);
      versioned.push({
        release: rel,
        tag,
        version: match[1],
        prerelease: isPrerelease(match[1]) || Boolean(rel.prerelease),
      });
    } catch {
      // Ignore non-SemVer tags.
    }
  }
  const byDesc = (a, b) => compareSemver(b.version, a.version);
  const keep = new Set(protectedTags);
  for (const item of versioned.filter((i) => !i.prerelease).sort(byDesc).slice(0, keepStable)) {
    keep.add(item.tag);
  }
  for (const item of versioned.filter((i) => i.prerelease).sort(byDesc).slice(0, keepBeta)) {
    keep.add(item.tag);
  }
  return versioned.filter((i) => !keep.has(i.tag)).map((i) => i.release);
}

function sha256File(filePath) {
  const hash = crypto.createHash("sha256");
  hash.update(fs.readFileSync(filePath));
  return hash.digest("hex");
}

function assertTrustedCnbUrl(rawUrl, { requireCnbHost = true } = {}) {
  const parsed = new URL(rawUrl);
  if (parsed.protocol !== "https:") throw new Error(`拒绝访问非 HTTPS 地址：${rawUrl}`);
  const host = parsed.hostname.toLowerCase();
  if (requireCnbHost && host !== "api.cnb.cool" && !host.endsWith(".cnb.cool")) {
    throw new Error(`拒绝向非受信任 CNB 域名发送令牌：${host}`);
  }
  return parsed.toString();
}

async function cnbRequest(token, endpoint, { method = "GET", body = undefined } = {}) {
  const url = assertTrustedCnbUrl(endpoint.startsWith("http") ? endpoint : `${CNB_API}${endpoint}`);
  const headers = { Authorization: `Bearer ${token}`, Accept: "application/vnd.cnb.api+json" };
  let payload;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = await fetch(url, { method, headers, body: payload, signal: AbortSignal.timeout(60_000) });
  const text = await res.text();
  if (!res.ok) throw new Error(`CNB API ${method} ${url} 失败 (${res.status}): ${text}`);
  return text ? JSON.parse(text) : null;
}

async function cnbFindRelease(token, tag) {
  const res = await fetch(`${CNB_API}/${CNB_REPO}/-/releases/tags/${encodeURIComponent(tag)}`, {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.cnb.api+json" },
    signal: AbortSignal.timeout(30_000),
  });
  if (res.status === 404) return null;
  const text = await res.text();
  if (!res.ok) throw new Error(`查询 CNB Release ${tag} 失败 (${res.status}): ${text}`);
  return text ? JSON.parse(text) : null;
}

async function cnbUploadAsset(token, releaseId, filePath, assetName) {
  const buffer = fs.readFileSync(filePath);
  const uploadInfo = await cnbRequest(token, `/${CNB_REPO}/-/releases/${encodeURIComponent(releaseId)}/asset-upload-url`, {
    method: "POST",
    body: { asset_name: assetName, size: buffer.length, overwrite: true, ttl: 0 },
  });
  if (!uploadInfo?.upload_url || !uploadInfo?.verify_url) {
    throw new Error(`CNB 未返回有效上传地址：${JSON.stringify(uploadInfo)}`);
  }
  const uploadUrl = assertTrustedCnbUrl(uploadInfo.upload_url, { requireCnbHost: false });
  const putRes = await fetch(uploadUrl, {
    method: "PUT",
    headers: { "Content-Type": "application/octet-stream", "Content-Length": String(buffer.length) },
    body: buffer,
    signal: AbortSignal.timeout(300_000),
  });
  if (!putRes.ok) throw new Error(`上传 CNB 附件 ${assetName} 失败 (${putRes.status})`);
  await cnbRequest(token, uploadInfo.verify_url, { method: "POST" });
}

async function loadExistingManifestPayload() {
  const candidates = [
    `${SITE_BASE_URL}/${MANIFEST_FILENAME}`,
    `https://github.com/${GITHUB_REPO}/releases/download/${MANIFEST_TAG}/${MANIFEST_FILENAME}`,
    `https://cnb.cool/${CNB_REPO}/-/releases/download/${MANIFEST_TAG}/${MANIFEST_FILENAME}`,
  ];
  let notFound = 0;
  const failures = [];
  const valid = [];
  for (const url of candidates) {
    try {
      const res = await fetch(url, {
        headers: { "User-Agent": "ComfyUI-Henjicc-Release-Publisher" },
        redirect: "follow",
        signal: AbortSignal.timeout(30_000),
      });
      if (res.status === 404) {
        notFound += 1;
        continue;
      }
      if (!res.ok) {
        failures.push(`${url}: HTTP ${res.status}`);
        continue;
      }
      valid.push(verifySignedManifest(await res.json()));
    } catch (err) {
      failures.push(`${url}: ${err.message}`);
    }
  }
  if (valid.length > 0) {
    valid.sort((a, b) => (Date.parse(b.generatedAt || "") || 0) - (Date.parse(a.generatedAt || "") || 0));
    return valid[0];
  }
  if (notFound === candidates.length) return null;
  throw new Error(`无法读取现有节点更新清单，已中止发布防清空通道（${failures.join("；")}）`);
}

function readPyprojectVersion(root) {
  const text = fs.readFileSync(path.join(root, "pyproject.toml"), "utf8");
  const m = /\[project\][\s\S]*?^version\s*=\s*"([^"]+)"/m.exec(text);
  if (!m) throw new Error("无法从 pyproject.toml 读取 version");
  return m[1];
}

function uploadManifestToGithub(files) {
  let exists = false;
  try {
    execFileSync("gh", ["release", "view", MANIFEST_TAG], { stdio: "ignore" });
    exists = true;
  } catch {
    exists = false;
  }
  if (!exists) {
    execFileSync(
      "gh",
      [
        "release",
        "create",
        MANIFEST_TAG,
        ...files,
        "--title",
        "节点更新清单",
        "--notes",
        "供痕迹AI 安装器与插件检查 ComfyUI-Henjicc 更新使用的签名清单，非正式发行版。",
        "--prerelease",
        "--latest=false",
      ],
      { stdio: "inherit" },
    );
  } else {
    execFileSync("gh", ["release", "upload", MANIFEST_TAG, ...files, "--clobber"], { stdio: "inherit" });
  }
}

async function main() {
  const root = process.cwd();
  const assetsDir = process.argv[2] || path.join(root, "release-assets");
  const notesBodyFile = process.argv[3];
  const signingKey = process.env.UPDATER_SIGNING_PRIVATE_KEY?.trim();
  const cnbToken = process.env.CNB_TOKEN?.trim() || "";
  if (!signingKey) throw new Error("缺少环境变量 UPDATER_SIGNING_PRIVATE_KEY");

  const version = readPyprojectVersion(root);
  const tag = `v${version}`;
  const prerelease = isPrerelease(version);
  const filename = `ComfyUI-Henjicc_${version}.zip`;
  const zipPath = path.join(assetsDir, filename);
  if (!fs.existsSync(zipPath)) throw new Error(`缺少打包资产：${zipPath}`);

  const stat = fs.statSync(zipPath);
  const sha256 = sha256File(zipPath);
  const notesBody = notesBodyFile && fs.existsSync(notesBodyFile)
    ? fs.readFileSync(notesBodyFile, "utf8").trim()
    : "";

  const previousPayload = await loadExistingManifestPayload();
  const entry = {
    version,
    tag,
    pubDate: new Date().toISOString(),
    prerelease,
    notes: notesBody,
    releaseUrl: `https://github.com/${GITHUB_REPO}/releases/tag/${encodeURIComponent(tag)}`,
    assets: {
      zip: {
        filename,
        sizeBytes: stat.size,
        sha256,
        urls: buildNodeAssetUrls({ tag, filename, includeCnb: Boolean(cnbToken) }),
      },
    },
  };
  const nextPayload = mergeNodeManifest(previousPayload, entry);
  const signed = signManifestPayload(nextPayload, signingKey);
  verifySignedManifest(signed);

  const manifestFile = path.join(assetsDir, MANIFEST_FILENAME);
  fs.writeFileSync(manifestFile, `${JSON.stringify(signed, null, 2)}\n`, "utf8");

  const latestScript = buildNodeSiteLatestScript(nextPayload);
  const latestFile = latestScript ? path.join(assetsDir, SITE_LATEST_FILENAME) : null;
  if (latestFile && latestScript) fs.writeFileSync(latestFile, latestScript, "utf8");

  const prevStable = previousPayload?.channels?.stable?.version || null;
  const advanceLatest = shouldAdvanceStableLatest(version, prevStable);

  if (cnbToken) {
    let rel = await cnbFindRelease(cnbToken, tag);
    if (!rel?.id) {
      rel = await cnbRequest(cnbToken, `/${CNB_REPO}/-/releases`, {
        method: "POST",
        body: {
          tag_name: tag,
          target_commitish: "main",
          name: `ComfyUI-Henjicc v${version}`,
          body: notesBody,
          draft: false,
          prerelease,
          make_latest: advanceLatest ? "true" : "false",
        },
      });
    }
    await cnbUploadAsset(cnbToken, rel.id, zipPath, filename);

    if (advanceLatest) {
      let latestRel = await cnbFindRelease(cnbToken, LATEST_TAG);
      if (!latestRel?.id) {
        latestRel = await cnbRequest(cnbToken, `/${CNB_REPO}/-/releases`, {
          method: "POST",
          body: {
            tag_name: LATEST_TAG,
            target_commitish: "main",
            name: "最新正式版固定通道",
            body: "供固定直链与安装器使用的最新正式版 ComfyUI-Henjicc 节点压缩包。",
            draft: false,
            prerelease: false,
            make_latest: "false",
          },
        });
      }
      await cnbUploadAsset(cnbToken, latestRel.id, zipPath, STABLE_ALIAS_ZIP);
    }

    let manifestRel = await cnbFindRelease(cnbToken, MANIFEST_TAG);
    if (!manifestRel?.id) {
      manifestRel = await cnbRequest(cnbToken, `/${CNB_REPO}/-/releases`, {
        method: "POST",
        body: {
          tag_name: MANIFEST_TAG,
          target_commitish: "main",
          name: "节点更新清单",
          body: "签名更新清单，非发行版。",
          draft: false,
          prerelease: true,
          make_latest: "false",
        },
      });
    }
    await cnbUploadAsset(cnbToken, manifestRel.id, manifestFile, MANIFEST_FILENAME);
    if (latestFile && fs.existsSync(latestFile)) {
      await cnbUploadAsset(cnbToken, manifestRel.id, latestFile, SITE_LATEST_FILENAME);
    }

    const all = await cnbRequest(cnbToken, `/${CNB_REPO}/-/releases?page=1&page_size=100`);
    if (Array.isArray(all)) {
      for (const old of selectCnbReleasesToPrune(all, nextPayload)) {
        await cnbRequest(cnbToken, `/${CNB_REPO}/-/releases/${encodeURIComponent(old.id)}`, { method: "DELETE" });
      }
    }
  } else {
    console.warn("未配置 CNB_TOKEN，跳过 CNB 镜像同步。");
  }

  uploadManifestToGithub(latestFile ? [manifestFile, latestFile] : [manifestFile]);
  console.log(`ComfyUI-Henjicc 签名更新清单发布完成：${tag}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
