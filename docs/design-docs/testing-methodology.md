# 测试方法论

> 核心理念源自 Guillermo Rauch "Write tests. Not too many. Mostly integration." 及 Kent C. Dodds Testing Trophy 模型——**集成测试为主食，单元测试为盐**。覆盖率不设硬指标，以信心密度（confidence per test）衡量测试质量。

## 1. 测试原则

### 1.1 集成优先（Integration-First）

新功能开发**从接口层开始编写测试**。原因：

- 集成测试同时验证"单元正确"和"单元能协作"，ROI 最高
- 一次集成测试覆盖多层代码（路由→依赖注入→service→DB），比逐层单测效率高

```python
def test_create_entity_success(client, novel):
    resp = client.post(f"/api/novels/{novel.id}/world/entities", json={"name": "孙悟空"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "孙悟空"

def test_create_entity_empty_name_rejected(client, novel):
    resp = client.post(f"/api/novels/{novel.id}/world/entities", json={"name": ""})
    assert resp.status_code == 422
```

### 1.2 单元测试填缝

接口测试跑通后，针对未被覆盖的路径补充纯逻辑单测：

- **复杂算法**：分词器、N-gram 检测、正则匹配
- **异常路径**：DB 回滚、事务冲突、网络超时等 HTTP 层难以触发的冷分支
- **纯函数**：字符串处理、数值计算、数据变换

```python
def test_parser_splits_cjk_names_correctly():
    result = extract_characters("孙悟空大战白骨精，唐僧念紧箍咒")
    assert "孙悟空" in result
    assert "白骨精" in result
```

### 1.3 覆盖率不设硬指标

覆盖率超过 **~80%** 后边际收益急剧下降，最后 20% 往往在测 getter/setter、纯声明式代码或框架胶水代码。以**信心密度**（测试能发现多少真实 bug）而非覆盖率数字衡量测试质量。

### 1.4 其他原则

- **验证工作流与契约，不验证代码路径**：测试面向产品行为，不与内部实现细节强绑定
- **证据来自后端，非模型编造**：涉及 LLM 的测试，证据/数据必须由后端真实产出
- **每次实质代码变更，验证能力应比改前更强**：优先沉淀成仓库内可直接运行的命令
- **同源更新**：代码、文档、测试、配置尽量同步修改

## 2. 测试分层

按**投入优先级**分四层，集成测试为绝对主力：

### 2.1 API 集成测试（优先级最高）

`TestClient` + `dependency_overrides` 注入测试 session，走完整 HTTP 栈。**新功能必写。**

```python
test_app = FastAPI()
test_app.include_router(router)
test_app.dependency_overrides[get_db] = override_get_db
with TestClient(test_app) as c:
    yield c
```

验证端到端 HTTP 契约（状态码、响应体、副作用）。`dependency_overrides` 让请求与断言共享同一 session，可直接 `db.refresh(entity)` 验证副作用。

### 2.2 纯单元测试（补充冷路径）

无 DB、无 HTTP、无 LLM。直接测纯函数。仅在集成测试无法触达时补充。适用于算法、正则匹配、数据变换等纯逻辑。

### 2.3 真实 DB 单元测试

内存 SQLite + 真实业务逻辑，不碰 HTTP 与 LLM。直接调内部函数验证确定性 DB 读写。

```python
engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

@pytest.fixture(scope="function")
def db():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
```

关键点：`StaticPool` 保持 `:memory:` 单一连接、`check_same_thread=False` 适应 TestClient 线程池、function scope 创建/销毁全表保证隔离。

### 2.4 外部服务烟测（network + InMemory/Live 资源双轨）

需要外部服务的测试，采用**资源双轨（InMemory/Live split）**模式：

| 资源类型 | InMemory（测试） | Live（真实，network） |
|----------|-----------------|----------------------|
| 数据源 | `InMemoryXxxSource`（预置数据） | `SessionFactoryXxxSource`（真实 DB） |
| 提取器/客户端 | `InMemoryXxxExtractor`（返回预置结果） | `LiveXxxExtractor`（真实 API） |
| 写入器 | `InMemoryXxxWriter`（记录调用列表） | `LiveXxxWriter`（真实写入） |

