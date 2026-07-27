# Backend Test Matrix (Codex)

> Source: Codex tester session 019f8ee4-fe15-79d1-89fd-475842212ae9

### A. 测试分层与文件建议

| 层 | 建议文件 | 覆盖重点 |
|---|---|---|
| Unit | `tests/graphiti/test_graph_catalog_pagination.py` | cursor 编解码、过滤指纹、分页边界、排序键、行映射、page size |
| API | `tests/api/test_world_graph.py` | catalog envelope、查询参数校验、错误映射、点读接口、鉴权/小说边界 |
| Integration | `tests/graphiti/test_graph_catalog_live.py` | Neo4j `MENTIONS` 关系、真实 Cypher 排序、跨页完整性 |
| Copilot | `tests/copilot/test_graph_read.py` | `list_entities(limit)` 分页循环、去重、截断、异常和死循环保护 |
| Fixtures | `tests/graphiti/conftest.py` 或各文件内 fixture | mock driver/session、最小 Episodic-Entity 图、分页结果 stub |

### B. 用例表

| ID | 层(unit/api/integration/copilot) | 模块/函数 | 场景 | 前置数据 | 步骤 | 期望断言 | 优先级(P0/P1/P2) | 自动化(是/手测) |
|---|---|---|---|---|---|---|---|---|
| TC-BE-001 | unit | `_encode_catalog_cursor` | 编码标准游标 | group=`novel_1`、filter 指纹、episode=10、uuid=`u1` | 调用编码 | 返回 URL-safe Base64 字符串；可被解码 | P0 | 是 |
| TC-BE-002 | unit | `_decode_catalog_cursor` | 编解码往返 | 合法 cursor payload | encode 后 decode | `v/g/f/e/u` 与原值一致 | P0 | 是 |
| TC-BE-003 | unit | `_decode_catalog_cursor` | 缺少字段 | payload 缺少 `u` | 调用 decode | 抛 `GraphCatalogCursorError` | P0 | 是 |
| TC-BE-004 | unit | `_decode_catalog_cursor` | 版本不支持 | `v=2` | 调用 decode | 抛 cursor 错误，不进入查询 | P0 | 是 |
| TC-BE-005 | unit | `_decode_catalog_cursor` | Base64/JSON 损坏 | 随机字符串、错误 padding、非 JSON | 调用 decode | 统一抛 cursor 错误 | P0 | 是 |
| TC-BE-006 | unit | `_decode_catalog_cursor` | group 不匹配 | cursor 属于 `novel_1`，请求 `novel_2` | 调用 decode | 抛 cursor 错误 | P0 | 是 |
| TC-BE-007 | unit | `_decode_catalog_cursor` | q 过滤指纹不匹配 | cursor 使用 `q=alice`，请求 `q=bob` | 调用 decode | 抛 cursor 错误 | P0 | 是 |
| TC-BE-008 | unit | `_decode_catalog_cursor` | entity_type 指纹不匹配 | cursor 使用 `Character`，请求 `Faction` | 调用 decode | 抛 cursor 错误 | P0 | 是 |
| TC-BE-009 | unit | filter normalization | 过滤值规范化 | q 前后空格、大小写；type 前后空格 | 计算指纹 | 规范化后等价过滤产生相同指纹 | P1 | 是 |
| TC-BE-010 | unit | filter normalization | q/type 变化生成新指纹 | q 或 entity_type 任一变化 | 计算指纹 | 指纹不同 | P0 | 是 |
| TC-BE-011 | unit | `list_graph_catalog` | 空图 | driver 返回空 rows | 调用首屏查询 | `items=[]`、`has_more=False`、`next_cursor=None` | P0 | 是 |
| TC-BE-012 | unit | `list_graph_catalog` | 少于 50 条 | 返回 1 或 49 条 | 调用查询 | 返回全部；不生成 next cursor | P0 | 是 |
| TC-BE-013 | unit | `list_graph_catalog` | 恰好 50 条 | 返回 50 条 | 调用查询 | 返回 50 条；`has_more=False`；无 next cursor | P0 | 是 |
| TC-BE-014 | unit | `list_graph_catalog` | 51 条分页判定 | 返回 51 条 | 调用查询 | 仅返回前 50 条；`has_more=True`；cursor 指向第 50 条 | P0 | 是 |
| TC-BE-015 | unit | `list_graph_catalog` | 100 条两页遍历 | mock 两次查询并使用 next cursor | 连续请求两页 | 两页 UUID 无重复，第二页正确结束 | P0 | 是 |
| TC-BE-016 | unit | `list_graph_catalog` | page_size 默认值 | 不传 page_size | 调用 service | Cypher `fetch_limit=51`；业务返回最多 50 | P0 | 是 |
| TC-BE-017 | unit | `list_graph_catalog` | page_size=1 | 3 条数据 | 传 `page_size=1` | 每页最多 1 条，游标可继续 | P1 | 是 |
| TC-BE-018 | unit | `list_graph_catalog` | page_size 大于 50 | 100 条数据，传 500 | 调用 service | 实际最多 50 条；不超过硬上限 | P0 | 是 |
| TC-BE-019 | unit | `list_graph_catalog` | page_size 为 0/负数 | 传 0、-1 | 调用 service | clamp 到最小有效值；不产生空转 | P1 | 是 |
| TC-BE-020 | unit | `list_graph_catalog` | page_size 非数字 | 传字符串或不可转换对象 | 调用 service | 抛清晰参数错误或按约定 clamp；不执行错误查询 | P1 | 是 |
| TC-BE-021 | unit | `list_graph_catalog` | Episodic 章节倒序 | episode keys 10、9、2 | 查询并检查结果 | 顺序为 10、9、2 | P0 | 是 |
| TC-BE-022 | unit | `list_graph_catalog` | 同章节 UUID 升序 | 同 episode=10，UUID=`b`,`a`,`c` | 查询并检查结果 | 顺序为 `a`,`b`,`c` | P0 | 是 |
| TC-BE-023 | unit | `list_graph_catalog` | 多章节取最大值 | 同一 Entity 关联章节 3、12、7 | 查询并检查投影 | `episode_sort_key=12` | P0 | 是 |
| TC-BE-024 | unit | `list_graph_catalog` | 无 Episodic 关联 | Entity 无 `MENTIONS` | 查询并检查结果 | 收录且 `episode_sort_key=-1`，排在有效章节之后 | P0 | 是 |
| TC-BE-025 | unit | `list_graph_catalog` | 非数字 Episodic.name | name=`"chapter-9"`、空串 | 查询并检查结果 | 不作为有效章节；排序键为 -1 | P0 | 是 |
| TC-BE-026 | unit | `list_graph_catalog` | 数字章节边界 | name=`"0"`、`"0009"`、超大数字 | 查询并检查结果 | 纯数字可转换；按数值而非字符串排序 | P1 | 是 |
| TC-BE-027 | unit | `list_graph_catalog` | Entity 缺失 uuid | rows 含空 uuid/null uuid | 查询 | 空 uuid 行被过滤，不出现在 items | P0 | 是 |
| TC-BE-028 | unit | `list_graph_catalog` | Entity 缺失 name/summary/labels | 对应字段为 null | 查询 | 映射为空字符串/空列表；不抛异常 | P1 | 是 |
| TC-BE-029 | unit | `list_graph_catalog` | q 仅匹配 name | name=`Alice`，summary 含 `dragon` | q=`dragon` | 不返回该 Entity | P0 | 是 |
| TC-BE-030 | unit | `list_graph_catalog` | q 大小写与子串 | name=`Alice Moon` | q=`alice`、`Moon` | 均匹配；按约定大小写不敏感 | P0 | 是 |
| TC-BE-031 | unit | `list_graph_catalog` | q 空白/空字符串 | q=`"  "`、`""`、None | 查询 | 等价无 q 过滤，不生成错误 | P1 | 是 |
| TC-BE-032 | unit | `list_graph_catalog` | entity_type 精确匹配 | Character、character、Other | 分别传类型 | 仅精确业务类型命中，不做模糊匹配 | P0 | 是 |
| TC-BE-033 | unit | `_map_graph_node` | 优先投影 entity_type | raw 同时有 `entity_type=Character` 和多 labels | 调用映射 | 使用 raw 的 entity_type | P0 | 是 |
| TC-BE-034 | unit | `_map_graph_node` | 无投影类型时从 labels 推导 | raw 无 entity_type，含已知 label | 调用映射 | 推导正确类型 | P1 | 是 |
| TC-BE-035 | unit | `_map_graph_node` | 未知 label 映射 Other | raw labels 无已知业务类型 | 调用映射 | `entity_type=Other` | P0 | 是 |
| TC-BE-036 | unit | `list_graph_catalog` | Graphiti/Neo4j 异常 | `session.run` 或 `result.data` 抛异常 | 调用 service | 转换为 `GraphitiServiceError`，不泄露驱动细节 | P0 | 是 |
| TC-BE-037 | api | `list_graph_catalog_ep` | 标准 envelope | service 返回 2 条 page result | GET catalog | HTTP 200；顶层为对象，含 `items/next_cursor/has_more` | P0 | 是 |
| TC-BE-038 | api | `list_graph_catalog_ep` | items 数量上限 | service 返回 50 条 | GET catalog | 响应 items≤50 | P0 | 是 |
| TC-BE-039 | api | `list_graph_catalog_ep` | 不暴露 limit 参数 | 请求不带 limit | GET catalog | service 使用固定 50，不传客户端 limit | P0 | 是 |
| TC-BE-040 | api | `list_graph_catalog_ep` | 客户端附带 limit | `?limit=500` | GET catalog | 不允许放大；仍最多 50，service 固定 page size | P0 | 是 |
| TC-BE-041 | api | `list_graph_catalog_ep` | 空页终止信号 | service 返回空 page | GET catalog | 200、`items=[]`、`has_more=false`、`next_cursor=null` | P0 | 是 |
| TC-BE-042 | api | `list_graph_catalog_ep` | q/type 查询透传 | q=`alice`、type=`Character` | GET catalog | service 收到规范化 q/type；响应仍为 envelope | P0 | 是 |
| TC-BE-043 | api | `list_graph_catalog_ep` | q 超长 | q 长度 101 | GET catalog | 422 validation；不调用 service | P1 | 是 |
| TC-BE-044 | api | `list_graph_catalog_ep` | entity_type 超长 | type 长度 65 | GET catalog | 422 validation；不调用 service | P1 | 是 |
| TC-BE-045 | api | `list_graph_catalog_ep` | cursor 超长 | cursor 长度 513 | GET catalog | 422 validation 或 invalid cursor；不执行图查询 | P1 | 是 |
| TC-BE-046 | api | `list_graph_catalog_ep` | 非法 cursor | 损坏、跨 group、过滤指纹不符 cursor | GET catalog | 422，错误码 `invalid_graph_catalog_cursor` | P0 | 是 |
| TC-BE-047 | api | `list_graph_catalog_ep` | 图服务故障 | service 抛 `GraphitiServiceError` | GET catalog | 503，错误码 `graph_unavailable`，不泄露异常文本 | P0 | 是 |
| TC-BE-048 | api | `list_graph_catalog_ep` | 小说不存在 | novel_id 不存在 | GET catalog | 404；不调用 Graphiti service | P0 | 是 |
| TC-BE-049 | api | `list_graph_catalog_ep` | 鉴权失败 | 覆盖 auth dependency 返回未授权 | GET catalog | 401/403，符合现有鉴权约定 | P1 | 是 |
| TC-BE-050 | api | `get_graph_entity_ep` | 点读成功 | service 返回指定 UUID Entity | GET `/graph/entities/{uuid}` | 200；映射为 `GraphEntityOut`，id 与 UUID 一致 | P0 | 是 |
| TC-BE-051 | api | `get_graph_entity_ep` | 点读不存在 | service 返回 None | GET 指定 UUID | 404，错误码 `graph_entity_not_found` | P0 | 是 |
| TC-BE-052 | api | `get_graph_entity_ep` | 非法 UUID | 空值、非法格式、过长 path 值 | GET 点读 | 422；不调用 service | P0 | 是 |
| TC-BE-053 | api | `get_graph_entity_ep` | 跨 group 访问 | UUID 存在于另一 novel group | GET 点读 | 404，不返回跨小说实体 | P0 | 是 |
| TC-BE-054 | api | `get_graph_entity_ep` | 点读图故障 | service 抛 `GraphitiServiceError` | GET 点读 | 503，错误码 `graph_unavailable` | P1 | 是 |
| TC-BE-055 | api | `get_graph_entity_ep` | 点读不依赖 catalog | catalog mock 为空，点读 service 返回实体 | 先不加载 catalog，直接 GET 点读 | 仍返回 200；未调用 catalog | P0 | 是 |
| TC-BE-056 | integration | Cypher catalog query | 真实 MENTIONS 章节排序 | Neo4j 中建立 3 个章节和 5 个 Entity | 插入图后请求首屏 | 顺序符合 episode DESC + uuid ASC | P0 | 是 |
| TC-BE-057 | integration | Cypher catalog query | 多章节关联取 max | Entity 同时 MENTIONS 章节 2、11 | 查询 catalog | 该 Entity 排序键为 11，而非最早章节 | P0 | 是 |
| TC-BE-058 | integration | Cypher catalog query | 无章节和坏章节混合 | Entity 无边、关联非数字 Episodic | 查询完整 catalog | 两类均排在有效章节之后，内部按 UUID 稳定排序 | P0 | 是 |
| TC-BE-059 | integration | Cypher catalog query | 章节 10 与 9 数值排序 | Episodic.name=`10`,`9` | 查询 catalog | 10 在 9 前，避免字符串序错误 | P0 | 是 |
| TC-BE-060 | integration | keyset traversal | 51 条跨页完整遍历 | Neo4j 写入 51 条 Entity | 循环使用 next_cursor 请求 | 收到 51 个唯一 UUID；无漏项/重复项 | P0 | 是 |
| TC-BE-061 | integration | keyset traversal | 101 条深分页 | 写入 101 条 Entity | 遍历直到 has_more=false | 每页≤50；最终 next_cursor=null；序全局单调 | P0 | 是 |
| TC-BE-062 | integration | filtered traversal | q 服务端过滤后分页 | 60 个 Entity，仅 51 个 name 命中 q | 带 q 遍历所有页 | 只返回命中项；仍按章节序分页 | P0 | 是 |
| TC-BE-063 | integration | filtered traversal | entity_type 精确过滤 | Character/Faction 混合实体 | 带 entity_type 遍历 | 仅返回精确类型；无其他类型泄漏 | P0 | 是 |
| TC-BE-064 | integration | cursor isolation | group/filter 绑定 | 两个 group、两个 q 过滤集 | 取得 group A cursor 后用于 B 或换 q | 请求均返回 422，不跨组/跨过滤串页 | P0 | 是 |
| TC-BE-065 | integration | empty graph | 空库真实查询 | group 无 Entity | 请求 catalog | 200 空 envelope，不 500 | P0 | 是 |
| TC-BE-066 | integration | point read | 未加载页实体点读 | 写入超过 50 条，目标实体位于第 2 页 | 不请求第 2 页，直接点读 | 目标实体可成功返回 | P1 | 是 |
| TC-BE-067 | integration | failure mapping | Neo4j 连接失败 | 停止/错误 graph driver | 请求 catalog 和点读 | API 均返回 503；响应不含 driver 密码/堆栈 | P0 | 是 |
| TC-BE-068 | copilot | `list_entities` | limit=0 | service 可用 | 调用 `list_entities(0)` | 返回空列表；不调用 catalog | P0 | 是 |
| TC-BE-069 | copilot | `list_entities` | limit=1 | 第一页含多个实体 | 调用 `list_entities(1)` | 只返回 1 个，保持首项排序 | P0 | 是 |
| TC-BE-070 | copilot | `list_entities` | limit=10 单页 | service 返回 10 条且无更多 | 调用 gateway | 返回 10 条；调用一次分页 service | P0 | 是 |
| TC-BE-071 | copilot | `list_entities` | limit=80 多页累积 | 第一页 50、第二页 30 | 调用 `list_entities(80)` | 调用 page_size≤50；返回 80 条，顺序保持 | P0 | 是 |
| TC-BE-072 | copilot | `list_entities` | limit 大于数据量 | 数据 55 条，limit=100 | 调用 gateway | 返回 55 条后停止，不空转 | P0 | 是 |
| TC-BE-073 | copilot | `list_entities` | 跨页 UUID 去重 | 两页边界重复同一 UUID | 调用 gateway | 返回结果 UUID 唯一；按首次出现顺序保留 | P0 | 是 |
| TC-BE-074 | copilot | `list_entities` | cursor 不推进 | mock 每次返回相同 next_cursor | 调用 gateway | 检测无进展并退出，不死循环 | P0 | 是 |
| TC-BE-075 | copilot | `list_entities` | has_more=false 提前终止 | 第一页不足 50 且无更多 | 调用 gateway | 不发第二次请求 | P0 | 是 |
| TC-BE-076 | copilot | `list_entities` | next_cursor=None 与 has_more 矛盾 | mock `has_more=true,next_cursor=None` | 调用 gateway | 安全停止或抛明确错误，不死循环 | P1 | 是 |
| TC-BE-077 | copilot | `list_entities` | service 图故障 | service 抛 `GraphitiServiceError` | 调用 gateway | 转换为 `CopilotGraphError` | P0 | 是 |
| TC-BE-078 | copilot | `list_entities` | 单页返回空列表 | 首次 page items=[]、has_more=false | 调用 gateway | 返回空列表；仅一次调用 | P0 | 是 |
| TC-BE-079 | copilot | `list_entities` | 负数 limit | 调用 `list_entities(-1)` | 调用 gateway | 按约定返回空或规范化；不得发异常分页请求 | P1 | 是 |
| TC-BE-080 | copilot | `list_entities` | 签名兼容性 | 现有调用方仅传 positional limit | 运行相关 Copilot 研究工具测试 | 不要求调用方传 cursor/page_size；业务结果不回归 | P0 | 是 |
| TC-BE-081 | copilot | `_row_to_view` | 新分页投影字段 | row 含 `entity_type/summary/episode_sort_key` | 转换为 `GraphEntityView` | 业务字段正确；忽略内部排序字段 | P1 | 是 |
| TC-BE-082 | copilot | `get_entity` | 点读未依赖 catalog | service 仅实现 `get_node_by_uuid` | 调用 `get_entity(uuid)` | 成功返回目标实体；不触发全量 catalog | P0 | 是 |
| TC-BE-083 | copilot | `get_entity` | 点读缺失 | service 返回 None | 调用 gateway | 返回 None 或既有约定错误，不降级扫描 catalog | P1 | 是 |
| TC-BE-084 | copilot | list/search integration | catalog 分页序对齐 Copilot | service 返回章节序分页数据 | 调用 list_entities 与 API 首屏/续页 | Copilot 列表顺序与 catalog 全序一致 | P1 | 是 |

