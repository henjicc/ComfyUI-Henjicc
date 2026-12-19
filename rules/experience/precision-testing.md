# 精准测试架构：从底层防过度运行与过度编写

> 适用范围：为项目搭建或改造测试目录结构、Diff 增量快检入口、裸全量测试防误触机制，以及治理单测膨胀、慢测试混入与重复测试。日常验证分级与执行纪律见 [`testing.md`](../testing.md)；大规模多代理自动评审模式见 [`verification-loops.md`](verification-loops.md)。
> 来源：综合多栈（TypeScript / Rust / Python / Go）AI 协作开发中的高频慢测与测试膨胀排坑整理，2026-12。文内脚本与配置示例为跨工具通用蓝图，接入时按项目实际测试框架核对参数。

## 为什么仅靠文字规则拦不住“跑全量”与“过度写测”

只写一句“不要跑全量测试”往往在真实开发里失效，根因在四个底层结构问题：

1. **默认入口本身就是全量**：`package.json` 的 `test`、`cargo test`、`pytest`、`go test ./...` 裸敲即跑整仓，AI 和人出于路径依赖总爱调用最显眼的默认命令。
2. **快测与慢测混在同一套发现规则里**：集成测试、浏览器 E2E、真实磁盘/进程测试和毫秒级纯单测放一起，跑一次动辄几分钟。
3. **缺少精准命令的零摩擦入口**：上下文里没写清单文件/单用例过滤模板和增量命令，AI 懒得查参数就会退回裸命令。
4. **过度编写放大运行成本**：动辄为低风险改动写几十个重复用例、跨层重复测同一分支、或在单测里塞 `sleep`/真实建仓/过度 Mock，测试越写越慢且一重构就碎。

## 四层底层防线（防止过度运行，跨所有 AI 工具与终端生效）

不能只依赖某一个 IDE/Agent 的专属钩子；要同时在**测试配置、项目脚本入口、上下文模板和 Agent 钩子**四层落锁。

### 第一层：物理隔离快测与慢测（配置层默认排除重测试）

把毫秒级纯内存单测与重型测试（真实 I/O、数据库、浏览器 E2E、跨进程、打包验包）**物理隔离**，让默认测试运行器从配置上就扫不到慢测试：

| 技术栈 | 物理隔离与默认排除做法 | 精准定向运行命令模板 |
|---|---|---|
| **Vitest** | E2E / 慢测独立放 `tests/e2e/` 并在主 `vitest.config` `exclude`（或拆独立 `projects`） | `npx vitest run <文件> -t "<用例>"`；变更关联：`npx vitest related <源文件...> --run` |
| **Jest** | 慢测拆独立 config/project，默认只扫单测目录 | `npx jest <文件> -t "<用例>"`；变更关联：`npx jest --findRelatedTests <源文件...>` |
| **Pytest** | 慢测/集成测加 `@pytest.mark.slow` / `@pytest.mark.e2e`，`pyproject.toml` 设 `addopts = "-m 'not slow and not e2e'"` | `pytest <文件>::<用例>` 或 `pytest -k "<关键词>"`；仅重跑失败：`pytest --lf` |
| **Rust (Cargo)** | 重型集成/真机测试标 `#[ignore]` 或独立 integration test target，常规单测保持纯内存 | `cargo test <模块或用例过滤词>`；指定集成目标：`cargo test --test <目标名> <过滤词>` |
| **Go** | 慢测加 `if testing.Short() { t.Skip() }` 或构建标签 `//go:build integration` | `go test ./<受影响子包> -run <TestName>` |
| **Playwright** | 严格独立于单测入口，开发期仅针对受影响 spec 运行 | `npx playwright test <spec文件> -g "<用例>"` |

### 第二层：反转默认入口 —— Diff 驱动增量快检（`check`）

把项目最显眼的验证命令（如 `npm run check` / `make check` / `scripts/check`）建成 **Git diff 驱动的增量路由**，而不是全量套件：

1. 收集暂存、未暂存与未跟踪变更文件列表（`git status --porcelain` / `git diff --name-only`）。
2. 按路径精确分流，只执行命中的最小切片：
   - 仅文档、规则、注释、静态说明变动 → **0 测试直接通过**（按需仅做链接/格式检查）；
   - 前端/TS 源码或单测变动 → 局部类型检查 + `vitest related <files> --run`（或 `jest --findRelatedTests`）；
   - 后端（Rust / Python / Go）模块变动 → 仅跑对应 crate/模块过滤词或匹配到的测试文件；
   - 公共基础设施或构建脚本变动 → 仅跑受影响子域，不自动拉起 E2E、打包或跨平台矩阵。
3. 把全量套件明确命名为重型入口（`test:all` / `check:all` / `test:e2e`），只用于 L3 发版前核验与 CI，**绝不把全量套件藏在 `check` 或 `test` 这类无害短名后面**。

### 第三层：仓内全量入口的本地防误触闸门（Antigravity / Codex / Cursor / 终端全生效）

在非 Claude Code 环境（如 Antigravity、Codex、Cursor 或普通终端）中，`.claude/hooks/` 不会执行。只需在项目自己的测试入口加 **10 行原生防呆检查**，就能在任何工具与操作系统下生效：