核心约束：
- **InMemory 变体必须覆盖所有 Live 变体的接口契约**，确保测试通过即可信 Live 可替换
- **env guard 是最后防线**：配置缺失时 `pytest.skip`
- **默认运行 InMemory，Live 用 `@pytest.mark.network` 标记并排除**

```python
@pytest.mark.network
def test_live_extractor():
    settings = reload_settings()
    if not settings.api_key:
        pytest.skip("missing live config")
    result = materialize(assets, resources={"extractor": LiveExtractor(), ...})
```

### 2.5 真实 LLM 端到端测试

`@pytest.mark.e2e_llm`，调真实 provider，验证完整 pipeline。需 `.env` 配置，非默认运行。通过模块级 `pytest.skip` 自动适配配置缺失。

## 3. mock 策略

对 mock 持克制态度——**只 mock 不确定性源和环境依赖，保留真实业务逻辑**。

### 3.1 允许 mock 的

| 场景 | 示例 |
|------|------|
| 外部 I/O（网络、外部进程） | LLM API、Neo4j、文件系统 |
| 环境依赖 | 鉴权 token、限流槽位、配额检查 |
| 编排胶水函数（需有独立测试覆盖其内部） | `_schedule_background_task`（其调用的底层函数有单独测试） |

### 3.2 不应 mock 的边界

mock 只能切在外部 I/O。**你的代码与框架之间的协议/契约边界不应 mock**——框架可能对传入对象做"你不知道"的操作，只有真实执行才能暴露这类隐式契约冲突。

**三类高危边界：**

**a) 框架生命周期边界。** 对象进入框架控制后（Dagster 资源初始化、FastAPI 依赖注入、SQLAlchemy session 管理），框架可能序列化/重新实例化/重新 attach 你的对象。如果你实现了框架的基类或协议，必须有一条测试验证"框架拿到你的对象后，实际使用的是你期望的状态"。

**b) 对象身份跨越"装配 → 执行"边界。** 当对象在装配阶段设好状态，由框架中介交给执行阶段消费者时，两阶段可能是**不同的对象实例**。

```python
# 装配阶段
source._session_factory = make_session_factory(engine)   # ← 在这个实例上设置

# 执行阶段（Dagster 内部）
new_instance = SourceClass(**config)                      # ← 框架用的是另一个实例
new_instance._session_factory → None                      # ← 丢失
```

装配和消费不能分开 mock 验证——必须让装配→框架→消费完整执行。

**c) 隐式配置遗漏。** 任何通过 `__init__` 之外的路径设置的状态（`PrivateAttr`、`__dict__` 直接赋值、类属性），在框架生命周期中都可能丢失。

### 3.3 mock 决策表

| 可否 mock | 条件 | 示例 |
|-----------|------|------|
| ✅ 可以 | 外部 I/O（网络、磁盘、外部进程） | Neo4j、LLM API、文件系统 |
| ✅ 可以 | 环境依赖（鉴权、限流、配额） | `get_current_user`、`acquire_llm_slot` |
| ✅ 可以 | 编排胶水函数（有独立测试覆盖其内部） | `_schedule_ingest` |
| ❌ 不行 | 你的代码进入框架的边界函数 | `dagster.materialize()` |
| ❌ 不行 | 你的 `ConfigurableResource` / Pydantic model / ORM entity 实现 | `SessionFactoryXxxSource` |
| ❌ 不行 | 确定性基础设施（DB、业务逻辑） | SQLite、`enqueue_job`、纯函数算法 |

**治理规则：** 每个 mock 决策必须回答两个问题：
1. **为什么可以 mock？** — 答案是"外部 I/O"或"有独立测试兜底"才算合格，"方便"不算
2. **被 mock 的边界，谁在测试？** — 必须有另一条测试覆盖被截断的逻辑

### 3.4 monkeypatch 优先

