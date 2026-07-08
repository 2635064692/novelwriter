# 测试方法论

> 状态：当前实现（2026-07-08）
> 摘要：沉淀 novelwriter 项目的测试策略、分层模型、基础设施、mock 策略与运行方式。核心理念源自 Guillermo Rauch "Write tests. Not too many. Mostly integration." 及 Kent C. Dodds Testing Trophy 模型——**集成测试为主食，单元测试为盐**，覆盖率不设硬指标，以信心密度（confidence per test）而非覆盖率数字衡量测试质量。

## 1. 测试原则

### 1.1 集成优先（Integration-First）

新功能开发**从接口层开始编写测试**，使用 ASGI TestClient 驱动主流程与核心错误返回。原因：

- **FastAPI TestClient 是同进程 ASGI 协议**，无网络开销，执行成本与直接调函数无异
- 集成测试同时验证"单元正确"和"单元能协作"，ROI 最高
- 一次集成测试覆盖多层代码（路由→依赖注入→service→DB），比逐层单测效率高

```python
# 正确：从 TestClient 开始，覆盖完整契约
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

- **复杂算法**：分词器（`character_parser.py`）、N-gram 检测（`prose_check.py`）
- **异常路径**：DB 回滚、事务冲突、网络超时等 HTTP 层难以触发的冷分支
- **纯函数**：字符串处理、数值计算、数据变换

```python
# 补充：直调内部函数，fixture 开销最小
def test_parser_splits_cjk_names_correctly():
    result = extract_characters("孙悟空大战白骨精，唐僧念紧箍咒")
    assert "孙悟空" in result
    assert "白骨精" in result
```

### 1.3 覆盖率不设硬指标

继承 Kent C. Dodds 的观点：覆盖率超过 **~80%** 后边际收益急剧下降，最后 20% 往往在测 getter/setter、纯声明式代码或框架胶水代码。以**信心密度**（测试能发现多少真实 bug）而非覆盖率数字衡量测试质量。

当前 `app/` 整体 84%，`app/core/graphiti/` 90%、`dagster_pipeline/` 72%，已处于健康区间。

### 1.4 其他原则

- **验证工作流与契约，不验证代码路径**：测试面向产品行为，不与内部实现细节强绑定
- **证据来自后端，非模型编造**：涉及 LLM 的测试，证据/数据必须由后端真实产出
- **每次实质代码变更，验证能力应比改前更强**：优先沉淀成仓库内可直接运行的命令
- **同源更新**：代码、文档、测试、配置尽量同步修改

## 2. 测试规模与运行

| 指标 | 数值 |
|------|------|
| 测试函数总数 | 954 (collected) / 933 (selected, 21 excluded) |
| 测试文件数 | 90 |
| 含 async 测试的文件 | 11 |
| 使用 TestClient 的文件 | 22 |
| conftest.py | 2（根级 `tests/conftest.py` + `tests/dagster_pipeline/conftest.py`） |
| 后端 app/ 覆盖率 | **84%** (12,792 statements, 2,079 missed) |
| 日构建工作流模块覆盖率 | dagster_pipeline 72% / graphiti 90% |

运行入口：

```bash
# 完整后端检查（lint + 全量测试）
scripts/backend_checks.sh

# 仅测试（经 uv 虚拟环境）
scripts/uv_run.sh pytest tests

