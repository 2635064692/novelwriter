# Graphiti 知识图谱接入：设计说明（图解版）

> **M7 覆盖说明（2026-07-20）**：本文中的 `DerivedAssetJob`、
> BackgroundTasks 和进程内 `materialize` 入图方案仅保留为历史设计。当前自动
> 入口为
> `outbox → graphiti_change_sensor → daemon → graphiti_ingest_job | graphiti_delete_job`。
> **触发收窄**：仅 create、最新章正文 update、delete、retry 写 outbox；仅改标题 /
> 非最新章正文不触发。删章经 `graphiti_delete_job` 调用
> `remove_exist_episode`（与入图 R7 先删同原语）。生产代码无同步入图 helper。
> 现行说明见 `docs/design-docs/graphiti-integration.md` 与
> `docs/runbooks/dagster-native-orchestration.md`。

> 配套：历史技术执行计划 `docs/exec-plans/completed/graphiti-knowledge-integration.md`
> 状态：历史设计归档（2026-07）。除本页顶部 M7 覆盖说明外，下方流程图与伪代码描述的是 M7 之前的进程内方案，不能作为当前启动/运维依据。

---

## 0. 一句话讲清楚（白话，历史方案）

把 novelwriter 的"AI 记忆"从**死板的数据库关键词匹配**，换成**会自动学习、带时间线的知识图谱（Graphiti）**。

具体三件事：
1. **写入（历史描述）**：用户更新章节正文时后台入图。**现行**：仅最新章正文 /
   create / delete / retry 走 durable outbox + daemon job，见现行集成文档。
2. **读取**：AI 续写时通过 dagster / Graphiti 检索组装上下文。
3. **手动 vs 自动分开**：Atlas 手动实体走关系库；正文自动提取走 Graphiti。

---

## 1. 整体架构：改了什么，没改什么

```mermaid
flowchart LR
    subgraph BEFORE["改之前"]
        A1["章节正文"] -->|"Aho-Corasick 关键词撞库"| A2[("WorldEntity/Relationship 表")]
        A2 --> A3["续写上下文"]
    end
    subgraph AFTER["改之后（双轨）"]
        B1["章节正文更新<br/>PUT /chapters/{n}"] -->|"后台异步自动入图"| B2[("Graphiti / Neo4j 图谱")]
        B3["Atlas 手动新增"] -->|"结构化写入"| B4[("WorldEntity/Relationship 表<br/>逻辑保留")]
        B2 -->|"dagster 同步检索"| B5["续写上下文"]
        B6["WorldSystem 设定"] -.->|"留关系库,不迁"| B5
    end
```

**白话**：
- 左边是老路（关键词撞库），右边是新路（图谱检索）。
- **自动化提取 → Graphiti**（跟随正文更新自动入图），**手动新增 → 老表**，这是核心双轨制。
- `WorldSystem`（世界观设定体系）不迁，继续读老库。

---

## 2. 核心流程图：入图全链路

