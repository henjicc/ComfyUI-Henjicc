# 更新日志

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格与语义化版本（SemVer 2.0），作为 Comfy Registry、GitHub Release 与签名更新清单的唯一事实源。

## [Unreleased]

## [0.1.2] - 2026-12-20

### Photoshop 双向桥接（Henji Bridge v1）

- 新增 `HenjiccLayerInput` 与 `HenjiccOutput` V3 协议节点及 `/henjicc/ps/*` 安全路由（支持本机/局域网 UXP 兼容与远程 `HENJICC_PS_TOKEN` Bearer 鉴权）。
- 新增 ComfyUI Nodes 2.0 侧边栏同步扩展：支持工作流保存即自动同步至 Photoshop 插件、一键深链 `henjicc_open` 跳转画布编辑、自动拦截非图像工作流并展示作者信息。
- 新增硬件遥测接口（`/henjicc/ps/telemetry`），结合显存、系统内存与分块 VAE 优化自适应分辨率安全上限及内存/显存保护。
- Preflight 预检支持按模型家族防串型匹配返回本机候选权重列表，完整保留透明通道、图层栈顺序命名与 SVG 矢量输出，并加固工作流并发读写互斥锁与单遍 Blob SHA-256 哈希。

### 核心 V3 节点精简与增强

- 精简移除原生可替代节点，聚焦 12 个核心 V3 节点。
- `HenjiccSuperLoader`（超级输入）自动适配 Fibo 2.0 及 2026 主流模型并支持通用引用格式配置；`HenjiccImageListToSlots`（图片组分配）扩展至 16 个独立槽并保持原有十槽兼容。
- `HenjiccResolutionBoard`（尺寸画板）升级显存、系统内存与分块 VAE 安全上限计算，支持最低像素下限、参考图尺寸同步与 Subgraph 尺寸追踪。

### 品牌、作者信息与发布体系

- 统一替换为新版品牌 Logo 与 Comfy Registry 图标，补齐节点包元数据、`README.md` 与侧边栏作者信息。
- 补齐 SemVer 版本校验、纯净节点包打包、GitHub Release / 签名更新清单（`comfyui-update.json`）及节点版本上报。

## [0.1.1] - 2026-10-19

- 补齐 MIT 许可证及 Comfy Registry 发布元数据。
- 修复测试代码的发布校验格式警告。
- 补充工作流导入、缺失节点安装及手动安装说明。
- 配置 GitHub Actions 自动发布 Comfy Registry 流水线。

## [0.1.0] - 2026-10-18

- 首次发布：多媒体超级输入与本地资源库、参考图处理、尺寸画板、本地提示词助手（Qwen3-VL / Qwen2.5-Omni）、MiniMax H3 辅助及人声伴奏混音。