# 真实 LLM 端到端测试（需 .env 配置 provider）
scripts/uv_run.sh pytest tests/copilot/test_e2e_llm.py -v -s
```

`backend_checks.sh` 顺序执行 `ruff check app tests scripts` + `pytest tests`，是提交前的默认门禁。

## 3. pytest 配置

`pyproject.toml`：

```toml
[tool.pytest.ini_options]
markers = [
    "contract: tests for deferred/unimplemented modules (update_detector, explorations)",
    "e2e_llm: real provider end-to-end LLM tests",
    "network: tests requiring external services (Neo4j/LLM); non-blocking observation",
]
addopts = "-m 'not contract and not network'"
```

三个自定义 marker：

- **`contract`**：针对未实现/延后模块的契约测试（如 `test_explorations.py`、`test_keyword_update_detector.py`）。默认 **跳过**（`addopts = -m 'not contract'`），避免未实现功能拖红主套件。模块实现后移除 marker 即可纳入。
- **`e2e_llm`**：真实 LLM provider 端到端测试（`tests/copilot/test_e2e_llm.py`）。通过模块级 `pytest.skip`（运行时检测不到 API key 即跳过）自动适配，不依赖 marker 排除；有配置时纳入默认运行，无配置时静默跳过。
- **`network`**：需要外部服务（Neo4j / LLM API）的测试。默认 **跳过**（`addopts = -m 'not network'`）。测试内通过 env guard 在配置缺失时 skip，手动 `-m network` 触发。配合 InMemory/Live 资源双轨模式使用（见 §5.5）。

## 4. 目录组织

```
tests/
├── conftest.py                      # 根级共享 fixture（autouse 全局设定）
├── test_*.py                        # 顶层模块测试（按功能域命名）
├── bootstrap/                       # 引导流程测试
├── copilot/                         # Copilot 工作流测试
├── dagster_pipeline/                # Dagster 工作流测试（2026-07 新建）
├── graphiti/                        # Graphiti 时序图谱测试（2026-07 新建）
├── world/                           # 世界模型测试
└── indexing/                        # 窗口索引/派生资产测试
```

命名约定：

- **文件**：`test_<功能域>.py`。子目录按子系统聚合（`copilot/`、`world/`、`indexing/`、`bootstrap/`）。
- **类**：`Test<主题>`，用 `# ===` 注释块分隔，每类聚焦一个契约面。
- **函数**：`test_<行为>_<条件/预期>`，描述行为而非实现。
- **迁移测试**：`test_migration_<编号>_<语义>.py`，按 alembic 版本号定位。

## 5. 测试分层

项目测试按 **投入优先级** 分四层——集成测试为绝对主力，单测补充冷路径：

### 5.1 API 集成测试（优先级最高）

`TestClient` + `dependency_overrides` 注入测试 session，走完整 HTTP 栈。**新功能必写。**

代表：`tests/test_chapter_crud.py`、`tests/copilot/test_runtime.py::TestApplyContract`

```python
test_app = FastAPI()
test_app.include_router(copilot_api.router)
test_app.dependency_overrides[get_db] = override_get_db  # 注入测试 session
test_app.dependency_overrides[get_current_user] = lambda: fake_user
with TestClient(test_app) as c:
    yield c
```

特点：验证端到端 HTTP 契约（状态码、响应体、副作用）。`dependency_overrides[get_db]` 让请求与断言共享同一 session，可直接 `db.refresh(entity)` 验证副作用。

### 5.2 纯单元测试（补充冷路径）

无 DB、无 HTTP、无 LLM。直接测纯函数。仅在集成测试无法触达时补充。

代表：`tests/test_language_policy.py`

```python
from app.language_policy import detect_language_from_text

def test_detect_language_from_text_supports_cjk_families():
    assert detect_language_from_text("Alice and Bob walked home.") == "en"
    assert detect_language_from_text("云澈看向远方。") == "zh"
```

特点：无 fixture、无 mock、无副作用，最快最稳。适用于算法、正则匹配、数据变换等纯逻辑。

### 5.3 真实 DB 单元测试

内存 SQLite + 真实业务逻辑，不碰 HTTP 与 LLM。直接调内部函数验证确定性 DB 读写。

代表：`tests/copilot/test_runtime.py::TestToolDispatch`、`tests/test_quota_atomicity.py`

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

### 5.4 真实 LLM 端到端测试（`e2e_llm`）

`@pytest.mark.e2e_llm`，调真实 provider，验证完整 pipeline。

代表：`tests/copilot/test_e2e_llm.py`

```python
pytestmark = [pytest.mark.e2e_llm, pytest.mark.asyncio]
```

特点：用《西游记》demo 数据，验证 prompt 质量、tool-loop 行为、JSON 解析、建议编译全链路。需 `.env` 配置，非默认运行。

### 5.5 外部服务烟测（network + InMemory/Live 资源双轨）

需要 Neo4j / LLM API 的测试，采用**资源双轨（InMemory/Live split）**模式将网络依赖隔离到单独 marker，避免拖慢默认套件或要求每个开发者配置外部服务。

核心模式：每种外部依赖定义一对资源实现：

