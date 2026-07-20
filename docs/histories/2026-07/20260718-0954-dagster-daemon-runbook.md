## [2026-07-18 09:54] | Task: 归档 Dagster daemon 本地启动方式

### 🤖 Execution Context

- **Agent ID**: HAPI / Codex
- **Base Model**: GPT-5 Codex
- **Runtime**: novelwriter worktree `hapi-feature-dagster-native-orchestration-migration`

### 📥 User Query

> 将 `export DAGSTER_HOME="$PWD/.dagster_home"` 与
> `./scripts/uv_run.sh dagster-daemon run -m dagster_pipeline.definitions -d "$PWD"`
> 的启动方式归档到文档，并检索现有文档中与当前任务缺失或冲突的内容，进行增删改。

### 🛠 Changes Overview

**Scope:** docs, execution plans, CCG task metadata

**Key Actions:**

- **Runbook**: 新增 `docs/runbooks/dagster-native-orchestration.md`，记录本机两终端启动、Compose 三服务拓扑、daemon 晚启动积压恢复、验收命令与排障矩阵。
- **Entry docs**: 更新 `README.md`、`dagster_pipeline/README.md`、`docs/RELIABILITY.md`、`docs/CICD.md`、学习指南中的 Dagster daemon 启动和共享 `DATABASE_URL` / `DAGSTER_HOME` 约束。
- **Design docs**: 修正 Graphiti / Dagster 设计索引和历史评估的 M7 状态；将早期 memory extraction active plan 归档为 superseded。

### 🧠 Design Intent (Why)

M7 后，FastAPI 只写 durable outbox，自动入图依赖常驻 Dagster daemon。把本机 `-m dagster_pipeline.definitions -d "$PWD"` 与 Compose `workspace.yaml` 两种启动模型明确分开，可避免“接口 200 但无 run”、DB 混用、`DAGSTER_HOME` 不一致和宿主机误用 Compose DNS 的排障反复。

### 📁 Files Modified

- `README.md`
- `dagster_pipeline/README.md`
- `docs/runbooks/README.md`
- `docs/runbooks/dagster-native-orchestration.md`
- `docs/ARCHITECTURE.md`
- `docs/RELIABILITY.md`
- `docs/CICD.md`
- `docs/learning.md`
- `docs/novelwriter_learning_guide_20260706.md`
- `docs/design-docs/graphiti-integration.md`
- `docs/design-docs/graphiti-dagster-evaluation.md`
- `docs/design-docs/graphiti-integration-design.md`
- `docs/design-docs/index.md`
- `docs/exec-plans/completed/2026-07-07-dagster-memory-extraction-pipeline.md`
- `docs/exec-plans/completed/2026-07-13-dagster-native-orchestration-migration.md`

注：`.ccg/tasks/.archive/dagster-local-daemon-docs/` 为本地任务归档，按本次提交要求不纳入 Git。
