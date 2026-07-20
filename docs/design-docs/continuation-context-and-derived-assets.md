# 续写上下文装配与派生资产任务框架

> 状态：当前实现（2026-07）
> 摘要：梳理 `POST /novels/{id}/continue` 的完整链路——从章节正文到 LLM prompt 的上下文装配（`context_assembly`），以及章节落库后异步重建窗口索引的派生资产任务框架（`derived_assets`）。明确实体/关系识别是代码关键词匹配而非 LLM 语义识别，并说明 `DerivedAssetJob` 的扩展方式。

## 1. 链路总览

```
POST /novels/{novel_id}/continue
  │
  ▼
_prepare_continuation_context (novels.py:302)        [run_in_threadpool]
  ├── 取最近 N 章正文 → recent_text
  ├── assemble_writer_context(db, novel_id, recent_text)   ← 上下文装配
  ├── apply_writer_context_budget(writer_ctx)              ← token 预算裁剪
  ├── format_world_context_for_prompt(writer_ctx)          ← 渲染为文本
  └── extract_narrative_constraints(writer_ctx)            ← 提取叙事约束
  │
  ▼
continue_novel / continue_novel_stream (generator.py)
  │
  ▼
_build_continuation_prompt (generator.py:175)
  └── world_context 塞入 <world_knowledge>...</world_knowledge>
  │
  ▼
LLM API call → 生成 Continuation（临时表）

[用户接受续写]
  │
  ▼
POST /novels/{novel_id}/chapters                        ← 接受正文 = 创建章节
  ├── 同步事务：total_chapters++ / 标记窗口索引过期 / 入队重建任务
  └── BackgroundTasks：异步重建窗口索引
```

关键边界：

- `Continuation` 表是**临时生成结果**，`Chapter` 表是**正式章节**。两者无自动转换，用户"接受"续写即调用 `POST /chapters` 把续写 content 作为新章节提交。
- `Continuation.rating` 字段与 `RatingRequest` schema 已定义但**当前无接口写入**，属预留未实现。

## 2. run_in_threadpool 的作用

`_prepare_continuation_context` 内部是同步 DB 查询 + Aho-Corasick 扫描，全是阻塞代码。直接在 `async def` 端点里调用会卡住事件循环。

`run_in_threadpool`（`starlette.concurrency`）把同步函数提交到线程池：

- 调用方 `await` 等待结果，期间事件循环不阻塞，可处理其他请求。
- 线程执行完后结果通过 future 传回，事件循环恢复当前协程。

项目用 SQLAlchemy 同步 `Session`，未改用 `AsyncSession`，`run_in_threadpool` 是最小侵入的适配方案——同步代码不动，调用时包一层线程池调度。

## 3. 上下文装配：assemble_writer_context

位置：`app/core/context_assembly.py:377`。职责：在 LLM 续写前，自动筛选章节中提及的世界实体/关系/系统，注入 prompt 的 `<world_knowledge>` 标签。

### 3.1 内部步骤

1. **实体识别**（`_find_relevant_entities`，L106）：Aho-Corasick 关键词扫描章节文本，找出哪些 `confirmed` 实体被提及。
2. **实体过滤**：只返回被提及的实体，按匹配次数降序排列。
3. **关系过滤**：仅保留两端实体都在 `relevant_ids` 中的关系。
4. **系统注入**：所有 `confirmed + visibility=active + display_type != outline` 的系统无条件注入。
5. **可见性过滤**：`hidden` 直接排除，`reference` 保留（budget 裁剪时优先丢弃）。

### 3.2 实体识别是代码匹配，不是 LLM 语义识别

`_find_relevant_entities`（L106-186）用 Aho-Corasick 自动机做关键词扫描：

```python
# L139-143 构建自动机
automaton = ahocorasick.Automaton()
for keyword, entity_id in keyword_to_entity_id.items():
    automaton.add_word(keyword, (int(entity_id), keyword, ...))
automaton.make_automaton()

# L146-152 扫描文本
for end_idx, (entity_id, keyword, display_keyword) in automaton.iter(text):
    ...
```

