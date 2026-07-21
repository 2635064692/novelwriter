# UX Variants — 布局选型批次（已完成）

| Variant | 固定结构 | 图内功能形态（同布局） | 浅色 sketch 产物 |
|---------|----------|------------------------|------------------|
| canvas-primary | 运行头 + 横向只读 DAG + 下方 Events | 未选 run / 选中节点 / 全完成禁重跑 / 失败可重跑 / 事件精简 | `ux/pipeline-run-detail/20260720_174249_canvas-primary.png` |
| split-detail-drawer | 左 DAG + 右产物抽屉 | 有产物 / 无产物 / 截断 / 禁重跑 / 排队 | `ux/pipeline-run-detail/20260720_173539_split-detail-drawer.png` |
| events-debug-toggle | 事件主区 + 紧凑节点条 | debug 关 / 开 / 流式 / 流错误 / 失败可重跑 | `ux/pipeline-run-detail/20260720_174351_events-debug-toggle.png` |

**Sketch**：`assets/copilot工作区.png`（白色样式）  
**API**：chat + `gpt-image-2_1k`，`use_images_api: false`，`timeout: 360`，串行  

**选定主实现**：`canvas-primary`（见 `variant-recommendation.md`）

```bash
python3 /root/.claude/skills/ux-prototype-generator/scripts/ux_generator_bridge.py \
  --cd /home/opensource/python/novelwriter \
  --function-dir pipeline-run-detail \
  --variant-name split-detail-drawer \
  --sketch /home/opensource/python/novelwriter/assets/copilot工作区.png \
  --PROMPT "$(cat .ccg/tasks/dagster-workflow-ui-improve/ux/prompts/split-detail-drawer.txt)"
```
