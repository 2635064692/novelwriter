## [2026-07-16 16:55] | Task: 按 Graphiti MCP 方式优化图谱检索精度

### 🤖 Execution Context

- **Agent ID**: HAPI / Claude Code
- **Base Model**: Claude Sonnet
- **Runtime**: WSL / novelwriter `feat/copilot-graphiti-read-source`

### 📥 User Query

> 参照 Graphiti MCP 检索形态优化图谱检索精度；度量后实现 dual node/edge、recipe、find 打包；live 多维对比；双模型 review；文档归档并提交。

### 🛠 Changes Overview

**Scope:** `app/core/graphiti`, `app/core/copilot`, tests, scripts, design-docs, `.ccg/tasks`

**Key Actions:**

- **Service.search**：keyword-only `mode` node|edge|combined；RRF / center→distance recipe；deep copy；limit 策略；`_batch_search` 显式 combined
- **Gateway**：`search_nodes` / `search_facts`；dual gather + overfetch；空 query catalog 兼容
- **find**：hydrate 边端点、rank、recall_guard（fallback≤2）、去掉强制保活；5+5 cap
- **prompting / live 脚本**：MCP 工作流文案；`--mode`/`--center`
- **测试 + live 报告 + 文档同步**

### 🧠 Design Intent (Why)

- 对齐 MCP 分通道 recipe，降低 combined 一把梭带来的噪声，同时保留语义 fallback 与 batch 兼容。
- find 层用 hydrate + lexical 主集替代「无命中仍保活」。

### 📁 Files Modified

- `app/core/graphiti/service.py`
- `app/core/copilot/graph_read.py`
- `app/core/copilot/research_tools.py`
- `app/core/copilot/prompting.py`
- `scripts/graphiti_search_live.py`
- `tests/graphiti/test_graphiti_service.py`
- `tests/copilot/test_graph_read.py`
- `docs/design-docs/graphiti-integration.md`
- `docs/histories/2026-07/20260716-1655-graphiti-search-mcp-precision.md`
- `.ccg/tasks/archive/2026-07/graphiti-search-mcp-precision/`（任务归档）
