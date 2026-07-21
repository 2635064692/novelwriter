# UX — pipeline run detail（dagster-workflow-ui-improve）

**状态：已完成（2026-07-20）**  
**主实现变体：`canvas-primary`**（并入 events debug 开关 + 宽屏 split 抽屉）

## 选型约定

与 `ux-prototype-generator` 对齐：

- **一张图 = 一种固定布局** + **多种功能形态**（能力切片）
- **批量 = N 布局 → N 张图**，图间对比选布局
- **Sketch**：`assets/copilot工作区.png`（**白色/浅色**产品壳；只作风格，不抄 Copilot 业务文案）
- **禁止默认**：多布局拼贴进一张图（除非明确要求 collage）

## 推荐选型三件套（浅色 sketch 批次）

| 布局 | 文件名（生成时） | 功能形态概要 |
|------|------------------|--------------|
| split-detail-drawer | `20260720_173539_split-detail-drawer.png` | 有产物 / 无产物 / 截断 / 禁重跑 / 排队 |
| canvas-primary | `20260720_174249_canvas-primary.png` | 未选 run / 选中节点 / 全完成禁重跑 / 失败可重跑 / 事件精简 |
| events-debug-toggle | `20260720_174351_events-debug-toggle.png` | debug 关 / 开 / 流式 / 流错误 / 失败上下文 |

目录：`ux/pipeline-run-detail/`（若工作区已清理二进制，可用下方命令按 prompt 重生成）。

## 生成命令

```bash
# config: use_images_api=false, model=gpt-image-2_1k, timeout>=360；串行
python3 /root/.claude/skills/ux-prototype-generator/scripts/ux_generator_bridge.py \
  --cd /home/opensource/python/novelwriter \
  --function-dir pipeline-run-detail \
  --variant-name canvas-primary \
  --sketch /home/opensource/python/novelwriter/assets/copilot工作区.png \
  --PROMPT "$(cat .ccg/tasks/dagster-workflow-ui-improve/ux/prompts/canvas-primary.txt)"
```

Prompt 骨架见 skill `Prompt Assembly Template`（Rules + Fixed layout + Functional forms + 白色 sketch tokens）。

## 实现映射

见 `variant-recommendation.md`：主 canvas-primary；Events 取 debug 开关；产物抽屉取 split 交互。
