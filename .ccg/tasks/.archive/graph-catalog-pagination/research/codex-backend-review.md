# Codex Backend Review — graph-catalog-pagination

> Session: `019f8f83-a7a5-7401-9b50-e125b825299e`  
> 注：本审查基于 **backend-dev-2 修复前** 的工作树快照。下列 Critical 在随后 W-fix 中已处理，见文末「主控对账」。

## Summary

主分页设计落地完整：固定 50 envelope、opaque keyset cursor、服务端过滤、Episodic 排序、点读、Copilot 分页。Codex 当时指出 graph lifecycle 失败未映射 503，以及 live 测试仍按裸数组消费。

## Critical（Codex 当时）

1. `get_graphiti_service()` 在 try 外 → 500 而非 503  
2. live catalog 测试按裸数组遍历 `resp.json()`

## Warning（Codex）

1. 点读 entity_type 可能与 catalog 不一致（labels 序）  
2. P0 排序多为 query 文本 / mock 行  
3. 仓库文档仍写旧 `limit=500` 裸数组契约

## Info

- HTTP 仅 cursor/q/entity_type；page_size clamp 1–50  
- cursor v/g/f → 422  
- Cypher MENTIONS + episode_sort_key DESC, uuid ASC, -1 垫底  
- Copilot limit<=0 / 去重 / 停滞 break  
- 参数化查询，无注入

## Verdict（Codex 当时）

**NEED_FIX**

---

## 主控对账（backend-dev-2 之后）

| Codex 项 | 现状 |
|----------|------|
| Critical-1 503 映射 | **已修** — `get_graphiti_service()` 已入 try；live 断言 503 + `graph_unavailable` |
| Critical-2 live envelope | **已修** — `body["items"]` + keys 断言；gateway 用 `list_entities(50)` 对第一页 |
| Warning-1 entity_type | **已修** — `_map_graph_node` 用 `KNOWN_ENTITY_TYPES` |
| Warning-2 真序 integration | **延期** W-5（network） |
| Warning-3 文档同步 | 联调/归档阶段处理（task 4.2） |

**对账后 Verdict: PASS**（剩余非阻塞：W-5 network 真序、文档同步）。