### C. 边界与负面清单（漏测风险）

- 游标 token 被截断、重复 padding、非法 UTF-8、非对象 JSON、字段类型错误、负数 episode key。
- cursor 的 `group_id`、q 指纹、entity_type 指纹校验必须在 Cypher 执行前完成。
- `q` 不得匹配 summary、labels、uuid；需要覆盖大小写、前后空格和空查询。
- entity_type 必须验证精确匹配，并验证未知 label 映射 `Other`。
- 章节名必须按数值解析：`10` 应排在 `9` 前；空串、负数、浮点、混合文本需明确处理。
- Entity 同时关联多个 Episodic 时必须取最大有效章节；重复 `MENTIONS` 不得造成重复实体。
- 无 Episodic、无效 Episodic、缺少 name 的实体不能导致查询失败。
- page size 必须在 service 层再次硬限制，不能只依赖 HTTP 层；客户端传入 `limit` 不得放大结果。
- 51/101 条数据是关键分页边界；需检查每页最多 50、末页终止、全局排序单调和无重复。
- service 返回异常时 API 不得泄露 Neo4j URL、用户名、密码、Cypher 或堆栈。
- 点读必须绑定 group，防止跨小说 UUID 访问；非法 UUID 与不存在 UUID 分别验证 422/404。
- Copilot 需要覆盖空结果、重复边界、next_cursor 不推进、`has_more` 与 cursor 矛盾，防死循环。
- 并发入图允许近似一致，但客户端/Copilot 必须通过 UUID 去重；不得使用 offset 假设快照。
- 旧裸数组契约不得在后端测试中继续作为成功响应断言。

