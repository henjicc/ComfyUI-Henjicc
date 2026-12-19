# 更新日志

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格与语义化版本（SemVer 2.0），作为 Comfy Registry、GitHub Release 与签名更新清单的唯一事实源。

## [Unreleased]

### Photoshop 双向桥接（Henji Bridge v1）

- 新增 `HenjiccLayerInput` 与 `HenjiccOutput` V3 协议节点及 `/henjicc/ps/*` 安全路由（支持本机/局域网 UXP 兼容与远程 `HENJICC_PS_TOKEN` Bearer 鉴权）。
- 新增 ComfyUI Nodes 2.0 侧边栏同步扩展：支持工作流保存即自动同步至 Photoshop 插件、一键深链 `henjicc_open` 跳转画布编辑、自动拦截非图像工作流。
- 新增硬件遥测接口（`/henjicc/ps/telemetry`）与基于显存、系统内存及分块 VAE 的自适应分辨率安全护栏。
- Preflight 预检支持按模型家族防串型匹配返回本机候选权重列表，完整保留透明通道、图层栈顺序命名与 SVG 矢量输出，并加固工作流并发读写互斥锁与单遍 Blob SHA-256 哈希。

### 通用素材与多图节点

- 超级输入自动识别 Fibo 2.0 及 2026 主流模型并支持通用引用格式配置。
- 图片组分配扩展至 16 个独立槽，保持原有十槽连接兼容。
- 统一替换为新版品牌 Logo 与 Comfy Registry 图标。

## [0.1.1] - 2026-10-19

- 补齐 MIT 许可证及 Comfy Registry 发布元数据。
- 修复测试代码的发布校验格式警告。
- 补充工作流导入、缺失节点安装及手动安装说明。
- 配置 GitHub Actions 自动发布 Comfy Registry 流水线。

## [0.1.0] - 2026-10-18

- 首次发布：多媒体超级输入与本地资源库、参考图处理、尺寸画板、本地提示词助手（Qwen3-VL / Qwen2.5-Omni）、MiniMax H3 辅助及人声伴奏混音。
