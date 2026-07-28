# 架构总览

`novelwriter` 当前是一个单仓库全栈应用：后端负责写作编排、世界模型、认证和提示词；前端负责 Studio / Atlas / Prompt 管理等工作流；数据库承载小说正文、世界设定、认证与 Copilot 运行态。

## 运行拓扑

```text
React SPA (web/)
  ├─ /library /novel/:id /world/:id /prompts
  └─ TanStack Query + BrowserRouter
          │
          ▼
FastAPI (app.main:app)
  ├─ /api/novels
  ├─ /api/novels/{id}/world
  ├─ /api/novels/{id}/world/copilot
  ├─ /api/novels/{id}/outline
  ├─ /api/auth /api/llm /api/prompts /api/usage
  └─ /api/health + SPA fallback
          │
          ▼
SQLAlchemy + Alembic
  ├─ 小说 / 章节 / 续写 / 大纲
  ├─ Lorebook / 世界实体 / 关系 / 系统
  ├─ 用户 / 身份 / 配额 / 事件
  └─ Copilot run / 提示词模板 / provider 配置
          │
          ├──────── durable Graphiti change outbox ────────┐
          │                                                ▼
          │                                      Dagster code-server + daemon
          │                                      ├─ dynamic chapter partitions
          │                                      ├─ outbox sensors
          │                                      └─ run/event/materialization history
          │                                                │
          │                                                ▼
          │                                      Graphiti / Neo4j + LLM
          │
          ▼
External LLM Providers
  ├─ OpenAI compatible endpoints
  └─ DeepSeek / 自定义 base URL
```

## 顶层目录职责

- `app/`
  - `main.py`：应用生命周期、启动校验、健康检查、日志中间件、SPA fallback
  - `api/`：HTTP 路由层，按业务边界拆分
  - `core/`：续写、世界模型、bootstrap、Copilot、提示词、配额与安全熔断
  - `models.py` / `schemas.py`：数据库模型与 API 契约
- `web/`
  - `src/App.tsx`：顶层路由和 Provider 装配
  - `src/pages/`：Home、Library、NovelStudio、NovelAtlas、Prompt 管理等页面
  - `src/hooks/` / `src/services/`：服务端状态访问和 UI 状态编排
- `alembic/`：数据库迁移；当前已有 38 个版本文件
- `dagster_pipeline/`：Graphiti 分区资产、命名 job、outbox sensor、资源与 durable IOManager
- `scripts/`：本地环境、后端检查、自托管 smoke、worldpack/演示数据辅助脚本
- `tests/`：75 个后端测试文件，覆盖 auth、quota、world、copilot、bootstrap、CLI 等
- `docs/`：仓库协作约束、架构文档、质量评估、扫描快照

## 后端分层

### 1. 路由层 `app/api/`

- `novels.py`：小说上传、章节 CRUD、续写、结果读取
- `world.py`：实体 / 关系 / 系统 / bootstrap / worldpack / 生成
- `copilot.py`：研究会话、run 轮询、建议 apply / dismiss
- `outline.py`：大纲系统生成与批准
- `lorebook.py`：Lorebook CRUD 与匹配
- `auth.py`：注册、邀请码、GitHub OAuth、配额与管理端点
- `llm.py` / `prompts.py` / `usage.py`：provider、prompt 模板、用量摘要

### 2. 编排层 `app/core/`

- `generator.py`：续写 prompt 构建与流式生成
- `context_assembly.py`：根据实体命中和可见性规则组装 world context
- `lore_manager.py`：Lorebook 关键词注入
- `world/`：世界模型 CRUD、bootstrap、worldpack 导入与生成
- `copilot/`：研究工具循环、建议编译、run store、apply 流程
- `text/`：多语言 prompt / snippet 目录与 seed 逻辑
- `safety_fuses.py` / `llm_semaphore.py` / `rate_limit.py`：配额、并发与运行防护

### Graphiti 原生编排

- 章节 create / **最新章正文** update / delete / retry 与 `GraphitiChangeEvent`
  在同一数据库事务提交；**仅改标题、非最新章改正文不写 outbox**。
- `source_trigger_version` 协议 **v2**：指纹忽略 `title`，仅 content 等字段。
- `graphiti_change_sensor` 使用单调 `event_id` cursor，注册
  `v1:{novel_id}:{chapter_number}` dynamic partition：
  - 非 delete → named `graphiti_ingest_job`（入图唯一自动入口）
  - delete → named `graphiti_delete_job`（`remove_exist_triplet_episode` / writer
    `delete_episode` 安全删边；与章节重跑预删同原语）
