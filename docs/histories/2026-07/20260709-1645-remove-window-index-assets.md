## [2026-07-09 16:45] | Task: remove window-index dagster assets

### 🤖 Execution Context

- **Agent ID**: `Codex Lead Agent`
- **Base Model**: `GPT-5`
- **Runtime**: `Codex CLI / local repo + pytest/ruff`

### 📥 User Query

> 将 window_index 相关的 asset 去除

### 🛠 Changes Overview

**Scope:** `dagster_pipeline/`, `tests/dagster_pipeline/`, `docs/design-docs/`, `docs/`

**Key Actions:**

- **删除 Dagster PoC 资产定义**：移除 `dagster_pipeline/assets.py` 与 `dagster_pipeline/jobs.py`，不再保留 `raw_chapters / window_index / index_summary` 及其 jobs/schedule。
- **收口默认 Definitions**：`dagster_pipeline/definitions.py:defs` 现直接指向 active Graphiti registry，不再保留 window-index-only 默认 defs。
- **清理只服务于已删除资产的资源/测试**：精简 `dagster_pipeline/resources.py`，删除 `tests/dagster_pipeline/test_pipeline.py` 与配套 `conftest.py`。
- **同步文档**：更新 `dagster_pipeline/README.md`、`VERIFICATION.md` 和设计文档中的 import/path 描述，避免继续引用已删除的 PoC 资产文件。

### 🧠 Design Intent (Why)

`window_index` 的真实业务能力仍在 `app/core/indexing/*` 中维护；继续保留一套不再使用的 Dagster PoC assets/jobs 只会增加维护噪音，并让 `dagster_pipeline` 的职责边界变得模糊。本次收口后，`dagster_pipeline` 只服务于当前仍在使用的 Graphiti ingest / writer-context workflows。

### 📁 Files Modified

- `dagster_pipeline/definitions.py`
- `dagster_pipeline/all_defs.py`
- `dagster_pipeline/resources.py`
- `dagster_pipeline/README.md`
- `dagster_pipeline/VERIFICATION.md`
- `dagster_pipeline/__init__.py`
- `tests/dagster_pipeline/test_definitions.py`
- `docs/design-docs/graphiti-dagster-evaluation.md`
- `docs/design-docs/graphiti-integration-design.md`
- `docs/exec-plans/completed/2026-07-09-remove-window-index-assets.md`
- `docs/histories/2026-07/20260709-1645-remove-window-index-assets.md`

### 🗑 Deleted Files

- `dagster_pipeline/assets.py`
- `dagster_pipeline/jobs.py`
- `tests/dagster_pipeline/test_pipeline.py`
- `tests/dagster_pipeline/conftest.py`