关键词来源是实体的 `name` 和 `aliases` 字段（`_iter_entity_keywords`，L54-58），归一化是纯字符串变换（NFKC + casefold，`language_policy.py:91-92`），不是语义 embedding。

| 维度 | 代码匹配（当前） | LLM 语义识别 |
|------|----------------|-------------|
| 指代消解 | 不支持（"她"/"那个人"不命中） | 可识别 |
| 同义词/近义词 | 不支持（必须精确匹配 name/alias） | 可识别 |
| 歧义关键词 | 直接禁用（两实体同名） | 可凭上下文消歧 |
| 准确率 | 零幻觉，匹配即命中 | 有幻觉风险 |
| 延迟 | 微秒级 | 秒级 |
| 成本 | 零 | 每次 LLM 调用 |

当前设计是故意的：MVP 阶段用确定性匹配保证零幻觉，代价是召回率受限。关系更直接——`assemble_writer_context` 不识别关系，只把两端都在 `relevant_ids` 中的已有关系捞出（L432-441），关系存在性由用户手动维护。

### 3.3 _find_relevant_entities 的噪声控制

- **歧义关键词禁用**（`_build_keyword_index`，L61-103）：归一化后映射到多个实体的关键词不参与匹配，宁可漏匹配不可错匹配。
- **最长匹配优先**（L163-174）：按 `(start 升序, 长度降序)` 排序后贪心过滤，`end <= max_end` 的匹配被丢弃，避免 "张" 吞掉 "张三"。
- **词边界过滤**（`match_has_word_boundaries`，`language_policy.py:97-106`）：西文检查前后是否单词边界，CJK 始终返回 True。

### 3.4 token 预算裁剪

`apply_writer_context_budget`（L295）在超预算时按确定性顺序裁剪：

1. 丢弃 `reference` 关系
2. 丢弃 `reference` 属性
3. 从尾部丢弃实体（并清理悬空关系）

预算用字符数启发式估算（`_estimate_writer_context_tokens`，L233），非精确 tokenizer，因为 100k 预算是安全熔断不需要精度。

## 4. 接受正文：POST /novels/{id}/chapters 的后置处理

用户接受续写 = 调用 `POST /novels/{novel_id}/chapters`（`novels.py:683`）创建章节。后置处理分两层。

### 4.1 同步事务内（commit 前）

```python
novel.total_chapters += 1
target_revision = mark_window_index_inputs_changed(novel)   # 标记索引过期
enqueue_window_index_rebuild_job(db, novel_id, target_revision)  # 入队任务记录
db.commit()
```

- `mark_window_index_inputs_changed`（`indexing/lifecycle.py:64`）：`window_index_revision += 1`，清空旧索引，`status = STALE/MISSING`。
- `enqueue_window_index_rebuild_job`：向 `derived_asset_jobs` 表 upsert 一条 `QUEUED` 记录，**只登记不执行**。

### 4.2 后台异步（响应返回后）

```python
_schedule_window_index_rebuild(background_tasks, db=db, novel_id=novel_id)
```

`_schedule_window_index_rebuild`（`novels.py:151`）用 FastAPI `BackgroundTasks` 注册 `run_window_index_rebuild_for_latest_revision`，HTTP 响应返回后在同进程内执行：

1. 新 session 重新解析 revision 并刷新任务记录
2. `run_derived_asset_job_until_idle` 循环 claim 任务 → `adapter.build` → finalize

### 4.3 关键区分：enqueue 不触发执行

执行由 `BackgroundTasks` 触发，**不依赖** enqueue 写入的 DB 记录。即使不写记录，`run_derived_asset_job_until_idle` 也会直接构建。DB 记录的作用是：

1. 任务队列载体（claim/lease/重试依赖它）
2. 崩溃恢复（记录持久化，重启后不丢）
3. 状态查询（前端可查进度）

若只 enqueue 而不注册 BackgroundTasks，任务记录会停在 `QUEUED` 永不执行——除非后续请求的 BackgroundTasks 顺带领走。

### 4.4 窗口索引的用途

`window_index` 是为续写上下文检索预计算的实体-章节位置索引：记录每个实体在哪些章节的哪些文本窗口出现过。构建耗时（扫描全部章节文本），故章节增删改后异步重建，不阻塞创建接口响应。