```mermaid
flowchart TD
    U["用户更新章节正文<br/>PUT /chapters/{n}"] --> EP["update_chapter 端点"]
    EP --> SAVE["保存 chapter.content"]
    SAVE --> ST["mark_chapter_graph_stale<br/>graph_ready=False, graph_status=stale"]
    ST --> EN["enqueue_graphiti_ingest<br/>(DerivedAssetJob, asset_kind=graphiti)"]
    EN --> RESP["返回 PUT 响应 (不阻塞)"]
    EN --> BG["BackgroundTasks 线程池<br/>(无 event loop)"]

    BG --> RUN["run_graphiti_ingest_for_pending"]
    RUN --> CLAIM["claim job<br/>(lease 抢占)"]
    CLAIM --> BUILD["adapter.build()"]

    BUILD --> Q1{"读 pending 章节<br/>(status in missing/stale/failed)"}
    Q1 -->|"有章节待入图"| LOOP["逐章循环"]
    Q1 -->|"无"| DONE["完成"]

    LOOP --> MAT["dagster.materialize([chapter_episode])<br/>(in-process, 无 daemon)"]
    MAT --> ASSET["chapter_episode asset"]
    ASSET --> BRIDGE["asyncio.run(svc.add_episode)<br/>同步桥接 async"]
    BRIDGE --> R7["先删后写(R7):<br/>按 name=章节号 + group 删旧 episode"]
    R7 --> INGEST["Graphiti LLM 抽取实体/关系<br/>写入 Neo4j"]

    INGEST --> PS{"persist_success"}
    PS -->|"成功章节"| OK["graph_ready=True, status=fresh"]
    PS -->|"失败章节"| FAIL["graph_ready=False, status=failed<br/>superseded=True → 重排队"]
    OK --> IDLE{"还有 pending?"}
    FAIL --> IDLE
    IDLE -->|"有"| CLAIM
    IDLE -->|"无"| DONE

    style RESP fill:#d4edda
    style BRIDGE fill:#ffe,stroke:#c90
    style MAT fill:#eef,stroke:#36c
```

**白话讲关键点**：

- **跟随正文更新自动触发**（修正 1）：用户 `PUT /chapters/{n}` 更新正文 → 接口立即返回（绿色高亮，不阻塞）→ 后台自动入图。无手动按钮。
- **复用 `DerivedAssetJob`**：不另造编排轮子，直接用现成的"队列+租约+重试+revision"机制，只是新增一个 `asset_kind="graphiti"`。
- **同步桥接 async**（黄色高亮）：编排器是同步的，但 Graphiti 是 async 的。解决办法是让入图任务跑在 FastAPI 的后台线程里（那里没有 Python event loop），于是 `build()` 里能安全地用 `asyncio.run()` 调 async 方法。
- **Dagster 当计算内核**（蓝色高亮）：`build()` 调 `dagster.materialize()`，dagster 资产 `chapter_episode` 内部真正调 `GraphitiService.add_episode`。dagster 不上常驻服务，纯进程内执行。
- **失败不阻塞**（R10）：某章入图失败，正文更新照样成功；失败的章节 `superseded=True` 会自动重排队重试。

---

## 3. 续写检索流程图

```mermaid
flowchart TD
    C["用户发起续写<br/>POST /continue"] --> PREP["_prepare_continuation_context"]
    PREP --> RC["取最近 N 章正文"]
    RC --> SRC["通过 dagster 同步获取上下文"]

    SRC --> MAT["dagster.materialize([writer_context_asset])<br/>(in-process, 同步阻塞)"]
    MAT --> ASSET["writer_context_asset<br/>(检索逻辑占位, 后续补充)"]
    ASSET -.->|"TODO 后续补充"| LOGIC["GraphitiService.search<br/>+ 映射 EntityNode/Edge<br/>+ 合并 WorldSystem<br/>+ apply_writer_context_budget"]
    ASSET --> OUT["返回 writer_ctx dict<br/>(当前占位结构)"]

    OUT --> FMT["format_world_context_for_prompt<br/>→ 续写提示词"]
    FMT --> LLM["送 LLM 生成"]

    style MAT fill:#eef,stroke:#36c
    style ASSET fill:#fed,stroke:#c33
```

**白话**：

- **检索走 dagster 同步**（修正 2）：续写时，上下文组装**通过 dagster 同步获取**——`dagster.materialize([writer_context_asset])` 同步阻塞拿到结果，而不是在 async 路径里 `await` GraphitiService。
- **dagster 检索逻辑先占位**（红色高亮）：`writer_context_asset` 当前返回占位结构，真正的 Graphiti search + 映射 + systems 合并 + token 预算**后续补充**。先把 dagster 同步获取这条链路打通。
- **去除 graph_ready 门控**：续写不校验图谱新鲜度，直接用当前图谱状态（可能滞后于刚更新的章节）。
- 后续 dagster asset 逻辑补全后，输出 dict 形状要与老路一致（entities/relationships/systems），下游 `format_world_context_for_prompt` 不改。

