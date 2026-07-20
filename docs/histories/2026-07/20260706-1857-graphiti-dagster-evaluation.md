## [2026-07-06 18:57] | Task: 调研 Graphiti 与 Dagster 并文档化归档

### 🤖 Execution Context

- **Agent ID**: `root-lead`
- **Base Model**: `Claude Opus 4.8`
- **Runtime**: `Claude Code / bash`

### 📥 User Query

> 调研 graphiti、Dagster；使用 grok search 联网检索；调研完成后文档化落盘。

### 🛠 Changes Overview

**Scope:** 外部库选型评估文档、design-doc 索引

**Key Actions:**

- **联网调研**: 通过 grok search + 官方文档抓取，对 Graphiti（时序上下文图谱引擎）与 Dagster（软件定义资产编排器）做权威检索与交叉验证。
- **新增选型评估文档**: 新建 `docs/design-docs/graphiti-dagster-evaluation.md`，合并对比两个库。覆盖核心数据模型（Graphiti 三层子图 + bi-temporal 四元时间戳；Dagster SDA/Op/Graph/Job/Resource/IOManager/Partition 全概念清单）、写入与检索机制、依赖与运维代价，并对照本项目实证（`DerivedAssetJob` 自研编排、Aho-Corasick 实体识别、关系型 `WorldEntity/WorldRelationship`）给出对症判断。
- **同步索引**: 更新 `docs/design-docs/index.md`，登记新文档入口。

### 🧠 Design Intent (Why)

评估结论为**两者当前阶段均不建议引入**，避免无效依赖扩张。理由落点：Dagster 的核心编排能力已被自研 `DerivedAssetJob`（队列 + lease 租约 + revision 版本号 + 状态机 + asset_kind 适配器）覆盖，且本项目派生资产为单类嵌入式任务，无数据平台级多源 ETL 需求；Graphiti 适用域是"事实随时间动态变化 + 跨时段推理"，而本项目世界观实体相对稳定、实体识别走确定性 Aho-Corasick 词表匹配、知识结构由关系型表 + visibility 承载，引入图数据库运维成本与 LLM 抽取的非确定性损失不匹配当前需求。文档同时记录"触发再评估的条件"，便于后续规模演进时复用判断框架。遵循 `core-beliefs.md`「优先小而清晰抽象」原则。

### 📁 Files Modified

- `docs/design-docs/graphiti-dagster-evaluation.md`
- `docs/design-docs/index.md`
