# 更新日志

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格与语义化版本（SemVer 2.0），作为 Comfy Registry、GitHub Release 与签名更新清单的唯一事实源。

## [0.1.8] - 2027-01-02

### Photoshop 工作流同步

- 新增 `HenjiccPSOption`（PS 选项）节点，支持在工作流中声明下拉、滑块、开关与文本参数并同步至 Photoshop 面板。
- 支持识别 ComfyUI 自带 LoRA 堆叠节点（`LoadLoraModel`、`LoadLoraTextEncoder`）与 `Power Lora Loader (rgthree)` 为 `lora_stack` 参数，普通 LoRA 节点默认展示为常用项，未启用或强度为 0 的 LoRA 不触发缺模型拦截。
- 侧边栏“暴露给 PS 的参数”支持逐项改名、切换常用/高级、调整排序以及设置数值范围与步长，配置保存在 `extra.henjicc_ps` 中。
- 批量数量类参数（`batch_size`、`batch_count`、`num_images`、`image_count`）不再出现在 Photoshop 参数面板，统一由面板底部的出图数量控制。

### 修复

- 修复旧工作流未填写可选项时，`PS Output` 的抠图与图层栈模式直接报错的问题。

## [0.1.7] - 2026-12-22

### 国内源站稳定版压缩包同步

- 发布流水线在同步签名更新清单至国内自有源站时一并同步稳定版压缩包 `ComfyUI-Henjicc.zip`，提供直连稳定的国内下载镜像。

## [0.1.6] - 2026-12-22

### 只读运行时探测接口与本机鉴权加固

- 新增只读运行时元数据探测接口 `GET /henjicc/ps/runtime`：非阻塞返回桥接协议版本、节点与 ComfyUI 版本、系统与 Python/Torch/设备后端信息、目录与多路径模型搜索配置（自动涵盖 `extra_model_paths.yaml` 与共享模型目录）、已安装自定义节点列表、ComfyUI-Manager 存在性及脱敏后的导入失败摘要，不执行子进程、不递归扫描模型文件且绝不暴露环境变量、密钥或原始堆栈。
- 为 `/henjicc/ps/runtime` 新增更严格的 `check_runtime_inspect_request` 鉴权守卫：始终拦截跨站 CSRF / 非法 `Origin` / DNS Rebinding，未提供有效 `HENJICC_PS_TOKEN` Bearer 令牌时仅放行严格回环地址（`127.0.0.1` / `::1`）且 `Host` 为 `localhost`/回环的请求，拒绝未认证局域网与远程访问并返回 JSON 错误。
- `/henjicc/ps/capabilities` 新增能力标志 `runtimeInspect: true`，完整保持与既有 Photoshop 插件及桥接协议的向后兼容。

## [0.1.5] - 2026-12-21

### 原子任务取消与宿主能力精准探测

- 新增 `POST /henjicc/ps/jobs/{prompt_id}/cancel` 原子任务取消接口：优先从等待队列移除目标任务，未命中时再在队列锁内精准核对并中断对应运行中任务，避免排队转运行竞态及误杀其他运行中任务；已完成或不存在的任务幂等返回 `not_found`。
- `/henjicc/ps/capabilities` 新增显式能力位 `jobCancel: true`，并将 `jobsApi` 改为按宿主 ComfyUI 实际注册的取消路由动态探测，避免旧版宿主因固定上报 `true` 而先触发 404。

## [0.1.4] - 2026-12-21

### Apple Silicon MPS 遥测与显存预算修复

- 适配 Apple Silicon MPS 硬件遥测与统一内存显存预算计算，避免重复叠加 MPS 推荐显存与系统内存。
- 修复 MPS 设备在跨平台显存检测中误落入 Windows DXGI / NVML 回退路径的问题。

## [0.1.3] - 2026-12-20

### 硬件遥测与统一内存显存监测

- 升级 `/henjicc/ps/telemetry` 硬件遥测能力：支持零新增依赖通过 `ctypes` 直接加载系统驱动 `nvml.dll` / `libnvidia-ml.so.1`（优先复用已安装的 `pynvml`），并将显卡名称、显存、利用率与温度查询单项隔离，避免统一内存环境下 `NVML_ERROR_NOT_SUPPORTED` 连带丢弃显卡利用率与温度。
- 新增 Windows 原生 DXGI（进程级缓存）与 PDH（持久非阻塞采样、`PdhAddEnglishCounterW` 兼容中文系统）遥测支持，按主显卡 LUID 过滤并汇总各引擎利用率，覆盖 ARM64 / AMD / Intel 及无 `pynvml` 环境。
- 新增统一内存识别（结合 CUDA `is_integrated`、Apple Silicon `mps` 与 Windows 物理内存差值）及可选遥测字段（`unifiedMemory`、专用/共享显存、`physicalRamTotalBytes`、`telemetrySource`），并统一清洗 `gpuName` 前后缀。
- 修正 `image/vram_budget.py` 的 `detect_vram_info()`：Windows 下优先采用 DXGI 专用显存上限，避免统一内存设备重复计入 WDDM 共享内存池。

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
