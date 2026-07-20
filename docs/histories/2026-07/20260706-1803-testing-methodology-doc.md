## [2026-07-06 18:03] | Task: 梳理项目单元测试方法论并归档

### 🤖 Execution Context

- **Agent ID**: `root-lead`
- **Base Model**: `Claude Sonnet 4.6`
- **Runtime**: `Claude Code / bash`

### 📥 User Query

> 将当前项目的单测方法论进行文档化归档。

### 🛠 Changes Overview

**Scope:** 项目测试体系设计文档、design-doc 索引、history

**Key Actions:**

- **新增专题设计文档**: 新建 `docs/design-docs/testing-methodology.md`，沉淀项目单测的组织、分层、基础设施、mock 策略与运行方式。覆盖测试原则、规模统计、pytest 配置（contract/e2e_llm marker）、目录组织、四层分层（纯单元/真实 DB 单元/API 集成/真实 LLM 端到端）、conftest autouse fixture、内存 SQLite+StaticPool 模式、mock 边界原则、双轮计数器模式、契约/迁移/并发回归测试、i18n 测试、新测试默认路径。
- **同步索引**: 更新 `docs/design-docs/index.md`，登记新文档入口。
- **补充变更历史**: 新增本条 history。

### 🧠 Design Intent (Why)

项目有 ~858 个测试函数、~75 个测试文件，但测试约定分散在 `conftest.py`、`pyproject.toml`、各测试文件 docstring 和 `REPO_COLLAB_GUIDE.md` 中，缺乏集中描述。把测试分层（纯单元/真实 DB/API 集成/真实 LLM）、DB 测试模式（内存 SQLite + StaticPool + function scope 隔离）、mock 边界原则（只 mock LLM 与环境依赖，保留真实业务逻辑）、契约 marker 机制、迁移回归范式等沉淀成一份文档，降低新测试编写时的决策成本，也方便 Agent 在无完整上下文时遵循项目既有测试风格。

### 📁 Files Modified

- `docs/design-docs/testing-methodology.md`
- `docs/design-docs/index.md`
- `docs/histories/2026-07/20260706-1803-testing-methodology-doc.md`
