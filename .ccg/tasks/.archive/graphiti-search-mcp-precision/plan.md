# Graphiti 检索按 MCP 方式提精度 — Implementation Plan

> Change ID: `graphiti-search-mcp-precision`  
> Strategy: `optimize-measure`  
> Branch: `feat/copilot-graphiti-read-source`  
> 对照：Graphiti MCP `search_nodes` / `search_memory_facts` + recipe 选择  
> Codex 审查：`APPROVE_WITH_CHANGES`（session `019f685d-5148-7fd1-811e-04e3c44c6683`）→ **本版已闭合 Critical/Warning**

## 0. 目标 / 非目标 / 对齐范围

### 目标
1. 检索 **精度↑（噪声↓）**，相关内容 **可召回**（有 recall guard，非无脑 lexical 全杀）。
2. **服务层 / 网关层** 能力对齐 MCP 检索形态：
   - 节点 / 事实 **分 recipe**（NODE_* / EDGE_*）
   - **有 `center_node_uuid` → distance recipe**
   - 支持 **`node_labels` / `edge_types` / 尊重小 limit**
3. find 包装层：分通道 top-k、去掉「弱命中强制保活」、**边端点 hydrate 后再过滤**。
4. 可度量：recipe 契约单测 + 标注金样 precision/recall（非循环 term 指标）。

### 对齐范围声明（Codex scope）
| 层级 | 本任务是否对齐 MCP |
|------|-------------------|
| `GraphitiService.search` recipe + filter + center | **是**（能力对齐） |
| `CopilotGraphReadGateway` search_nodes / search_facts | **是** |
| Copilot `find` **tool schema** 暴露 mode/center/types | **否（本阶段）** — 内部 dual；schema 仅文案引导短 query |
| 默认 5+5 top-k | **本产品策略**，非 MCP 默认 `max_nodes/facts=10` 的字面 parity |

### 非目标
- 不换图引擎；不默认 cross_encoder / MMR。
- 不暴露统一「confidence > 0.5」业务分。
- 不删除 `list_neighborhood` / get_by_uuid（distance 是 **邻近重排**，不是精确一跳遍历；一跳仍用 neighborhood）。
- 不改前端 UI；prompting 仅同步工具指引。
- `_batch_search`：**显式** `mode="combined"`，不改 writer-context 检索形态。

---

## 1. 基线度量（optimize-measure）

### 指标（修订：禁止循环 M2）
| 指标 | 定义 | 测量方式 |
|------|------|----------|
| **M1 pack 数** | find world_rows 返回 packs 条数 | 固定 mock SearchResults 或 live |
| **M2′ 标注噪声比** | 在 **人工标注** 的「应保留 / 应丢弃」集合上，误保留比例 | 多 query 金样表（中/英、专名、关系端点、可选语义近邻） |
| **M3 召回** | 金样 uuid（实体/边）是否仍在结果中 | live `novel_1`+`虎啸` 等；mock 注入金样 |
| **M4 契约** | recipe **结构**（node/edge config 有无）+ `group_ids` + filter 转发 | unit mock；**不用** recipe 对象 identity |
| **M5 成本** | dual 时 `search_` 调用次数（期望 2）与可选 wall time | mock call count；可选 live 计时 |

### 基线记录
- 实现前：写 `baseline.md`（至少 mock 路径 M1/M4/M5；有 .env 时补 M3 live）。
- 实现后：同协议复测；M2′ 需金样表至少 3 条 query。

### 金样表示例（实现时落 `tests/.../fixtures` 或 plan 附件）
| query | 必须命中（uuid/name） | 可接受语义近邻 | 应尽量不进 top |
|-------|----------------------|----------------|----------------|
| 虎啸 | 虎啸 entity uuid | 白虎岭（可选 fallback 槽） | 无关 Skill/旁支边 |
| （关系端点） | 边 uuid + 端点名 | — | 无 fact/name 命中的远边 |

---

## 2. 架构