---

## 4. 数据流程图（Data Flow Diagram）

```mermaid
flowchart LR
    %% 外部实体
    USER(["用户"])
    LLMEXT(["LLM Provider<br/>(OpenAI 兼容)"])

    %% 进程
    subgraph APP["FastAPI 应用进程"]
        API["API 层<br/>novels.py"]
        ADAPT["GraphitiJobAdapter<br/>(同步编排)"]
        DAG["dagster materialize<br/>(in-process)"]
        CSM["context_assembly<br/>(async)"]
        MAIN["lifespan<br/>graphiti 单例"]
    end

    %% 数据存储
    DB[("关系库<br/>Novel/Chapter/<br/>WorldEntity/WorldSystem")]
    NEO[("Neo4j<br/>Graphiti 图谱")]

    %% 写入流
    USER -->|"PUT /chapters/{n}"| API
    API -->|"graph_status=stale"| DB
    API -->|"enqueue job"| DB
    API -.->|"BackgroundTasks 异步<br/>(不阻塞响应)"| ADAPT
    ADAPT -->|"读 pending 章节"| DB
    ADAPT --> DAG
    DAG -->|"add_episode"| LLMEXT
    LLMEXT -->|"抽取实体/关系"| DAG
    DAG -->|"写 episode+节点+边"| NEO
    ADAPT -->|"graph_ready=True"| DB

    %% 读取流
    USER -->|"续写"| API
    API --> CSM
    CSM -->|"dagster 同步获取<br/>(检索逻辑占位)"| DAG2["dagster materialize<br/>writer_context_asset"]
    DAG2 -.->|"TODO"| NEO
    CSM -->|"读 WorldSystem"| DB
    CSM -->|"writer_ctx"| API
    API -->|"提示词"| LLMEXT

    %% 生命周期
    MAIN -->|"initialize/close"| NEO

    style NEO fill:#fef3c7,stroke:#d97706
    style DB fill:#dbeafe,stroke:#2563eb
```

**白话**：这张图看"数据往哪流"。
- **黄方块 Neo4j**：新的图谱库，存自动提取的人物/关系/事件。每条事实带"有效时间区间"（时序），旧事实失效不删除。
- **蓝方块关系库**：老库，保留。`Chapter` 表新加 `graph_ready` 标记每章入图状态；`WorldEntity/Relationship` 表继续服务手动新增；`WorldSystem` 继续读。
- **入图流**（上线）：用户→API→(置 stale)→关系库 + enqueue job；后台线程→读 pending→dagster→LLM 抽取→写 Neo4j→(置 ready)→关系库。
- **检索流**（下线）：用户续写→API→context_assembly→(读 WorldSystem 库 + 搜 Neo4j 图谱)→组装提示词→LLM。
- 两条流共用 `app/main.py` lifespan 维护的 Graphiti 单例连接。

---

## 5. 关键伪代码

### 5.1 同步桥接 async（核心难点）

```python
# app/core/graphiti/lifecycle.py
class _GraphitiJobAdapter:
    asset_kind = "graphiti"

    def build(self, *, novel_id, target_revision, session_factory, settings):
        # 注意: 此函数跑在 BackgroundTasks 线程池线程, 无 event loop
        db = session_factory()
        pending = db.query(Chapter)...filter(graph_status.in_(MISSING, STALE, FAILED)).all()
        db.close()
        if not pending:
            return GraphitiBuildOutput(asset_state=FRESH)

        from dagster import materialize          # lazy import (optional-extra)
        group = graph_group_id(novel_id)          # f"novel:{novel_id}"
        ingested, failed = [], []
        for ch_num, content in pending:
            try:
                result = materialize([chapter_episode], resources={
                    "chapter_episode_input": EpisodeInputResource(
                        chapter_number=ch_num, content=content, group_id=group),
                    "io_manager": InMemoryIOManager(store={}),
                })
                (ingested if result.success else failed).append(ch_num)
            except Exception:
                failed.append(ch_num)
        return GraphitiBuildOutput(ingested=ingested, failed=failed)
```