| 资源类型 | InMemory（测试） | Live（真实，network） |
|----------|-----------------|----------------------|
| 章节来源 | `InMemoryGraphitiChapterSource` | `SessionFactoryGraphitiChapterSource` |
| 提取器 | `InMemoryGraphitiExtractor` (返回预置 entity/relation) | `LiveGraphitiExtractor` (真实 LLM API) |
| 入图器 | `InMemoryGraphitiEpisodeWriter` (记录 writes 列表) | `LiveGraphitiEpisodeWriter` (真实 Neo4j + Graphiti) |

单元测试使用 InMemory 资源，不标记 `network`，纳入默认运行：

```python
def _resources(rows):
    return {
        "graphiti_chapter_source": FakeGraphitiChapterSource(chapters=rows),
        "graphiti_extractor": FakeGraphitiExtractor(
            canned_entities=[{"id": 1, "type": "Character", "content": {"name": "陈凡"}}],
            canned_relationships=[],
            canned_raw="{}",
        ),
        "graphiti_episode_writer": FakeGraphitiEpisodeWriter(),
    }

def test_full_lineage_materializes_all_assets():
    result = materialize(ALL_FIVE_ASSETS, resources=_resources(SAMPLE_ROWS))
    assert result.success
```

烟测使用 Live 资源 + `@pytest.mark.network` + env guard skip，默认排除：

```python
@pytest.mark.network
def test_live_graphiti_extractor_extracts_real_entities():
    settings = reload_settings()
    if not settings.graphiti_api_key:
        pytest.skip("missing live Graphiti config")

    resources = {
        "graphiti_chapter_source": FakeGraphitiChapterSource(chapters=[...]),
        "graphiti_extractor": LiveGraphitiExtractor(),  # 真实 LLM
        "graphiti_episode_writer": FakeGraphitiEpisodeWriter(),
    }
    result = materialize(ALL_FIVE_ASSETS, resources=resources)
    assert result.success
    payload = result.output_for_node("chapter_graph_payload")
    assert payload[0].parse_error is None
    assert len(payload[0].entities) > 0
```

```bash
# 默认运行（不含 network）
uv run pytest tests/dagster_pipeline/ -q

# 包含真实服务烟测
uv run pytest tests/dagster_pipeline/ -q -m network
```

要点：
- **InMemory 变体必须覆盖所有 Live 变体的接口契约**（`extract()` / `ingest_episode()` / `load()`），确保测试通过即可信 Live 可替换。
- **env guard 是最后防线**：配置缺失时 `pytest.skip`，不依赖 marker 单独生效。
- **分离提取与入图的 e2e 测试**：`test_live_extractor` 验证 LLM 提取+解析、`test_live_writer` 验证 Graphiti 写入，两者独立运行降低排障成本。

## 6. 覆盖率

### 6.1 整体

```bash
uv run pytest --cov=app --cov-report=term -m "not contract and not network" tests/
```

| 指标 | 数值 |
|------|------|
| 语句总数 | 12,792 (app/) |
| 未覆盖 | 2,079 |
| 整体覆盖率 | **84%** |
| 全量测试耗时 | ~29 分钟（933 用例，含 5 个 e2e_llm） |
| 排除 e2e_llm 后耗时 | ~26-28 分钟 |

### 6.2 分模块覆盖

| 模块 | 覆盖率 | 备注 |
|------|--------|------|
| `app/models.py` | 100% | 纯声明式 ORM |
| `app/schemas.py` | 98% | Pydantic schema |
| `app/config.py` | 99% | 配置加载 |
| `app/core/cache.py` | 100% | diskcache 封装 |
| `app/core/graphiti/graph_model.py` | 100% | 图模型 |
| `app/core/graphiti/service.py` | 97% | Graphiti 服务核心 |
| `app/core/world/crud.py` | 99% | 世界模型 CRUD |
| `app/core/world/gen.py` | 88% | 世界生成 |
| `app/core/copilot/` | 79-99% | Copilot 子模块（apply 74% / runtime 79%） |
| `app/core/auth.py` | 82% | 鉴权逻辑 |
| `app/api/novels.py` | 80% | 小说 CRUD API |
| `app/api/copilot.py` | 66% | Copilot API（集成测试为主） |
| `app/api/pipeline.py` | **17%** | 最严重缺失 — Pipeline 查看器重构后待覆盖 |
| `app/cli.py` | 43% | CLI 入口，集成测试覆盖不足 |
| `app/core/character_parser.py` | 38% | 角色解析器，边界路径缺覆盖 |

