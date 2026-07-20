# Grok2API 学习指南

> 生成时间：2026-07-14
> 项目仓库：https://github.com/chenyme/grok2api
> 目标读者：中级（熟悉 Go / HTTP / REST，希望理解架构与协议实现细节）
> 聚焦问题：① Grok Build / Web / Console 三者区别　② 出口代理（Egress）　③ 2API 协议实现　④ 项目架构设计

---

## 目录
- [项目概述](#项目概述)
- [聚焦问题一：Grok Build / Web / Console 三者区别](#聚焦问题一grok-build--web--console-三者区别)
- [聚焦问题二：出口代理（Egress）的含义与使用](#聚焦问题二出口代理egress的含义与使用)
- [聚焦问题三：2API 的协议实现](#聚焦问题三2api-的协议实现)
- [聚焦问题四：项目架构设计](#聚焦问题四项目架构设计)
- [技术栈分析](#技术栈分析)
- [学习路径建议](#学习路径建议)
- [源码阅读目标问题清单](#源码阅读目标问题清单)
- [最佳实践与常见陷阱](#最佳实践与常见陷阱)
- [参考资源](#参考资源)
- [总结](#总结)

---

## 项目概述

### 项目简介
Grok2API 是一个**纯 Go 实现的 Grok API 网关**。它把 Grok 的三种上游接入形态——**Grok Build（OAuth）、Grok Web（SSO）、Grok Console（SSO）**——组织成各自独立的账号池，对外统一暴露 **OpenAI 风格接口**（Responses / Chat Completions / Images / Videos）和 **Anthropic Messages 兼容接口**，并附带账号、模型、密钥、用量、出口代理的后台管理 UI。

一句话心智模型：**它是 Grok 三种"客户端身份"与 OpenAI/Anthropic 标准协议之间的翻译层 + 多账号调度网关。**

### 解决的问题
1. Grok 没有官方开放 API，只有 Web/Console/Build 三种消费端形态，各自协议私有、各自计费。
2. 想用标准 OpenAI/Anthropic SDK 调用 Grok，需要一个"协议适配 + 账号池调度"中间层。
3. 多账号场景需要优先级、并发、额度、冷却、故障切换等调度能力，单账号无法满足稳定性需求。

### 适用场景
- 用 OpenAI/Anthropic SDK 直接驱动 Grok 模型
- 多 Grok 账号负载均衡、额度耗尽自动切换
- 团队/个人搭建私有大模型网关，统一计费与审计

### 新手先知道什么
- **心智模型**：网关 = 协议翻译（transport）+ 调度编排（gateway）+ 上游适配（provider adapter）。
- **范围边界**：本项目是"消费端账号"的反向代理，不是 Grok 官方 SDK，也不做模型训练。
- **不要先钻**：不要一开始就读 `responses_*.go` 的协议字段映射细节，先理解三层分层与 `Definition` 契约。

---

## 聚焦问题一：Grok Build / Web / Console 三者区别

这是本项目最核心的概念。三者是 **Grok 的三种不同上游消费端形态**，对应三个独立的 Provider 渠道（`account.Provider`）。**源码目录名与产品名的映射**容易让人困惑，先记住下表：

| 产品名（README/UI） | `Provider` 常量 | 源码包目录 | 心智标签 |
|---|---|---|---|
| **Grok Build** | `grok_build` | `infra/provider/cli` | "开发者 CLI / 计费 API" |
| **Grok Web** | `grok_web` | `infra/provider/web` | "网页版 Grok，含图片/视频" |
| **Grok Console** | `grok_console` | `infra/provider/console` | "控制台，无状态 Responses" |

> ⚠️ **关键陷阱**：`cli` 目录 = Grok **Build**，不是"命令行工具"。Build 渠道用 OAuth（Device OAuth / OAuth JSON）接入，是唯一带计费（billing）额度的渠道。

### 1.1 三者的能力契约对比

项目用一个权威的静态描述对象 `provider.Definition`（位于 `infra/provider/definition.go`）集中声明每个 Provider 的能力边界。这是**理解三者区别的最权威来源**：

| 维度 | Grok Build (`cli`) | Grok Web (`web`) | Grok Console (`console`) |
|---|---|---|---|
| **模型目录** | `remote`（从上游动态发现） | `static`（内置静态） | `static`（内置静态） |
| **模型能力** | `Responses` | `Chat`/`Image`/`ImageEdit`/`Video` | `Responses` |
| **额度来源** | `billing`（真实计费） | `remote_window`（远端窗口） | `local_window`（本地滑动窗口） |
| **认证类型** | `OAuth`（支持 Refresh + Device OAuth） | `SSO` | `SSO` |
| **对话协议** | Responses/Chat/Messages + Compact + StoredResponses | Responses/Chat/Messages + StoredResponses | Responses/Chat/Messages |
| **媒体能力** | 无 | 图片生成/编辑 + 视频生成 | 无 |
| **Usage 统计** | `upstream`（上游权威） | `estimated`（本地估算） | `upstream` |
| **特殊策略** | — | `RetryForbiddenAsEgress`（403 重试出口） | — |

源码对照（`cli/definition.go` vs `web/definition.go` vs `console/definition.go`）：

```go
// Build：唯一带计费、OAuth、Device OAuth、Compact 的渠道
Definition{ Provider: ProviderBuild, Quota: QuotaBilling,
    Credential: {AuthType: OAuth, Refresh: true, DeviceOAuth: true},
    Conversation: {..., Compact: true, StoredResponses: true} }

// Web：唯一支持媒体（图片/视频）、Usage 估算、403 转出口重试
Definition{ Provider: ProviderWeb, Quota: QuotaRemoteWindow,
    ModelCapabilities: {Chat, Image, ImageEdit, Video},
    Media: {ImageGeneration, ImageEdit, VideoGeneration},
    Inference: {Usage: Estimated, RetryForbiddenAsEgress: true} }

// Console：最简单，无状态 Responses，本地窗口计费
Definition{ Provider: ProviderConsole, Quota: QuotaLocalWindow,
    Credential: {AuthType: SSO}, Conversation: {Responses, Chat, Messages} }
```

### 1.2 实现层面的区别

三个 Provider 各有一个 `Adapter`（实现 `provider.Adapter` + `provider.DefinitionAdapter` 接口），但**目录名 ≠ 产品名**，因为它们对接的上游协议不同：

```mermaid
graph LR
    A[统一请求 Responses/Chat/Messages] --> R[provider.Registry 能力查询]
    R -->|grok_build| B[cli.Adapter<br/>OAuth + billing API]
    R -->|grok_web| W[web.Adapter<br/>SSO 私有协议 含媒体]
    R -->|grok_console| C[console.Adapter<br/>SSO 无状态 Responses]
    B --> UB[(Grok Build 上游)]
    W --> UW[(Grok Web 上游)]
    C --> UC[(Grok Console 上游)]
```

| Provider 包 | 上游协议形态 | 接入方式 | 关键文件 |
|---|---|---|---|
| `provider/cli` (Build) | OAuth Bearer + Codex 风格 Responses | Device OAuth / OAuth JSON 导入 | `oauth.go`, `responses_*.go`, `billing.go` |
| `provider/web` (Web) | SSO Cookie 私有协议 | SSO JSON / 逐行 SSO Token | `definition.go`, `import.go` |
| `provider/console` (Console) | SSO 无状态 Responses | SSO JSON | `definition.go`, `catalog.go` |

**核心区别总结**：
- **Build** 是"开发者计费 API"，能力最全（Compact 压缩、存储式 Responses、动态模型发现、OAuth 自动刷新），但不支持图片/视频。
- **Web** 是"网页版逆向"，唯一支持图片生成/编辑和视频生成，但 Usage 需本地估算，且 403 可能是 Cloudflare anti-bot（故有 `RetryForbiddenAsEgress`）。
- **Console** 是"控制台形态"，最轻量，仅无状态文本 Responses，额度走本地窗口。

---

## 聚焦问题二：出口代理（Egress）的含义与使用

### 2.1 含义

**出口代理（Egress）= 项目访问上游 Grok 时所走的"网络出口节点"**。

Grok（尤其 Web 渠道）对请求来源有严格的 **Cloudflare anti-bot 检测**：直接用服务器 IP 请求，容易触发 403。Egress 机制让每个上游请求可以从一个**配置了代理 IP、浏览器 User-Agent、Cloudflare Cookie 的"出口节点"**发出，从而：
1. **绕过 anti-bot**：用住宅/干净代理 IP + 浏览器指纹伪装。
2. **多出口负载均衡**：多个代理节点轮换，避免单 IP 被风控。
3. **会话粘滞（affinity）**：同一会话固定走同一出口，维持 Cookie 连续性。

> 领域模型位置：`domain/egress/egress.go`。`Node`（出口节点）= 代理 URL + UA + Cloudflare Cookie + 健康度 + 冷却状态。

### 2.2 出口的四种 Scope

Egress 按 Provider 维度划分作用域，外加一个 Web 资产专用作用域：

| Scope | 用途 |
|---|---|
| `grok_build` | Build 渠道出口（标准 HTTP 客户端，无浏览器伪装） |
| `grok_web` | Web 渠道出口（浏览器指纹 + CF Cookie） |
| `grok_console` | Console 渠道出口 |
| `grok_web_asset` | Web 媒体资源（图片/视频）下载出口，找不到时 fallback 到 `grok_web` |

### 2.3 三种模式

`egress.Mode` 定义了出口的组织方式：
- **`direct`**：不走代理，直接用本机 IP 请求（默认 fallback）。
- **`single`**：单节点模式，所有请求走一个指定出口。
- **`pool`**：节点池模式，按健康度/并发负载动态选择。

### 2.4 核心机制：Lease（租约）+ 选择 + 反馈

出口代理的运行时核心在 `infra/egress/manager.go` 的 `Manager`。流程是经典的 **Acquire → 用 → Feedback** 租约模型：

```mermaid
sequenceDiagram
    participant GA as Gateway/Adapter
    participant M as Egress Manager
    participant DB as EgressRepository
    participant UP as Grok 上游

    GA->>M: Acquire(scope, affinity)
    M->>DB: ListEgressNodes(scope) [带1s缓存+singleflight]
    M->>M: 过滤启用+未冷却节点
    Note over M: 无节点→direct fallback<br/>有节点→selectNode(健康度/负载/affinity哈希)
    M-->>GA: Lease{ProxyURL, UA, CFCookies, client}
    GA->>UP: 经代理发请求
    UP-->>GA: 响应(status/err)
    GA->>M: Feedback(nodeID, status, err)
    M->>DB: 更新 Health/Cooldown/FailureCount
    Note over M: 2xx→Health+0.1<br/>403(非Build)→anti-bot降健康<br/>5xx/err→指数退避冷却
    GA->>M: Release() (inflight计数-1)
```

**关键设计点**（源码 `manager.go`）：

1. **节点选择策略**（`selectNode`）：
   - 有 `affinity`（会话粘滞）：用 `sha256(affinity)` 哈希固定选一个节点，健康度<0.8 时才退化为选最健康的。
   - 无 affinity：选 **inflight 并发数最少** 的节点，并列时选健康度最高的。

2. **健康度反馈**（`Feedback`）—— 区分对待状态码：
   - 成功：`Health = min(1, +0.1)`，清零失败计数。
   - `401/429`：不动健康度（这是账号问题，不是出口问题）。
   - **`403` 且非 Build 渠道**：判定为 anti-bot 拒绝，降健康度、失效客户端缓存。
   - **`403` 且是 Build 渠道**：**故意不降健康度**——Build 的 403 可能是账号权限/额度/Token 问题，不能误判为 Web anti-bot（源码注释明确说明）。
   - 其他错误：指数退避冷却（`30s * 2^(failures-1)`，上限 10 分钟）。

3. **客户端区分**（`clientFor`）：
   - **Build 渠道**：`newBuildClient` —— 标准 HTTP 客户端 + 代理。
   - **Web/Console 渠道**：`newBrowserClient` —— **浏览器指纹客户端**（TLS 指纹伪装），这才是绕 anti-bot 的关键。

4. **缓存与并发控制**：
   - 节点列表 1 秒快照缓存 + `singleflight` 防穿透。
   - `inflight` map 记录每节点并发数，用于负载均衡。
   - 客户端按 `fingerprint`（proxy+ua+cookies 哈希）缓存，变更时 `CloseIdleConnections`。

### 2.5 使用方式

在管理后台 `/api/admin/v1/egress`（`transport/http/egress/handler.go`）配置出口节点：填写代理 URL、UA、Cloudflare Cookie，绑定到对应 Scope。配置后，对应 Provider 的请求会自动经出口节点发出；**不配置则自动 `direct` 直连**（`AcquireIfConfigured` 方法返回"未配置"标记，调用方退化为直连）。

> Provider Adapter 通过 `SetEgress(manager)` 注入出口管理器（见 `cli/adapter.go:57`），在构造上游请求时 `Acquire` 租约。

---

## 聚焦问题三：2API 的协议实现

"2API"指**把 Grok 的私有协议反向封装成标准 OpenAI/Anthropic 协议**。本项目的协议实现分两层：**对外标准协议入口** + **对内统一抽象 + 协议转换**。

### 3.1 对外标准协议入口（transport 层）

所有标准 API 挂在 `/v1` 路由组下（`transport/http/server.go`），由 `inference.Handler` 注册（`transport/http/inference/handler.go:49`）：

| 标准端点 | 方法 | 对应协议 |
|---|---|---|
| `/v1/responses` | POST | OpenAI Responses API |
| `/v1/chat/completions` | POST | OpenAI Chat Completions |
| `/v1/messages` | POST | **Anthropic Messages API** |
| `/v1/images/generations` | POST | OpenAI Images |
| `/v1/images/edits` | POST | OpenAI Images Edit |
| `/v1/videos/generations` | POST | 视频生成（异步） |
| `/v1/videos/:requestId` | GET | 查询视频任务 |
| `/v1/responses/compact` | POST | Build 专有：压缩上下文 |
| `/v1/responses/:responseId` | GET/DELETE | 有状态 Responses |
| `/v1/models` | GET | 模型列表 |

中间件链：`TrafficReady` 检查 → `ClientAuth`（Client Key 鉴权）→ Handler。

> **鉴权模型**：对外用项目自管的 **Client Key**（`domain/clientkey`），不是 Grok 账号凭据。Client Key 是用户发给网关的钥匙；网关内部再用 Grok 账号池凭据访问上游。

### 3.2 协议转换的核心抽象：`provider.Response` + `ForwardResponse`

2API 的"翻译"不在 transport 层做字段拼接，而是建立在**统一中间表示**之上：

```mermaid
graph TB
    subgraph "对外标准协议"
        R1[/v1/responses OpenAI/]
        R2[/v1/chat/completions OpenAI/]
        R3[/v1/messages Anthropic/]
    end
    R1 --> G[Gateway.Service<br/>模型路由+账号选择+故障切换]
    R2 --> G
    R3 --> G
    G -->|统一请求| ADP[provider.Adapter.ForwardResponse]
    ADP -->|标准化 provider.Response<br/>含流式 Body + Finalize 回调| G
    G -->|按请求协议序列化| R1
    G --> R2
    G --> R3
    ADP --> UP[Grok 上游私有协议]
```

**核心接口**（`infra/provider/provider.go:227`）——每个 Provider Adapter 实现它：

```go
type Adapter interface {
    Provider() account.Provider
    // 核心：把统一请求转发到上游，返回标准化 Response
    ForwardResponse(ctx, request ResponseResourceRequest) (*Response, error)
    ListModels(ctx, credential) ([]string, error)
    GetBilling(ctx, credential) (account.Billing, error)
    RefreshCredential(ctx, credential) (RefreshedCredential, error)
    // ...Device OAuth、导入、图片/视频等
}
```

**`provider.Response`**（标准化中间表示）是 2API 的关键：它把上游各种私有流式格式统一成 `Body io.ReadCloser + Finalize func(usage, responseID, errorCode)`。这样 Gateway 只需处理一份中间表示，再按客户端请求的协议（OpenAI/Anthropic）序列化输出。

### 3.3 三种对话协议的归一化路径

以 `cli/adapter.go` 的 `ForwardResponse` 为例（行 77-199），关键逻辑：
- 入参 `request.Operation` 区分是 `Responses` / `Chat` / `Messages`。
- **Chat / Messages 请求会被先转成内部 Responses 语义**（`request.Operation == Chat || Messages` 分支），再发给上游。
- 这意味着**上游只认 Responses 协议**，Chat/Messages/Responses 三种对外协议在 Adapter 内部统一收敛到 Responses，再由 Gateway 按客户端期望格式反向序列化。

协议归一化的具体映射在 `provider/cli/responses_*.go`（`responses_input.go` 输入转换、`responses_response.go` 响应转换、`responses_tools.go` 工具调用、`responses_codex_tools.go` Codex 工具适配）。**这是源码最密集、最值得深读的部分。**

### 3.4 流式（SSE）处理

- 对外流式由 `Gateway.Result.Body io.ReadCloser` 承载（`gateway/service.go`）。
- `Streaming bool` 字段（`Input` 结构）控制是否 SSE。
- `Finalize` 回调在流结束后收口 usage 计量与审计——**usage 不在流中解析，而是在流结束后由 Provider 上报或本地估算**（对应 `UsageUpstream` vs `UsageEstimated`）。

---

## 聚焦问题四：项目架构设计

### 4.1 整体分层（经典 Go DDD / 端口适配架构）

```mermaid
graph TB
    subgraph "表现层 transport/http"
        T1[inference Handler<br/>/v1 标准协议]
        T2[admin Handlers<br/>账号/模型/密钥/出口/审计]
        T3[middleware<br/>ClientAuth]
    end
    subgraph "应用层 application"
        A1[gateway.Service<br/>编排:路由+选择+切换+审计]
        A2[account.Service<br/>账号池调度]
        A3[egress.Service<br/>出口应用逻辑]
        A4[其它: model/clientkey/audit/...]
    end
    subgraph "领域层 domain"
        D1[account/model/egress<br/>clientkey/audit/media]
    end
    subgraph "基础设施 infra"
        I1[provider/cli|web|console<br/>上游协议适配]
        I2[egress Manager<br/>出口租约+健康反馈]
        I3[persistence/relational<br/>SQLite/GORM 仓储]
        I4[security Cipher<br/>凭据加密]
    end
    T1 --> A1
    T2 --> A2
    T2 --> A3
    A1 --> I1
    A1 --> A2
    A1 --> I2
    A2 --> D1
    I1 --> D1
    I1 --> I2
    A1 & A2 & A3 --> I3
    I3 --> D1
```

| 层 | 目录 | 职责 |
|---|---|---|
| **transport/http** | `internal/transport/http` | Gin 路由、HTTP DTO、鉴权中间件 |
| **application** | `internal/application` | 用例编排（gateway 编排核心、account 调度、egress 等） |
| **domain** | `internal/domain` | 纯领域模型与契约（account/model/egress/audit…） |
| **infra** | `internal/infra` | 上游适配（provider）、出口（egress）、持久化（persistence）、加密（security） |

### 4.2 核心编排：`gateway.Service`

`application/gateway/service.go` 是整个网关的大脑，串联协议转换全流程：

```mermaid
sequenceDiagram
    participant C as 客户端 SDK
    participant H as inference Handler
    participant G as gateway.Service
    participant S as Selector 账号选择
    participant A as account.Service
    participant E as Egress Manager
    participant P as provider.Adapter
    participant UP as Grok 上游

    C->>H: POST /v1/chat/completions (ClientKey)
    H->>G: Forward(Input{model, body, streaming})
    G->>G: 模型路由 publicID→provider+upstreamModel
    G->>S: 选账号(优先级/并发/额度/冷却/粘滞)
    S->>A: 取可用凭据
    G->>E: Acquire(scope, affinity)
    E-->>G: Lease(出口节点)
    G->>P: ForwardResponse(统一请求)
    P->>UP: 经出口发上游私有请求
    UP-->>P: 流式响应
    P-->>G: provider.Response{Body, Finalize}
    G-->>H: Result(按客户端协议序列化)
    H-->>C: SSE 流式
    Note over G: 失败→failure.go 故障切换到下一账号<br/>成功→Finalize 记录 usage/审计
```

Gateway 子文件职责（`application/gateway/`）：
- `service.go`：主流程、模型路由、审计收口。
- `selector.go`：账号选择策略。
- `attempt.go`：单次尝试封装。
- `failure.go`：**故障分类与切换决策**（区分账号问题 vs 出口问题 vs 上游限流）。
- `egress_audit.go`：出口选择审计。
- `timing.go`：耗时计量。
- `video.go`：异步视频任务。

### 4.3 关键设计原则

| 原则 | 体现 |
|---|---|
| **能力契约驱动** | `provider.Definition` 是 Provider 的权威静态描述，`Validate()` 在启动时自洽校验，防接口与路由漂移（`definition_contract_test.go` 契约测试） |
| **端口适配分离** | `domain` 定义接口，`infra` 实现适配器；Provider 协议细节封装在各自 Adapter，上层只依赖 `provider.Adapter` 接口 |
| **中间表示解耦** | `provider.Response` 作为协议转换的统一中间层，三类对外协议共享一套上游转换逻辑 |
| **调度与协议正交** | 账号调度（selector）、出口调度（egress manager）与协议转换（adapter）三者独立，可单独演进 |
| **可观测的安全边界** | 凭据全加密存储（`security.Cipher`），Client Key 与上游账号分离鉴权 |

### 4.4 启动装配

入口 `cmd/grok2api/main.go` → `internal/app/startup.go` / `application.go`：注册三个 Provider Adapter 到 `provider.Registry`，装配各 application Service，建表（`persistence/relational/schema.go`），挂 Gin 路由。

---

## 技术栈分析

| 技术 / 框架 | 用途 | 出现位置 | 为什么重要 |
|---|---|---|---|
| **Go 1.26** | 后端主语言 | `backend/` | 高并发网关场景的标准选择 |
| **Gin** | HTTP 路由与中间件 | `transport/http/server.go` | 对外协议入口 |
| **GORM** | ORM / 持久化 | `infra/persistence/relational` | 账号/模型/审计/出口仓储，默认 SQLite |
| **React 19** | 管理后台 UI | `frontend/` | 账号/模型/出口/用量管理 |
| **singleflight** | 防缓存穿透 | `infra/egress/manager.go` | 出口节点列表并发加载去重 |
| **TLS 指纹客户端** | anti-bot 绕过 | `infra/egress/tlsclient.go` | Web 渠道浏览器伪装的核心 |
| **AES Cipher** | 凭据加密 | `infra/security` | OAuth Token / SSO Cookie / 代理 URL 落库加密 |
| **swag / gin-swagger** | API 文档 | `docs/`, `server.go` | 后台 API 自文档 |

---

## 学习路径建议

| 阶段 | 学习目标 | 建议阅读内容 | 完成标志 |
|---|---|---|---|
| **入门** | 建立心智模型，跑通服务 | README、`config.example.yaml`、`main.go`、`server.go` 路由表 | 能说出三层分层 + 三 Provider 区别 |
| **进阶** | 理解协议转换主链路 | `provider/definition.go`、`provider.go`(Adapter 接口)、`gateway/service.go`、`inference/handler.go` | 能画出"客户端→Handler→Gateway→Adapter→上游"完整链路 |
| **深入** | 理解调度与出口 | `gateway/selector.go`、`gateway/failure.go`、`infra/egress/manager.go`、`cli/responses_*.go` | 能解释故障切换、出口健康反馈、协议归一化细节 |

### 分阶段清单

#### 入门阶段
- [ ] 读 README，理解"三 Provider 网关"定位
- [ ] 对照本文 Provider 映射表，记住 `cli=Build / web=Web / console=Console`
- [ ] 看 `server.go` 梳理 `/v1` 与 `/api/admin/v1` 两组路由
- [ ] 理解 `provider.Definition` 是能力契约的权威来源

#### 进阶阶段
- [ ] 读懂 `provider.Adapter` 接口与 `ForwardResponse` 返回的 `provider.Response`
- [ ] 跟踪一次 `/v1/chat/completions` 请求如何穿过 Handler → Gateway → Adapter
- [ ] 理解 Chat/Messages 在 Adapter 内部如何收敛为 Responses 语义
- [ ] 理解 Client Key（对外）与 Grok 账号凭据（对上游）是两套独立鉴权

#### 深入阶段
- [ ] 读 `gateway/selector.go` + `failure.go`，理解账号优先级/并发/额度/冷却/粘滞与故障分类切换
- [ ] 读 `infra/egress/manager.go`，理解 Lease 模型、健康反馈的状态码分级、Build vs Web 的 403 差异处理
- [ ] 读 `cli/responses_input.go` + `responses_response.go`，理解 OpenAI ↔ Grok 协议字段映射
- [ ] 理解 `RetryForbiddenAsEgress` 如何让 Web 403 触发出口重试

---

## 源码阅读目标问题清单

- 入口在哪里？`main.go` → `app/startup.go` → `server.go` 如何装配路由与 Service？
- 三 Provider 如何被注册？`provider.Registry` 在哪里组装三个 Adapter？契约测试如何防漂移？
- `provider.Definition` 声明的能力，如何被 Gateway 在运行时查询并约束行为？
- 一次 `/v1/messages`（Anthropic 协议）请求，如何变成 Grok 上游的 Responses 调用？穿过哪些文件？
- `provider.Response` 的 `Body` 与 `Finalize` 分别在何时被消费？流式 usage 如何收口？
- 账号选择器如何综合优先级、并发上限、剩余额度、冷却、会话粘滞排序候选？
- 故障切换（`failure.go`）如何区分"账号耗尽"、"出口被 ban"、"上游限流"三类失败，分别走不同重试路径？
- Egress Manager 的 `selectNode` 在有/无 affinity 时策略有何不同？健康度如何随状态码变化？
- 为什么 Build 渠道的 403 不降出口健康度，而 Web 渠道的 403 会？
- 如果要新增第四种 Provider，需要实现哪些接口、改动哪些注册点？

---

## 最佳实践与常见陷阱

### 推荐做法
- **先读 `Definition` 再读 Adapter**：能力契约是理解每个 Provider 行为的地图。
- **关注状态码分级**：Egress 健康反馈对 401/429/403/5xx 有截然不同的处理，理解它才能调试出口问题。
- **区分两套鉴权**：对外 Client Key、对上游 Grok 账号，不要混淆。
- **善用契约测试**：`definition_contract_test.go` 是理解 Provider 能力边界的活文档。

### 常见陷阱
- **`cli` ≠ 命令行工具**：它是 Grok **Build** 渠道，是唯一带 billing/OAuth/Device OAuth/Compact 的渠道。
- **Build 403 ≠ Web 403**：Build 的 403 是账号/权限问题，不能当 anti-bot 处理降出口健康度（源码已特判）。
- **Usage 估算差异**：Web 渠道 Usage 是本地估算（`UsageEstimated`），不能当真实计费依据。
- **direct fallback 隐性风险**：未配置出口时自动直连，生产环境 Web 渠道可能被 anti-bot 大量 403。

### 初学者不要过早关注
- `responses_codex_tools.go` 的 Codex 工具适配细节
- `persistence/relational/mapping.go` 的 GORM 字段映射
- `audit/pricing.go` 的计费定价表
- 前端 React 组件实现

---

## 参考资源

### 官方资源
- 官方仓库：https://github.com/chenyme/grok2api
- DeepWiki（结构化文档）：`chenyme/grok2api` 的 Overview / Architecture / API Layer / Egress 章节

### 建议优先阅读的源码（按顺序）
1. `backend/internal/infra/provider/definition.go` — 能力契约（理解三 Provider 区别的根）
2. `backend/internal/domain/account/account.go` — Provider/AuthType/额度常量
3. `backend/internal/infra/provider/provider.go` — `Adapter` 接口（2API 转换的抽象根）
4. `backend/internal/application/gateway/service.go` — 网关编排主流程
5. `backend/internal/infra/egress/manager.go` — 出口代理运行时
6. `backend/internal/transport/http/inference/handler.go` — 对外协议入口
7. `backend/internal/infra/provider/cli/adapter.go` + `responses_*.go` — Build 协议转换实现

### 补充说明
- 本指南基于**本地源码直接阅读**（最权威证据）+ DeepWiki 结构交叉验证。
- 三 Provider 目录名（cli/web/console）与产品名（Build/Web/Console）的映射、Egress 的状态码分级特判、协议归一化路径，均源自源码实证，非社区推测。

---

## 总结

### 项目亮点
- **能力契约驱动**：`provider.Definition` + 契约测试，让三 Provider 的差异可声明、可校验、防漂移。
- **协议归一化**：三类对外协议（Responses/Chat/Messages）在 Adapter 内部收敛为单一 Responses 语义，再用 `provider.Response` 中间表示解耦。
- **调度三正交**：账号调度、出口调度、协议转换相互独立，各自可演进。
- **出口代理的状态码分级反馈**：对 Build/Web 的 403 差异化处理，体现了对上游协议特性的深度理解。

### 适合谁学习
- 想学 **Go DDD / 端口适配分层** 的工程师
- 想学 **API 网关 + 多账号调度** 设计的人
- 想学 **私有协议反向封装为标准协议（2API 模式）** 的人
- 想学 **anti-bot 绕过的工程化**（TLS 指纹 + 代理池 + 健康反馈）的人

### 下一步行动
1. 按学习路径读 `definition.go` → `provider.go` → `gateway/service.go`，跑通主链路心智模型。
2. 实操：用 OpenAI SDK 发一次 `/v1/chat/completions`，结合日志跟踪请求穿过各层。
3. 深读 `cli/responses_*.go`，理解 OpenAI ↔ Grok 字段映射的具体实现。
4. 配置一个出口节点，观察 Egress 健康度随请求状态码的变化。