### D. Fixture / mock 数据草图（Episodic MENTIONS 最小图）

```text
group_id = "novel_1"

Episodic:
  ep_2: {name: "2", group_id: "novel_1"}
  ep_9: {name: "9", group_id: "novel_1"}
  ep_10: {name: "10", group_id: "novel_1"}
  ep_bad: {name: "chapter-x", group_id: "novel_1"}

Entity:
  a-uuid: {name: "Alice", summary: "hero", labels: ["Entity", "Character"]}
  b-uuid: {name: "Bob", summary: "dragon", labels: ["Entity", "Character"]}
  c-uuid: {name: "Castle", summary: "Alice visits", labels: ["Entity", "Location"]}
  d-uuid: {name: "Guild", summary: "", labels: ["Entity", "Faction"]}
  e-uuid: {name: "NoEpisode", summary: "", labels: ["Entity", "Item"]}
  f-uuid: {name: "BadEpisode", summary: "", labels: ["Entity", "Other"]}

MENTIONS:
  ep_10 -> a-uuid
  ep_10 -> b-uuid
  ep_9  -> c-uuid
  ep_2  -> c-uuid
  ep_bad -> f-uuid
  # e-uuid 无关联，排序键 -1
  # a-uuid 可额外关联 ep_2，验证取 max=10
```