### 6.3 工作流模块覆盖（dagster_pipeline + graphiti）

```bash
uv run pytest tests/dagster_pipeline/ tests/graphiti/ -m "not network" \
  --cov=app/core/graphiti --cov=dagster_pipeline
```

| 目标 | 覆盖率 | 缺失重点 |
|------|--------|---------|
| `app/core/graphiti/` | **90%** | `lifecycle.py` 73%（episode 管理边界） |
| `dagster_pipeline/` | **72%** | `graphiti_resources.py` 60%（Live 初始化路径需真实 Neo4j）、`all_defs.py` 0%（Dagster 入口注册，需完整 runtime） |

### 6.4 未覆盖路径的常见原因

- **部署模式分支**：hosted-only 代码路径在 CI/E2E 环境外无法触发
- **外部依赖初始化**：Neo4j/Live LLM resource 的实例化需真实服务
- **CLI 入口**：`app/cli.py` 的 Typer 命令需子进程调用，集成测试编写成本高
- **dagster 入口注册**：`all_defs.py` 依赖完整 Dagster runtime（`Definitions` 对象构造链路长）

## 7. 异步测试说明

项目使用 `pytest-asyncio`，配置为 `Mode.STRICT`：

```toml
# pyproject.toml（隐式，pytest-asyncio >=0.24 默认 STRICT）
asyncio_mode = "strict"
```

- 所有 async 测试函数必须显式标记 `@pytest.mark.asyncio`
- 标记集中在含 LLM/Neo4j/Graphiti 调用的模块（~40+ 处）：`test_runtime.py`、`test_e2e_llm.py`、`test_graphiti_service.py`、`test_ai_client.py` 等
- `asyncio_default_test_loop_scope = "function"`：每个测试独立 event loop

## 8. 耗时与快速反馈

全量测试 ~29 分钟，开发时可按需缩小范围：

```bash
# 变更模块快速验证（< 30s）
uv run pytest tests/copilot/test_runtime.py -x -q

# 单类测试（< 5s）
uv run pytest tests/copilot/test_runtime.py::TestBackendEvidence -q

# 排除两大慢模块
uv run pytest tests --ignore=tests/copilot/test_runtime.py --ignore=tests/test_prose_check.py -q
```

主要耗时模块：

| 模块 | 估测耗时 | 原因 |
|------|---------|------|
| `test_runtime.py` | ~260-300s | ~93 用例，每用例 DB 重建 + HTTP 往返 |
| `test_prose_check.py` | ~80-120s | 30 个纯 CPU 文本分析（迭代式 n-gram） |
| `test_research_tools.py` | ~100-140s | 43 工具调用用例 |
| `world/test_contract.py` | ~80-110s | 43 个 API 契约用例 |

## 9. 共享基础设施（conftest.py）

根级 `tests/conftest.py` + 模块级 `tests/dagster_pipeline/conftest.py`（InMemory/Live 双轨资源），两个 **autouse** fixture 提供全局确定性：

### 9.1 `_force_selfhost_settings`（autouse）

```python
@pytest.fixture(autouse=True)
def _force_selfhost_settings():
    if os.getenv("DEPLOY_MODE", "").strip().lower() == "hosted":
        yield; return
    config_mod._settings_instance = Settings(deploy_mode="selfhost", _env_file=None)
    yield
```

- 强制 selfhost 模式（无 auth token、无 owner_id 隔离），忽略开发者本地 `.env`。
- 测试需 hosted 模式时，设 `DEPLOY_MODE=hosted` 环境变量并 `reload_settings()`（见 `test_invite_quota.py`）。
- hosted 专用测试用局部 fixture 覆盖（如 `test_runtime.py` 的 `hosted_settings`）。

### 9.2 `_bypass_auth`（autouse）

```python
@pytest.fixture(autouse=True)
def _bypass_auth():
    fake_user = User(id=1, username="testuser", role="admin", generation_quota=999, ...)
    app.dependency_overrides[get_current_user] = lambda: fake_user
    app.dependency_overrides[require_admin] = lambda: fake_user
    app.dependency_overrides[check_generation_quota] = lambda: fake_user
    yield
    # 清理 overrides
```

