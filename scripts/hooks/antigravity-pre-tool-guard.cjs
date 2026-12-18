#!/usr/bin/env node
const path = require("node:path");
const { evaluateVerifyCommand } = require("../lib/verify-command-guard.cjs");

const repoRoot = path.resolve(__dirname, "..", "..");

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  input += chunk;
});
process.stdin.on("end", () => {
  try {
    const payload = JSON.parse(input || "{}");
    const args = payload?.toolCall?.args ?? {};
    const command = String(args.CommandLine ?? args.command ?? "");
    const root =
      typeof payload?.cwd === "string" && payload.cwd.trim()
        ? payload.cwd
        : repoRoot;
    const result = evaluateVerifyCommand(command, { root });
    if (!result.allowed) {
      process.stdout.write(
        JSON.stringify({ decision: "deny", reason: result.reason }),
      );
      process.exit(0);
    }
    process.stdout.write(JSON.stringify({ decision: "allow" }));
    process.exit(0);
  } catch {
    process.stdout.write(JSON.stringify({ decision: "allow" }));
    process.exit(0);
  }
});
