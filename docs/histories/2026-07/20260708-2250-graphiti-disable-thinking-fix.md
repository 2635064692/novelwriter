## [2026-07-08 22:50] | Task: 修复 graphiti_ingest_result char 0 故障（关闭 deepseek 思考）

### 🤖 Execution Context

- **Agent ID**: claude-code (opus)
- **Base Model**: claude-opus-4-8
- **Runtime**: 本地 WSL2 / venv

### 📥 User Query

> `graphiti_ingest_result` dagster 执行失败：`Expecting value: line 1 column 1 (char 0)`、`Error code: 502`，输入为合法的 entity/relation JSON。分析原因并修复。

### 🛠 Changes Overview

**Scope:** `app/core/graphiti`, `dagster_pipeline`, `third_party/graphiti_core`, `tests`, `.env`, `app/config`

**Key Actions:**

- **[根因定位]**: 经多轮实测确认故障根因是 `deepseek-v4-flash` 为推理模型，复杂 prompt 下思考链吃满 max_tokens，导致 `content=""` 且 `finish_reason="length"`；Graphiti 内部 `OpenAIGenericClient` 对空 content 执行 `json.loads("")` 抛 `JSONDecodeError: char 0`，重试耗尽后 STEP_FAILURE。**非代理 502**。
- **[网关对比实测]**: claw 网关的 deepseek-v4-flash 无法关闭思考（所有参数无效）；opencode zen/go 网关的同一模型可通过 `thinking:{type:disabled}` 关闭思考（实测 3 轮 rt=0、content 正常、finish=stop）。
- **[双网关拆分]**: 发现 opencode zen/go 无 embedding 端点（404），单切网关会砸掉 Graphiti 必需的 embedding。故将 chat 走 zen/go（关思考），embedding 走 claw（BAAI/bge-m3），拆为独立 client。
- **[参数注入]**: 在 4 处 LLM 调用（提取、Graphiti 内部抽取、batch queries、refine）统一注入 `extra_body={thinking:{type:disabled}}`，由配置项 `graphiti_llm_disable_thinking` 控制。
- **[补单测]**: 固化 char 0 复现、入图 per-chapter 失败不隔离（已知缺口）、参数注入、双网关拆分契约。

### 🧠 Design Intent (Why)

- char 0 不是 max_tokens 太小（DEFAULT_MAX_TOKENS=8192），而是推理模型思考链无上限膨胀；唯一根治是关闭思考。
- claw 网关不支持关思考，opencode zen/go 支持，但后者无 embedding——必须双网关，不能单点切换。
- 改 vendored 第三方 `OpenAIGenericClient` 时新增可注入 `extra_body` 参数而非硬编码，保持第三方独立性，便于上游升级时重新应用补丁（已加注释标记）。

### 📁 Files Modified

- `.env`：chat 网关切 opencode zen/go，新增 embedding 专用网关配置
- `app/config.py`：新增 `graphiti_llm_disable_thinking`、`graphiti_embedder_api_key`、`graphiti_embedder_api_base_url`
- `app/core/graphiti/service.py`：`initialize` 拆分 chat/embedding 双 client；4-step pipeline 两处 create 注入 extra_body；新增 `_llm_extra_body()`
- `dagster_pipeline/graphiti_resources.py`：`_extract_async` 注入 extra_body；新增 `_disable_thinking_extra_body()` helper
- `third_party/graphiti_core/llm_client/openai_generic_client.py`：`OpenAIGenericClient` 增加 extra_body 注入点（本地补丁）
- `tests/dagster_pipeline/test_graphiti_pipeline.py`：新增 char 0 固化、per-chapter 隔离缺口、参数注入、空 content 降级共 5 个单测
- `tests/graphiti/test_graphiti_service.py`：新增双网关拆分、向后兼容、关思考注入 3 个单测
