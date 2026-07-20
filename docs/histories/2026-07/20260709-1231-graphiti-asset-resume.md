## [2026-07-09 12:31] | Task: Graphiti asset 断点续传

### 🤖 Execution Context

- **Agent ID**: `codex-lead`
- **Base Model**: `gpt-5.2-codex`
- **Runtime**: `Codex API / local repo`

### 📥 User Query

> 吸收 `/root/.claude/plans/nifty-cooking-goose.md` 后将方案落盘归档，并开始试做；按测试方法论文档补充此次修改的单测覆盖。

### 🛠 Changes Overview

**Scope:** Graphiti Dagster 入图管线、asset output 持久化、单章断点续传、测试与文档。

**Key Actions:**

- **[Plan Archive]**: 将 nifty-cooking-goose 方案交叉分析归档到 `.ccg/tasks/.../research/`，并更新 active execution plan 的吸收记录与实施进度。
- **[Checkpoint Model]**: 新增 `PipelineAssetCheckpoint` / `PipelineAssetOutput` 及 Alembic 040 迁移，用 app DB 保存 per-asset 状态和输出。
- **[Resume Runtime]**: 新增 `CheckpointPlanner`、`GraphitiDBIOManager`、Graphiti JSON serializer，并改造 `run_pipeline()` 通过 `materialize(all_assets, selection=...)` 从失败 asset 继续。
- **[Invalidation]**: 章节正文变更时同步将该章 Graphiti checkpoint 标记为 stale，避免旧产物误复用。
- **[Tests]**: 按测试方法论补充 planner 纯单测、Dagster 框架集成测试、parse-error 不复用测试、迁移测试，并回归章节 stale 与 Graphiti adapter 测试。
- **[Checkpoint summary API/UI]**: 新增 `/api/pipeline/checkpoints`，扩展 `/api/pipeline/runs` / `POST /api/pipeline/runs` 摘要字段，并在 PipelinePage 运行详情展示每个 asset 的 checkpoint 状态、resume 起点与 skipped assets。
- **[Idempotency + Retention]**: `remove_exist_episode()` 改为删除所有同名 episode；`GraphitiDBIOManager` 按配置保留最近 N 个 output 版本。

### 🧠 Design Intent (Why)

断点续传不能只靠 IOManager；IOManager 负责产物读写，跳过策略必须由独立 planner 根据 checkpoint 决定。正式实现采用 app DB + Alembic、输入 fingerprint 和 JSON serializer，避免独立 SQLite / pickle 带来的可观测性、迁移和误复用风险。

### 📁 Files Modified

- `app/core/graphiti/checkpoints.py`
- `app/core/graphiti/pipeline_runtime.py`
- `app/core/graphiti/lifecycle.py`
- `app/models.py`
- `dagster_pipeline/io_managers.py`
- `dagster_pipeline/README.md`
- `alembic/versions/040_add_pipeline_asset_checkpoints.py`
- `tests/dagster_pipeline/test_graphiti_db_io_manager.py`
- `tests/graphiti/test_asset_resume_planner.py`
- `tests/test_migration_040_pipeline_asset_checkpoints.py`
- `docs/exec-plans/completed/2026-07-09-graphiti-asset-checkpoint-resume.md`
- `.ccg/tasks/graphiti-asset-checkpoint-resume-plan/research/nifty-cooking-goose-cross-analysis.md`