```text
find(world_rows, query)  # schema 暂不暴露 mode/center
  │
  ├─ empty query → 保持现状：catalog 实体 + relationships=[]  （compat）
  │
  └─ non-empty → dual（产品策略）:
        Gateway.search_nodes(q, node_limit, entity_types?, center?)
          → Service.search(mode="node", num_results=node_limit, ...)
          → NODE_HYBRID_SEARCH_RRF | NODE_HYBRID_SEARCH_NODE_DISTANCE
        Gateway.search_facts(q, edge_limit, edge_types?, center?)
          → Service.search(mode="edge", num_results=edge_limit, ...)
          → EDGE_HYBRID_SEARCH_RRF | EDGE_HYBRID_SEARCH_NODE_DISTANCE
        → [并行 asyncio.gather；任一路 Graphiti 失败 → 整体 CopilotGraphError]
        → hydrate missing edge endpoints (bulk)
        → rank + recall_guard filter + per-channel cap
        → EvidencePacks

read(uuid) / list_neighborhood(center)   # 精读 / 精确一跳（已有）
```

### Recipe 选择表（Service）— 钉死
| mode | center_node_uuid | recipe |
|------|------------------|--------|
| `node` | 无 / 空 | `NODE_HYBRID_SEARCH_RRF` |
| `node` | 非空 | `NODE_HYBRID_SEARCH_NODE_DISTANCE` |
| `edge` | 无 / 空 | `EDGE_HYBRID_SEARCH_RRF` |
| `edge` | 非空 | `EDGE_HYBRID_SEARCH_NODE_DISTANCE` |
| `combined` | 任意（忽略 center 对 recipe 的切换，或仍传入 center 若底层支持） | `COMBINED_HYBRID_SEARCH_RRF` |
| 非法 mode | — | **显式 ValueError / GraphitiServiceError**，禁止静默 combined |

`node_labels` / `edge_types` → `SearchFilters`（现有逻辑保留）。

### Limit 政策 — 钉死（Codex compat）
| 调用方 | 规则 |
|--------|------|
| `mode=node` 或 `edge` | `config.limit = clamp(int(num_results), 1, 50)`，**不** floor 到 10 |
| `mode=combined` | `config.limit = clamp(max(int(num_results), 10), 10, 50)`（保留 batch 软下限） |
| `_batch_search` | **显式** `mode="combined"`，`num_results=max(top_k, 10)` |
| Gateway dual | `node_limit = min(limit, 5)`，`edge_limit = min(limit, 5)`（产品 5+5；**overfetch**：service 侧各取 `min(limit, 5) * OVERFETCH`，见 §3.3） |
| OVERFETCH | 常量 `GRAPH_SEARCH_OVERFETCH = 2` → service 请求 `min(50, channel_limit * 2)`，打包前再 cap 到 5 |

---

## 3. 分层改动

### 3.1 `app/core/graphiti/service.py` — `search`
**改**
- 增加 **keyword-only** `mode: Literal["node","edge","combined"] = "combined"`。
- `pick_recipe(mode, center_node_uuid)` 单函数；非法 mode 抛错。
- **`config = recipe.model_copy(deep=True)`** 后设 `config.limit`（防污染全局 recipe）。
- Limit 按 §2 表执行。
- docstring 标明：能力对齐 MCP；combined 为兼容默认。

**兼容**
- 所有现有 `search(...)` 调用不传 mode → combined。
- `_batch_search` **改为显式** `mode="combined"`（契约写死，不靠默认隐式）。

### 3.2 `app/core/copilot/graph_read.py` — Gateway
**改**
- 新增：
  - `search_nodes(query, limit, *, entity_types=None, center_uuid=None)`
  - `search_facts(query, limit, *, edge_types=None, center_uuid=None)`
- 保留 `search(query, limit)` **dual**：
  1. **空 query**：`list_entities(limit)` + `relationships=[]`（**必须保留**，加兼容测试）。
  2. **非空**：`asyncio.gather(search_nodes, search_facts)`，limit 按 dual 政策；失败语义 **all-or-error**（任一路 `CopilotGraphError` 上抛，不半套结果）。