- 全局绕过 JWT 鉴权，所有测试默认以 admin 身份运行。
- hosted 配额测试用专用 `hosted_client` fixture（`generation_quota=2`）覆盖，测真实配额扣减。

### 9.3 `allow_public_llm_url_resolution`（按需）

BYOK 场景把测试 host 解析到稳定公网 IP，不跳过校验。返回 `_install` 闭包供测试按需调用。

## 10. DB 测试模式

### 10.1 内存 SQLite + StaticPool

几乎所有 DB 测试用同一套模板：

```python
engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},  # 允许跨线程（TestClient 在线程池跑同步端点）
    poolclass=StaticPool,                        # 单连接共享，保证 :memory: 不丢
)
```

- `:memory:`：每个 engine 实例独立内存库，无磁盘 IO。
- `StaticPool`：复用同一连接，否则 `:memory:` 每次连接会建新空库。
- `check_same_thread=False`：`TestClient` 用 `run_in_threadpool` 跑同步端点，需跨线程访问。

### 10.2 function scope 隔离

```python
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

每个测试建全表 → 跑 → 销毁全表，测试间零状态泄漏。`engine` 多为模块级（跨测试复用连接池），但表结构每测重建。

### 10.3 链式数据 fixture

```python
@pytest.fixture
def novel(db): ...
@pytest.fixture
def entities(db, novel): ...
@pytest.fixture
def relationships(db, novel, entities): ...
```

数据按依赖链构造，测试按需取用，避免每个测试重复造数据。

## 11. mock 策略

项目对 mock 持克制态度——**只 mock 不确定性源和环境依赖，保留真实业务逻辑**。

### 11.1 mock 边界原则

| mock 对象 | 何时 mock | 理由 |
|-----------|----------|------|
| LLM (`generate_with_tools`) | 涉及 agent loop 的测试 | 不确定性源，需确定性断言 |
| LLM 槽位 (`acquire_llm_slot`) | agent loop 测试 | 环境依赖，测试无需限流 |
| `ensure_ai_available` | hosted client | 避免 AI 可用性检查阻塞 |
| 鉴权依赖 | 全局 autouse | 测试不应依赖 token |

**不 mock** 的：DB、业务逻辑（`gather_evidence`、`compile_suggestions`、`apply_suggestions`、`_tool_find` 等）、SQLAlchemy session。这些是确定性逻辑，真实执行才能覆盖业务路径。

### 11.2 双轮 mock 计数器模式

`TestAgentLoop` 用 `call_count` 让单个 mock 函数返回不同轮次响应：

```python
call_count = 0
async def mock_generate_with_tools(self_client, **kwargs):
    nonlocal call_count
    call_count += 1
    if call_count == 1:
        return ToolLLMResponse(tool_calls=[ToolCall(name="find", ...)], finish_reason="tool_calls")
    else:
        return ToolLLMResponse(content='{"answer": "...", "suggestions": []}', finish_reason="stop")
```

模拟 agent「思考-行动-观察-作答」闭环，比写多个 mock 简洁，且天然验证循环轮数。

### 11.3 `_noop_coro` 辅助

```python
async def _noop_coro():
    pass
