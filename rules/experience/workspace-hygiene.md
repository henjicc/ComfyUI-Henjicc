# 工作区目录、Worktree 与本机缓存治理

> 适用范围：整理已有仓库的根目录杂项与本机产物、为仓内 `.worktrees/` 适配工具链、在 Windows 上安全拆除联接点，以及在 Rust 项目中渐进接入 `cargo-gc`。日常边界见 [`.gitignore`](../../.gitignore)、[`AGENTS.md`](../../AGENTS.md) 和 [`git-workflow.md`](../git-workflow.md)。
> 来源：一个同时包含 Node.js 与 Rust 的 Windows 工程的实际目录治理实践。整理于 2026-12。

长期开发和多代理并行容易在仓库根目录堆出大量 `.tmp`、基准输出、截图、过期缓存以及分散在各处的孤儿 worktree。把“能随时清的缓存”“删了重建很贵的本机数据”和“含未合并代码的活工作区”混放，很快就会演变成误删样本、删毁主仓依赖或工具链误扫。

## 存量仓库的只读盘点四分法

整理已有项目时，**先只读盘点并向用户汇报方案，确认后再迁移或删除**，不凭目录名猜归属：

1. **逐项核对事实**：统计根目录所有隐藏目录与被忽略临时项的文件数、磁盘占用、Git 跟踪状态和最后修改时间；在代码、脚本、测试、CI、构建配置与规则文档里核对精确引用。注意区分根目录 `.tmp/` 和普通临时后缀（如 `*.tmp`），避免把后缀规则当成目录引用。
2. **按删除代价与协议归为四类**：
   - **外部工具协议目录（不可移动）**：`.git`、`.github`、`.claude`、`.codex`、`.cargo`、`.vscode` 等由外部工具硬编码约定的目录，保持原位。
   - **0 引用孤儿目录与过期产物**：确认没有任何代码、脚本或本机数据依赖后清除。
   - **本机持久数据（迁入 `.local-data/`）**：真实回归样本、视觉基线、手工归档、近期作品等删后重建代价高的数据。逐项查看内容给出保留建议；迁移时先核对文件完整性，确认无误再清理旧路径。
   - **一次性缓存与临时产物（收拢入 `.local/`）**：`tmp/`、`bench/`、`scratch/`、测试截图、巡检与脚本输出。统一迁入 `.local/<用途>/`，确保整个 `.local/` 随时可无心理负担清空。
3. **写嵌套目录前自动建父目录**：脚本或测试往 `.local/tmp/` 这类子目录写文件前，必须 `mkdir -p`（或等价 `recursive: true`），避免清空 `.local/` 后首次运行报 `ENOENT`。

## 仓内 Worktree 的工程坑

把所有 worktree 统一收拢到根目录 `/.worktrees/` 可以消灭仓外垃圾，但会引入几类工具链和依赖边界坑，需要在接入时一并排掉：

- **先查外部历史残留**：检查 `git worktree list`、`git branch -a`、仓库父目录，以及常见 AI 工具默认位置（如 `.claude/worktrees/`、`~/.codex/worktrees/`）是否有本项目的僵尸工作树或空壳，核对无未保存改动后再清理。
- **配置排除 `.worktrees/`**：`tsconfig.json`、`vite.config.*`、`eslint.config.*`、测试框架（Vitest / Jest / Pytest）和打包脚本默认递归扫描项目根，容易把 `.worktrees/` 里的源码当成重复模块或重复用例扫进去。各工具的 ignore / exclude 列表应显式排除 `.worktrees/`。
- **Node.js 向上查找父目录 `node_modules` 的隐蔽陷阱**：因为 `.worktrees/<name>` 位于主仓库子目录内，Node.js 的模块解析会沿目录树向上找到主仓库根目录的 `node_modules`。普通无依赖改动往往能“看似正常”运行，一旦改动了 `package.json`、锁文件或 workspace 包，就会静默加载父目录的旧依赖，造成极难排查的假绿或串包。涉及依赖或 workspace 包改动时，必须在 worktree 内显式安装隔离依赖，不依赖父目录。

