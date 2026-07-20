## [2026-07-13 21:48] | Task: Graphiti summary 资源测试补全与分组修正

### 🤖 Execution Context

- **Agent ID**: `codex-lead`
- **Base Model**: `gpt-5.4`
- **Runtime**: `Codex API / local repo`

### 📥 User Query

> 其他的改动应该是一些bug，也进行提交。

### 🛠 Changes Overview

**Scope:** Graphiti chapter summary 资源测试、asset 分组、独立 graphiti 测试 group_id 隔离。

**Key Actions:**

- **[Asset group fix]**: 将 `chapter_summary_payload` 的 Dagster `group_name` 从 `graphiti_ingest` 调整为 `chapter_summary`，与该 asset 的语义和 pipeline 展示分组保持一致。
- **[Summary resource coverage]**: 新增 `tests/dagster_pipeline/test_graphiti_summary_resources.py`，覆盖 summary prompt 归一化、in-memory/live summarizer、DB-backed summary store 以及 `chapter_summary_payload` integration 行为。
- **[Graphiti test isolation]**: graphiti 独立测试数据统一使用 `test_novel_{id}` 前缀，避免与真实 `novel_{id}` 分区混淆。

### 🧠 Design Intent (Why)

`chapter_summary_payload` 是章节概要分支，不应继续挂在 `graphiti_ingest` 分组下，否则 pipeline 展示和测试语义都会混乱。补齐 summary 资源测试后，可以直接锁住 prompt 归一化、DB summary 回写和错误处理这类容易回归的行为。

### 📁 Files Modified

- `dagster_pipeline/graphiti_assets.py`
- `tests/dagster_pipeline/test_graphiti_summary_resources.py`