- 日志：`source=graphiti mode=node|edge center=... count=...`

### 3.3 `app/core/copilot/research_tools.py` — find 包装
**常量**
- `MAX_GRAPH_ENTITY_PACKS = 5`
- `MAX_GRAPH_REL_PACKS = 5`
- `GRAPH_SEARCH_OVERFETCH = 2`
- `MAX_SEMANTIC_FALLBACK_ENTITIES = 2`（无 lexical 命中时保留的语义槽）
- `MAX_SEMANTIC_FALLBACK_RELS = 2`

**`_find_from_world_rows` 流程（钉死）**
1. `ents, rels = await gateway.search(q, limit=MAX_EVIDENCE_PACKS)`（dual + overfetch 在 gateway/service 内完成，或 find 传更大 limit）。
2. **Hydrate 边端点（Critical）**  
   - 收集 rel 的 `source_id`/`target_id` 中不在 `ents` 的 uuid。  
   - 有界 bulk：`get_entity` 并发（上限 N，如 20）或 service 增加 `get_nodes_by_uuids`（若已有 Neo4j 批量则用之；否则 gather get_node）。  
   - 合并进 name 字典，**禁止**仅用 `#uuid` 做 lexical 判断（除非 hydrate 失败）。
3. **Rank**（稳定序）  
   - entity：`exact normalized name` > `name 含 term` > Graphiti 原序。  
   - rel：`fact/label 含 term` 或 `端点 name 含 term` > 原序。
4. **Recall guard（替换「无 term 全丢」）**  
   - 若 `query_terms` **非空**：  
     - **主集**：lexical hit（name/aliases/description 或 fact/label/端点名）→ 优先进入 cap。  
     - **fallback 槽**：lexical 未命中但排在 Graphiti 前列的结果，实体最多 2、边最多 2，避免语义全灭。  
   - 若 `query_terms` **为空**（分词失败）：不按 term drop；按 Graphiti 序 + name 非空取 top-k（并尽量对 query 原文做 substring 命中 boost）。  
   - **删除**「无 match 仍 `match_terms = entity.name` 强制保活」旧逻辑。
5. Systems：仍 RDB keyword；计入总 `MAX_EVIDENCE_PACKS`。
6. 总 packs `dedupe` 后 `[:MAX_EVIDENCE_PACKS]`。

**Schema / prompting**
- find schema：**本阶段不扩** mode/center/types；description 强调短专名 + world_rows。
- prompting：先专名 find → `read(uuid)` → 关系短句 find；写明 distance ≠ neighborhood。

### 3.4 精确路径（不重写）
- `get_entity` / `get_relationship` / `list_neighborhood` 保持。
- center 二次检索：会话已有 focus uuid 时，后续可传 center（Gateway API 具备；find 本阶段可不自动推断，避免错误 center）。

---

## 4. 伪码

```text
# service.search(*, mode="combined", center_node_uuid=None, ...)
if mode not in {node, edge, combined}: raise
recipe = pick_recipe(mode, center_node_uuid)
config = recipe.model_copy(deep=True)
config.limit = limit_for(mode, num_results)  # §2 表
return await graphiti.search_(..., config=config, search_filter=..., center_node_uuid=center)

# gateway.search dual
if not query.strip():
  return list_entities(limit), []
node_lim = min(limit, 5) * OVERFETCH
edge_lim = min(limit, 5) * OVERFETCH
nodes, facts = await gather(
  search_nodes(q, node_lim, ...),
  search_facts(q, edge_lim, ...),
)  # any error → raise
return nodes, facts

# pack
names = {e.id: e for e in ents}
missing = endpoints(rels) - names
names |= await bulk_get_entities(missing)  # Critical hydrate
ents_ranked = rank_entities(ents, query, terms)
rels_ranked = rank_rels(rels, query, terms, names)
ents_kept = take_with_recall_guard(ents_ranked, terms, cap=5, fallback=2)
rels_kept = take_with_recall_guard(rels_ranked, terms, cap=5, fallback=2, names=names)
→ packs
```