```python
# dagster_pipeline/assets.py —— dagster 资产内部真正调 async
@asset
def chapter_episode(context, chapter_episode_input):
    svc = get_graphiti_service()
    async def _ingest():
        return await svc.add_episode(
            name=str(chapter_episode_input.chapter_number),   # R7 幂等键 = 章节号
            group=chapter_episode_input.group_id,             # R11 = novel:{id}
            content=chapter_episode_input.content,
        )
    asyncio.run(_ingest())   # 安全: materialize 也在同一线程池线程
    return {"ingested": True}
```

**白话**：编排器（同步）→ dagster（同步 materialize）→ asset 里 `asyncio.run`（异步 add_episode）。三层套娃，但全程在同一个无 event loop 的后台线程里，所以 `asyncio.run` 不会报"已有运行中 loop"。

### 5.2 检索 + 映射（走 dagster 同步，逻辑占位）

```python
# dagster_pipeline/assets.py —— 续写上下文 asset (检索逻辑占位, 后续补充)
@asset
def writer_context_asset(context, writer_context_input: WriterContextInput) -> dict:
    """续写上下文组装。当前占位, 后续补充 Graphiti 检索 + 映射。"""
    # TODO 后续补充:
    #   svc = get_graphiti_service()
    #   results = asyncio.run(svc.search(query=..., novel_code=f"novel:{novel_id}"))
    #   映射 EntityNode/Edge → writer_ctx dict (UUID→int id, summary→desc, fact→desc)
    #   合并 WorldSystem (留关系库)
    #   apply_writer_context_budget
    context.log.info("writer_context_asset 占位返回, novel=%s", writer_context_input.novel_id)
    return {"entities": [], "relationships": [], "systems": [], "debug": {"source": "graphiti-placeholder"}}
```

```python
# app/core/context_assembly.py —— 同步入口, 调 dagster 获取上下文
def assemble_writer_context_via_dagster(db, novel_id, chapter_text):
    from dagster import materialize           # lazy import (optional-extra)
    from dagster_pipeline.graphiti_assets import writer_context_asset
    from dagster_pipeline.graphiti_resources import WriterContextInputResource
    from dagster_pipeline.resources import bind_io_manager

    result = materialize([writer_context_asset], resources=bind_io_manager({
        "writer_context_input": WriterContextInputResource(
            novel_id=novel_id, chapter_text=chapter_text, db_session_factory=...),
    }, reset_in_memory=True))
    return result.output_for_node("writer_context_asset")   # writer_ctx dict
```

**白话**：续写上下文**通过 dagster 同步获取**。`context_assembly` 提供一个同步入口，调 `dagster.materialize([writer_context_asset])` 拿到组装好的 dict。dagster asset 内部的 Graphiti 检索 + 映射逻辑**当前占位**（返回空结构），后续补充。占位阶段续写能用，只是上下文为空；补全后才有真实图谱内容。

### 5.3 正文更新自动入图（不阻塞响应）

```python
# app/api/novels.py update_chapter
if req.content is not None:
    chapter.content = req.content
    mark_chapter_graph_stale(db, novel_id=novel_id, chapter_number=chapter_number)
    # ↑ 失效 graph_ready
    mark_novel_graph_inputs_changed(novel)            # bump graph_revision
    enqueue_graphiti_ingest(db, novel_id=novel_id, target_revision=...)
# window_index 逻辑不变 (R9: 并存)
target_revision = mark_window_index_inputs_changed(novel)
enqueue_window_index_rebuild_job(...)
db.commit()
_schedule_graphiti_ingest(background_tasks, db=db, novel_id=novel_id)   # 后台异步, 不阻塞响应
_schedule_window_index_rebuild(background_tasks, db=db, novel_id=novel_id)
```

