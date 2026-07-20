# 统一 LLM 调用到 ai_client 并支持显式思考控制

## 目标

把仓库内直接触达 OpenAI-compatible SDK 的业务调用尽量统一收口到 `app/core/ai_client.py`，同时为调用方提供显式的“是否需要思考/推理”控制，避免 Graphiti 和 provider probe 再维护旁路实现。

## 范围

- 包含：
  - 扩展 `app/core/ai_client.py` 作为统一调用入口。
  - 收口 `app/api/llm.py` 的探测请求实现。
  - 收口 `app/core/graphiti/service.py` 的直接 LLM 请求实现。
  - 为调用方暴露显式思考控制参数，并保持现有对外接口兼容。
  - 补最小测试验证统一后的调用契约。
- 不包含：
  - 改写 Graphiti 第三方库内部 `OpenAIGenericClient` 行为。
  - 修改前端 API 契约。
  - 引入新的非 OpenAI-compatible SDK。

## 背景

- 相关文档：`docs/ARCHITECTURE.md`、`docs/REPO_COLLAB_GUIDE.md`
- 相关代码路径：
  - `app/core/ai_client.py`
  - `app/api/llm.py`
  - `app/core/graphiti/service.py`
  - `app/core/llm_request.py`
- 已知约束：
  - 现有主业务链路已大量依赖 `AIClient`，改动需保持兼容。
  - Graphiti 保留独立配置 `graphiti_*`，但直接调用路径应尽量复用统一封装。
  - “思考”控制当前主要通过 `extra_body={"thinking": {"type": "disabled"}}` 注入，收口后不能丢行为。

## 风险

- 风险：统一后如果请求参数拼装不兼容，可能影响流式、JSON mode、tool calling 或 Graphiti 精炼链路。
- 缓解方式：
  - 保持 `AIClient` 现有公开方法签名兼容，仅新增可选参数和共享底层原语。
  - 用针对性测试覆盖 stream / structured / Graphiti disable-thinking / provider probe。
  - 尽量不改动路由层外部返回格式。

## 里程碑

1. 调研与方案收敛。
2. 分阶段实现统一调用与思考控制。
3. 验证、交付与收尾。

## 验证方式

- 命令：`pytest tests/test_ai_client.py tests/graphiti/test_graphiti_service.py tests/test_llm_provider.py`
- 手工检查：确认 `app/api/llm.py` 与 `app/core/graphiti/service.py` 不再自行拼装主要 chat completion 请求。
- 观测检查：确认 usage/billing/错误信息与既有行为一致。

## 进度记录

- [x] 确认范围和约束。
- [x] 完成 `AIClient` 共享原语与思考控制参数设计。
- [x] 完成 provider probe / Graphiti 调用收口。
- [x] 完成测试与任务收尾。

## 决策记录

- 2026-07-09：决定保留 Graphiti 独立配置来源，但把它的直接聊天调用收口到 `AIClient`，避免仓库内继续分叉实现。
- 2026-07-09：决定通过显式可选参数表达“是否思考”，默认保持现有调用行为不变，避免对主业务链路造成隐式语义变更。

- 2026-07-09：实现后确认 `app/` 与 `dagster_pipeline/` 只有 `app/core/ai_client.py` 直接触达 OpenAI SDK；请求级 `X-LLM-Thinking` 进入统一配置链路。
