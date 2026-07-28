# 将 LLM 预抽 entity/relation JSON 改为 add_triplet 并发入图 — Implementation Tasks

> Change ID: add-triplet-ingest
> currentPhase: 5-optimization

---

### Phase 1: 映射与服务编排

- **current_phase**: `4-implementation`
- **task_phase**: `1`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **1.1** 新增 `triplet_ingest.py` 校验/映射纯函数；预留 `triplet_write.py` 模块骨架 — plan: §6:parse_triplet_payload;§6:build_entity_nodes;§6:build_triplet_inputs — depends-on: 无
- [x] **1.2** 在 `triplet_write.py` 实现 batch exact name lookup 与 type-aware 选择 — plan: §6:lookup_existing_entity_uuids — depends-on: 1.1
- [x] **1.3** 在 `triplet_write.py` 实现 episode shell、provenance attach 与共享边安全删除 — plan: §6:_create_triplet_episode_shell;§6:_attach_triplet_provenance;§6:remove_exist_triplet_episode;§6:_remove_triplet_episode — depends-on: 1.2
- [×] **1.4** 在 `triplet_write.py` 实现 `add_extracted_triplets`（prewarm + semaphore 并发 add_triplet + 聚合错误） — plan: §6:add_extracted_triplets;§6:_write_and_attach_triplet;§6:_prewarm_entity_embeddings — depends-on: 1.3

---

### Phase 2: Dagster 接入

- **current_phase**: `4-implementation`
- **task_phase**: `2`
- **Parallel ID**: ``
- **depends-on**: Phase 1

- [×] **2.1** Writer 增加 `ingest_graph_payload`（调 `triplet_write`，不改 `GraphitiService`）并切换 delete 到 safe delete — plan: §6:GraphitiEpisodeWriter.ingest_graph_payload;§6:add_extracted_triplets — depends-on: 1.4
- [×] **2.2** `graphiti_ingest_result` 改走 structured payload，不再 add_episode 二次抽取 — plan: §6:graphiti_ingest_result — depends-on: 2.1

---

### Phase 3: 测试与文档

- **current_phase**: `4-implementation`
- **task_phase**: `3`
- **Parallel ID**: ``
- **depends-on**: Phase 2

- [×] **3.1** 映射/并发/provenance/安全删除单测 — plan: §7:1;§7:2 — depends-on: 2.2
- [×] **3.2** Dagster 契约与读路径回归（catalog sort / re-ingest / shared edge） — plan: §7:3;§7:4 — depends-on: 3.1
- [×] **3.3** 更新 ARCHITECTURE/histories（及必要 README） — plan: §2.5;§9;§10 — depends-on: 3.2

---

## 总计

**Total Tasks**: 9
