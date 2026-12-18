#!/usr/bin/env node
const path = require("node:path");
const {
  evaluateVerifyCommand,
} = require("../../scripts/lib/verify-command-guard.cjs");

const repoRoot = path.resolve(__dirname, "..", "..");

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  input += chunk;
});
process.stdin.on("end", () => {
  let command = "";
  let cwd = repoRoot;
  try {
    const payload = JSON.parse(input || "{}");
    command = String(payload?.tool_input?.command ?? "");
    if (typeof payload?.cwd === "string" && payload.cwd.trim()) {
      cwd = payload.cwd;
    }
  } catch {
    process.exit(0);
  }
  const result = evaluateVerifyCommand(command, { root: cwd });
  if (!result.allowed) {
    process.stderr.write(result.reason + "\n");
    process.exit(2);
  }
  process.exit(0);
});