## 5. 派生资产任务框架：DerivedAssetJob

位置：`app/core/derived_assets/jobs.py`。`window_index` 是其第一个具体实现，框架为扩展而设计。

### 5.1 Adapter 模式

框架核心（enqueue/claim/run_until_idle/lease/重试）与具体任务解耦，通过 `DerivedAssetJobAdapter` Protocol 接入：

```python
class DerivedAssetJobAdapter(Protocol):
    asset_kind: str
    def build(self, *, novel_id, target_revision, session_factory, settings) -> Any: ...
    def persist_success(self, *, db, job, target_revision, build_output) -> DerivedAssetPersistResult: ...
    def persist_failure(self, *, db, job, target_revision, error) -> bool: ...
    def sanitize_error(self, exc: Exception) -> str: ...
```

DB 层用 `(novel_id, asset_kind)` 唯一键，不同 `asset_kind` 互不干扰，各自排队/claim/执行。`asset_kind` 是普通字符串字段，无需建表/迁移即可新增类型。

### 5.2 框架内置能力（扩展时免费获得）

| 能力 | 说明 |
|------|------|
| 任务持久化 | 崩溃不丢任务 |
| 乐观锁/版本控制 | `target_revision` + `persist_success` 检查，防旧结果覆盖新数据 |
| Lease 抢占 | 多 worker 不重复执行 |
| Stale 任务回收 | 卡住的任务可被重新领取 |
| 失败处理 | 错误脱敏后落库 |
| 循环直到空闲 | 一次触发清理积压任务 |
| 状态快照 | `inspect_derived_asset_job(s)` 供前端查询 |

### 5.3 扩展新任务的步骤

以新增"角色关系图谱构建"为例：

1. **定义 asset_kind 常量**：`DERIVED_ASSET_KIND_RELATIONSHIP_GRAPH = "relationship_graph"`
2. **实现 Adapter**：参照 `_WindowIndexJobAdapter`（`lifecycle.py:222`）实现 4 个方法。
3. **Novel 模型加状态字段**：参照 `window_index_revision` / `window_index_built_revision` / `window_index_status`。
4. **触发点 enqueue + 注册 BackgroundTasks**：参照 `novels.py:713-741`。
5. **查询接口**（可选）：`inspect_derived_asset_job(..., asset_kind=...)`。

### 5.4 扩展约束

1. `asset_kind` 全局唯一，冲突会导致任务互相覆盖。
2. `build` 必须自建 session（`session_factory()`），不能复用请求 session。
3. `persist_success` 必须做 revision 检查：构建耗时长，期间可能有新变更，`current_revision > target_revision` 时返回 `superseded`。
4. `build` 应避免重资源路径：后台任务跑在 web 进程内，`window_index` 特意用纯 Python matcher 而非 native automaton（`lifecycle.py:251-254` 注释），避免崩溃服务器。新任务若 CPU/内存密集需同样谨慎。
5. **无独立 worker 进程**：执行依赖 `BackgroundTasks`（请求触发），框架不提供主动调度。新任务若需定时/主动调度，需自行加 startup hook 或外部 cron。

## 6. 关键文件

| 文件 | 职责 |
|------|------|
| `app/api/novels.py` | `/continue`、`/chapters` 端点；`_prepare_continuation_context`、`_schedule_window_index_rebuild` |
| `app/core/context_assembly.py` | `assemble_writer_context`、`_find_relevant_entities`、`apply_writer_context_budget` |
| `app/core/continuation_text.py` | `format_world_context_for_prompt`、`extract_narrative_constraints` |
| `app/core/generator.py` | `_build_continuation_prompt`、`continue_novel` |
| `app/language_policy.py` | `LanguagePolicy`、`normalize_for_matching`、`match_has_word_boundaries` |
| `app/core/derived_assets/jobs.py` | `DerivedAssetJobAdapter` Protocol、`enqueue/claim/run_until_idle` 通用调度 |
| `app/core/indexing/lifecycle.py` | `_WindowIndexJobAdapter`、`mark_window_index_*` 状态机 |
| `app/core/indexing/builder.py` | `build_window_index` 滑动窗口 + AC 自动机匹配 |