**白话**：用户 `PUT /chapters/{n}` 更新正文 → 标记图谱过期 + bump revision + enqueue 入图 job → 接口立即返回 → 后台线程异步跑入图。正文更新永远成功，不被图谱故障拖累。入图失败由 DerivedAssetJob 的重试机制兜底。

---

## 6. 关键设计决策一览

| 决策 | 选择 | 原因 |
|------|------|------|
| 入图触发 | 跟随 `PUT /chapters/{n}` 后台异步自动 | 无手动入口；更新即入图 |
| 入图编排 | 复用 `DerivedAssetJob` + 同步桥接 async | 不另造轮子；保留 lease/retry/revision 语义（R4/R9） |
| dagster 角色 | 计算内核（入图 + 检索都走 dagster materialize） | 真正进运行时，但不上常驻 daemon（R8） |
| 检索获取 | dagster 同步 materialize（非 async await） | 续写路径同步拿上下文 |
| 检索逻辑 | dagster asset 内部占位，后续补充 | 先打通链路，检索逻辑后填 |
| R6 门控 | **去除**（连占位也不要） | 入图自动后台跑，续写用当前图谱状态 |
| revision 计数 | 新增 `Novel.graph_revision` | 与 window_index 独立，避免耦合 |
| graphiti 禁用 | 抛异常 | 强依赖 Neo4j，不降级 |
| 双轨存储 | 自动提取→Graphiti；手动新增→关系库表 | 避免删表级联断裂；保住 Atlas 审稿语义 |
| WorldSystem | 留关系库 | graph_model 无 System 节点；语义不同质 |

---

## 7. 实施切片（更新版）

```mermaid
flowchart LR
    S1["Slice1<br/>schema+迁移037"] --> S2["Slice2<br/>graphiti单例<br/>+config+lifespan"]
    S2 --> S3["Slice3<br/>chapter_episode asset<br/>+writer_context asset(占位)<br/>+pyproject extra"]
    S3 --> S4["Slice4<br/>GraphitiJobAdapter<br/>+enqueue/run"]
    S4 --> S5["Slice5<br/>update_chapter<br/>自动入图触发"]
    S5 --> S6["Slice6<br/>context_assembly<br/>调 dagster 同步获取"]
    S6 --> S7["Slice7<br/>续写接入<br/>(暂不改 async)"]
    S7 --> S8["Slice8<br/>测试+文档"]

    style S1 fill:#d4edda
    style S8 fill:#d4edda
```

**白话**：绿色已完成（Slice 1）。关键变化：
- **Slice 5**：不再是手动入图 API，改为在 `update_chapter` 里自动触发后台入图。
- **Slice 3**：新增 `writer_context_asset`（检索占位），与 `chapter_episode`（入图）并列。
- **Slice 6**：`context_assembly` 改为调 dagster 同步获取，而非 async `await`。
- **Slice 7**：续写接入 dagster 同步检索，**暂不改 async**（保持同步签名）。

**进度**：
- [x] Slice 1：schema + migration 037（已完成，验证通过）
- [ ] Slice 2-8：待实施

---

## 8. 风险与已知 TODO

- **检索逻辑占位**：`writer_context_asset` 当前返回空结构，续写能用但上下文为空。**后续必须补全** Graphiti search + 映射 + systems 合并 + token 预算。已记 TODO。
- **图谱滞后续写**：入图后台异步，续写发起时图谱可能未刷新。当前**无门控**，续写直接用当前图谱状态。如需门控后续再加。
- **graphiti search limit**：`service.py` 原硬编码 `config.limit=10`，补全检索逻辑时改为用 `num_results` 参数。
- **批量入图慢**：每次正文更新触发入图，每章一次 LLM 调用。DerivedAssetJob 的去重/合并机制（同 novel 单 job 行）可避免重复入图。
- **graphiti 禁用即异常**：无 Neo4j 环境续写会报错——部署文档需明确 `graphiti_enabled` + Neo4j 为续写前置。
- **dagster optional-extra**：base 安装无 dagster 时，lazy import 抛清晰错误。