```

mock 异步的 `acquire_llm_slot` 时返回它，绕过槽位控制。文件级定义，跨测试复用。

### 11.4 monkeypatch 而非全局 patch

统一用 `monkeypatch.setattr`（pytest 内置，测试结束自动还原），不用 `unittest.mock.patch` 装饰器，保持 fixture 风格一致。

### 11.5 不应 mock 的边界

mock 只能切在外部 I/O（网络、磁盘、外部进程）。**你的代码与框架之间的协议/契约边界不应 mock**——框架可能对传入对象做"你不知道"的操作，只有真实执行才能暴露这类隐式契约冲突。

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

**mock 决策表：**

| 可否 mock | 条件 | 示例 |
|-----------|------|------|
| ✅ 可以 | 外部 I/O（网络、磁盘、外部进程） | Neo4j、LLM API、文件系统 |
| ✅ 可以 | 环境依赖（鉴权、限流、配额） | `get_current_user`、`acquire_llm_slot` |
| ✅ 可以 | 编排胶水函数（有独立测试覆盖其内部逻辑） | `_schedule_graphiti_ingest` |
| ❌ 不行 | 你的代码进入框架的边界函数 | `dagster.materialize()` |
| ❌ 不行 | 你的 `ConfigurableResource` / Pydantic model / ORM entity 实现 | `SessionFactoryGraphitiChapterSource` |
| ❌ 不行 | 确定性基础设施（DB、业务逻辑） | SQLite、`gather_evidence`、`enqueue_derived_asset_job` |

**治理规则：** 每个 mock 决策必须回答两个问题：
1. **为什么可以 mock？** — 答案是"外部 I/O"或"有独立测试兜底"才算合格，"方便"不算
2. **被 mock 的边界，谁在测试？** — 必须有另一条测试覆盖被截断的逻辑

**案例：`ConfigurableResource._session_factory` 丢失 bug（2026-07-08）**

`run_pipeline` 将 `SessionFactoryGraphitiChapterSource` 实例（设置好 `_session_factory`）传入 `dagster.materialize()`，但 Dagster 内部对 `ConfigurableResource` 子类基于**类**重新实例化，导致 `_session_factory` 回退为 `PrivateAttr(default=None)`。三层测试全未发现：

| 测试 | mock 边界 | 为什么不触发 |
|------|----------|-------------|
| `test_session_factory_*_from_sqlalchemy` | 直调 `.load()`，绕过 `materialize` | 不走框架生命周期 |
| `test_run_pipeline_materializes_*` | mock `dagster.materialize` | 资源初始化契约被跳过 |
| `TestUpdateChapterGraphiti` | mock `_schedule_graphiti_ingest` | 整条后台链路未执行 |

修复后（`ResourceDefinition.hardcoded_resource()` 包裹实例 + `run_pipeline` 集成测试），框架边界被真实覆盖，同类型 bug 不会再漏过。

## 12. 测试类组织范式

以 `tests/copilot/test_runtime.py` 为标杆（3794 行，11 个测试类）：

```
class TestSessionOpenReuse:       # 会话开/复用契约
class TestBackendEvidence:        # 证据来自后端、窗口索引状态门控
class TestSuggestionCompilation:  # 建议编译对实时世界状态校验
class TestApplyContract:          # apply 审批边界、回滚、链式依赖
class TestDismiss:                # dismiss 不修改世界模型
class TestAdmissionControl:       # 准入控制（单会话单 run、配额上限）
class TestHostedQuotaBilling:     # hosted 配额预留/扣费/退还
class TestPromptContracts:        # prompt 契约
class TestScopeAndPrompt:         # scope snapshot 加载
class TestRunPoll:                # 轮询 run 状态
class TestScenarioDerivation:     # 纯函数派生
class TestToolDispatch:           # 工具分发（真实 DB，无 LLM）
class TestEvidencePack:           # 证据包 ID/去重
class TestAgentLoop:              # agent 循环（mock LLM）
```

每类用 `# ===` 注释分隔，类名即契约面。类内可有专属 fixture（如 `TestAgentLoop.mock_setup`），仅该类可见。

## 13. 契约测试与回归测试

### 13.1 contract marker

`@pytest.mark.contract`（`pytestmark = pytest.mark.contract`）标记未实现模块的契约测试，默认跳过。模块实现后移除 marker 即纳入主套件。代表：`test_explorations.py`、`test_keyword_update_detector.py`。

### 13.2 迁移回归测试

`test_migration_<编号>_<语义>.py` 系列，针对 alembic 迁移做回归。代表 `test_migration_016_sqlite_novels_autoincrement_preserves_schema.py`：

- 用 `importlib.util` 动态加载迁移脚本
- 用 `sqlite3` + `alembic.migration.MigrationContext` + `Operations` 在真实 SQLite 上执行迁移
- 断言迁移不破坏既有 index/trigger/constraint

这类测试不依赖 `Base.metadata`，而是验证迁移脚本本身的 DDL 正确性。

### 13.3 并发/原子性回归

`test_quota_atomicity.py` 用**两个独立 session** 模拟「lost update」，验证配额扣减的原子性。`test_indexing/test_freshness_contract.py` 用 `threading` 验证并发场景下的索引新鲜度。

## 14. i18n 测试

多处测试验证本地化契约：同一逻辑在 `zh`/`en` locale 下产出正确文案。模式是同一测试传不同 `interaction_locale` 参数，断言本地化字符串。

代表：`tests/copilot/test_i18n.py`、`test_runtime.py` 中 `test_compile_suggestions_localizes_preview_to_english` 等。

