# Chapter update A-D 测试补全计划

## 目标

围绕 `PUT /api/novels/{novel_id}/chapters/{chapter_number}` 建立 A-D 四层测试：纯逻辑单测、TestClient mock 编排测试、真实 LLM/network 下游验证、启动服务后的真实接口 smoke，使章节更新变更能在后端与运行态两侧都有稳定验收入口。

## 范围

- 包含：
  - `app/api/novels.py` 的章节更新行为抽象（仅在有助于单测时做最小抽取）
  - `tests/` 下 A/B/C 层测试
  - `scripts/` 下 D 层 smoke 脚本
  - 必要的文档/history 更新
- 不包含：
  - 页面级 Playwright E2E
  - 与 `update_chapter` 无关的全局测试体系重构

## 背景

- 相关文档：
  - `docs/design-docs/testing-methodology.md`
  - `docs/CICD.md`
- 相关代码路径：
  - `app/api/novels.py`
  - `tests/test_chapter_crud.py`
  - `app/core/graphiti/lifecycle.py`
  - `dagster_pipeline/graphiti_assets.py`
  - `dagster_pipeline/graphiti_summary_resources.py`
- 已知约束：
  - 仓库已有大量 `TestClient` 集成测试，A 层只能补纯逻辑“缝隙”，不能为了单测过度重构。
  - C 层必须默认可 skip，不能阻断常规 CI。
  - B/C/D 统一使用唯一只读模板库 `data/test-fixtures/novelwriter-demo-template.db`；每次执行复制到临时目录，结束后清理副本和 SQLite sidecar。

## 风险

- 风险：C 层真实 LLM 响应存在波动。
  - 缓解方式：仅验证“可解析且能回写 summary”的稳定契约，不校验具体文案。
- 风险：D 层 smoke 启动真实服务时会触发 background graphiti ingest。
  - 缓解方式：使用临时库、只断言同步提交的数据字段，避免依赖异步图谱状态。
- 风险：当前 worktree 已有未提交变更。
  - 缓解方式：严格限制本次文件范围，不碰无关脏文件。

## 里程碑

1. 落 tasklist 与测试分层边界。
2. 完成 A/B/C/D 四层测试切片。
3. 跑针对性验证并记录命令入口。

## 验证方式

- 命令：
  - `pytest tests/test_chapter_update_unit.py -q`
  - `pytest tests/test_chapter_crud.py -q`
  - `pytest tests/dagster_pipeline/test_chapter_update_live_summary.py -m network -q`（有配置时）
  - `scripts/chapter_update_api_smoke.sh`
- 手工检查：
  - 查看临时 DB 中 chapter title/content/summary/derived job 是否符合 smoke 断言。
- 观测检查：
  - 启动脚本打印 health、HTTP status 与 DB 快照。

## 进度记录

- [x] 确认 A-D 分层范围、命令入口与最小实现面。
- [x] 完成 A 层 helper + 单测。
- [x] 完成 B 层 TestClient mock 编排测试。
- [x] 完成 C 层真实 LLM/network 测试。
- [x] 完成 D 层真实服务 smoke 脚本。
- [x] 完成验证、history 与交付说明。

## 决策记录

- 2026-07-13：A 层通过最小 helper 抽取补单测，而不是把整个 endpoint service 化；因为当前函数复杂度可控，目标是补测试层次而非做大重构。
- 2026-07-13：C 层选择“真实 LLM summarizer + 章节 summary 回写”作为远端依赖验证点，而不是强绑 Neo4j ingest；因为它更稳定、依赖更少，且与 `update_chapter` 的内容变更下游更直接。
- 2026-07-13：B/C/D 不共享可变数据库；仓库只保留一份只读模板库，每个测试运行使用副本，保证真实数据一致性与测试隔离。
