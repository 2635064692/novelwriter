## [2026-07-04 14:15] | Task: 梳理大纲探究 Copilot 工作流

### 🤖 Execution Context

- **Agent ID**: `codex-cli`
- **Base Model**: `GPT-5.2`
- **Runtime**: `Codex CLI / bash`

### 📥 User Query

> 大纲探究 Copilot 其下有哪些子流程，将子流程梳理，绘制mermaid 流程图，工具调用等 落盘到md文档

### 🛠 Changes Overview

**Scope:** 设计文档索引、Copilot 工作流说明、history 留痕

**Key Actions:**

- **[链路梳理]**: 复核大纲探究 Copilot 的入口、run 生命周期、tool loop、suggestion compile 与 apply
- **[文档落盘]**: 新增 `docs/design-docs/outline-copilot-workflow.md`，包含 Mermaid 图和工具调用表
- **[数据映射]**: 补充 Copilot 模块的数据流转、`copilot_sessions` / `copilot_runs` / `quota_reservations` 字段映射，以及 `workspace_json` / `suggestions_json` / `trace_json` 内部结构说明
- **[索引同步]**: 更新 `docs/design-docs/index.md`，让新文档可发现

### 🧠 Design Intent (Why)

大纲探究 Copilot 同时复用了通用 Copilot runtime 和 outline system 数据模型，容易被误认为“直接调用大纲生成 API”。把真实子流程、边界和 apply 语义写清楚，能降低后续维护误判。

### 📁 Files Modified

- `.ccg/tasks/outline-copilot-workflow-doc/task.json`
- `docs/design-docs/index.md`
- `docs/design-docs/outline-copilot-workflow.md`
- `docs/histories/2026-07/20260704-1415-outline-copilot-workflow-doc.md`
