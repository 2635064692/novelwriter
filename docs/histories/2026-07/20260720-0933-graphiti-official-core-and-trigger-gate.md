## [2026-07-20 09:33] | Task: 官方 graphiti-core + 章节触发收窄 + 删章清 episode

### 🤖 Execution Context

- **Agent ID**: HAPI / Claude Code
- **Base Model**: claude-sonnet
- **Runtime**: local develop-dagster-native

### 📥 User Query

> 验证官方 graphiti 能否支撑项目；适配后切换依赖并删 fork；改章节名不应触发正文工作流；
> 仅最新章正文修改触发入图；补 delete job（与 R7 先删后写同原语）；更新相关文档。

### 🛠 Changes Overview

**Scope:** `app/core/graphiti`, `app/api/novels`, `dagster_pipeline`, `pyproject`/`uv.lock`, docs

**Key Actions:**

- **[官方包]**: 依赖 `graphiti-core>=0.29.2,<0.30`；删除 `third_party/graphiti_core`；
  适配层 `openai_generic_client` / `neo4j_attr_sanitize` / `episode_custom`。
- **[触发收窄]**: `update_chapter` 仅 `updates_content` 且最新 `chapter_number` 写 outbox；
  source version **v2** 忽略 title。
- **[删章]**: sensor 对 delete 提交 `graphiti_delete_job` → `remove_exist_episode`
  （与最新章更新入图前先删一致）。

### 🧠 Design Intent (Why)

- 避免 vendored fork 与上游漂移；plot 语义以项目内 thin port 保留。
- 标题/旧章改写不应烧 LLM 重入图；删章需清 episode，但不做跨章实体精删。

### 📁 Files Modified

- `pyproject.toml` / `uv.lock`
- `app/core/graphiti/{service,episode_custom,openai_generic_client,neo4j_attr_sanitize,change_events}.py`
- `app/api/novels.py` / `app/config.py`
- `dagster_pipeline/{graphiti_assets,graphiti_jobs,graphiti_sensors,graphiti_resources,all_defs,definitions}.py`
- `tests/test_chapter_crud.py` / `tests/dagster_pipeline/test_graphiti_*.py`
- `docs/design-docs/graphiti-integration.md` / `docs/ARCHITECTURE.md` /
  `docs/runbooks/dagster-native-orchestration.md` / `dagster_pipeline/README.md` /
  `docs/releases/feature-release-notes.md`

### Commits

- `74b657f` update(graphiti)：切换官方 graphiti-core 并保留 plot custom 入图
- `a8cc7be` update(graphiti)：限制章节更新仅最新正文触发入图
- `5fa3ef5` feat(graphiti)：新增 graphiti_delete_job 处理删章清 episode