建议 mock row 额外覆盖：

```python
{
    "uuid": "a-uuid",
    "name": "Alice",
    "labels": ["Entity", "Character"],
    "entity_type": "Character",
    "summary": "hero",
    "episode_sort_key": 10,
}
```

分页 mock 应提供：

- 50 条 + 第 51 条：验证 `has_more` 和 next cursor。
- 第二页首项 UUID 与第一页末项重复：验证去重。
- `next_cursor` 不变：验证 Copilot 退出。
- service 抛 `GraphitiServiceError`：验证 API 503/Copilot 错误映射。

### E. 覆盖率目标与 CI 命令建议

- 目标：新增 service/API/Copilot 代码行覆盖率 ≥95%；分支覆盖率 ≥90%。
- P0 用例全部自动化并纳入默认 CI；P1 纳入常规回归；P2 可安排 nightly。
- 默认单测与 API 测试：

```bash
./scripts/uv_run.sh pytest -q \
  tests/graphiti/test_graph_catalog_pagination.py \
  tests/api/test_world_graph.py \
  tests/copilot/test_graph_read.py
```

- 质量检查：

```bash
./scripts/uv_run.sh ruff check app tests
```

- 覆盖率报告：

```bash
./scripts/uv_run.sh pytest -q \
  --cov=app.core.graphiti.service \
  --cov=app.api.world \
  --cov=app.core.copilot.graph_read \
  --cov-report=term-missing \
  tests/graphiti/test_graph_catalog_pagination.py \
  tests/api/test_world_graph.py \
  tests/copilot/test_graph_read.py
```

- Neo4j 真实集成测试单独标记，避免阻塞默认 CI：

```bash
./scripts/uv_run.sh pytest -q -m network tests/graphiti/test_graph_catalog_live.py
```

- 全量回归：

```bash
./scripts/uv_run.sh pytest tests/
```

---