- **通用约定**：未处于 CI（`$CI` 为空）且未显式声明 `ALLOW_FULL_TEST=1` 时，若以**无文件/无过滤词的裸方式**调用 `test` / `test:all` / `check:all`，脚本直接非零退出并打印精准单测用法；CI 环境下自动零感知放行。
- **Node 项目示例**（在 `package.json` 的 `test` 或 `test:all` 前置调用跨平台 `scripts/guard-full-test.mjs`）：
  ```js
  // scripts/guard-full-test.mjs：本地无过滤参数且无 CI / ALLOW_FULL_TEST=1 时拒绝跑全量
  const allow = process.env.CI || process.env.ALLOW_FULL_TEST === "1";
  const hasFilter = process.argv.slice(2).some((a) => !a.startsWith("-"));
  if (!allow && !hasFilter) {
    console.error("本地禁止裸跑全量测试。请改跑 `npm run check` 或 `npx vitest run <测试文件>`；确需 L3 全量请设 ALLOW_FULL_TEST=1。");
    process.exit(2);
  }
  ```
- **Pytest 项目示例**（在根 `conftest.py` 的 `pytest_configure(config)` 中校验）：若本地未设 `CI` 与 `ALLOW_FULL_TEST=1`，且 `config.args` 为空或仅为 `.`/`tests` 且未传 `-k`/`-m`/`--lf`，直接调用 `pytest.exit("请指定测试文件或 -k 过滤词；L3 全量请设 ALLOW_FULL_TEST=1", returncode=2)`。
- **Makefile / justfile 示例**：全量目标（`test-all`）开头检查 `[ -n "$$CI" ] || [ "$$ALLOW_FULL_TEST" = "1" ]`，否则输出精准目标用法并退出。

### 第四层：Agent 工具调用层硬拦截（`.claude/hooks/guard-full-tests`）

模板已内置 [`.claude/hooks/guard-full-tests`](../../.claude/hooks/guard-full-tests)（在 [`.claude/settings.json`](../../.claude/settings.json) 中与防误删钩子并行挂载），在 Claude Code 调用 `Bash` 前直接解析命令并拦截常见生态的裸全量测试（`npm/pnpm/yarn/bun test`、`test:all`/`check:all`、裸 `vitest`/`jest`、裸 `playwright`/`cypress`、裸 `pytest`/`pytest tests/`、裸 `cargo test`/`cargo test --workspace`/`cargo nextest run`、裸 `go test ./...`），同时精准放行带测试文件、`-t`/`-k`/`-run`/`related`/`--changed`/`--lf`/`--no-run` 过滤词的命令。

- **严格遵守 `ALLOW_FULL_TEST=1` 纪律**：该变量仅是 L3 全量验证（影响面无法界定的重构、核心依赖/构建变更、发版或用户明确要求跑全量）的显式通道；**严禁被拦截后不加思考顺手加 `ALLOW_FULL_TEST=1` 绕过**，应先改写成精准定向命令。

## 从根源防止过度编写测试代码

好测试的核心指标是**单位运行时间抓到的真实缺陷数**，不是用例条数或覆盖率数字。

### 动笔前先排除：默认不写测试的五类低信号场景

1. **静态保障已锁死的事实**：类型系统、编译器借用检查、Schema 定义或 lint 已经能 100% 拦截的问题（例如给 Rust/TypeScript 非空入参硬造 `null` 测试、验证枚举字面量拼写）。
2. **无分支透传与纯配置**：纯常量表、简单字段转发/getter、直接透传给成熟库的薄壳包装、无逻辑分支的样式或文案微调。
3. **第三方库自身的基础能力**：验证 React 渲染、Zod 校验语法、SQLite 基础 CRUD 或标准库排序本身是否工作。
4. **镜像内部实现与过度 Mock**：把生产代码公式抄进断言、Mock 内部私有函数、断言某个辅助函数“被调用了恰好 2 次且顺序如此”——这类测试在重构时必碎，却抓不到真实功能损坏。
5. **跨层重复验证同一分支**：同一条参数校验或边界规则，在单测、组件测、集成测、E2E 里各写一套相同用例。

### 高信号精准编写的四条硬准则

- **按风险靶点下刀**：把测试预算集中在**核心业务不变量、状态机转换、真实边界条件、解析/协议编解码、权限/安全边界、并发/取消/恢复，以及修过的真实缺陷回归**。
- **等价类收敛 + 表驱动参数化**：同一规则只按“代表性正常输入 + 真实边界值（空/0/上限/特殊字符）+ 关键异常输入”划分等价类，用 `it.each` / `@pytest.mark.parametrize` / Rust 循环表驱动写成一组紧凑用例，拒绝复制粘贴十几个换汤不换药的 `test(...)` 块。
- **只在最小能抓住问题的层级写一次**：纯规则在单测层守住；跨组件/跨进程契约在集成层只测接线与协议边界，不再重演单测已经测过的全部参数组合；E2E 只守极少数核心用户主链路。
- **编写即锁死“毫秒级与纯隔离”**：单测严禁 `sleep` 轮询（用假时钟/事件驱动）、严禁真实网络与真实全局目录、避免在循环里反复 `git init` 或起子进程（尤其在 Windows 上进程 `fork` 代价极高，见 [`testing.md`](../testing.md)）；Mock 只放在真实外部依赖边界（网络/文件系统/系统调用/时间），绝不穿透模块内部实现。
