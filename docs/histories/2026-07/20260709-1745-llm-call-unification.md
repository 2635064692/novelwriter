# 统一 LLM 调用到 ai_client 并支持思考控制

## 用户诉求

用户希望把项目中的 LLM 调用统一封装到 `ai_client.py`，并允许调用方自行定义是否需要模型思考/推理。

## 主要改动

- 扩展 `app/core/ai_client.py`：
  - 新增统一 SDK client 工厂 `create_openai_client()`。
  - 新增统一 chat completion 入口 `create_chat_completion()`。
  - 新增 `thinking` 控制与 `build_thinking_extra_body()`，支持 `auto` / `enabled` / `disabled`。
  - 现有 `generate()`、`generate_stream()`、`generate_with_tools()`、`generate_structured()` 改为复用统一入口。
- 收口旁路调用：
  - `app/api/llm.py` provider / model probe 不再直接创建 `AsyncOpenAI`。
  - `app/core/graphiti/service.py` 的 writer-context 直接 LLM 调用改走 `AIClient.create_chat_completion()`。
  - `dagster_pipeline/graphiti_resources.py` 的 LiveGraphitiExtractor 改走统一 `AIClient` 调用入口。
- 配置链路：
  - `app/core/llm_request.py` 新增 `X-LLM-Thinking` 请求头解析，支持 `auto|enabled|disabled`。
  - Copilot 的 LLM kwargs 提取保留并传递 `thinking` 字段。
- 文档与测试：
  - 更新架构文档和 Graphiti 集成说明。
  - 补充 `ai_client` thinking 行为测试、LLM provider 配置测试，并调整 Graphiti / hosted BYOK 相关测试 patch 点。

## 设计动机

此前主业务多数调用已走 `AIClient`，但 `/api/llm` 探测、Graphiti writer-context 和 Dagster extractor 仍直接拼装 OpenAI-compatible SDK 请求，导致 usage 记录、base URL 归一化、stream options 兼容、thinking 参数等行为分叉。本次把项目自有 chat completion 请求收口到 `AIClient`，第三方 Graphiti 适配器仍保留必要的 SDK client 注入，但 client 也由 `AIClient` 工厂创建。

## 受影响文件

- `app/core/ai_client.py`
- `app/core/llm_request.py`
- `app/api/llm.py`
- `app/core/copilot/__init__.py`
- `app/core/graphiti/service.py`
- `dagster_pipeline/graphiti_resources.py`
- `docs/ARCHITECTURE.md`
- `docs/design-docs/graphiti-integration.md`
- 相关后端测试文件

## 验证

- `python -m py_compile`：相关变更文件通过。
- `ruff check`：相关变更文件通过。
- 相关测试集合：`295 passed, 2 deselected`。
- `rg` 检查：`app/` 与 `dagster_pipeline/` 中只有 `app/core/ai_client.py` 直接导入 / 调用 OpenAI SDK。
- 默认 `./scripts/backend_checks.sh`：Ruff 通过；全量 pytest 受本地真实 LLM / Graphiti 数据状态和既有 release 合同测试影响，未作为本次封装变更的完成门槛。

## 2026-07-09 Follow-up：Graphiti batch query 固定无思考

- 将 `GraphitiService._generate_batch_queries()` 的 LLM 调用改为固定 `thinking=False`，不再受 `graphiti_llm_disable_thinking` 配置关闭影响。
- 保持 `_refine_results()` 继续走原有配置控制。
- 增加 `tests/graphiti/test_graphiti_writer_context.py::test_generate_batch_queries` 断言，确保配置为允许 thinking 时 batch query 仍传 `thinking=False`。