---

## 5. 测试计划（扩展矩阵）

### Service（`tests/graphiti/test_graphiti_service.py`）
- [ ] 默认 / 显式 `combined` → combined recipe 结构 + limit floor 10  
- [ ] `mode=node` 无 center → NODE RRF 结构；limit=3 → config.limit==3  
- [ ] `mode=edge` + center → EDGE NODE_DISTANCE 结构  
- [ ] `mode=node` + center → NODE NODE_DISTANCE  
- [ ] filters 转发 node_labels / edge_types  
- [ ] 非法 mode → 抛错  
- [ ] `_batch_search` 调用含 `mode="combined"`（mock spy）

### Gateway / find（`tests/copilot/test_graph_read.py`）
- [ ] 空 query → catalog + rels=[]  
- [ ] dual 调用 node+edge 两次（mock service）  
- [ ] gather 一路失败 → CopilotGraphError  
- [ ] hydrate：边端点不在 node 结果中仍可按端点名 lexical 命中  
- [ ] lexical hit 优先；fallback 槽数量上限  
- [ ] 强制保活逻辑已删除（无 match 且超出 fallback 不进 pack）  
- [ ] exact name 稳定序  
- [ ] per-channel cap 5+5  

### Live（可选 network）
- [ ] novel_1 + 虎啸：M3 金样命中；M1 ≤ 基线；标注噪声不升  

### 回归
- `tests/copilot/test_graph_read.py`  
- `tests/graphiti/test_graphiti_service.py -k search`  
- 默认 CI 不跑 network  

---

## 6. 风险与回滚

| 风险 | 缓解 |
|------|------|
| dual 延迟 / 双 embed | gather 并行；overfetch 有界；M5 记调用次数 |
| lexical 过严降召回 | recall guard + fallback 槽；金样 M3 |
| hydrate 放大 Neo4j QPS | 缺端点 uuid 去重 + 上限 20 |
| batch 被误伤 | 显式 combined + 单测 spy |
| recipe 单例污染 | **deep=True** 必测 |
| distance ≠ 一跳 | 文档 + 仍用 list_neighborhood |

回滚：单 commit 恢复 combined-only + 旧打包。

---

## 7. 执行切分

| Step | 内容 | 验证 |
|------|------|------|
| S0 | 写 baseline.md（M1/M4/M5；可选 live M3） | 文件落地 |
| S1 | Service mode/recipe/limit + batch 显式 combined | pytest graphiti search |
| S2 | Gateway nodes/facts/dual/empty/gather | pytest test_graph_read |
| S3 | hydrate + recall_guard + top-k 打包 | pytest test_graph_read |
| S4 | prompting 微调 | diff review |
| S5 | 可选 live + script `--mode` | network |
| S6 | history + task 状态 | 文档 |

---

## 8. Codex 闭合对照

| Codex 要求 | 本 plan |
|------------|---------|
| 边端点 bulk hydrate | §3.3 步骤 2；测试 hydrate |
| 非无条件 lexical drop | §3.3 recall guard + fallback |
| 非循环 M2 | §1 M2′ 标注噪声 |
| MCP 范围澄清 | §0 对齐范围表；5+5 产品策略 |
| 空 query catalog | §2 / §3.2 / 测试 |
| limit + batch 显式 combined | §2 limit 表；§3.1 |
| 测试矩阵 | §5 扩展 |
| deep copy | §3.1 |
| dual 并行与失败语义 | §3.2 all-or-error gather |

---

## 9. 执行模式（编码前 HARD STOP）

1. 本会话 Claude 直接改  
2. Codex 协作实现 + 本会话收口测试  
3. Agent Teams 分文件（service / gateway+tools / tests）  

未选择前不写业务代码。
