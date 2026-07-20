## [2026-07-09 16:15] | Task: Dagster workflow registry

### 🤖 Execution Context

- **Agent ID**: `Codex Lead Agent`
- **Base Model**: `GPT-5`
- **Runtime**: `Codex CLI / local repo + web test toolchain`

### 📥 User Query

> 基于 graphiti-asset-checkpoint-resume-plan 任务，检索当前项目用到的 Dagster 工作流，统一 IOManager 逻辑，且均要求注册，能够在前端进行展示。

### 🛠 Changes Overview

**Scope:** `dagster_pipeline/`, `app/core/`, `app/api/`, `web/src/`, `tests/`, `docs/`

**Key Actions:**

- **统一 workflow 注册面**：把 `writer_context_asset` 补进统一 Definitions，并新增 `writer_context_job`，让 window-index / graphiti-ingest / writer-context 三类 workflow 都能被 viewer 枚举。
- **统一 IOManager 装配**：新增共享 `bind_io_manager` / `build_in_memory_io_manager` / `build_graphiti_io_manager`，去掉 Definitions 与 materialize 入口里分散的内联绑定。
- **补齐 viewer 展示链路**：Dagster run 增加标准 tags，API 对无 `DerivedAssetJob` 的 run 从 tags 回填上下文；前端 Pipeline 页面新增“工作流”视图展示已注册 jobs。
- **修正 writer-context 资源契约**：`GraphitiServiceResource.assemble()` 参数名改为 `chapter_text`，与资产调用方和既有测试保持一致。

### 🧠 Design Intent (Why)

这轮不是继续扩大 Dagster 能力，而是把仓库里已经“在用”的三条 workflow 收到同一个注册/展示面上，避免 writer-context 继续游离在 viewer 之外；同时把 IOManager 绑定抽成统一入口，降低后续再加 workflow 时的复制和漂移风险。

### 📁 Files Modified

- `dagster_pipeline/resources.py`
- `dagster_pipeline/io_managers.py`
- `dagster_pipeline/definitions.py`
- `dagster_pipeline/all_defs.py`
- `dagster_pipeline/graphiti_jobs.py`
- `dagster_pipeline/graphiti_resources.py`
- `app/core/dagster_runtime.py`
- `app/core/graphiti/pipeline_runtime.py`
- `app/core/context_assembly.py`
- `app/api/pipeline.py`
- `web/src/pages/PipelinePage.tsx`
- `web/src/hooks/pipeline/usePipelineJobs.ts`
- `web/src/types/pipeline.ts`
- `tests/dagster_pipeline/test_definitions.py`
- `tests/test_pipeline_api.py`
- `web/src/__tests__/PipelinePage.test.tsx`
- `dagster_pipeline/README.md`
- `docs/exec-plans/completed/2026-07-09-dagster-workflow-registry.md`
