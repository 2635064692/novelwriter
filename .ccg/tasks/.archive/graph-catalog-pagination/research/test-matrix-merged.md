# Test Coverage Merge — graph-catalog-pagination

| 来源 | 状态 | 文件 | 用例规模 |
|---|---|---|---|
| Codex（backend tester） | ✅ | `test-matrix-backend.md` | **TC-BE-001…084**（84） |
| Gemini（frontend tester） | ❌ 参数错误 + API 500，**不再重试** | — | — |
| Claude fallback（frontend） | ✅ | `test-matrix-frontend.md` | **TC-FE-001…050** + 5 a11y |

## P0 最小必测包（实施验收）

### Backend P0（摘录）
- Cursor 编解码/指纹/跨 group：BE-001…008
- 分页边界 0/49/50/51 + 硬顶 50：BE-011…018
- 章节数值序、同章 uuid、多章 max、无章节垫底：BE-021…025, 059
- q 仅 name、type 精确：BE-029…032
- API envelope / 无 limit / 422 cursor / 503：BE-037…047
- 点读 200/404/422/跨 group：BE-050…055
- 跨页遍历无漏重：BE-060…061
- Copilot list_entities 0/10/80/去重/防死循环：BE-068…075, 080

### Frontend P0（摘录）
- API 无 limit + envelope：FE-001…005, 050
- infinite 续页/停页/重置过滤：FE-008…014
- 失败保留 + 重试：FE-016…017, 032
- 点读不依赖 catalog：FE-019…021
- EntityNavigator 四态 + 服务端搜索/类型：FE-023…030
- e2e mock envelope + 滚动：FE-040…043

## 映射 plan §7

| 四维 | 主要 TC |
|---|---|
| 1 单测 | BE-001…036, 068…084；FE-001…022, 046 |
| 2 Mock | BE-037…055；FE-023…039, e2e mock |
| 3 远端真调 | BE-056…067（`-m network`） |
| 4 服务启动后 | FE-040…044 + BE 联调对照 §E |

## 实施时任务挂载建议

- **2.5 后端测试** → 优先实现 BE P0 子集（≥30 条自动化）
- **3.4 / 4.1** → FE P0 + e2e mock 改造（世界图 spec 中 catalog 数组 → envelope）
