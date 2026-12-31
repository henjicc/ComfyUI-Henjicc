# Photoshop 插件双仓协作与联调规范

> 读取时机：修改本仓 `ps_bridge/`、`web/ps-bridge.js`、`web/ps/`，与配套 Photoshop UXP 插件仓库（`henji-ai-ps`）联合开发，或双端联调时。

## 双仓定位与边界

本 ComfyUI 自定义节点仓（`ComfyUI-Henjicc`）与配套 Photoshop UXP 插件仓（`henji-ai-ps`）共同维护 **Henji Bridge v1** 双向集成能力，两仓独立版本管理、分别提交与推送：

| 仓库 | 职责边界 | 核心入口 |
|---|---|---|
| 本仓（`ComfyUI-Henjicc`） | ComfyUI V3 协议节点（`HenjiccLayerInput`、`HenjiccOutput`、`HenjiccPSOption`）、`/henjicc/ps/*` 路由与安全校验、Blob 去重缓存、工作流包仓库、Preflight 体检与 Nodes 2.0 侧边栏同步扩展 | `ps_bridge/`、`web/ps-bridge.js`、`web/ps/`、`tests/test_ps_bridge.py`、`tests/ps-graph-analyzer.test.mjs` |
| 配套插件仓（`henji-ai-ps`） | UXP 宿主桥接、Imaging 采图/Crop&Stitch/多语义落图、HTTP/WS 客户端、工作流本地仓库与动态模型编译、WebView 参数与同步界面 | `src/infrastructure/comfyui/`、`src/photoshop/queries/comfy-capture.ts`、`src/photoshop/commands/comfy-place.ts` |

## 跨仓契约同步原则

1. **协议单一事实来源**：涉及以下变更时，必须同步检查并更新两仓，禁止只改一端留下协议漂移：
   - `/henjicc/ps/capabilities`、`runtime`、`blob`、`workflows`、`preflight`、`output`、`jobs/{prompt_id}/cancel`、`telemetry` 路径、请求头与 JSON Schema；
   - `capabilities` 返回的 `protocolVersion` 必须与插件支持的版本完全相等，否则插件拒绝连接并提示更新较旧的一端；只有不兼容变更才提升版本号，新增可选能力用 `capabilities` 能力标志表达；
   - `HenjiccLayerInput` / `HenjiccOutput` / `HenjiccPSOption` 节点输入输出端口语义、类型约束与默认值，以及 `lora_stack` 参数结构和 `extra.henjicc_ps` 参数编排字段；
   - 工作流可同步性判定（仅放行图片/遮罩/SVG 矢量输出工作流；视频、音频、3D 模型工作流在两端一致拦截）；
   - 安全与鉴权边界（普通路由对本机/局域网兼容 UXP 请求头并防跨站 CSRF，非局域网强制校验环境变量 `HENJICC_PS_TOKEN` Bearer 凭据；只读运行时路径探测 `/henjicc/ps/runtime` 仅放行严格回环地址 + `localhost`/回环 `Host` 或有效 `HENJICC_PS_TOKEN` Bearer 令牌，拒绝未认证局域网访问）。
   - **共享契约样例** `bridge-contract-v1.json` 在两仓各存一份且内容必须一致（本仓 `tests/fixtures/bridge-contract-v1.json`，对方 `src/infrastructure/comfyui/__fixtures__/bridge-contract-v1.json`），包含协议常量、合成工作流与期望分析结果，由两仓各自的分析器单测核对；`henji-ai-ps` 的 CI 还会比对两份文件。改动协议常量或分析规则时，先改样例，再让两端同时通过，先推送节点仓、后推送插件仓。
2. **保持 ComfyUI 自由度，不写死模型与配方**：节点与同步分析器按工作流实际连线与 widget 动态声明输入输出，不写死具体模型、采样器组合或个人工作流配方。
3. **跨仓分别提交与精准测试**：
   - 两仓改动各自做显式路径暂存、按各自规则编写提交信息并分别推送，不在一仓中复制另一仓源码。
   - **两仓均严格执行精准测试**（禁止日常全量测试，确需全量须用户明确授权并设 `HENJI_ALLOW_FULL_TEST=1`）：
     - 本仓：使用 ComfyUI 宿主 Python 运行单模块 `python -m unittest tests.test_<name> -v`（注入 `PYTHONPATH=<ComfyUI根目录>`），前端单测运行单文件 `node --test tests/<name>.test.mjs`。
     - `henji-ai-ps`：`pnpm test <具体 *.spec.ts 文件...>`（≤ 5 个）。

## 本机双仓联调规程（无隐私泄漏）

- **获取本机路径**：配套 PS 插件仓库目录、本机 ComfyUI 根目录、启动脚本、虚拟环境 Python、端口与 Node 22 路径均保存在**不被 Git 跟踪**的 `.local-data/dev-env.md`。联调前直接读取该文件，**绝不把真实路径或端口回写到任何已跟踪文档、脚本或注释中**。
- **服务复用与生命周期**：
  - 仅修改 `web/` 前端 JS 时，通常刷新 ComfyUI 页面即可生效；修改 `ps_bridge/` 或其他 Python 节点后需先确认队列为空，再按 [ComfyUI 控制操作规程](comfyui-nodes.md#控制操作规程) 受控重启。
  - 操作 PS 插件仓构建或 dev 监听时，先检查是否已有运行中的 `pnpm dev`，避免与 `pnpm build` 并发写入 `dist/`。
- **数据隔离与保护**：
  - 联调只使用合成测试图与隔离最小工作流，不修改用户个人工作流、素材库或模型目录；个人工作流、输出成品、真实截图与日志严禁提交进任一仓库。