统一用 `monkeypatch.setattr`（pytest 内置，测试结束自动还原），不用 `unittest.mock.patch` 装饰器，保持 fixture 风格一致。

### 3.5 双轮 mock 计数器模式

让单个 mock 函数返回不同轮次响应，模拟 agent「思考-行动-观察-作答」闭环：

```python
call_count = 0
async def mock_generate(self_client, **kwargs):
    nonlocal call_count
    call_count += 1
    if call_count == 1:
        return ToolLLMResponse(tool_calls=[ToolCall(name="find", ...)], finish_reason="tool_calls")
    return ToolLLMResponse(content='{"answer": "...", "suggestions": []}', finish_reason="stop")
```

## 4. 测试命名与组织

### 4.1 命名约定

- **文件**：`test_<功能域>.py`。子目录按子系统聚合。
- **类**：`Test<主题>`，用 `# ===` 注释块分隔，每类聚焦一个契约面。
- **函数**：`test_<行为>_<条件/预期>`，描述行为而非实现。
- **迁移测试**：`test_migration_<编号>_<语义>.py`

### 4.2 测试类组织范式

```
class TestSessionOpenReuse:       # 会话开/复用契约
class TestBackendEvidence:        # 证据来源于后端验证
class TestApplyContract:          # 审批边界、回滚、链式依赖
class TestAdmissionControl:       # 准入控制
class TestToolDispatch:           # 工具分发
class TestAgentLoop:              # agent 循环（mock LLM）
```

每类一个契约面，类内可有专属 fixture，仅该类可见。

## 5. 编写新测试的默认路径

### 第一步：接口级集成测试（必做）

```
新 API 端点 / 新功能入口 → TestClient + dependency_overrides[get_db]
                           ↓
                   覆盖主流程（200）+ 核心错误（401/403/404/409/422）
                           ↓
                   断言 HTTP 契约 + db.refresh 验证副作用
```

**每个新功能必须交付，不可跳过。**

### 第二步：内部逻辑单测（按需补充）

触发条件：
- 覆盖率报告发现未被任何测试触达的行
- 复杂算法需验证边界（解析器、正则匹配）
- DB 事务异常、重试逻辑等 HTTP 层无法构造的冷路径

### 第三步：外部依赖烟测（独立标记）

外部服务（Neo4j/LLM API）→ InMemory 变体（默认运行）+ Live 变体（`@pytest.mark.network`，默认排除）

### 完整决策树

```
新功能测试计划
│
├─ 有 API 端点？
│   ├─ 是 → Step 1: TestClient 集成测试（主流程 + 参数化验证 + 错误返回）
│   │        ↓
│   │      覆盖率检查：存在未被覆盖的内部逻辑？
│   │        ├─ 是 → Step 2: 补充纯逻辑单测
│   │        └─ 否 → 完成
│   └─ 否 → 是纯函数/算法？
│            ├─ 是 → Step 2: 纯逻辑单测
│            └─ 否 → 是外部服务适配器？
│                     └─ 是 → Step 3: InMemory 单测 + Live 烟测（network）
│
├─ 需求外部服务（Neo4j/LLM）？
│   └─ 是 → Step 3: InMemory/Live 双轨
│
├─ 模块尚未实现？
│   └─ 是 → @pytest.mark.contract（默认跳过）
│
└─ 是迁移变更？
    └─ 是 → test_migration_<编号>_<语义>.py
```

## 6. pytest marker 约定

| marker | 含义 | 默认行为 |
|--------|------|---------|
| `contract` | 未实现/延后模块的契约测试 | 跳过 |
| `network` | 需外部服务（Neo4j/LLM）的烟测 | 跳过 |
| `e2e_llm` | 真实 LLM provider 端到端测试 | 配置缺失时自动 skip |

```toml
# pyproject.toml
[tool.pytest.ini_options]
markers = ["contract: ...", "e2e_llm: ...", "network: ..."]
addopts = "-m 'not contract and not network'"
```

> 项目级具体配置、覆盖率数据、文件索引、模块耗时等状态信息见 `docs/design-docs/testing-status.md`。
