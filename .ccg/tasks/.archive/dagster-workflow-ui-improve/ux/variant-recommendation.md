# UX 变体结论（外部生成 + Lead 归档）

生成时间：2026-07-20  
产物目录：`ux/pipeline-run-detail/`

| 变体 | 文件 |
|------|------|
| canvas-primary | `20260720_174249_canvas-primary.png` |
| split-detail-drawer | `20260720_173539_split-detail-drawer.png` |
| events-debug-toggle | `20260720_174351_events-debug-toggle.png` |

## 选定主实现

**主变体：`canvas-primary`**

- 运行头（runId / status / chapter / duration / 重跑 + reason）
- 主区：只读横向 Graphiti 节点链（状态色点，点击开产物）
- 底区：Events +「显示 debug」开关
- 抽屉：节点产物（可与 split 在宽屏合并）

## 并入主实现的交互

1. **events-debug-toggle**：默认精简事件；开关打开后 verbose / 全量
2. **split-detail-drawer**：宽屏 Graph | Drawer 分栏；窄屏 drawer overlay

## 不采用

- 不以 events 为唯一主视觉（debug 图仅指导 Events 面板）
- 不实现 Dify 可编辑编排

用户 2026-07-20 确认外部 PNG 已生成并要求继续后续任务 → 解除 `ux_prototype_approval`，恢复 Phase 6。