- 章节预抽入图：`LiveGraphitiExtractor` → `ingest_graph_payload` →
  `add_extracted_triplets`（校验/映射 + 并发 `add_triplet`）；**不**对预抽
  JSON 再走 `add_episode(source=json)`。轻量 Episodic shell + `MENTIONS`
  保留 Catalog `episode_sort_key` 与时间窗契约。模块：`triplet_ingest.py` /
  `triplet_write.py`；`GraphitiService` 默认未扩大；Plot
  `add_episode_with_plot` 仍走 `add_episode`。
- 并发：`graphiti.max_coroutines` + `semaphore_gather`。
- source asset 与 outbox 共用 canonical version 作 Dagster `DataVersion`；
  终态 `graphiti_ingest_status` 配置时间窗口 `FreshnessPolicy`。
- `PipelineAssetOutput` 按 partition + data version 寻址；M7 已删
  `PipelineAssetCheckpoint`。
- FastAPI 不 enqueue Graphiti `DerivedAssetJob` / BackgroundTasks；只写 outbox。
- 必须有长期运行的 `dagster-daemon`；仅 Uvicorn 时 outbox 会堆积，daemon
  可晚启动并从持久 cursor 后消费。

### LLM 调用收口

- 项目自有的 OpenAI-compatible chat completion 调用统一从 `app/core/ai_client.py` 发起。
- `AIClient` 负责 SDK client 创建、base URL 归一化、usage 记录、流式 `stream_options` 兼容、JSON mode / tool calling 和可选 thinking 控制。
- API 请求可通过 `X-LLM-Thinking: auto|enabled|disabled` 显式声明是否需要 provider 推理/思考；Graphiti 仍使用 `graphiti_llm_disable_thinking` 做默认禁用控制，其中 batch query 生成固定禁用 thinking。
- Graphiti 第三方库内部仍需要注入 SDK client / `extra_body` 适配，但项目自有 provider probe、writer context、Dagster extractor/summary 不再直接拼装 OpenAI SDK 请求。
- Graphiti ingest 会额外生成 Dify 2.3 节点风格的章节回顾卡并写入 `chapters.summary`；writer context 的历史剧情输入从该字段读取，不再回查 Neo4j `Episodic.content`。

### 3. 数据层

数据库主要实体包括：

- 小说写作：`Novel`、`Chapter`、`Continuation`、`Outline`
- 章节记忆：`Chapter.summary`（Graphiti ingest 生成的章节回顾卡，供 writer context 读取）
- Lorebook：`LoreEntry`、`LoreKey`
- 世界模型：`WorldEntity`、`WorldRelationship`、`WorldSystem`
- 认证 / 账户：`User`、`AuthIdentity`、偏好与配额相关表
- Copilot / 提示词：run、provider、template 与相关辅助表

## 前端结构

- **公开页**：`/`、`/login`、`/terms`、`/privacy`、`/copyright`
- **受保护页**：`/library`、`/settings`、`/prompts`
- **小说工作流**：
  - `/novel/:novelId`：Studio，围绕章节编辑、续写、设定注入与建议处理
  - `/world/:novelId`：Atlas，围绕实体 / 关系 / 系统与草稿审查
  - `/novel/:novelId/chapter/:chapterNum/results`：结果与调试信息

`NovelShell` 让 Studio / Atlas / Copilot 抽屉共享壳层状态，避免在工作面切换时丢失上下文。

## 运行模式

- `selfhost`
  - 默认本地 / 单租户模式
  - 允许 BYOK LLM 配置
  - 当 CORS 配置仍是默认值时跳过额外 CORS 中间件
- `hosted`
  - 启用邀请码 / GitHub OAuth / 用户配额 / 服务端 LLM 策略
  - 启动阶段禁止使用默认 JWT secret

## 已知架构债务

- 仓库文档曾长期停留在模板状态，本轮已补齐首批真实说明，但后续仍需跟代码同源维护。
- CI / 发布链路存在分支与文件契约漂移，见 `docs/CICD.md`。
- `scripts/selfhost_smoke.sh` 引用了当前仓库快照中缺失的 `deploy/selfhost/docker-compose.yml`，说明自托管交付资产尚未完全收口。
