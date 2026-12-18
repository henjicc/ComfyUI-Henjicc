const fs = require("node:fs");
const path = require("node:path");

const MAX_DIRECT_TEST_FILES = 5;
const GLOB_PATTERN = /[*?[\]{}]/;
const INFO_FLAGS = new Set(["--help", "-h", "--version", "-V"]);

const PY_TEST_FILE_PATTERN = /(?:^|[\\/])(?:test_[^\\/]+\.py|[^\\/]+_test\.py)(?:::.*)?$/i;
const PY_UNITTEST_MODULE_PATTERN = /^(?:tests\.)?test_[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*$/;
const NODE_TEST_FILE_PATTERN = /\.(?:test|spec)\.[cm]?js$/i;

const UNITTEST_FLAGS_WITH_VALUE = new Set(["-k"]);
const DISCOVER_FLAGS_WITH_VALUE = new Set(["-s", "--start-directory", "-p", "--pattern", "-t", "--top-level-directory", "-k"]);
const PYTEST_FLAGS_WITH_VALUE = new Set(["-k", "-m", "-c", "-o", "--rootdir", "--maxfail", "--tb", "-n", "--junitxml", "-W"]);
const NODE_FLAGS_WITH_VALUE = new Set([
  "-r",
  "--require",
  "--import",
  "--loader",
  "--conditions",
  "-C",
  "--test-name-pattern",
  "--test-reporter",
  "--test-reporter-destination",
  "--test-shard",
  "--env-file",
]);

function splitShellSegments(command) {
  const segments = [];
  let current = "";
  let quote = null;
  for (let i = 0; i < command.length; i += 1) {
    const ch = command[i];
    const next = command[i + 1];
    if (quote) {
      if (ch === quote) quote = null;
      current += ch;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      current += ch;
      continue;
    }
    if ((ch === "&" && next === "&") || (ch === "|" && next === "|")) {
      if (current.trim()) segments.push(current.trim());
      current = "";
      i += 1;
      continue;
    }
    if (ch === ";" || ch === "|" || ch === "\n" || ch === "\r") {
      if (current.trim()) segments.push(current.trim());
      current = "";
      continue;
    }
    current += ch;
  }
  if (current.trim()) segments.push(current.trim());
  return segments;
}

function tokenizeSegment(segment) {
  const tokens = [];
  let current = "";
  let quote = null;
  for (let i = 0; i < segment.length; i += 1) {
    const ch = segment[i];
    if (quote) {
      if (ch === quote) quote = null;
      else current += ch;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (/\s/.test(ch)) {
      if (current) {
        tokens.push(current);
        current = "";
      }
      continue;
    }
    current += ch;
  }
  if (current) tokens.push(current);
  return tokens;
}

function stripLeadingEnvAssignments(tokens) {
  const env = {};
  let index = 0;
  while (index < tokens.length) {
    const token = tokens[index];
    if (token === "cross-env" || token === "env") {
      index += 1;
      continue;
    }
    const eq = /^([A-Za-z_][A-Za-z0-9_]*)=(.*)$/.exec(token);
    if (eq) {
      env[eq[1]] = eq[2];
      index += 1;
      continue;
    }
    break;
  }
  return { env, rest: tokens.slice(index) };
}

function hasExplicitFullTestOverride(command, env) {
  if (
    env.HENJI_ALLOW_FULL_TEST === "1" ||
    env.CI === "1" ||
    env.CI === "true"
  ) {
    return true;
  }
  return /\$env:HENJI_ALLOW_FULL_TEST\s*=\s*['"]?1['"]?|\bHENJI_ALLOW_FULL_TEST=1\b|\$env:CI\s*=\s*['"]?(?:1|true)['"]?|\bCI=(?:1|true)\b/.test(
    command,
  );
}

function isDirectoryPath(target, root) {
  if (!root) return false;
  const clean = target.split("::")[0];
  if (!clean || GLOB_PATTERN.test(clean)) return false;
  const resolved = path.resolve(root, clean);
  if (!fs.existsSync(resolved)) return false;
  try {
    return fs.statSync(resolved).isDirectory();
  } catch {
    return false;
  }
}

function evaluateUnittestArgs(args, root) {
  if (args.some((t) => INFO_FLAGS.has(t))) return { allowed: true };

  // python -m unittest discover ...
  if (args[0] === "discover") {
    let pattern = null;
    for (let i = 1; i < args.length; i += 1) {
      const token = args[i];
      if (token === "-p" || token === "--pattern") {
        pattern = args[i + 1] || "";
        i += 1;
      } else if (token.startsWith("--pattern=")) {
        pattern = token.slice("--pattern=".length);
      } else if (DISCOVER_FLAGS_WITH_VALUE.has(token)) {
        i += 1;
      }
    }
    if (!pattern || GLOB_PATTERN.test(pattern) || !PY_TEST_FILE_PATTERN.test(pattern)) {
      return {
        allowed: false,
        reason:
          "拦截全量 Python 测试（unittest discover）：日常改动禁止全量扫描 tests/。\n" +
          "请直接运行本次改动相关的单个测试模块，例如：\n" +
          "  python -m unittest tests.test_ps_bridge -v\n" +
          "确属 L3 且用户明确要求全量测试时，显式加 HENJI_ALLOW_FULL_TEST=1 放行。",
      };
    }
    return { allowed: true };
  }

  const targets = [];
  for (let i = 0; i < args.length; i += 1) {
    const token = args[i];
    if (token.startsWith("-")) {
      if (UNITTEST_FLAGS_WITH_VALUE.has(token)) i += 1;
      continue;
    }
    targets.push(token);
  }

  if (targets.length === 0) {
    return {
      allowed: false,
      reason:
        "拦截全量 Python 测试（无参数的 python -m unittest 会自动全量发现 tests/）。\n" +
        "请指定具体测试模块（≤ 5 个），例如：python -m unittest tests.test_ps_bridge -v\n" +
        "确属 L3 且用户明确要求全量测试时，显式加 HENJI_ALLOW_FULL_TEST=1 放行。",
    };
  }
  if (targets.length > MAX_DIRECT_TEST_FILES) {
    return {
      allowed: false,
      reason: `拦截批量测试：单次指定了 ${targets.length} 个 unittest 目标（上限 ${MAX_DIRECT_TEST_FILES} 个）。请收缩为精准测试；确需全量加 HENJI_ALLOW_FULL_TEST=1。`,
    };
  }
  for (const target of targets) {
    if (GLOB_PATTERN.test(target) || isDirectoryPath(target, root)) {
      return {
        allowed: false,
        reason: `拦截目录/通配符测试（${target}）：请指定具体测试模块或单个 test_*.py 文件；确需全量加 HENJI_ALLOW_FULL_TEST=1。`,
      };
    }
    if (!PY_TEST_FILE_PATTERN.test(target) && !PY_UNITTEST_MODULE_PATTERN.test(target)) {
      return {
        allowed: false,
        reason: `拦截非具体测试目标（${target}）：请指定具体的 tests.test_xxx 模块或 tests/test_xxx.py 文件。`,
      };
    }
  }
  return { allowed: true };
}

function evaluatePytestArgs(args, root) {
  if (args.some((t) => INFO_FLAGS.has(t))) return { allowed: true };
  const targets = [];
  for (let i = 0; i < args.length; i += 1) {
    const token = args[i];
    if (token.startsWith("-")) {
      if (PYTEST_FLAGS_WITH_VALUE.has(token)) i += 1;
      continue;
    }
    targets.push(token);
  }
  if (targets.length === 0) {
    return {
      allowed: false,
      reason:
        "拦截全量 pytest：禁止运行无具体测试文件的 pytest。\n" +
        "请指定具体测试文件（≤ 5 个），例如：pytest tests/test_ps_bridge.py\n" +
        "确属 L3 且用户明确要求全量测试时，显式加 HENJI_ALLOW_FULL_TEST=1 放行。",
    };
  }
  if (targets.length > MAX_DIRECT_TEST_FILES) {
    return {
      allowed: false,
      reason: `拦截批量 pytest：单次指定了 ${targets.length} 个目标（上限 ${MAX_DIRECT_TEST_FILES} 个）。确需全量加 HENJI_ALLOW_FULL_TEST=1。`,
    };
  }
  for (const target of targets) {
    const filePart = target.split("::")[0];
    if (GLOB_PATTERN.test(filePart) || isDirectoryPath(filePart, root) || !PY_TEST_FILE_PATTERN.test(target)) {
      return {
        allowed: false,
        reason: `拦截非单文件 pytest（${target}）：请传入具体的 test_*.py 文件路径；确需全量加 HENJI_ALLOW_FULL_TEST=1。`,
      };
    }
  }
  return { allowed: true };
}

function evaluateNodeTestArgs(args, root) {
  const targets = [];
  let hasTestFlag = false;
  let afterDoubleDash = false;
  for (let i = 0; i < args.length; i += 1) {
    const token = args[i];
    if (!afterDoubleDash && token === "--") {
      afterDoubleDash = true;
      continue;
    }
    if (!afterDoubleDash && token === "--test") {
      hasTestFlag = true;
      continue;
    }
    if (!afterDoubleDash && token.startsWith("-")) {
      if (NODE_FLAGS_WITH_VALUE.has(token)) i += 1;
      continue;
    }
    targets.push(token);
  }
  if (!hasTestFlag) return { allowed: true };

  if (targets.length === 0) {
    return {
      allowed: false,
      reason:
        "拦截全量前端单测（node --test 无参数）：禁止自动扫全仓测试。\n" +
        "请指定具体测试文件（≤ 5 个），例如：node --test tests/ps-graph-analyzer.test.mjs\n" +
        "确属 L3 且用户明确要求全量测试时，显式加 HENJI_ALLOW_FULL_TEST=1 放行。",
    };
  }
  if (targets.length > MAX_DIRECT_TEST_FILES) {
    return {
      allowed: false,
      reason: `拦截批量前端单测：单次指定了 ${targets.length} 个文件（上限 ${MAX_DIRECT_TEST_FILES} 个）。确需全量加 HENJI_ALLOW_FULL_TEST=1。`,
    };
  }
  for (const target of targets) {
    if (GLOB_PATTERN.test(target) || isDirectoryPath(target, root) || !NODE_TEST_FILE_PATTERN.test(target)) {
      return {
        allowed: false,
        reason: `拦截通配符/目录前端单测（${target}）：禁止使用 tests/*.test.mjs 或目录扫测，请指定具体 *.test.mjs 文件；确需全量加 HENJI_ALLOW_FULL_TEST=1。`,
      };
    }
  }
  return { allowed: true };
}

function evaluateSegment(segment, { root, allowFull }) {
  const rawTokens = tokenizeSegment(segment);
  if (rawTokens.length === 0) return { allowed: true };
  const tokens = rawTokens[0] === "&" ? rawTokens.slice(1) : rawTokens;
  const { env, rest } = stripLeadingEnvAssignments(tokens);
  if (rest.length === 0) return { allowed: true };

  const segAllowFull =
    allowFull ||
    env.HENJI_ALLOW_FULL_TEST === "1" ||
    env.CI === "1" ||
    env.CI === "true";

  const cmd = path.basename(rest[0]).toLowerCase().replace(/\.(?:cmd|exe|ps1|bat)$/, "");
  const args = rest.slice(1);

  if (cmd === "pytest") {
    if (segAllowFull) return { allowed: true };
    return evaluatePytestArgs(args, root);
  }

  if (cmd === "python" || cmd === "python3" || cmd === "py") {
    let mod = null;
    let modArgs = [];
    for (let i = 0; i < args.length; i += 1) {
      if (args[i] === "-m" && args[i + 1]) {
        mod = args[i + 1].toLowerCase();
        modArgs = args.slice(i + 2);
        break;
      }
      if (args[i].startsWith("-m") && args[i].length > 2) {
        mod = args[i].slice(2).toLowerCase();
        modArgs = args.slice(i + 1);
        break;
      }
    }
    if (mod) {
      if (mod === "unittest" || mod === "unittest.main") {
        if (segAllowFull) return { allowed: true };
        return evaluateUnittestArgs(modArgs, root);
      }
      if (mod === "pytest") {
        if (segAllowFull) return { allowed: true };
        return evaluatePytestArgs(modArgs, root);
      }
    }
    return { allowed: true };
  }

  if (cmd === "node") {
    if (segAllowFull) return { allowed: true };
    return evaluateNodeTestArgs(args, root);
  }

  return { allowed: true };
}

function evaluateVerifyCommand(command, options = {}) {
  const root = options.root || process.cwd();
  const text = String(command || "");
  if (!text.trim()) return { allowed: true };

  const allowFull = hasExplicitFullTestOverride(text, options.env || {});
  const segments = splitShellSegments(text);
  for (const segment of segments) {
    const result = evaluateSegment(segment, { root, allowFull });
    if (!result.allowed) return result;
  }
  return { allowed: true };
}

module.exports = {
  MAX_DIRECT_TEST_FILES,
  evaluateVerifyCommand,
};
