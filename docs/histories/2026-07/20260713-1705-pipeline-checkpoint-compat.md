## [2026-07-13 17:05] | Task: Pipeline checkpoint 缺表兼容

### 🤖 Execution Context

- **Agent ID**: `codex-lead`
- **Base Model**: `gpt-5.4`
- **Runtime**: `Codex API / local repo`

### 📥 User Query

> `/api/pipeline/runs?novel_id=1` 后端接口报错，SQLite 提示 `no such table: pipeline_asset_checkpoints`。

### 🛠 Changes Overview

**Scope:** Pipeline API 的 Graphiti checkpoint 摘要读取兼容、测试补强。

**Key Actions:**

- **[Compatibility Fallback]**: 为 Graphiti checkpoint 摘要新增空结果构造器，统一 API 降级返回结构。
- **[API Guard]**: `app/api/pipeline.py` 在只读摘要路径上捕获 `pipeline_asset_checkpoints` 缺表错误；旧库未执行 Alembic 040 时不再返回 500，而是返回空 checkpoint summary。
- **[Regression Tests]**: 在 `tests/test_pipeline_api.py` 补充 `/api/pipeline/checkpoints` 和 `/api/pipeline/runs` 的缺表兼容测试，确保正常路径与降级路径都可用。

### 🧠 Design Intent (Why)

`pipeline_asset_checkpoints` 是较新的增量 schema。对于已经存在但尚未补齐迁移的本地/selfhost SQLite 库，Pipeline 只读接口应该优先保持可用，并把“无 checkpoint 数据”当作兼容降级，而不是因为可选摘要表缺失直接 500。真正的迁移仍由 Alembic/selfhost bootstrap 负责。

### 📁 Files Modified

- `app/api/pipeline.py`
- `app/core/graphiti/checkpoints.py`
- `tests/test_pipeline_api.py`
