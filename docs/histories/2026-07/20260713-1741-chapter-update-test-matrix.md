## [2026-07-13 17:41] | Task: 章节更新接口 A-D 测试补全

### 🤖 Execution Context

- **Agent ID**: `codex-lead`
- **Base Model**: `gpt-5.4`
- **Runtime**: `Codex API / local repo`

### 📥 User Query

> 尝试针对 `PUT /api/novels/{novel_id}/chapters/{chapter_number}` 接口，补全 A-D 测试脚本；规划 tasklist 逐一实施。

### 🛠 Changes Overview

**Scope:** 章节更新接口的四层测试、最小 helper 抽取、真实接口 smoke 与文档入口。

**Key Actions:**

- **[Plan in repo]**: 新建 `docs/exec-plans/active/2026-07-13-chapter-update-test-matrix.md` 与 `.ccg/tasks/chapter-update-test-matrix/task.json`，把 A-D 范围、命令和风险写回仓库。
- **[A / Unit]**: 在 `app/api/novels.py` 抽出 `_apply_chapter_update()` 纯逻辑 helper，并新增 `tests/test_chapter_update_unit.py` 覆盖 title-only / content-only / both / empty payload。
- **[B / TestClient mock]**: 在 `tests/test_chapter_crud.py` 增补 mocked orchestration 测试，验证内容更新时 graphiti 相关编排与 event 记录调用，标题更新时跳过 graphiti 编排。
- **[C / Live network]**: 新增 `tests/dagster_pipeline/test_chapter_update_live_summary.py`，先调用章节更新接口，再用真实 `LiveGraphitiChapterSummarizer` 对更新后的章节做 summary 并回写 DB，默认 `network` skip。
- **[C / Live chain upgraded]**: `test_chapter_update_live_summary.py` 进一步升级为真实 `chapter_update -> graphiti ingest` 全链路验证：除 `Chapter.summary` 外，还校验 `DerivedAssetJob`、`PipelineAssetCheckpoint`、Dagster run 记录，以及 Neo4j 中对应 chapter episode 的落点。
- **[D / Startup smoke]**: 新增 `scripts/chapter_update_api_smoke.sh`，启动真实服务、创建临时 SQLite DB，按 title-only / content-only / both / empty payload 四组参数打接口并校验落盘。
- **[Shared demo DB template]**: 新增唯一只读模板库 `data/test-fixtures/novelwriter-demo-template.db` 和 `app.testing.demo_database`；B/C/D 每次复制模板到临时目录，使用《西游记》第 26 回真实库表数据，测试结束后删除副本及 SQLite sidecar。
- **[Graphiti test group isolation]**: graphiti 独立测试数据统一改用 `test_novel_{id}` 前缀；生产章节更新全链路仍显式断言正式 `novel_{id}` group_id 契约。
- **[Docs]**: 更新 `docs/CICD.md` 与 `docs/design-docs/testing-status.md`，补充新的 smoke 入口。

### 🧠 Design Intent (Why)

章节更新接口的风险点不只在 HTTP 契约，还在于：内容更新会触发 graphiti 下游、真实 LLM summary 写回，以及 selfhost 启动后真实 DB 落盘。单靠现有 `TestClient` 用例不足以覆盖全部层次，因此本轮按 A-D 补齐：A 层补纯逻辑缝隙，B 层验证接口编排，C 层验证真实远端依赖契约，D 层验证启动服务后的真实落盘。

### 📁 Files Modified

- `app/api/novels.py`
- `tests/test_chapter_update_unit.py`
- `tests/test_chapter_crud.py`
- `tests/dagster_pipeline/test_chapter_update_live_summary.py`
- `scripts/chapter_update_api_smoke.sh`
- `scripts/build_demo_test_db.py`
- `app/testing/demo_database.py`
- `data/test-fixtures/novelwriter-demo-template.db`
- `tests/test_demo_database_fixture.py`
- `docs/exec-plans/active/2026-07-13-chapter-update-test-matrix.md`
- `docs/CICD.md`
- `docs/design-docs/testing-status.md`
