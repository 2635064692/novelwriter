# UX Variants（任务定义，PNG 待执行）

| Variant | 结构 | 主要状态 |
|---------|------|----------|
| canvas-primary | 运行头 + 只读横向节点链 + Events | 未选 run / 加载 / 成功禁重跑 / 失败可重跑 / stale 可重跑 |
| split-detail-drawer | 左图画布 + 右产物抽屉 | 有产物 / 无产物 / 截断 / 禁重跑说明 / queued |
| events-debug-toggle | 事件主区 + debug 开关 | 精简默认 / debug 开 / 流错误 / 运行中 |

Prompts: `ux/prompts/*.txt`（已归档）  
生成命令（待 4.x 执行，勿在未确认时跑）：

```bash
python3 /root/.claude/skills/ux-prototype-generator/scripts/ux_generator_bridge.py \
  --cd /home/opensource/python/novelwriter \
  --function-dir pipeline-run-detail \
  --variant-name canvas-primary \
  --PROMPT "$(cat .ccg/tasks/dagster-workflow-ui-improve/ux/prompts/canvas-primary.txt)"
```

上次失败：远程 `502 Bad Gateway` on images API（2026-07-20）。
