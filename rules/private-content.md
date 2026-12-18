# 私人内容不进仓库

> 读取时机：任何会修改仓库文件的任务，在第一次改动前。

什么内容属于项目、什么不该进仓库，判断标准和替代做法以 [`AGENTS.md`](../AGENTS.md) 的“私人内容不进仓库”一节为准；本文件说明门禁机制、本机私密环境配置的存放方式，以及发现已泄漏时的处置流程。

泄漏通常发生在联调 ComfyUI 工作流、截图验收、记录本机路径或造测试数据时，顺手把本机真实文件、用户名或绝对路径写进了已跟踪文件；因此必须在写入时就避开，门禁是最后一道防线。

## 本机环境信息怎么留给 AI 读（不进 Git）

双仓联调路径、本机 ComfyUI 启动脚本与端口、本机 Python / Node 工具路径等**属于本机信息，绝不能写进任何已跟踪规则或文档**。

正确做法：
- 统一写入仓库根目录下已被 `.gitignore` 忽略且受钩子保护的 **`.local-data/dev-env.md`**（持久本机目录，绝不会被 `scripts/clean-local` 清空）。
- 仓库内公开文档（如 [`ps-co-dev.md`](ps-co-dev.md)、[`comfyui-nodes.md`](comfyui-nodes.md)、[`project-context.md`](project-context.md)）只写通用架构、协议与 `<ComfyUI目录>` / `<PS插件仓库目录>` 这类占位说明，并指向 `.local-data/dev-env.md`。
- AI 会话启动或进入联调任务时读取 `.local-data/dev-env.md` 即可无障碍获取本机路径，同时开源仓库里零个人痕迹。
- 若本机没有 `.local-data/dev-env.md`（例如其他贡献者克隆了本仓），AI 应从环境变量或向用户询问获取，不猜测也不硬编码。

## 提交前门禁

[`.githooks/pre-commit`](../.githooks/pre-commit) 在每次 `git commit` 前自动运行，命中即拦截，自身任何一步出错也按拦截处理：

- **媒体、字幕、文档与二进制文件**：不在 [`.githooks/media-allowlist`](../.githooks/media-allowlist) 登记目录内的一律拦截。
- **本机信息**：文件名或本次新增行里出现本机用户主目录、仓库所在绝对目录（含 worktree 所属主仓库）、以及本机 `.git/config` 登记的私人路径与词条（自动识别 `/`、`\`、`\\`、URL 编码和 AI 会话目录名写法）。
- **通用特征（CI 同样生效）**：macOS / Windows 上非假名表中的真实用户名路径（示例只能用 `demo`、`test` 等假名或 `~` 占位）；内嵌的真实 base64 媒体负载（紧跟至少 64 个 base64 字符，允许源码里的 Data URI 前缀拼接、API 文档与极短合成测试占位）。

说明：
- 常规提交只检查本次**新增行**，历史遗留不会阻断无关提交；加 `--all` 检查索引里全部已跟踪文件，用于盘点与 CI（见 [`.github/workflows/privacy-check.yml`](../.github/workflows/privacy-check.yml)）。
- 钩子通过 `git config core.hooksPath .githooks` 启用（每个本地克隆各执行一次）。开始改动前可用 `git config core.hooksPath` 确认。
- 钩子猜不到的本机目录或敏感词登记在 `.git/config`（不进仓库、各 worktree 共用）：
  - 目录：`git config --add privatecheck.path "<至少两级的目录>"`（例如本机素材盘、ComfyUI 安装根目录、配套 PS 插件仓库目录、本地工具链根目录）。
  - 词条：`git config --add privatecheck.term "<词条>"`（例如真实姓名、手机号、私人邮箱、不公开的客户/合作方名称）。
- 白名单 `.githooks/media-allowlist` 只登记真正属于开源项目的资源目录，不为放行单个文件而放宽目录。
- **禁止**使用 `--no-verify`、`git add -f` 或修改 `core.hooksPath` 绕过门禁。确属误报时，向用户说明命中内容并由用户决定如何调整，不静默放宽脚本。

## 钩子拦不到的盲区（提交前须人工核对）

- 提交信息本身与无冲突的 merge / rebase / cherry-pick 不触发 `pre-commit`，提交前必须自行核对。
- 普通文本里的人名、合作方名称、个人作品描述或私密业务背景没有固定格式，须逐项检查 staged diff。

## 发现已泄漏进仓库时的处置

若发现已跟踪文件或 Git 历史中包含私人内容或密钥：
1. 立即停止推送，向用户报告具体文件、所在提交及仓库当前公开状态。
2. 清理当前版本与改写历史的具体步骤与注意事项见 [`experience/repo-privacy-cleanup.md`](experience/repo-privacy-cleanup.md)。
3. 改写历史、强制推送、切换仓库可见性每一步均须用户明确授权，绝不自行执行；已泄漏密钥一律视为失效并立即轮换。
