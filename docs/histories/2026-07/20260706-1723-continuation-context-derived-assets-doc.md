## [2026-07-06 17:23] | Task: 梳理续写上下文装配与派生资产任务框架文档

### 🤖 Execution Context

- **Agent ID**: `root-lead`
- **Base Model**: `Claude Sonnet 4.6`
- **Runtime**: `Claude Code / bash`

### 📥 User Query

> 逐层剖析续写链路：`assemble_writer_context` 作用、实体/关系识别是否为代码匹配、`run_in_threadpool`、接受正文的接口及后置处理、`DerivedAssetJob` 是否可扩展执行不同任务。最终构建文档并落盘。

### 🛠 Changes Overview

**Scope:** `app/core/context_assembly` + `app/core/derived_assets` 设计文档、design-doc 索引、history

**Key Actions:**

- **新增专题设计文档**: 新建 `docs/design-docs/continuation-context-and-derived-assets.md`，覆盖续写完整链路、`run_in_threadpool` 适配、`assemble_writer_context` 上下文装配、实体识别为代码关键词匹配（非 LLM 语义）、`POST /chapters` 后置处理、窗口索引重建、`DerivedAssetJob` 框架及扩展方式。
- **同步索引**: 更新 `docs/design-docs/index.md`，登记新文档入口。
- **补充变更历史**: 新增本条 history，沉淀本轮文档化工作的动机与影响面。

### 🧠 Design Intent (Why)

续写链路横跨 `novels.py`、`context_assembly.py`、`generator.py`、`derived_assets/jobs.py`、`indexing/lifecycle.py` 多个模块，且存在几个易混淆点：实体识别是确定性关键词匹配而非 LLM 语义、`enqueue` 只登记不执行（执行由 BackgroundTasks 驱动）、`Continuation` 与 `Chapter` 是两张独立表无自动转换。把这些语义集中成一份文档，降低后续修改上下文装配、扩展派生资产任务、调整窗口索引重建时的理解成本，也方便 Agent 在无完整聊天上下文时快速定位真实边界。

### 📁 Files Modified

- `docs/design-docs/continuation-context-and-derived-assets.md`
- `docs/design-docs/index.md`
- `docs/histories/2026-07/20260706-1723-continuation-context-derived-assets-doc.md`
