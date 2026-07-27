# Backend Review

## 审查范围
- **变更文件**: `app/schemas.py`, `app/core/graphiti/service.py`, `app/api/world.py`, `app/core/copilot/graph_read.py` + 相关 tests
- **对照**: `backend-design.md` §2–§6、`plan.md` §5–§7、P0 矩阵
- **角色**: 只读审查，未改产品代码、未 commit

---

## Critical
（无）

产品主路径契约与实现一致：envelope、固定 50、keyset、cursor 指纹、点读、Copilot 循环分页均落地。

---

## Warning

### [W-1] [错误映射] `get_graphiti_service()` 在 try 外，禁用/未就绪时落到 500 而非 503
- **文件**: `app/api/world.py:614-635`、`659-666`
- **描述**: `list_graph_catalog_ep` / `get_graph_entity_ep` 只捕获 service 调用中的 `GraphitiServiceError`；`get_graphiti_service()` 在 `graphiti_enabled=False` 时会直接抛 `GraphitiServiceError`，未进入 503/`graph_unavailable` 映射。
- **修复建议**: 将 `get_graphiti_service()` 放入 try，与调用一并捕获 `GraphitiServiceError` → 503。

### [W-2] [契约] `_map_graph_node` 未按已知标签清单推导 entity_type
- **文件**: `app/api/world.py:185-191`
- **描述**: 设计要求优先 `raw["entity_type"]`，否则按 `KNOWN_ENTITY_TYPES` 从 labels 推导，无匹配 → `Other`。点读路径 `get_node_by_uuid` 不返回 `entity_type`，会受 labels 序抖动影响。
- **修复建议**: 复用 `KNOWN_ENTITY_TYPES` 推导。

### [W-3] [测试] Live 契约未适配 envelope / 分页语义
- **文件**: `tests/copilot/test_graph_read_live.py:326-333`
- **描述**: 仍按裸数组遍历 `resp.json()`；`list_entities(500)` 与单页 catalog（≤50）全集比对在大图上错误。
- **修复建议**: 读 `body["items"]`；第一页或翻页后比对。

### [W-4] [测试 P0] 点读 503 / 跨 group 404 缺自动化
- **文件**: `tests/api/test_world_graph.py`
- **修复建议**: 增补 `test_graph_entity_service_error_503`、跨 group 404。

### [W-5] [测试 P0] 章节数值序仅靠 mock 行
- **描述**: 无对 `max(CASE WHEN name =~ '^[0-9]+$' ...)` 的集成断言。
- **修复建议**: network 套件小图 seed 验证 10>9 / 非数字 / 无 MENTIONS。

---

## Info

### [I-1] catalog/entity 的 503 映射已比 nodes/edges/seed 更完整
### [I-2] Copilot `list_entities` 实现与设计对齐
### [I-3] Cursor codec / keyset / HTTP 契约主体正确
### [I-4] 503 响应不泄露驱动细节
### [I-5] 前端仍消费裸数组（联调风险，前端工蚁处理中）

---

## 验收清单对照

| 项 | 结果 |
|----|------|
| API envelope / 无 limit / page_size=50 / cursor·q·entity_type | PASS |
| keyset: episode_sort_key DESC + uuid ASC；无 Episodic → -1；MENTIONS | PASS |
| cursor v/g/f；过滤变更 422 | PASS |
| 点读 200/404/422；跨 group → not found | PASS（实现）；跨 group 测试缺 |
| Copilot list_entities 签名/循环/去重/limit≤0 | PASS |
| CursorError→422、ServiceError→503 | 部分：调用路径 PASS；service 获取路径 → W-1 |
| 测试 P0 | 主体覆盖；live envelope / 点读 503 / 真序 → W-3..W-5 |

---

## Verdict: PASS

- **Critical**: 0
- **Warning**: 5
- **Info**: 5
- **总体**: 后端产品实现达到设计主契约，可进入联调；建议合入前修 W-1/W-2，并修 live 测试 W-3。