## Windows 联接点与符号链接的安全拆除

在 Windows 上，包管理器（pnpm 等）或手动提速常在 worktree 或临时目录里建立 NTFS 目录联接点（Directory Junction / `ReparsePoint`）或符号链接指向主仓库的 `node_modules` 或构建缓存。

- **为什么不能直接递归删**：部分递归删除命令会跟随联接点深入目标目录，删一个 worktree 顺带把主仓库的依赖目录删空。
- **正确拆除顺序**：删除目录前先检查目标子树中的全部符号链接与 `ReparsePoint`；先用非递归方式逐个断开链接本身（如 `unlink <路径>`、PowerShell `[System.IO.Directory]::Delete("<路径>")` 或 `cmd /c rmdir "<路径>"`，不带 `/s` 或 `-Recurse`），**再次扫描确认归零后**，再执行 `git worktree remove` + `git worktree prune` 或清理普通目录。
- **模板内建防线**：
  - [`.claude/hooks/protect-local-dirs`](../../.claude/hooks/protect-local-dirs)（由 [`.claude/settings.json`](../../.claude/settings.json) 的 `PreToolUse` 注册）在 Claude Code 执行 Bash 前拦截对 `.local-data/` 的删除与移动、对 `.worktrees/` 及其子路径的递归删除、直接删除工作树根目录，以及未限定安全路径的 `git clean -fdx`；同时放行 `git worktree remove/prune` 和工作树深层路径的非递归断链。仅在改动该脚本本身时按需运行 `.claude/hooks/selftest`。
  - [`scripts/clean-local`](../../scripts/clean-local) 只清理 `.local/`，支持 `--dry-run` 和 `--only <子路径>`，删除前同时检查符号链接与 Windows `dir /AL` 联接点，发现即中止，永不触碰 `.local-data/` 和 `.worktrees/`。仅在改动该脚本本身时按需运行 `scripts/selftest`。

## Rust / Cargo 编译缓存治理

多分支或频繁迭代下，Rust 的 `target/` 目录极易膨胀到数十 GB；直接 `cargo clean` 会丢掉全部增量缓存导致下次编译极慢。

- **渐进封装 `cargo-gc`**：模板提供 [`scripts/cargo-gc-run`](../../scripts/cargo-gc-run)（非 Rust 项目初始化时删除）。它仅在满足以下全部条件时把调用转发为 `cargo gc <参数>`，否则静默回退原生 `cargo`：
  1. 子命令是 `build` 或 `test`（不拦截 `clippy`、`fmt`、`check`、`metadata`、`publish` 等，也不拦截显式 `+toolchain` 调用）；
  2. 未处于 CI 环境（`$CI` 为空）且未设置 `CARGO_GC_DISABLE=1`；
  3. 本机 `PATH` 中已安装 `cargo-gc`。
  在项目的构建与测试脚本（`Makefile`、`justfile`、`package.json`、CI/本地入口脚本）里通过 `scripts/cargo-gc-run build ...` / `scripts/cargo-gc-run test ...` 调用，就能让装了 `cargo-gc` 的开发机自动控体积、未装机器与 CI 零破坏回退。
- **本机配置 `[gc]` 上限**：以 `leostera/cargo-gc` 为例，在用户级 `~/.cargo/config.toml` 或本机未跟踪的 `.cargo/config.toml` 配置上限（阈值按本机磁盘按需调整，使用前对照当前 `cargo-gc` 文档核对字段名）：
  ```toml
  [gc]
  keep = 8
  max-size = "20G"
  ```
- **多 worktree 共享构建缓存注意**：不要在多个 worktree 里随意手建指向主仓库 `target/` 的联接点，既容易在清理时触发穿透删除，也会在并行编译时争锁；确需共享缓存时优先用 `CARGO_TARGET_DIR` 环境变量或 `sccache`。
