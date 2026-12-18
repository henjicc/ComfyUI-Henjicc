import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { evaluateVerifyCommand } = require("../scripts/lib/verify-command-guard.cjs");

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("blocks full-suite Python unittest and pytest invocations", () => {
  const blockedCommands = [
    "python -m unittest",
    "python -m unittest -v",
    "python -munittest discover -s tests -v",
    "python -m unittest discover -s tests -v",
    "& 'D:\\anaconda\\ComfyUI\\python.exe' -m unittest discover -s tests -v",
    "python -m unittest discover -s tests -p 'test_*.py'",
    "python -m unittest tests",
    "python -m unittest tests.test_a tests.test_b tests.test_c tests.test_d tests.test_e tests.test_f",
    "pytest",
    "pytest tests",
    "pytest tests/",
    "pytest tests/test_*.py",
    "python -m pytest",
    "python -mpytest tests",
  ];

  for (const cmd of blockedCommands) {
    const result = evaluateVerifyCommand(cmd, { root: REPO_ROOT });
    assert.equal(result.allowed, false, `Expected blocked: ${cmd}`);
    assert.match(result.reason, /拦截/);
  }
});

test("blocks full-suite and glob Node test invocations", () => {
  const blockedCommands = [
    "node --test",
    "node --test tests",
    "node --test tests/",
    "node --test tests/*.test.mjs",
    "node --test tests/a.test.mjs tests/b.test.mjs tests/c.test.mjs tests/d.test.mjs tests/e.test.mjs tests/f.test.mjs",
  ];

  for (const cmd of blockedCommands) {
    const result = evaluateVerifyCommand(cmd, { root: REPO_ROOT });
    assert.equal(result.allowed, false, `Expected blocked: ${cmd}`);
    assert.match(result.reason, /拦截/);
  }
});

test("allows targeted single-file or <=5 test invocations and non-test commands", () => {
  const allowedCommands = [
    "python -m unittest tests.test_ps_bridge -v",
    "& 'D:\\anaconda\\ComfyUI\\python.exe' -m unittest tests.test_ps_bridge -v",
    "python -m unittest tests.test_ps_bridge.TestPsBridge.test_health",
    "python -m unittest tests/test_ps_bridge.py -v",
    "python -m unittest discover -s tests -p test_ps_bridge.py -v",
    "pytest tests/test_ps_bridge.py",
    "pytest tests/test_ps_bridge.py::TestPsBridge::test_health",
    "node --test tests/ps-graph-analyzer.test.mjs",
    "node --test tests/ps-graph-analyzer.test.mjs tests/verify-command-guard.test.mjs",
    "node -e \"console.log('ok')\"",
    "python -c \"print('ok')\"",
    "git status",
  ];

  for (const cmd of allowedCommands) {
    const result = evaluateVerifyCommand(cmd, { root: REPO_ROOT });
    assert.equal(result.allowed, true, `Expected allowed: ${cmd} (reason: ${result.reason})`);
  }
});

test("allows explicit full-test override via HENJI_ALLOW_FULL_TEST=1 or CI=1", () => {
  const overrides = [
    "HENJI_ALLOW_FULL_TEST=1 python -m unittest discover -s tests -v",
    "$env:HENJI_ALLOW_FULL_TEST='1'; python -m unittest discover -s tests -v",
    "$env:HENJI_ALLOW_FULL_TEST='1'; node --test tests/*.test.mjs",
    "CI=1 pytest",
  ];

  for (const cmd of overrides) {
    const result = evaluateVerifyCommand(cmd, { root: REPO_ROOT });
    assert.equal(result.allowed, true, `Expected override allowed: ${cmd}`);
  }

  assert.equal(
    evaluateVerifyCommand("python -m unittest discover -s tests", {
      root: REPO_ROOT,
      env: { HENJI_ALLOW_FULL_TEST: "1" },
    }).allowed,
    true,
  );
  assert.equal(
    evaluateVerifyCommand("node --test", {
      root: REPO_ROOT,
      env: { CI: "true" },
    }).allowed,
    true,
  );
});
