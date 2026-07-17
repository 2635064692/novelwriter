## [2026-07-09 18:42] | Task: 章节概要入库并改用 DB 概要组装 writer context

### 🤖 Execution Context

- **Agent ID**: `codex-lead`
- **Base Model**: `gpt-5.3-codex`
- **Runtime**: `Codex API / local shell (uv)`

### 📥 User Query

> Graphiti ingest 工作流增加章节概要节点，使用 Dify memory-content-extraction 2.3 概要提取 prompt，接收 `graphiti_source_chapters` 并入库；writer context 原先从 Graphiti/Neo4j 读取历史内容，需要改成从数据库概要表读取。

### 🛠 Changes Overview

**Scope:** `dagster_pipeline` Graphiti ingest、`app.core.graphiti` writer context、SQLAlchemy/Alembic schema、相关测试与文档。

**Key Actions:**

- **[Chapter summary field]**: 在 `chapters` 表新增唯一字段 `summary`，通过 `041_add_chapter_summary_to_chapters.py` 迁移保存每章最新章节回顾卡。
- **[Summary asset]**: 新增 `chapter_summary_payload` Dagster asset，依赖 `graphiti_source_chapters`，使用 Dify 2.3 节点 prompt 生成 Markdown 章节回顾卡并写入 `Chapter.summary`。
- **[Runtime wiring]**: 将 summary asset 加入 `_all_graphiti_ingest_assets`、jobs、definitions、checkpoint asset order 与 runtime resources。
- **[DB-backed history]**: `GraphitiService.query_history_records()` 改为读取 `chapters.summary`，`GraphitiServiceResource` 从调用方 DB session 注入 session factory，不再查询 Neo4j `Episodic.content`。
- **[Continuation context]**: `_prepare_continuation_context()` 不再把最近章节原文渲染给 advisory post-check，避免与 DB 概要历史路径混用。
- **[Coverage/docs]**: 更新 Dagster pipeline tests、writer-context history lookup test、`dagster_pipeline/README.md` 与架构文档。

### 🧠 Design Intent (Why)

章节原文和 Graphiti Episodic 内容不适合作为 writer context 的历史输入；先在 ingest 阶段把高密度章节概要沉淀到章节自身的 `summary` 字段，可以让续写检索前的 history 更稳定，同时避免为一章一份最新概要引入额外 1:1 表。

### 📁 Files Modified

- `app/models.py`
- `app/api/novels.py`
- `app/selfhost_db_bootstrap.py`
- `alembic/versions/041_add_chapter_summary_to_chapters.py`
- `app/core/graphiti/service.py`
- `app/core/context_assembly.py`
- `app/core/graphiti/checkpoints.py`
- `app/core/graphiti/pipeline_runtime.py`
- `dagster_pipeline/graphiti_assets.py`
- `dagster_pipeline/graphiti_resources.py`
- `dagster_pipeline/graphiti_summary_resources.py`
- `dagster_pipeline/graphiti_jobs.py`
- `dagster_pipeline/definitions.py`
- `dagster_pipeline/all_defs.py`
- `dagster_pipeline/README.md`
- `docs/ARCHITECTURE.md`
- `docs/exec-plans/completed/2026-07-09-graphiti-asset-checkpoint-resume.md`
- `tests/dagster_pipeline/test_graphiti_pipeline.py`
- `tests/dagster_pipeline/test_definitions.py`
- `tests/graphiti/test_graphiti_writer_context.py`
