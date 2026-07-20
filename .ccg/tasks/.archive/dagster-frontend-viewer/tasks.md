# 自建 Dagster 运行查看器（持久化 instance + 通用查看器 API + React 前端三视图）— Implementation Tasks

> Change ID: dagster-frontend-viewer
> currentPhase: 4-parallel
> 权威方案来源：docs/exec-plans/active/2026-07-07-dagster-dagit-frontend-integration.md

---

### Phase 1: 后端基础设施（instance + 统一 Definitions + 迁移）

- **current_phase**: `4-parallel`
- **task_phase**: `1`
- **Parallel ID**: `p1`
- **depends-on**: 无

- [×] **1.1** 持久化 DagsterInstance — 新建 `app/core/dagster_runtime.py`：`get_dagster_instance()` 模块级 lazy 单例，指向 `$DAGSTER_HOME`（默认 `./.dagster_home`），lifespan 校验目录可写并写 `dagster.yaml`（SQLite storage）；`get_definitions()` 返回统一 Definitions；`.env`/`.env.example` 新增 `DAGSTER_HOME`。⛔ 与应用 DB（DATABASE_URL）分离为不同文件/目录。 — depends-on: 无
- [×] **1.2** 统一 Definitions — 新建 `dagster_pipeline/all_defs.py`：聚合 Graphiti 5 资产 + window-index 3 资产到一个 Definitions，绑定真实资源（DB session source / live extractor/writer，通过 setup_for_execution lazy 读 settings/engine）+ 注册 asset job。不破坏现有 `definitions.py:defs` 与 `build_graphiti_definitions`。 — depends-on: 1.1
- [×] **1.3** DerivedAssetJob 加 dagster_run_id — `app/models.py` 加 `dagster_run_id = Column(String(64), nullable=True, index=True)`；新建 alembic 迁移 `039_add_dagster_run_id_to_derived_asset_jobs.py`（以 038 为模板）。 — depends-on: 无

---

### Phase 2: 后端执行入口 + 查看器 API

- **current_phase**: `4-parallel`
- **task_phase**: `2`
- **Parallel ID**: `p2`
- **depends-on**: p1

- [×] **2.1** 抽取执行入口 + build() 落 instance — `app/lifecycle.py`：抽取 `run_pipeline(asset_kind, novel_id, chapter_number, instance) -> tuple[run_id, MaterializeResult]` 作为单一执行入口（后台 build() 与手动重跑共用）；`build()` 改调 `materialize([...], instance=get_dagster_instance(), raise_on_error=False)`，run_id 回填 `DerivedAssetJob.dagster_run_id`；persist_success/failure 仍读 `result.output_for_node(...)`。 — depends-on: 1.1, 1.3
- [×] **2.2** 查看器 API — 新建 `app/api/pipeline.py`（注册到 main.py include_router）：`GET /api/pipeline/assets`（资产节点+依赖边，源自 `get_definitions().resolve_asset_graph()`）、`GET /api/pipeline/jobs`、`GET /api/pipeline/runs?novel_id=&asset_kind=`（分页 `DagsterInstance.get_run_records()`，左联 DerivedAssetJob）、`GET /api/pipeline/runs/{run_id}/events`（NDJSON StreamingResponse，复用 novels.py 流式模式，DagsterEvent→精简 dict）、`POST /api/pipeline/runs`（手动重跑，调 run_pipeline()）。 — depends-on: 2.1, 1.2

---

### Phase 3: 前端查看器

- **current_phase**: `4-parallel`
- **task_phase**: `3`
- **Parallel ID**: `p3`
- **depends-on**: p1

- [×] **3.1** 前端查看器页面 — `web/src/pages/PipelinePage.tsx` + `web/src/hooks/pipeline/`：路由 `/pipeline`（RequireAuth 保护）；三视图（资产谱系 DAG/树、运行列表表格、运行详情进度+逐节点卡片）；复用 `api.ts` NDJSON 消费（getReader()+TextDecoder()）+ @tanstack/react-query；navbar 加「流水线」入口。先用 mock 数据，联调阶段替换。 — depends-on: 无

---

### Phase 4: 联调 + docker + 文档

- **current_phase**: `5-integration`
- **task_phase**: `4`
- **Parallel ID**: ``
- **depends-on**: p2, p3

- [×] **4.1** 联调对接 — 前端 services 层替换 mock 为真实 `/api/pipeline/*` 接口；统一错误处理（4xx/5xx→error 态）；数据格式转换。验证三视图正常渲染 + 流式事件订阅。 — depends-on: 2.2, 3.1
- [×] **4.2** docker 卷 + 文档 — `docker-compose.yml`：FastAPI 挂载 `dagster-home:/opt/dagster_home`，env `DAGSTER_HOME=/opt/dagster_home`；更新 `dagster_pipeline/README.md`（澄清 protobuf 冲突仅限 Dagit，新增「自定义 API 查看器」）；按 docs/HISTORY_GUIDE.md 记 history；更新 docs/ARCHITECTURE.md。 — depends-on: 4.1
- [×] **4.3** 全量验证 — tests/ 全量通过（无 protobuf/依赖回归）；docker compose up 后 DAGSTER_HOME 卷持久化；验收标准 7 条逐条核对。 — depends-on: 4.2

---

## 总计

**Total Tasks**: 9（后端 5 + 前端 1 + 联调验证 3）

**依赖关系**：
- p1（Phase1，1.1/1.2/1.3 串行）→ p2（Phase2，2.1/2.2 串行）
- p1 → p3（Phase3，前端可与后端 p2 并行）
- p2 + p3 → Phase4 联调串行（4.1→4.2→4.3）
