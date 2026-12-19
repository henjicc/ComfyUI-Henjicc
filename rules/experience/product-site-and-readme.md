# 产品介绍官网、开源 README 与静态站点部署

> 适用范围：为软件项目搭建静态产品介绍官网（静态预渲染、SEO/GEO、免 CORS 动态版本直链、国内独立源站增量部署），或编写/重构面向用户的开源 README。基础发版闭环与 CI 供应链纪律见 [`release-and-distribution.md`](../release-and-distribution.md)，隐私路径与配图白名单门禁见 [`private-content.md`](../private-content.md)。
> 来源：跨平台开源桌面软件官网与双语 README 工程实战整理，2026-12。

官网与 README 的核心目标是**发版后零人工维护**：版本号、最新直链和徽章全部自动联动或走永久固定别名，杜绝“发了新版但官网链接和 README 还停留在老版本”。

## 产品静态官网工程

### 仓库组织与托管边界

- 主仓库内维护独立静态子项目（如 `site/`），配置独立的构建配置、TypeScript 配置与命令（如 `site:dev` / `site:build` / `site:typecheck`），与主应用构建彻底解耦。
- 面向国内用户且拥有已备案域名时，采用国内源站（轻量云/ECS）+ 国内 CDN 同步体验最稳（微信/B站等内置浏览器打开不卡）；无备案零成本起步选 Cloudflare Pages；有海外流量需求时可结合 DNS 境内外分线路解析。

### 构建期静态预渲染（Post-build Prerender）与防坑

纯 SPA 构建出的 `index.html` 只有空 `<div id="root"></div>`，国内搜索引擎和多数 AI 爬虫不执行客户端 JS，会导致收录空白：

- **构建期预渲染**：在静态构建完成后用 SSR 入口（如 Vite SSR 构建 `entry-server`）将完整语义 HTML 写回 `dist/index.html`，并在脚本内加核心关键词断言，防止静默产出空壳。
- **防 Hydration Mismatch**：首屏组件初始 state 必须与服务端预渲染输出一致；`localStorage`、UA 操作系统高亮等浏览器专有状态放到挂载（`useEffect`）后再切换。
- **防首屏主题闪烁**：在 `<head>` 放极简同步内联脚本，在首帧绘制前读取 `localStorage` 并写入根元素主题属性（如 `document.documentElement.dataset.tone`）。

### SEO 与 GEO（AI 搜索引擎优化）

- **结构化数据（JSON-LD `@graph`）**：写入 `WebSite`、`SoftwareApplication`（价格、系统要求、协议、核心能力列表；**`softwareVersion` 由构建插件从 `package.json` 自动注入**，不手写副本）与 `FAQPage`。
- **完整抓取入口**：提供 `robots.txt`、`sitemap.xml` 与面向 AI 检索的 `llms.txt`（并在 `<head>` 加 `<link rel="alternate" type="text/plain" href="/llms.txt" title="LLMs.txt" />`），用简洁 Markdown 清晰写明产品定位、支持平台、核心能力与官方链接。

### 免 CORS 动态版本直链、多语言与合规

- **静态兜底 + JSONP 动态升级**：浏览器直接 `fetch` 代码托管平台的 Release 附件常因 302 跳到对象存储缺少 `Access-Control-Allow-Origin` 而触发 CORS 拦截。推荐页面默认写死无版本号固定别名直链（确保脚本失败时下载 100% 有效），挂载后异步插入 `<script async referrerPolicy="no-referrer" src="...update-manifest/latest.js?t=<分钟时间戳>">`（分钟级时间戳既防 CDN 缓存卡旧版又避免每次刷新击穿缓存；`latest.js` 发布与转义要求见 [`china-distribution-and-updater.md`](china-distribution-and-updater.md)）。
- **前端校验与降级**：为脚本加载设超时（如 6s）与清理逻辑；收到回调后**严格校验**版本号符合 SemVer 正则且每个下载 URL 均以受信任的官方前缀开头，全部通过才替换展示版本与精确直链，任何异常静默保留静态兜底。
- **操作系统高亮与多语言**：挂载后按 UA 高亮当前系统下载卡片，但始终完整保留其他平台及国内镜像/GitHub 入口。多语言优先级为 `URL ?lang=` > 本地用户手动选择 > 浏览器语言（非中文落英文）；用户主动切换语言时持久化并用 `history.replaceState` 移除 `?lang=`，防止刷新页面时旧 URL 参数反盖用户手动选择。
- **国内域名合规**：备案号链接放在页面底部贴边展示，不侵占首屏视觉高度。

