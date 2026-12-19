# 软件发版、分发与对外门面

> 读取时机：调整版本号、撰写更新日志、配置 Comfy Registry / GitHub Release 发版流水线、生成节点包签名更新清单，或维护对外 README 时。普通节点业务开发不触发。

发版的核心是建立以 **`pyproject.toml` + `CHANGELOG.md` + Git Tag** 为唯一事实源的单向闭环，避免多处手工维护导致版本漂移、Registry 与 GitHub Release 不一致或下游安装器拉取旧包。涉及具体子域实现时，按需读取对应经验文件（未涉及的不读）：

- 面向国内用户的平台选型、双源镜像同步与签名更新清单：[`experience/china-distribution-and-updater.md`](experience/china-distribution-and-updater.md)
- 开源 README 门面与产品官网协作：[`experience/product-site-and-readme.md`](experience/product-site-and-readme.md)

## 版本号与单一事实源

- **严格 SemVer 2.0**：正式版 `MAJOR.MINOR.PATCH`，预发布追加后缀（如 `0.2.0-beta.1`），Git Tag 统一 `v<version>`。比较版本号必须按数值段与预发布段比较，严禁字符串字典序。
- **唯一版本文件与强校验**：
  - 版本权威源：[`pyproject.toml`](../pyproject.toml) 的 `[project].version`（同时由 `ps_bridge/routes.py` 的 `/henjicc/ps/capabilities` 动态读取作为 `nodeVersion` 上报给 Photoshop 插件与安装器）。
  - 更新日志权威源：[`CHANGELOG.md`](../CHANGELOG.md) 中对应 `## [x.y.z] - YYYY-MM-DD` 小节（兼容历史 `## 0.1.1` 格式）。
  - 发版与 CI 第一步运行 `python scripts/verify_release_version.py [v<version>]` 强校验 `pyproject.toml`、Git Tag 与 `CHANGELOG.md` 实质内容一致；禁止手工在多处硬编码版本号。
- **`latest` 推进保护**：预发布版本必须标记 `--prerelease --latest=false`，不得覆盖稳定版固定别名 `ComfyUI-Henjicc.zip` 或 `comfyui-update.json` 的 `stable` 通道。仅当新正式版 SemVer `>=` 当前最新正式版时才推进 `latest`。

## 更新日志（`CHANGELOG.md`）

- 撰写前先 `git fetch`，核对上一发布版本以来的完整 `git log` 与未合入分支/worktree，按用户可感知的节点/前端/桥接功能域组织，不堆砌无感知内部重构。
- 提取脚本 [`scripts/release_notes.py`](../scripts/release_notes.py) 禁用单行截断陷阱，强校验当期小节剔除注释、空行、占位词（`TODO`/`TBD`/`待补充`/`暂无`）后至少含一行实质内容，同时为 Registry 发布（`publish.yml`）与 GitHub Release（`release.yml`）提供同一份变更说明。

## 双轨发布流水线（Comfy Registry + Release / 更新清单）

1. **Comfy Registry 通道（[`.github/workflows/publish.yml`](../.github/workflows/publish.yml)）**：
   - `main` 分支 `pyproject.toml` 版本号变更或 `workflow_dispatch` 时触发；
   - 校验隐私门禁、版本与更新日志、执行 `comfy node validate` 与 `ruff` 安全规则检查，再以 `REGISTRY_ACCESS_TOKEN` 发布至 Comfy Registry（已存在同版本自动跳过）；
   - 上传成功不等于 Manager 立即搜到，审核状态与 Manager 可安装性分别核验。
2. **GitHub Release + 国内镜像 + 签名清单通道（[`.github/workflows/release.yml`](../.github/workflows/release.yml)）**：
   - 推送 `v*.*.*` Tag 或 `workflow_dispatch` 触发；
   - 打包纯净的节点包压缩文件（排除 `.git`、`.local*`、`.worktrees`、测试与隐藏开发文件，根目录下含 `ComfyUI-Henjicc/`）：
     - 版本化归档包：`ComfyUI-Henjicc_<ver>.zip`
     - 稳定版固定别名包：`ComfyUI-Henjicc.zip`
     - 校验文件：`SHA256SUMS.txt`
   - 草稿先行（`--draft`）、全部资产上传后再 `--draft=false` 原子公开；
   - 由 [`scripts/publish_node_manifest.mjs`](../scripts/publish_node_manifest.mjs) 生成并签署 Ed25519 更新清单 `comfyui-update.json`（与 Photoshop 插件仓同源安全信封结构），同步至 GitHub `update-manifest` Tag、CNB 镜像（配置 `CNB_TOKEN` 时自动同步并清理旧版），并按单文件无 `--delete` 方式同步至自有国内加速域名 `https://henjihenji.com/t/henji-ai-ps/comfyui-update.json`（配置 ECS Secrets 时），供桌面安装器与 Photoshop 插件无代理安全检查与带 SHA-256 校验安装。

## 供应链、官网联动与授权边界

- **供应链与权限最小化**：所有 GitHub Actions `uses:` 一律锁定完整 40 位 Commit SHA 并注释版本；顶层 `permissions: contents: read`，仅发布 Job 局部 `contents: write`；发布工作流设 `concurrency.cancel-in-progress: false`。
- **与官网专题联动**：本节点包目前与「痕迹 AI · Photoshop 版」作为一体化创作套件呈现，官方中文/英文专题介绍与下载入口托管在 `henji-ai-ps` 仓 `site/`（线上地址 `https://henjihenji.com/t/henji-ai-ps/#comfyui`）；节点列表、安装方式或协议版本有重大变更时同步核对官网与本仓 `README.md`。
- **授权边界**：改动 CI/发版工作流或签名发布脚本属于高风险改动，按 [`testing.md`](testing.md) 只提交、不自动推送，待用户确认后再推送；推送 `v*` 发版 Tag、发布 Comfy Registry 或同步线上更新清单必须获用户明确授权，并在发版后完整盯守 Job 变绿与线上验收。
