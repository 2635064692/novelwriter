## [2026-07-13 17:13] | Task: selfhost 启动自动补 DB 迁移

### 🤖 Execution Context

- **Agent ID**: `codex-lead`
- **Base Model**: `gpt-5.4`
- **Runtime**: `Codex API / local repo`

### 📥 User Query

> `/api/novels/1/chapters/26` 接口异常。

### 🛠 Changes Overview

**Scope:** selfhost 启动时的数据库准备流程、回归测试。

**Key Actions:**

- **[Root Cause Verification]**: 复现确认当前 `data/novels.db` 停留在 Alembic `039`，`chapters` 表缺少 `summary` 列，导致章节读取 ORM 查询直接失败。
- **[Startup Bootstrap]**: `app/database.py` 的 `init_db()` 在 `deploy_mode=selfhost` 下改为调用 `ensure_selfhost_database_ready(...)`，让旧版本地/selfhost 数据库在应用启动时自动升级到 head。
- **[Regression Test]**: 在 `tests/test_selfhost_db_bootstrap.py` 补充 `init_db()` 走 selfhost bootstrap 分支的测试，防止后续又退回到仅 `create_all()` 的旧行为。

### 🧠 Design Intent (Why)

这次不是第 26 章数据坏了，而是 selfhost 启动没有把已有 SQLite 库从旧 Alembic 版本升级到当前 schema。仅在章节接口里回避 `summary` 列会留下更多隐患；把启动入口改成统一走 selfhost bootstrap，才能同时修复 `chapters.summary` 和后续新增 schema（如 pipeline checkpoint 表）的缺失问题。

### 📁 Files Modified

- `app/database.py`
- `tests/test_selfhost_db_bootstrap.py`
