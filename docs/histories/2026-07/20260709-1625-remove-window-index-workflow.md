## [2026-07-09 16:25] | Task: remove unified window-index workflow

### 🤖 Execution Context

- **Agent ID**: `Codex Lead Agent`
- **Base Model**: `GPT-5`
- **Runtime**: `Codex CLI / local repo + test toolchain`

### 📥 User Query

> 1. 移除 window-index 工作流
> 2. writer-context 仅是检索上下文，并不需要进行存储；多次执行该工作流后，是否会造成内存泄漏

### 🛠 Changes Overview

**Scope:** `dagster_pipeline/`, `app/core/`, `app/api/`, `tests/`, `docs/`

**Key Actions:**

- **移除 active registry 中的 window-index**：`all_defs` 不再注册 `window-index` 资产和 jobs，因此 pipeline viewer 只展示 Graphiti ingest + writer-context。
- **writer-context 改为非持久化执行**：`assemble_writer_context_via_dagster()` 不再显式传入 persistent `DagsterInstance`，改用 Dagster ephemeral instance。
- **补充契约验证**：新增/调整 Definitions 与 writer-context 调用测试，确认 writer-context materialize 不再携带 `instance`。
- **顺手修复继续写作上下文 bug**：恢复 `recent_text` 的构造，修复 continuation endpoint 中的 `NameError`。

### 🧠 Design Intent (Why)

`window-index` 在仓库里仍是 PoC，而非当前活跃的 Dagster 业务工作流；继续把它暴露给统一 viewer 会混淆“在用”和“留档”。

`writer-context` 是一次性检索，不需要保存 run history 或 asset output；改为 ephemeral execution 后，可避免无意义的持久化存储增长，同时维持当前同步获取结果的用法。

### 📁 Files Modified

- `dagster_pipeline/all_defs.py`
- `dagster_pipeline/README.md`
- `app/core/context_assembly.py`
- `app/api/novels.py`
- `tests/dagster_pipeline/test_definitions.py`
- `tests/graphiti/test_graph_context_assembly.py`
- `docs/exec-plans/completed/2026-07-09-remove-window-index-workflow.md`
