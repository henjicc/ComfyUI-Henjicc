# 经验库

> 读取时机：实现涉及下表主题时，先读命中的文件；要沉淀新经验时读本文件的写法。没有命中的主题不读。

经验是在实际项目或可靠资料中得到、换一个项目仍然成立的具体知识，限于特定技术栈、平台或领域。对所有项目都成立的做法写进对应细则；只对当前项目成立的写进 [`project-context.md`](../project-context.md)。

| 主题 | 何时读 | 文件 |
|---|---|---|
| 国内软件分发、镜像同步与签名更新清单 | 规划国内节点包分发镜像、配置 CNB / 自有域名静态清单与 Ed25519 签名验证 | [`china-distribution-and-updater.md`](china-distribution-and-updater.md) |
| 产品介绍官网与开源 README | 编写或重构对外开源 README、与产品官网专题页协同维护固定别名直链与零硬编码版本 | [`product-site-and-readme.md`](product-site-and-readme.md) |
| 仓库隐私盘点与历史清理 | 盘点仓库里已有的私人内容；清理已跟踪的媒体、路径和夹具；改写已公开的历史；改动提交门禁脚本 | [`repo-privacy-cleanup.md`](repo-privacy-cleanup.md) |
| 工作区目录、Worktree 与本机缓存治理 | 整理根目录杂项与本机缓存；为 `.worktrees/` 适配工具链；安全拆除 Windows 联接点 | [`workspace-hygiene.md`](workspace-hygiene.md) |
| 精准测试架构与防过度治理 | 搭建或改造项目测试目录隔离、裸全量测试防误触闸门，或治理单测膨胀与慢测试混入 | [`precision-testing.md`](precision-testing.md) |
