# Dagster native orchestration M7 — Task List

- [x] 用户确认 M6 门禁完成，可进入 M7
- [x] 盘点 checkpoint/planner/Graphiti DerivedAssetJob 生产引用
- [x] 移除 checkpoint ORM、读写、resume planner 与 legacy IO 分支
- [x] 让章节变更和手动 retry 仅通过 outbox → sensor 自动触发
- [x] 新增 Alembic 044，删除 `pipeline_asset_checkpoints` 并保留 durable output
- [x] 更新 API、配置、测试、README、架构/可靠性和执行计划
- [x] 完成删表 schema downgrade + SQLite 备份恢复演练与操作说明
- [x] 运行目标测试、Ruff、definitions、compose 与 diff 检查
- [x] 高风险交叉审查并修复失败定位、积压事件、sensor 启用和 native runs 投影

## 验收

- 目标测试：`240 passed, 7 deselected`
- Ruff / py_compile / `git diff --check`：通过
- Dagster definitions validate：通过
- Docker Compose config：通过
- Alembic head：`044`
- 生产 legacy 引用扫描：零命中
- Git commit：随本次 M7 变更提交
