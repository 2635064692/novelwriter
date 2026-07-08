# 设计文档索引

用这个目录集中管理架构设计和产品设计文档。

建议约定：

- 一个主题一份文档。
- 每份文档写清当前状态和简短摘要。
- 关联引入它的 execution plan 或 spec。

## 初始文档

- `core-beliefs.md`
- `outline-copilot-workflow.md`：大纲探究 Copilot 的会话、tool loop、建议编译与 apply 工作流
- `copilot-tool-loop-runtime.md`：聚焦 `run_tool_loop` 的启动路径、恢复语义、工具批处理、预算与租约控制
- `continuation-context-and-derived-assets.md`：续写上下文装配（`assemble_writer_context`）、实体识别机制、窗口索引重建与 `DerivedAssetJob` 派生资产任务框架
- `testing-methodology.md`：单元测试方法论——分层、DB 测试模式、mock 策略、契约/回归测试与运行方式
- `graphiti-dagster-evaluation.md`：Graphiti（时序知识图谱）与 Dagster（软件定义资产编排）选型评估，对照本项目 `DerivedAssetJob` 与 Aho-Corasick 实体识别给出引入判断
- `graphiti-integration.md`：Graphiti 核心服务集成（fork 依赖、Settings 配置、节点边模型契约、先删后写 R7、离线+烟测双轨），迁移自 llm_novel，暂缓 DTW/编排
- `light-theme-reference.md`：前端浅色主题权威来源——归档 `/assets` 三张示意图，提炼色彩 / 字体 / 间距 / 圆角 / 阴影 token 与三种布局骨架，**所有 UX 原型必须遵从**
