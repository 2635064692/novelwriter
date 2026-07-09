## [2026-07-09 17:10] | Task: fix continuation recent text

### 🤖 Execution Context

- **Agent ID**: `Codex Lead Agent`
- **Base Model**: `GPT-5`
- **Runtime**: `Codex CLI / local repo + pytest/ruff`

### 📥 User Query

> 拆两次提交

### 🛠 Changes Overview

**Scope:** `app/api/`

**Key Actions:**

- **恢复续写上下文输入拼装**：重新启用 `format_recent_chapters_for_prompt(...)`，保证 `_ContinuationContext.recent_text` 有定义。
- **修复续写接口异常**：避免 `/api/novels/{id}/continue` 在上下文准备阶段触发 `NameError`。

### 🧠 Design Intent (Why)

这是一次小型回归修复。前面的 Dagster 工作流调整暴露了旧代码里被注释掉的 `recent_text` 赋值；若不修复，续写接口在准备 prompt 上下文时会直接失败。

### 📁 Files Modified

- `app/api/novels.py`
- `docs/histories/2026-07/20260709-1710-continuation-recent-text-fix.md`
