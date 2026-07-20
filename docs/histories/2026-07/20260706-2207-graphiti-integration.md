## [2026-07-06 22:07] | Task: 迁移 Graphiti 核心服务到 novelwriter 并构建单测

### 🤖 Execution Context

- **Agent ID**: `root-lead`
- **Base Model**: `Claude Opus 4.8`
- **Runtime**: `Claude Code / bash`

### 📥 User Query

> 使用 llm_novel/third_party/graphiti_core fork 依赖；参照 llm_novel 的节点/边构建与服务用法迁移到当前项目；使用 llm_novel 的 .env 配置；参照单测文档构建完善的单测验证 graphiti。

### 🛠 Changes Overview

**Scope:** 第三方 fork 引入、Settings 扩展、graphiti 核心服务与节点边模型迁移、单测双轨、文档同步

**Key Actions:**

- **引入 fork 依赖**: 复制 `third_party/graphiti_core/`（71 .py，vendored）。`pyproject.toml` 改 `[tool.setuptools.packages.find]` `where=[".","third_party"]` + `include=["app*","graphiti_core*"]` 使 `import graphiti_core` 可用；增补 `neo4j/numpy/tenacity/diskcache/python-dotenv` 依赖；**未引入 sentence-transformers**（核实仅 `bge_reranker_client.py` 用且无人引用，service 用 OpenAIRerankerClient，避免拉 torch）。
- **扩展 Settings**: `app/config.py` 增 `graphiti_neo4j_url/user/password` + `graphiti_api_key/base_url/llm_model/llm_small_model/embedder_model` 字段（`graphiti_` 前缀，独立于 deepseek/openai BYOK），`.env.example` 同步可选配置说明。
- **迁移核心服务**: 新建 `app/core/graphiti/{__init__,graph_model,service}.py`。`graph_model` 直接复用 llm_novel 版本（通用图 7 实体+8 关系 / Plot 图 5 实体+NEXT）；`service.py` 基于 llm_novel 改造——配置源改 `get_settings()` 扁平字段，**去除 DTW**（`_build_dtw_matcher`/`search_with_dtw`），保留 `initialize/add_episode/add_episode_with_plot/search/search_chapter_in_graph/remove_exist_episode(先删后写 R7)/close`。
- **离线单测**: `tests/graphiti/test_graphiti_service.py`（21 用例），patch 命名空间 `app.core.graphiti.service`，覆盖标签契约/initialize/先删后写顺序/json 路由/错误包裹/search 过滤。**全绿**。
- **真实烟测**: `tests/graphiti/test_neo4j_smoke.py` 标 `network` marker（新增 marker，`addopts` 默认排除），OS env 守卫无配置则 skip，验证连通性 + 端到端。
- **文档同步**: 新增 `graphiti-integration.md`；更新 `graphiti-dagster-evaluation.md`（Graphiti 状态从"暂不引入"→"核心服务已引入，DTW/编排仍暂缓"）；`index.md` 登记入口。

### 🧠 Design Intent (Why)

四个决策点经与用户对齐：fork 复制到 third_party（源端同款 vendored）、仅迁核心服务+节点边模型（暂缓 DTW/编排）、离线+烟测双轨、扩展 novelwriter Settings（不污染 BYOK 字段）。去 sentence-transformers 是关键剪枝——核实 import 链不触达它，省去 torch GB 级依赖。先删后写 R7 契约严格保留，保证同 group+name 重复入图幂等。`network` marker 设计保证默认 CI 不跑真实服务、不阻断，符合 novelwriter 全离线测试体系。

### ⚠️ 验证说明

- 本次新增 `tests/graphiti/` 离线 21 用例全绿；烟测默认排除、显式 `-m network` 无配置正确 skip。
- 全量 pytest 有 15 个失败，**经核实全部 pre-existing 且与 graphiti 无关**：`test_e2e_llm`（需真实 LLM key）、`test_release_pipeline_contract`（CI 文件契约）、`test_world/test_write` + `test_llm_json`（近期 `c177b38` 大纲重构遗留的 schema 不匹配，失败测试均不引用任何 graphiti 代码）。本次改动零回归。
- `backend_checks.sh` 的 lint 阶段报 8 个 F401/F841，同样 pre-existing（`tests/test_llm_provider.py`，未本次触及）；本次改动文件 `ruff check` 全过。

### 📁 Files Modified

- `third_party/graphiti_core/**`（新建，vendored fork）
- `pyproject.toml`、`uv.lock`、`.env.example`
- `app/config.py`、`app/core/graphiti/{__init__,graph_model,service}.py`
- `tests/graphiti/{__init__,test_graphiti_service,test_neo4j_smoke}.py`
- `docs/design-docs/graphiti-integration.md`、`graphiti-dagster-evaluation.md`、`index.md`
