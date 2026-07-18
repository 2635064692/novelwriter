# NovelWriter (NovWr) 高级深度学习指南

> **目标仓库**：`Hurricane0698/novelwriter`（本地仓库即其开发版本）
> **证据来源**：DeepWiki（Hurricane0698/novelwriter）+ 本地仓库源码 + `docs/design-docs/`
> **深度**：Advanced（面向有 FastAPI / React / LLM 工程经验的开发者）
> **生成日期**：2026-07-06

> ⚠️ **重要更正**：`vkbo/novelWriter` 是一个**完全无关**的 Python+Qt6 桌面小说编辑器。本指南基于正确的上游 `Hurricane0698/novelwriter`（FastAPI + React 的 AI 长篇写作系统）生成。两者仅名字相近，代码、架构、技术栈毫无关联。

---

## 目录

- [项目概述](#一项目概述)
- [快速开始](#二快速开始)
- [核心架构](#三核心架构双模态上下文工程系统)
- [核心模块拆解](#四核心模块拆解)
- [技术栈分析](#五技术栈分析)
- [设计理念与原则](#六设计理念与原则)
- [核心概念体系](#七核心概念体系)
- [典型使用场景](#八典型使用场景)
- [最佳实践与常见陷阱](#九最佳实践与常见陷阱)
- [分阶段学习路径](#十分阶段学习路径)
- [源码阅读目标问题清单](#十一源码阅读目标问题清单)
- [参考资源](#十二参考资源)
- [总结](#十三总结)

---

## 一、项目概述

### 1.1 项目本质

NovelWriter（内部代号 NovWr / SCNGS，CLI 运行名 `novwr`）不是"AI 聊天写作工具"，而是一个**世界模型驱动的上下文工程系统**。它的核心命题不是"如何让 AI 写出好看的文字"，而是**"长篇创作中，如何让 AI 在第 200 章仍然记得第 3 章设定的世界观"**。

> **DeepWiki 原文**：「Unlike generic chat interfaces, NovWr treats world-building as a first-class citizen... The core challenge of long-form writing is not word count, but the management of world consistency and logical integrity.」

### 1.2 解决的核心问题

传统 LLM 在长篇小说场景有两大致命缺陷，NovWr 系统性地针对它们设计：

| 缺陷 | NovWr 的对策 | 实现模块 |
| :--- | :--- | :--- |
| **上下文遗忘**（超出窗口就忘） | Lorebook 关键词触发注入 + World Model 实体相关性门控 + Window Index 滑动窗口索引 | `lore_manager.py`、`context_assembly.py`、`indexing/` |
| **世界观漂移**（人物/势力/规则前后矛盾） | 结构化世界知识图谱 + 后生成验证（Lore Drift 检测）+ 双状态机（draft/confirmed） | `world/`、`continuation_postcheck.py`、`prose_check.py` |

### 1.3 高级读者必须先建立的三个心智模型

在阅读任何代码前，先内化这三点：

1. **本质是"上下文工程"，不是"文本生成"** — 所有核心模块都在回答"给 LLM 什么上下文"，而非"如何调用 LLM"。理解了上下文如何被组装、过滤、预算，就理解了系统的 80%。
2. **存在两条平行的知识轨道** — Lorebook（非结构化、关键词触发）与 World Model（结构化、实体关系图谱）是**两套独立**的上下文来源，在 `generator.py` 中合并而非替换。
3. **后端是大脑，前端是工作面** — 后端代码量与复杂度远超前端；学习重心应在 `app/core/` 的生成管线、世界模型、Copilot 三大子系统。Copilot 子系统（`app/core/copilot/`，7400+ 行）是抽象最密集的部分，应最后深入。

---

## 二、快速开始

### 2.1 环境要求

- Python 3.13+，包管理器 `uv`（版本锁定在 `pyproject.toml` + `uv.lock`）
- Node.js 18+
- 一个 OpenAI 兼容的 LLM API Key（支持 OpenAI / DeepSeek / 任意兼容端点）

### 2.2 启动

```bash
# 后端
cp .env.example .env        # 编辑填入 OPENAI_API_KEY
./scripts/setup_python_env.sh
./scripts/uv_run.sh uvicorn app.main:app --reload --port 8000

# Graphiti 自动入图：另开终端保持 daemon 常驻
export DAGSTER_HOME="$PWD/.dagster_home"
./scripts/uv_run.sh dagster-daemon run \
  -m dagster_pipeline.definitions \
  -d "$PWD"

# 前端
cd web && npm ci && npm run dev   # http://localhost:5173

# 或 Docker 一键启动
docker compose up --build         # http://localhost:8000
```

### 2.3 首次运行观察点

- `GET /api/health` 返回 `{"status": "healthy", "db_connected": true}` → DB 就绪
- 日志出现 `SCNGS started` → `lifespan()` 初始化完成
- 章节更新只写 durable Graphiti outbox；自动入图需要
  `graphiti_change_sensor` 由常驻 `dagster-daemon` 消费
- selfhost 模式下 CORS 默认跳过（仅允许 `localhost:5173`）
- CLI 入口：`novwr`（`app/cli:main`）

### 2.4 验证手段

```bash
./scripts/backend_checks.sh                    # 后端
cd web && npm run lint && npm run test:run     # 前端单测
cd web && npm run test:e2e:mock                # E2E
```

---

## 三、核心架构：双模态上下文工程系统

### 3.1 整体架构图

```mermaid
graph TB
    subgraph Frontend["前端 React 19 (web/)"]
        Studio["Studio 写作工作台<br/>章节编辑 + 续写"]
        Atlas["Atlas 世界图谱<br/>实体/关系/系统 + 大纲"]
        CopilotUI["Copilot 研究助手抽屉<br/>研究/大纲探究"]
        Library["Library 书架"]
    end

    subgraph Gateway["后端网关 app/main.py"]
        MW["CORS + SlowAPI 限流 + Structlog"]
    end

    subgraph API["API 路由层 app/api/"]
        NovelsAPI["novels.py 续写/章节"]
        WorldAPI["world.py 世界模型"]
        CopilotAPI["copilot.py 会话/run/apply"]
        OutlineAPI["outline.py 大纲系统"]
        LoreAPI["lorebook.py 关键词注入"]
        AuthAPI["auth.py 认证/配额"]
    end

    subgraph Core["核心编排层 app/core/"]
        Generator["generator.py 续写引擎"]
        CtxAssembly["context_assembly.py<br/>多源上下文组装"]
        LoreManager["lore_manager.py<br/>Aho-Corasick 关键词"]
        Postcheck["prose_check.py +<br/>continuation_postcheck.py<br/>后生成验证"]
        Outline["outline_gen.py<br/>大纲体系生成"]
        CopilotCore["copilot/ 工具循环 Agent"]
        WorldCore["world/ 世界模型逻辑"]
        Indexing["indexing/ 滑动窗口索引"]
    end

    subgraph Data["数据层"]
        DB[("SQLite / PostgreSQL")]
        DerivedJobs["derived_assets/<br/>后台作业框架"]
    end

    subgraph External["外部"]
        LLM["OpenAI 兼容 LLM API"]
    end

    Studio --> MW & NovelsAPI
    Atlas --> MW & WorldAPI
    CopilotUI --> MW & CopilotAPI
    Library --> MW & NovelsAPI

    NovelsAPI --> Generator
    Generator --> CtxAssembly
    CtxAssembly --> LoreManager
    CtxAssembly --> WorldCore
    Generator --> LLM
    Generator --> Postcheck
    Generator --> Outline
    CopilotAPI --> CopilotCore
    CopilotCore --> Indexing
    WorldAPI --> WorldCore
    Indexing --> DerivedJobs
    WorldCore --> DB
    Outline --> DB
```

### 3.2 请求生命周期（DeepWiki 视角的中间件栈）

```mermaid
sequenceDiagram
    participant SPA as React SPA
    participant CORS as CORSMiddleware
    participant RL as SlowAPI RateLimiter
    participant LOG as Structlog Middleware
    participant APP as FastAPI App
    participant AUTH as get_current_user_or_default
    participant ROUTER as APIRouter
    participant CORE as Core Logic

    SPA->>CORS: HTTP Request
    CORS->>RL: 通过
    RL->>LOG: 限流通过
    LOG->>APP: 记录请求
    APP->>AUTH: 解析身份
    AUTH->>ROUTER: 注入 current_user
    ROUTER->>CORE: 调用业务逻辑
    CORE-->>SPA: Response
```

### 3.3 续写生成数据流（系统主线）

这是整个系统最重要的数据流，务必先吃透：

```mermaid
sequenceDiagram
    participant U as 用户
    participant API as novels.py
    participant Gen as generator.py
    participant Ctx as context_assembly.py
    participant Lore as lore_manager.py
    participant World as world/ + outline_gen.py
    participant Sem as llm_semaphore.py
    participant AI as ai_client.py
    participant LLM as LLM API
    participant PC as prose_check + postcheck

    U->>API: POST /novels/{id}/continue/stream
    API->>Gen: continue_novel_stream()
    Gen->>Ctx: assemble_writer_context()
    Ctx->>Lore: match(chapter_text)
    Lore-->>Ctx: matched LoreEntry (按优先级)
    Ctx->>World: 查询 confirmed 实体/关系/systems
    Ctx->>World: fetch_outline_context() 当前卷+章纲
    World-->>Ctx: 相关实体 + 大纲上下文
    Ctx-->>Gen: WriterContext (预算化)
    Gen->>Gen: _build_continuation_prompt()
    Gen->>Sem: acquire_llm_slot()
    Sem-->>Gen: 槽位授予
    Gen->>AI: generate_stream(prompt)
    AI->>LLM: chat.completions.create(stream=True)
    loop NDJSON chunks
        LLM-->>AI: token chunk
        AI-->>U: yield token event
    end
    Gen->>Gen: _sanitize + _trim_to_target_chars
    Gen->>PC: prose_check + postcheck (非阻塞)
    PC-->>Gen: ProseWarning + PostcheckWarning
    Gen-->>U: 最终 Continuation + 调试警告
```

### 3.4 架构理解要点

1. **三层上下文合并**：章节文本（近期窗口）+ Lorebook（关键词触发）+ World Model（实体相关性门控）+ Outline（当前卷/章纲）四源在 `context_assembly.py` 汇聚，经 `apply_writer_context_budget` 按 **Priority 1: Systems → Priority 2: Entities → Priority 3: Relationships** 预算化注入。
2. **流式优先**：`continue_novel`（同步）与 `continue_novel_stream`（NDJSON 流式）双版本，前端用流式版本。
3. **生成后双层验证**：`prose_check.py`（散文质量：重复 n-gram、长段落、总结腔）+ `continuation_postcheck.py`（Lore Drift：新造专有名词、未授权称谓），均为**确定性、无状态、无 LLM 调用**，非阻塞地以 `debug` 字段返回前端。
4. **Copilot 异步作业模型**：`create run → poll status → get result → apply/dismiss`，通过 lease 机制管理并发，配额仅在 run 成功完成后实际 charge。
5. **语言感知贯穿始终**：`Novel.language` → `LanguagePolicy`（CJK 分词/匹配规则）→ `PromptKey` locale → 所有文本处理环节。

---

## 四、核心模块拆解

### 4.1 核心模块总览表

| 模块/子系统 | 主要职责 | 为什么重要 | 关键文件（行数） | 阅读优先级 |
| :--- | :--- | :--- | :--- | :--- |
| **续写引擎** | 编排续写全流程：prompt 构建 → LLM → 后处理 → 验证 | 系统核心价值入口 | `core/generator.py` (684) | ★★★ |
| **上下文组装** | 四源合并 + token 预算化注入 | 所有上下文策略的汇聚点 | `core/context_assembly.py` (604) | ★★★ |
| **AI 客户端** | 封装 OpenAI SDK，4 种调用模式 + 配额预约 | 唯一 LLM 通信层 | `core/ai_client.py` (567) | ★★★ |
| **后生成验证** | 散文质量 + Lore Drift 双层确定性检测 | 防漂移的最后一道闸 | `prose_check.py` (408) + `continuation_postcheck.py` | ★★ |
| **Lore Manager** | Aho-Corasick O(M) 多模式关键词匹配 | 上下文一致性的核心机制 | `core/lore_manager.py` (268) | ★★ |
| **大纲系统** | 卷纲/章纲生成 + 续写时注入当前卷/章纲 | ⭐ 新增模块，控制叙事节奏 | `core/outline_gen.py` (378) + `outline_domain.py` (159) | ★★ |
| **Copilot 系统** | 工具循环 Agent：研究/大纲探究 → 证据 → 建议 → apply | 系统中最复杂的子系统 | `core/copilot/` (7420) | ★（最后） |
| **World Model** | 实体/属性/关系/系统 CRUD + LLM 生成 + Worldpack | 结构化世界知识持久层 | `core/world/` (12 文件) | ★★ |
| **Window Index** | 滑动窗口倒排索引 + Freshness Contract + 后台作业 | Copilot 搜索性能基础 | `core/indexing/` + `derived_assets/` | ★ |
| **Bootstrap** | 从正文批量 LLM 提取实体/关系 | 世界模型冷启动 | `core/bootstrap.py` | ★ |

### 4.2 模块依赖关系图

```mermaid
graph LR
    Gen["generator.py<br/>续写引擎"] --> Ctx["context_assembly.py<br/>上下文组装"]
    Gen --> AI["ai_client.py<br/>LLM客户端"]
    Gen --> PC["prose_check +<br/>postcheck"]
    Gen --> OL["outline_gen.py<br/>大纲体系"]
    Ctx --> Lore["lore_manager.py<br/>关键词匹配"]
    Ctx --> World["world/crud.py<br/>世界模型"]
    Ctx --> OL
    Lore --> Cache["cache.py<br/>自动机缓存"]
    PC --> Lang["language_policy.py<br/>语言策略"]

    Copilot["copilot/<br/>工具循环Agent"] --> AI
    Copilot --> Scope["copilot/scope.py<br/>作用域快照"]
    Copilot --> Tools["copilot/research_tools.py<br/>研究工具"]
    Tools --> WIndex["indexing/<br/>窗口索引"]
    Tools --> World
    Copilot --> Sugg["copilot/suggestions.py<br/>建议编译"]
    Sugg --> Apply["copilot/apply.py<br/>应用到世界模型"]

    Boot["bootstrap.py"] --> AI
    Boot --> WIndex
    WIndex --> Jobs["derived_assets/jobs.py<br/>后台作业框架"]

    Config["config.py<br/>双模配置"] -.-> Gen
    Config -.-> AI
    Config -.-> Copilot
    Lang -.-> Lore
    Lang -.-> Ctx
```

### 4.3 重点模块深入

#### 🔧 generator.py — 续写引擎（684 行）

- **入口**：`continue_novel()` / `continue_novel_stream()`
- **内部流程**：`_build_continuation_prompt()` → `ai_client.generate(_stream)()` → `_sanitize_continuation_content()` → `_trim_to_target_chars()` → 后生成验证
- **关键设计**：
  - `PromptKey` 枚举驱动多语言 prompt 模板选择
  - `target_chars` 基于**字符数**而非 token 截断（适配 CJK）
  - `_THINK_BLOCK_RE` 正则清洗 LLM 输出中的思维链残留
  - 第 256 行 `fetch_outline_context(db, novel_id, next_chapter)` 注入当前卷的卷纲 + 章纲（⭐ 新增行为）
- **为什么先学它**：理解它就理解了数据流向

#### 🔧 context_assembly.py — 上下文组装（604 行）

- **核心函数**：
  - `assemble_writer_context()` — 续写场景，**visibility 门控**（排除 hidden）
  - `assemble_checker_context()` — 审校场景，包含 hidden + truth 数据
- **Aho-Corasick 实体发现**：`_find_relevant_entities()` 用 `pyahocorasick` 在章节文本匹配世界模型实体关键词，构建相关性 ID 集合
- **歧义关键词处理**：多实体共享同关键词 → 标记 ambiguous → 禁用自动匹配
- **⭐ 大纲集成**：第 30 行 `from app/core/outline_domain import OUTLINE_DISPLAY_TYPE`，大纲作为 `WorldSystem(display_type='outline')` 参与注入，但 `<world_knowledge>` 段排除大纲体系，`<outline>` 段改用新大纲体系填充（见 commit `c177b38`）
- **预算化**：`apply_writer_context_budget` 按三级优先级裁剪

#### 🔧 ai_client.py — LLM 客户端（567 行）

- **四种调用模式**：
  - `generate()` — 标准 chat completion
  - `generate_stream()` — NDJSON 流式
  - `generate_structured()` — 结构化输出（World 生成 / Bootstrap）
  - `generate_with_tools()` — tool call（Copilot）
- **关键设计**：
  - `_resolve_config()` 三级配置降级：请求参数 → hosted 服务端配置 → 用户设置
  - `stream_options={"include_usage": True}` 带降级重试（部分 provider 不支持）
  - 信号量 `max_concurrent_llm_calls` 控制并发上限
  - 配额预约模式：`reserve_quota` → generate → `charge`/`refund`
  - LLM 不可用（503）时不扣配额

#### 🔧 prose_check.py + continuation_postcheck.py — 后生成验证（⭐ 新增重点）

这是 DeepWiki 单列一章（2.5）的子系统，也是旧版 learning.md 完全缺失的部分。两者均为**确定性、无状态、轻量、零 LLM 调用、零 DB 读写**。

| 层 | 模块 | 检测对象 | 方法论 |
| :--- | :--- | :--- | :--- |
| **Prose Check** | `prose_check.py` | 散文结构问题（重复、长度、语气） | N-gram 分析 + 正则 |
| **Postcheck** | `continuation_postcheck.py` | Lore Drift（新造专有名词、未授权称谓） | 语言相关正则 + Aho-Corasick |

**Prose Check 规则表**：

| 规则码 | 描述 | 阈值 |
| :--- | :--- | :--- |
| `repeated_ngram` | LLM "循环"重复 | 3-6 gram 出现 ≥3 次 |
| `long_paragraph` | 难解析长段落 | CJK >600 字 / EN >250 词 |
| `abnormal_sentence_length` | 过长句子 | CJK >200 字 / EN >60 词 |
| `summary_tone` | 叙事→总结腔转换 | 匹配 "总之"/"Eventually..." |

**Postcheck Lore Drift 模式**（`continuation_postcheck.py`）：
- `《...》` 书名号内新名词、`【...】` 方括号新设定
- `名为/称为/其名/号称...` 命名提示
- 对话称呼中的新称谓

**语言分支**：CJK 系（zh/ja/ko）用字符级 n-gram（脚本范围 `一-鿿`、`぀-ヿ`）；空白系（en）用词级 tokenization。

#### 🔧 outline_gen.py + outline_domain.py — 大纲系统（⭐ 新增模块）

这是 2026-06 后新增的完整子系统，控制长篇叙事节奏，旧版 learning.md 完全未覆盖。

- **数据落点**：大纲不是独立表，而是 `WorldSystem(display_type='outline', name='大纲体系')`，其 `data` JSON 存 `{volume_number, volume_title, chapter_start, chapter_end, outline_text, chapters[]}`
- **`outline_domain.py`**：纯领域对象与策略（Pydantic 模型 `OutlineVolumeDraft` / `OutlineChapterDraft`，含 `suspense_density`、`cognitive_twist` 等叙事字段）
- **关键函数**：
  - `get_outline_state()` — 列出大纲 systems
  - `approve_outline_system()` — draft → confirmed
  - `fetch_outline_context(db, novel_id, chapter_number)` — 续写时定位当前卷 + 当前章纲
  - `generate_outline_system_stream()` — 流式生成卷纲/章纲
- **两条链路**（见 `docs/design-docs/outline-copilot-workflow.md`）：
  1. **大纲管理弹窗** → `/api/novels/{id}/outline/generate/stream` → 生成/审核卷纲章纲
  2. **大纲探究 Copilot** → 通用 `/world/copilot/...`（`mode='outline'`）→ 研究 + 建议 + apply

#### 🔧 copilot/ — Copilot 子系统（7420 行，系统最复杂）

```mermaid
graph TD
    subgraph "Copilot 工具循环"
        SysPrompt["prompting.py<br/>系统提示词构建 1527行"] --> Loop["tool_loop.py<br/>Agent循环 318行"]
        Loop --> Tools["research_tools.py<br/>find/open/read/load_scope_snapshot 941行"]
        Tools --> Snap["scope.py<br/>ScopeSnapshot 不可变快照 673行"]
        Tools --> WS["workspace.py<br/>运行时状态 209行"]
        Loop --> Sugg["suggestions.py<br/>建议编译 954行"]
        Sugg --> Apply["apply.py<br/>应用到世界模型 526行"]
        RunStore["run_store.py<br/>持久化+lease 175行"]
        Trace["tracing.py<br/>工具调用审计 294行"]
    end
```

- **后端中介代理（backend-mediated agency）**：LLM **不直接写库**，只参与工具循环收集证据、提出建议，后端编译验证后由用户显式 apply
- **四种工具**（确定性，无 LLM 记忆依赖）：
  - `find(query, scope)` — 搜索证据，scope 可为 `story_text`/`world_rows`/`all`/`outline`（⭐ `outline` 为新增）
  - `open(pack_id)` — 展开证据包全文
  - `read(target_refs)` — 读取 live world rows
  - `load_scope_snapshot` — 刷新世界快照
- **ScopeSnapshot**：运行开始时从 DB 加载的**不可变**世界状态快照（entities + relationships + systems + drafts），工具基于快照操作，不直接改 DB
- **EvidencePack**：结构化证据，带 `pack_id` 支持渐进式披露
- **建议编译（Suggestions）**：outline 模式只允许 3 类 suggestion：`update_outline_volume` / `update_outline_chapters` / `review_outline_issue`，编译时校验 `target_id` 对应的 system 是否存在且 `display_type='outline'`，否则降级为 non-actionable

#### 🔧 Window Index — 滑动窗口索引 + Freshness Contract（⭐ 新增重点）

DeepWiki 单列一章（3），这是旧版 learning.md 提及但未深入的部分。

- **本质**：对近期章节构建的实体倒排索引，msgpack 二进制序列化，存于 `Novel.window_index`
- **⭐ Freshness Contract**（新契约）：通过两个 revision 计数器判定新鲜度
  - `window_index_revision`（目标）vs `window_index_built_revision`（上次成功构建）
  - 四态：`MISSING` / `STALE` / `FRESH` / `FAILED`
  - 文本变更 → `mark_window_index_inputs_changed()` → revision++ → STALE
- **⭐ DerivedAssetJob 框架**：通用后台作业状态机（Claim → Execute → Persist → Idle Check）
  - lease 机制保证单一 worker 处理特定 asset
  - 构建期间若 `target_revision` 再增，自动启动新一轮构建追赶最新状态
  - `_window_index_build_lock` 线程锁（Jieba 分词 + Aho-Corasick 构建非线程安全）

---

## 五、技术栈分析

| 技术 / 框架 | 用途 | 出现位置 | 为什么重要 |
| :--- | :--- | :--- | :--- |
| **FastAPI** | 后端 Web 框架 | `app/main.py`, `app/api/` | 异步原生，自动 OpenAPI |
| **SQLAlchemy 2.x** | ORM | `app/models.py`, `app/database.py` | 声明式模型，SQLite/PostgreSQL 双引擎 |
| **Alembic** | DB 迁移 | `alembic/`（38 版本） | Schema 版本管理 |
| **Pydantic v2** | 配置与校验 | `app/config.py`, `app/schemas.py` | Settings 模式，类型安全 |
| **OpenAI Python SDK** | LLM 通信 | `core/ai_client.py` | AsyncOpenAI，流式 + tool call |
| **pyahocorasick** | 多模式字符串匹配 | `lore_manager.py`, `context_assembly.py` | O(M) 关键词匹配性能保证 |
| **msgpack** | 二进制序列化 | `core/indexing/` | Window Index 紧凑存储 |
| **structlog** | 结构化日志 | `app/main.py` | 生产 JSON 日志 |
| **React 19** | 前端框架 | `web/src/` | 并发渲染 |
| **TanStack Query 5** | 服务端状态 | `web/src/hooks/`（21 个） | 缓存/重试/乐观更新 |
| **Tailwind + Radix UI** | 样式 + 无障碍组件 | `web/src/components/` | 玻璃质感工作台布局 |

### 技术选型观察

- **SQLite（dev）/ PostgreSQL（prod）双引擎** — 开发体验与生产可靠性并重；WAL 模式 + `busy_timeout=5000` 缓解 SQLite 写锁
- **pyahocorasack** — 直接解决中文实体匹配性能问题（vs 逐个正则匹配）
- **OpenAI SDK** — 确保与大量兼容 provider（DeepSeek、本地模型）互操作

---

## 六、设计理念与原则

> 本节综合 DeepWiki 项目哲学 + 本地 `docs/DESIGN.md` + `docs/design-docs/core-beliefs.md`。

### 6.1 核心设计原则

| 原则 | 含义 | 代码体现 |
| :--- | :--- | :--- |
| **1. 世界优先，不让正文独自承担记忆** | 长篇核心问题是"继续写时别忘"，优先暴露世界结构而非藏在 prompt 背后 | World Model / Lorebook / Outline 一等公民 |
| **2. AI 建议默认非破坏** | 假设模型会犯错，交互必须"看见、核对、再决定" | Copilot 先证据后建议不落库；世界生成先草稿后确认；Prompt 编辑支持版本回滚 |
| **3. 工作面按任务分区，不按技术分区** | 用户沿写作任务自然切换，无需关心后端模块名 | Studio / Atlas / Prompt 管理 三工作面 |
| **4. URL 承载可恢复状态** | 刷新回原位，Copilot 建议可深链回目标 | Atlas/Studio 的 stage/entity/chapter 走路由参数 |
| **5. 所有 AI 动作给出上下文解释** | 帮用户判断是模型/上下文/设定问题 | 结果页、注入摘要、建议卡均说明"为何出现" |
| **6. 后端中介代理** | LLM 不直接写库，只提案 | Copilot tool loop + Suggestions + Apply 边界 |
| **7. 渐进式披露** | 先摘要后详情，省 token | EvidencePack `pack_id` 机制 |

### 6.2 关键设计模式

| 模式 | 应用位置 | 说明 |
| :--- | :--- | :--- |
| **策略模式** | `LanguagePolicy` | 每种语言有不同分词/匹配/截断规则 |
| **依赖注入** | `ToolLoopDeps` dataclass | Copilot 工具循环依赖构造器注入，便于测试 |
| **快照模式** | `ScopeSnapshot` | Copilot 运行时世界状态不可变快照 |
| **缓存失效** | `CacheManager` + `window_index_revision` | 语言变更触发自动机清除 + 索引版本推进 |
| **配额预约** | `QuotaReservation` | LLM 调用前预约，成功扣费，失败退还 |
| **lease 模式** | `CopilotRun` / `DerivedAssetJob` | 异步运行通过 lease token 管理生命周期，防僵尸 |
| **Freshness Contract** | Window Index 双 revision | 派生资产与源数据的一致性契约 |
| **SPA Fallback** | `_mount_spa_static_files()` | 非 `/api` 路径全返 `index.html`，前端路由接管 |

---

## 七、核心概念体系

### 7.1 核心概念速查

```mermaid
graph TD
    Novel["Novel (language)"] --> LP["LanguagePolicy<br/>分词/匹配规则"]
    Novel --> PK["PromptKey locale<br/>prompt 模板选择"]
    Novel --> WI["Window Index<br/>滑动窗口倒排索引"]

    LP --> LoreManager["LoreManager<br/>Aho-Corasick 关键词"]
    LP --> CtxAssembly["context_assembly<br/>实体发现+预算"]
    LP --> Postcheck["postcheck<br/>Lore Drift 检测"]

    ChapterText["章节文本"] --> LoreManager
    ChapterText -->|实体名匹配| CtxAssembly
    LoreManager -->|matched LoreEntry| CtxAssembly
    CtxAssembly -->|注入| Generator["generator prompt"]

    WorldModel["World Model"] --> Entity["WorldEntity<br/>draft/approved"]
    WorldModel --> Rel["WorldRelationship<br/>签名去重"]
    WorldModel --> Sys["WorldSystem<br/>含 display_type=outline"]
    Entity -.->|visibility 门控| CtxAssembly

    Outline["大纲体系"] -->|WorldSystem subtype| Sys
    Outline -->|fetch_outline_context| Generator

    Copilot["Copilot"] --> Snap["ScopeSnapshot<br/>不可变快照"]
    Copilot --> WS["Workspace<br/>可变运行态"]
    Copilot --> EP["EvidencePack<br/>渐进式披露"]
```

### 7.2 核心概念详解

**Lorebook（知识书）** — 关键词触发式上下文注入。`LoreEntry` 含多条 `LoreKey`（关键词/正则），章节文本匹配关键词时注入 `content`。优先级数值越低越优先（1=主角级）。**非结构化**，用户自由编写。与 World Model **平行**，非替换。

**World Model（世界模型）** — 结构化世界知识图谱：
- `WorldEntity`：人物/地点/物品/势力/事件，`status`(draft/approved)、`origin`(manual/bootstrap/worldpack/worldgen)、`visibility`(active/reference/hidden)
- `WorldEntityAttribute`：键值对，`surface` 为散文友好版本
- `WorldRelationship`：有向边，`label_canonical` 经规范化去重
- `WorldSystem`：世界规则，支持 `display_type`(list/hierarchy/graph/**outline**)

**visibility 三级**：`active`（用户可见 + 注入 LLM）/ `reference`（可见但不注入，省 token）/ `hidden`（仅系统/作者可知的"真相"，永不注入，用于剧情反转）

**Outline（大纲体系）** ⭐ — `WorldSystem(display_type='outline')` 的子类型，每卷卷纲对应一条，存卷号/卷名/章节范围/卷纲正文/章纲数组。状态机 `draft → confirmed`，**续写只消费 confirmed outline**。

**Window Index（滑动窗口索引）** — 近期章节实体倒排索引，msgpack 存储。`NovelIndex` 含 `entity_windows`（实体→窗口列表）与 `window_entities`（窗口→实体集）。支持 `find_entity_passages(name)` 与 `find_cooccurrence(a,b)`。受 Freshness Contract 约束。

**Copilot Tool Loop** — Agent 架构研究助手：`User Prompt → System Prompt（含世界摘要）→ LLM → 解析 tool_calls → dispatch(find/open/read) → 结果注入 → LLM 继续 → ... 最多 N 轮 → 最终 JSON 答案 → 编译 Suggestions`。

**Prompt 模板系统** — `PromptKey` 枚举 + locale 驱动多语言模板，`resolve_prompt_locale()` 确定语言，locale 回退链 `zh → en → DEFAULT_LOCALE`。`SnippetKey` 用于更小文本片段（章节标题格式、分隔符）。

---

## 八、典型使用场景

### 场景 1：基础续写（最简路径）

1. 上传 `.txt` → `POST /api/novels/upload`，`parser.py` 按**语言相关章节正则**（zh/ja/ko/en 各有模式）切分章节
2. 点击续写 → `POST /api/novels/{id}/continue/stream`
3. 加载近期 N 章 + 匹配的 Lorebook → 组装 → 流式返回 → 后生成验证

**代码路径**：`novels.py:continue_stream` → `generator.py:continue_novel_stream()` → `ai_client.py:generate_stream()` → `prose_check.py` + `continuation_postcheck.py`

### 场景 2：世界模型驱动的续写（完整路径）

1. Bootstrap 从文本提取实体 → `POST /api/novels/{id}/world/bootstrap`（实体 draft 态）
2. 用户 confirm → `POST /api/novels/{id}/world/entities/confirm`
3. 续写时 `context_assembly.py` 基于章节文本实体名匹配，拉取相关 approved 实体/关系
4. 世界上下文注入 prompt 的 `world_context` 段

### 场景 3：大纲驱动续写 ⭐

1. 通过大纲管理弹窗生成卷纲/章纲 → `/api/novels/{id}/outline/generate/stream`
2. 大纲 system 处 draft 态，`approve_outline_system()` 转 confirmed
3. 续写时 `generator.py:256` 调 `fetch_outline_context()` 定位当前卷 + 当前章纲
4. 注入 prompt 的 `<outline>` 段（`<world_knowledge>` 排除大纲体系）

### 场景 4：Copilot 大纲探究 ⭐

1. Copilot 分类卡选"大纲探究" → `openDrawer({mode:'outline', scope:'whole_book'})`
2. 创建通用 Copilot session，`derive_focus_variant()='outline'`
3. run 进入 tool loop：先看 auto-preload 的 outline systems + 全书薄概览，再 `find/open/read` 检索
4. 输出 `update_outline_volume` / `update_outline_chapters` / `review_outline_issue`
5. 用户 apply → `_merge_outline_volume_data` / `_merge_outline_chapters` → `stage_update_system()` 落回 `WorldSystem.data`

> ⚠️ 注意：`profile=broad_exploration`（全书范围）但 `focus_variant=outline`（大纲专题），首轮 preload 是全书薄概览 + outline 样本，**不是**单卷全文。

---

## 九、最佳实践与常见陷阱

### 9.1 推荐做法

1. **阅读顺序**：`main.py` → `config.py` → `models.py` → `ai_client.py` → `generator.py` → `context_assembly.py` → 验证层 → 子系统
2. **调试技巧**：`ENABLE_DEBUG_ENDPOINTS=true`，`GET /api/debug/settings` 验证运行时配置
3. **语言缓存失效**：修改 `Novel.language` 后**必须**调 `invalidate_novel_language_caches(db, novel_id)`
4. **理解 Copilot**：先读 `scope.py` + `workspace.py`（数据结构）→ `tool_loop.py`（流程）→ `prompting.py`（提示词）
5. **测试运行**：`scripts/uv_run.sh pytest tests/` — `conftest.py` 自动设 selfhost 模式并绕过认证

### 9.2 常见陷阱

1. **混淆 Lorebook 和 World Model** — 两套独立上下文来源，在 `generator.py` 平行合并，非替换
2. **忽略部署模式差异** — selfhost `get_current_user_or_default()` 返回默认用户；hosted 必须 JWT 认证
3. **低估语言策略影响** — CJK 分词/匹配规则完全不同，`LanguagePolicy` 影响 LoreManager、上下文组装、截断、postcheck 所有环节
4. **Copilot 并发控制** — `copilot_max_runs_per_session/per_user/global` 三级限制 + lease 超时机制，处理异步运行必须理解
5. **Worldpack 导入非幂等覆盖** — 已手动编辑数据会被保留，经 `worldpack_import_planner.py` 三阶段 plan 实现
6. **续写只消费 confirmed outline** ⭐ — Copilot apply 改完若仍 draft 态，续写不会自动注入
7. **Window Index Freshness** ⭐ — 文本变更后索引变 STALE，需 DerivedAssetJob 后台重建才能 FRESH；Copilot `find` 性能依赖索引新鲜度
8. **后生成验证非阻塞** ⭐ — `prose_check` / `postcheck` 的警告只进 `debug` 字段，**不会拦截**生成结果，前端单独面板展示

---

## 十、分阶段学习路径

### 高级路径（4 阶段）

| 阶段 | 学习目标 | 建议阅读内容 | 完成标志 |
| :--- | :--- | :--- | :--- |
| **Stage 1: 全景** | 系统骨架与请求生命周期 | `main.py` → `config.py` → `database.py` → `models.py` → `api/novels.py`（仅路由注册 + 续写端点） | 能画出"用户请求 → API → Core → LLM → 验证 → 响应"完整链路 |
| **Stage 2: 上下文引擎** | 掌握上下文工程全策略 | `ai_client.py` → `lore_manager.py` → `context_assembly.py` → `generator.py`（完整） → `prose_check.py` + `continuation_postcheck.py` | 能解释四源合并 + 预算化注入 + 后生成验证 |
| **Stage 3: 世界模型与大纲** | 结构化知识 + 大纲全生命周期 | `language.py` + `language_policy.py` → `core/world/crud.py` → `core/world/gen.py` → `outline_gen.py` + `outline_domain.py` → `core/indexing/` + `derived_assets/` → `core/bootstrap.py` | 能解释从文本提取→世界建模→大纲生成→上下文注入的闭环 |
| **Stage 4: Copilot** | Agent 架构工程实现 | `copilot/scope.py` → `workspace.py` → `research_tools.py` → `tool_loop.py` → `prompting.py` → `suggestions.py` → `apply.py` → `__init__.py`（1373 行主协调） | 能修改工具定义并理解完整 tool loop 生命周期 |

### 分阶段清单

#### Stage 1: 全景
- [ ] `lifespan()` 启动四件事：配置加载 → 安全验证 → 日志初始化 → DB 初始化（为何安全验证在 DB 前？）
- [ ] `_mount_spa_static_files()` 的 SPA fallback 机制
- [ ] 读完 `models.py` 所有模型，理解外键关系与索引设计
- [ ] 追踪 `POST /api/novels/{id}/continue/stream` 从路由到响应完整调用链

#### Stage 2: 上下文引擎
- [ ] `AIClient._resolve_config()` 三级配置降级
- [ ] `LoreManager.build_automaton()` + `match()` 双自动机设计
- [ ] `_find_relevant_entities()` 的 Aho-Corasick 实体发现
- [ ] `_build_continuation_prompt()` 的 system/user 组装 + outline 注入（第 256 行）
- [ ] `_sanitize_continuation_content()` + `_trim_to_target_chars()` 后处理链
- [ ] `prose_check_continuation()` 的四规则与语言分支
- [ ] `postcheck_continuation()` 的 Lore Drift 模式

#### Stage 3: 世界模型与大纲
- [ ] `LanguagePolicy` 对 CJK 分词的影响
- [ ] `generate_world_drafts()` 分块 + LLM 提取 + 合并流程
- [ ] `outline_domain.py` 的 Pydantic 模型与存储策略
- [ ] `fetch_outline_context()` 如何按 `chapter_number` 定位卷 + 章纲
- [ ] `worldpack_import.py` 三阶段同步与冲突处理
- [ ] `NovelIndex` 数据结构与 Freshness Contract 四态转换
- [ ] `DerivedAssetJob` 的 Claim/Lease/Execute 循环

#### Stage 4: Copilot
- [ ] `ScopeSnapshot` 加载与不可变语义
- [ ] `Workspace` 序列化/反序列化（中断恢复）
- [ ] `run_tool_loop()` 完整循环
- [ ] `EvidencePack` 渐进式披露设计
- [ ] `prompting.py` 意图分类与 outline workflow hint
- [ ] `compile_suggestions()` 如何将 LLM 回答转可操作建议
- [ ] outline 模式 3 类 suggestion 的编译校验
- [ ] `copilot/__init__.py`（1373 行）依赖注入与生命周期

---

## 十一、源码阅读目标问题清单

### 入口与流程
1. `app/main.py:lifespan()` 启动做哪四件事？为何安全验证在 DB 初始化前？
2. `POST /api/novels/{id}/continue/stream` 从 FastAPI 到首个 NDJSON chunk 经哪些函数？
3. `ai_client.py` 的信号量 `max_concurrent_llm_calls` 如何实现？何时阻塞？
4. `prose_check` 与 `postcheck` 为何设计为非阻塞？它们的输出如何到达前端？

### 核心抽象
5. `LoreManager` 为何维护两个 Aho-Corasick 自动机？各解决什么问题？
6. `ScopeSnapshot` 为何设计为不可变？Copilot 如何感知世界模型实时变更？
7. Window Index 的 Freshness Contract 双 revision 如何防止"读到过期索引"？
8. `DerivedAssetJob` 的 Idle Check 为何在构建结束后再次检查 `target_revision`？

### 模块协作
9. `context_assembly.py` 中 Lorebook 匹配与 World Model 实体发现是独立还是有依赖？
10. `generator.py` 的 `world_context` / `lorebook_context` / `outline` 参数各从哪来？合并策略？
11. ⭐ `<world_knowledge>` 为何排除大纲体系，`<outline>` 改用新大纲体系？（commit `c177b38`）
12. Copilot `find` 工具搜索 `story_text` 为何优先用 Window Index 而非直接查库？
13. ⭐ `prose_check.py` 的语言分支如何根据 `novel_language` 切换 n-gram 提取策略？

### 设计权衡
14. selfhost/hosted 的 `.env` 优先级为何反转？安全考量？
15. `CopilotRun` 的 lease 在何场景触发 `lease_lost_error`？恢复策略？
16. World Model entity 为何用 `confirmed` + `draft` 双状态而非直接生效？
17. 后生成验证用确定性规则而非 LLM-as-judge，权衡了什么？

### 扩展思考
18. 添加新 Lorebook 匹配策略（如语义匹配）需改哪些文件？
19. 支持新语言（如法语）需创建哪些文件、改哪些配置？
20. 将 Copilot 改为流式输出（边生成边返回），`tool_loop.py` 需哪些改动？
21. ⭐ 添加新的大纲 suggestion 类型（如 `update_outline_volume_order`）需触碰哪些编译/apply 节点？

---

## 十二、参考资源

### 项目内文档（本地仓库 `docs/`）
- `docs/ARCHITECTURE.md` — 系统结构、模块边界、运行模式
- `docs/DESIGN.md` — 产品与交互设计原则
- `docs/design-docs/core-beliefs.md` — Agent-first 工作原则
- `docs/design-docs/outline-copilot-workflow.md` ⭐ — 大纲探究 Copilot 完整工作流（含 3 张 Mermaid + 表结构字段映射）
- `docs/generated/repo-scan.md` — 仓库深度扫描快照（2026-07-04）
- `docs/learning.md` — 旧版学习指南（2026-05-01，**未覆盖 outline/验证层**，本指南已取代）
- `docs/FRONTEND.md` / `docs/CICD.md` / `docs/SECURITY.md` — 专项约束

### DeepWiki（Hurricane0698/novelwriter）
8 大主题领域：Project Overview / Backend Core Systems / Window Index & Bootstrap / Novel Copilot / Frontend / Deployment / Data Assets / Glossary

### 建议阅读顺序（按行数）
1. `app/main.py` — 全局视图
2. `app/config.py` — 配置体系
3. `app/models.py` — 数据模型全貌
4. `app/core/ai_client.py` (567) — LLM 通信层
5. `app/core/generator.py` (684) — 续写核心
6. `app/core/lore_manager.py` (268) — 关键词引擎
7. `app/core/context_assembly.py` (604) — 上下文编排
8. `app/core/prose_check.py` (408) + `continuation_postcheck.py` — 验证层 ⭐
9. `app/core/outline_gen.py` (378) + `outline_domain.py` (159) — 大纲 ⭐
10. `app/core/copilot/scope.py` + `workspace.py` → `tool_loop.py` → `__init__.py` (1373) — Copilot

---

## 十三、总结

### 项目亮点

1. **上下文工程实战范例** — 多源异构上下文（章节文本 + 关键词匹配 + 实体图谱 + 大纲）的合并、过滤、预算化注入策略，是 LLM 应用开发中极具参考价值的模式
2. **生成后确定性验证层** ⭐ — `prose_check` + `continuation_postcheck` 用零成本规则捕获 LLM "循环"与 Lore Drift，是"不信任模型输出"理念的具体落地
3. **Agent 架构工程化实践** — Copilot 的 tool loop 不是简单 ReAct 循环，而是包含 scope 快照、workspace 持久化、lease 管理、证据渐进披露、建议编译校验的完整工程系统
4. **派生资产 Freshness Contract** ⭐ — Window Index 的双 revision 契约 + DerivedAssetJob 后台框架，是派生数据与源数据一致性问题的教科书式解法
5. **多语言策略模式** — `LanguagePolicy` 抽象 CJK 文本处理差异，跨语言系统设计良好范例

### 适合谁学习

- **构建 LLM 应用的后端工程师** — 上下文工程、流式 API、配额管理、后生成验证的实践模式
- **AI Agent 架构开发者** — Copilot 是完整的 tool-augmented agent 工程范例
- **处理 CJK 文本的开发者** — 语言策略 + Aho-Corasick 关键词匹配系统有直接参考价值
- **派生数据/索引系统设计者** — Freshness Contract + 后台作业框架的工程化方案

### 与上游 DeepWiki 的对齐说明

本指南所有架构性陈述均与 DeepWiki（Hurricane0698/novelwriter）一致并经本地源码交叉验证。⭐ 标记的内容（outline 系统、后生成验证层细节、Window Index Freshness Contract、大纲探究 Copilot 工作流）基于本地仓库较 DeepWiki 快照更新的代码与 `docs/design-docs/outline-copilot-workflow.md` 补充，置信度 **High**。

### 下一步行动

1. 克隆仓库，按"快速开始"跑通本地环境
2. 按 Stage 1 路径阅读源码，在 `continue_novel_stream` 关键函数打断点调试
3. 尝试回答"源码阅读目标问题清单"前 8 题，验证理解深度
4. 对照 `docs/design-docs/outline-copilot-workflow.md` 的 Mermaid 图，跑通一次大纲探究 Copilot 全流程

---

**说明**：本地已存在 `docs/learning.md`（2026-05-01 旧版），但缺失 outline 系统、prose/postcheck 验证层、Window Index Freshness Contract、DerivedAssetJob 框架、大纲探究 Copilot 等后续新增的核心子系统。本指南已完整覆盖这些缺口，建议作为最新版本使用。

---

**文档元信息**
- 生成日期：2026-07-06
- 证据来源：DeepWiki (Hurricane0698/novelwriter) + 本地源码 + `docs/design-docs/`
- 覆盖范围：截至 commit `0bdc186`（2026-07-06）的系统架构与核心模块
- 目标读者：Advanced（FastAPI + React + LLM 工程经验）
