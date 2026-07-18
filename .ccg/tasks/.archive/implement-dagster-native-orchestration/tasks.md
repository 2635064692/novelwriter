# Dagster native orchestration migration — Task List

- [x] M0：依赖、锁文件、打包、Dagster code-server/daemon 部署基线
- [x] M1：事务 Outbox、canonical trigger version、输出存储双键迁移
- [x] M2：Dynamic partitions、DataVersion、backfill/invalidate
- [x] M3：Outbox sensor shadow、run key、retry generation
- [x] M4：Dagster history + source version 状态投影与 dual-read
- [x] M5：Sensor cutover、停止 BackgroundTasks/DerivedAssetJob 自动触发
- [ ] M6：Freshness 代码完成；待生产 7 天/1,000 事件量化门禁后切 native 状态源
- [ ] M7：native sensor 已停止 checkpoint 写；待连续 7 天零读写、备份恢复后删表
- [x] 完善后端、Dagster、API、前端测试
- [x] 运行 lint/test/definitions/compose/wheel 验证
- [x] 更新架构、可靠性、CICD、history 与执行计划

## 本地验收

- 后端目标组合套件：283 passed, 1 skipped, 7 deselected
- Pipeline Viewer：8 passed
- 变更相关前端 ESLint：通过；全仓 ESLint 有 53 个既有错误
- Ruff（变更相关范围）：通过
- Dagster definitions validate：通过
- Compose config：通过
- Wheel：包含 `dagster_pipeline`
- Git commit：未执行
