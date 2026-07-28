## [2026-07-28 00:35] | Task: 章节预抽改 add_triplet 并发入图

### 🤖 Execution Context

- **Agent ID**: `add-triplet-ingest` / builder dev-9 (docs 3.3)
- **Base Model**: Claude
- **Runtime**: fullstack Phase 3 文档收尾

### 📥 User Query

> 章节预抽 entity/relation JSON 停止走 `add_episode(source=json)` 二次抽取，改为并发 `add_triplet` 入图；保留 Episodic shell + MENTIONS 以兼容 Catalog/删除/时间窗；更新架构与 history。

### 🛠 Changes Overview

**Scope:** Graphiti chapter write path + docs（本 history 仅记录整任务；3.3 只改文档）

**Key Actions:**

- **[Write path]** 预抽 JSON → `triplet_ingest` 校验映射 → `triplet_write.add_extracted_triplets`（lookup / shell / `semaphore_gather(add_triplet)` / MENTIONS provenance）
- **[Delete]** 章节 delete / re-ingest 预删：`remove_exist_triplet_episode`（remaining-episodes 安全删边）；writer `delete_episode` 对齐
- **[Service]** `GraphitiService` 默认未扩大；Plot `add_episode_with_plot` 仍 `add_episode`
- **[Docs]** ARCHITECTURE / dagster README 纠正过时 `remove_exist_episode` 与 add_episode(json) 表述

### 🧠 Design Intent (Why)

`add_episode(source=json)` 会对已预抽图再跑 Graphiti 抽取；`add_triplet` 跳过该步并可控并发。轻量 Episodic shell + MENTIONS 维持 `episode_sort_key`、R7 删章与 writer 时间窗；独立模块避免继续膨胀 `service.py`。

### 📁 Files Modified

- `app/core/graphiti/triplet_ingest.py` — 纯校验/映射
- `app/core/graphiti/triplet_write.py` — lookup / shell / add_triplet / MENTIONS / safe delete
- `dagster_pipeline/graphiti_resources.py` — `ingest_graph_payload` / `delete_episode` 接新写删原语
- `tests/**` — unit + integration 覆盖
- `docs/ARCHITECTURE.md` — 预抽→add_triplet 路径与 safe delete
- `dagster_pipeline/README.md` — delete/ingest 描述对齐
- `docs/histories/2026-07/20260728-0035-add-triplet-ingest.md`

### ✅ Verification

- 相关 unit/integration：`43+86` tests 等量级通过（任务验收口径）
- 文档自检：章节主路径不再写 `add_episode(json)`；README/ARCHITECTURE 章节删边原语为 `remove_exist_triplet_episode`

### ⚠ Residual / Known

- 旧 `remove_exist_episode` / Service 侧 API 可仍供其它路径
- `add_triplet` 不承诺完全无 LLM；Plot 路径未改