## 15. 关键文件索引

| 文件 | 职责 |
|------|------|
| `tests/conftest.py` | 根级 autouse fixture：selfhost 强制、鉴权绕过、BYOK URL 解析 |
| `tests/copilot/test_runtime.py` | Copilot 主工作流测试，测试组织标杆（~93 用例） |
| `tests/copilot/test_e2e_llm.py` | 真实 LLM 端到端测试（5 用例，e2e_llm） |
| `tests/dagster_pipeline/conftest.py` | InMemory/Live 双轨资源 fixture + FakeGraphiti* 实现 |
| `tests/dagster_pipeline/test_graphiti_pipeline.py` | Graphiti 工作流测试（InMemory 单测 + network 烟测） |
| `tests/dagster_pipeline/test_pipeline.py` | window-index PoC 测试 |
| `tests/graphiti/test_graphiti_service.py` | GraphitiService 核心服务测试（21 用例） |
| `tests/graphiti/test_graphiti_writer_context.py` | writer context 拼装流程测试（8 用例） |
| `tests/graphiti/test_neo4j_smoke.py` | Graphiti Neo4j 连通性 + CRUD 烟测（network，3 用例） |
| `tests/test_quota_atomicity.py` | 配额原子性回归（双 session lost update） |
| `tests/test_migration_016_*.py` | 迁移回归测试范式 |
| `tests/test_prose_check.py` | 中文散文检测（30 用例，含 parametrize） |
| `tests/indexing/test_freshness_contract.py` | 并发新鲜度契约 |
| `pyproject.toml` | pytest marker 与 addopts 配置 |
| `scripts/backend_checks.sh` | 提交前门禁：ruff + pytest |

## 16. 编写新测试的默认路径

遵循 **集成优先（Integration-First）** 策略，从大粒度到小粒度逐层补强：

### 第一步：接口级集成测试（必做）

```
新 API 端点 / 新功能入口 → TestClient + dependency_overrides[get_db]
                            ↓
                    覆盖主流程（200）+ 核心错误（401/403/404/409/422）
                            ↓
                    断言 HTTP 契约 + db.refresh 验证副作用
```

**这是每个新功能必须交付的测试，不可跳过。**

```python
# 示例：新功能 "更新实体属性"
class TestUpdateEntityAttribute:
    def test_update_success(self, client, novel, entity_with_attrs):
        resp = client.put(
            f"/api/novels/{novel.id}/world/entities/{entity_with_attrs.id}/attributes",
            json={"key": "power_level", "surface": "9000"}
        )
        assert resp.status_code == 200
        assert resp.json()["surface"] == "9000"

    def test_update_nonexistent_entity_returns_404(self, client, novel):
        resp = client.put(
            f"/api/novels/{novel.id}/world/entities/99999/attributes",
            json={"key": "x", "surface": "y"}
        )
        assert resp.status_code == 404

    @pytest.mark.parametrize("payload,expected_code", [
        ({"key": "", "surface": "ok"}, 422),
        ({"key": "valid", "surface": "x" * 5000}, 422),
    ])
    def test_validation_rejects_invalid_input(self, client, novel, entity, payload, expected_code):
        resp = client.put(
            f"/api/novels/{novel.id}/world/entities/{entity.id}/attributes",
            json=payload
        )
        assert resp.status_code == expected_code
```

### 第二步：内部逻辑单测（按需补充）

```
检查遗漏 → 未被集成测试覆盖的纯函数/算法/异常路径
         → 直接调内部函数，无 HTTP 层开销
```

触发条件：
- `--cov-report=term-missing` 发现 `app/core/xxx.py` 有未被任何测试触达的行
- 复杂算法或正则匹配需验证边界（如 `character_parser.py`、`prose_check.py`）
- DB 事务异常、重试逻辑等 HTTP 层无法构造的冷路径

```python
# 仅当集成测试无法触达时才补充
def test_parse_trait_values_field_supports_version_default_and_return():
    result = parse_attribute_value("战斗力:9000", trait_registry=DEFAULT_REGISTRY)
    assert result["power_level"].raw == "9000"
```

### 第三步：外部依赖烟测（独立标记）

```
外部服务（Neo4j/LLM API）→ InMemory 变体（默认运行）+ Live 变体（network marker，默认排除）
```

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