### 独立源站 `rsync` 增量部署安全规范

通过 CI 往自有静态源站同步时，按以下防线规避误删与凭据泄漏：

- **精准触发与 Fork 兼容**：`on.push.paths` 限定仅官网及关联文件变更时触发；部署 Secrets 全缺失（如 Fork 仓库）优雅 `exit 0` 跳过，**部分缺失立即报错**防隐蔽漏配；部署工作流设 `concurrency.cancel-in-progress: false`。
- **防 `rsync --delete` 灾难**：同步前强制校验远程目标路径变量非空且禁止等于 `/`、禁止包含 `..` 或空白字符。
- **最小权限 SSH 与近似原子更新**：使用独立部署专用 SSH key；临时密钥和 `known_hosts` 写在 `umask 077` + `mktemp -d` 目录并用 `trap` 确保退出清理，强制开启 `StrictHostKeyChecking=yes` 防 MITM；同步命令使用 `rsync -rlpzc --omit-dir-times --delay-updates --delete-delay --chmod=D755,F644` 实现近似原子增量更新。

## 开源 README 门面规范

### 面向转化与阅读的动线

遵循“先打动用户、立刻能下载、再服务开发者”的顺序：

1. **居中头图区（黄金 5 秒）**：Logo + 标题 + 一句话 Slogan + 语言切换（如 `简体中文 | English`）+ 锚点快捷导航 + 4–5 个精炼动态徽章（官网 / Latest Release / Downloads / License / Stars）+ 多语言演示视频封面直跳图。
2. **核心定位与卖点（6–9 条）**：用“加粗卖点 + 一句话结果”面向用户表达，不先堆技术栈。
3. **脱敏界面预览**：精选 2–4 张脱敏压缩截图并排展示。
4. **免跳页下载与安装**：固定别名直链表格 + 分平台常见排障（如 Windows WebView2、macOS 未公证放行命令与系统权限清单）。
5. **快速上手、系统要求（最低 vs 推荐对比表）**。
6. **开发与构建（放中后部）**：环境要求、常用命令与精简目录树。
7. **常见问题 FAQ**：用 `<details><summary>` 折叠收纳高频问题，保持主干清爽且支持站内搜索。
8. **许可证、致谢与克制的引导**。

### README 长期零维护与避坑要点

- **零版本号硬编码**：版本展示靠动态 Badge，下载链接靠无版本号固定别名直链，确保发版零改动 README。
- **中英文分源与同步细节**：中文 README 主推国内高速直链、附 GitHub 备用；英文 README 主推 GitHub Direct、附国内镜像。英文版官网链接附 `?lang=en`，页内锚点随英文标题同步更新；终端示例命令若路径含空格或 `!`，一律用单引号包裹防 shell 转义出错。
- **视频用多语言封面图外跳**：GitHub 不适合直接塞入大体积演示视频，采用轻量封面图（如中英分版）点击跳转外部视频平台，既减小仓库体积又贴合受众网络。
- **公开仓隐私防线**：文档内所有本机路径使用 `~`、`%USERPROFILE%`、`<仓库目录>` 占位；README 配图与媒体文件按 [`private-content.md`](../private-content.md) 登记到允许目录并确认脱敏。
