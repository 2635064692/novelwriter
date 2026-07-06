## [2026-07-06 16:35] | Task: 梳理 tool loop 运行时文档

### 🤖 Execution Context

- **Agent ID**: `root-lead`
- **Base Model**: `OpenAI Codex runtime (exact model not exposed in workspace)`
- **Runtime**: `Codex CLI / bash`

### 📥 User Query

> 剖析 `app/core/copilot/tool_loop.py` 中的 `run_tool_loop`，梳理成文档并落盘。

### 🛠 Changes Overview

**Scope:** `app/core/copilot` 设计文档、design-doc 索引、history

**Key Actions:**

- **新增专题设计文档**: 新建 `docs/design-docs/copilot-tool-loop-runtime.md`，拆解 `run_tool_loop` 的依赖注入、启动路径、resume/follow-up 语义、工具批处理、预算与租约控制。
- **同步索引**: 更新 `docs/design-docs/index.md`，登记新的 tool-loop 文档入口。
- **补充变更历史**: 新增本条 history，沉淀本轮文档化工作的动机与影响面。

### 🧠 Design Intent (Why)

`run_tool_loop` 是 Copilot tool mode 的运行时核心，但它的职责边界分散在 `tool_loop.py`、`__init__.py`、`workspace.py`、`run_store.py` 和测试里。把这些语义集中成一份文档，可以降低后续修改 resume、pending tool batch、trace 持久化和 one-shot fallback 时的理解成本，也方便 Agent 在没有完整聊天上下文的情况下快速定位这段代码的真实边界。

### 📁 Files Modified

- `docs/design-docs/copilot-tool-loop-runtime.md`
- `docs/design-docs/index.md`
- `docs/histories/2026-07/20260706-1635-tool-loop-runtime-doc.md`
- `.ccg/tasks/tool-loop-runtime-doc/task.json`
