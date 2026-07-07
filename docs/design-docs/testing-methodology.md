# 单元测试方法论

> 状态：当前实现（2026-07）
> 摘要：沉淀 novelwriter 项目的单测组织、分层、基础设施、mock 策略与运行方式。测试原则是「验证用户工作流和产品契约，而非代码路径」，证据来自后端而非模型编造。

## 1. 测试原则

源自 `tests/copilot/test_runtime.py` 顶部 docstring 与 `docs/REPO_COLLAB_GUIDE.md`：

- **验证工作流与契约，不验证代码路径**：测试面向产品行为，不与内部实现细节强绑定。
- **证据来自后端，非模型编造**：涉及 LLM 的测试，证据/数据必须由后端真实产出，不允许模型自行虚构。
- **每次实质代码变更，验证能力应比改前更强**：优先沉淀成仓库内可直接运行的命令。
- **同源更新**：代码、文档、测试、配置尽量同步修改。

## 2. 测试规模与运行

| 指标 | 数值 |
|------|------|
| 测试函数总数 | ~858 |
| 测试文件数 | ~75 |
| 含 async 测试的文件 | 11 |
| 使用 TestClient 的文件 | 22 |
| conftest.py | 1（仅根级 `tests/conftest.py`） |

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
- **`e2e_llm`**：真实 LLM provider 端到端测试（`tests/copilot/test_e2e_llm.py`）。默认**不跳过**，但因需 `.env` 配置真实 provider，CI/无配置环境会失败，需显式单独运行。
- **`network`**：需要外部服务（Neo4j / LLM API）的测试。默认 **跳过**（`addopts = -m 'not network'`）。测试内通过 env guard 在配置缺失时 skip，手动 `-m network` 触发。配合 InMemory/Live 资源双轨模式使用（见 §5.5）。

## 4. 目录组织

```
tests/
├── conftest.py              # 根级共享 fixture（autouse 全局设定）
├── test_*.py                # 顶层模块测试（按功能域命名）
├── bootstrap/               # 引导流程测试
│   ├── test_contract.py
│   ├── test_safety_fuses.py
│   └── ...
├── copilot/                 # Copilot 工作流测试
│   ├── test_runtime.py      # 主工作流（会话/证据/建议/apply/配额）
│   ├── test_e2e_llm.py      # 真实 LLM 端到端
│   ├── test_i18n.py
│   └── ...
├── world/                   # 世界模型测试
│   ├── test_contract.py
│   ├── test_crud.py
│   └── ...
└── indexing/                # 窗口索引/派生资产测试
    ├── test_freshness_contract.py
    ├── test_job_seam.py
    └── ...
```

命名约定：

- **文件**：`test_<功能域>.py`。子目录按子系统聚合（`copilot/`、`world/`、`indexing/`、`bootstrap/`）。
- **类**：`Test<主题>`，用 `# ===` 注释块分隔，每类聚焦一个契约面。
- **函数**：`test_<行为>_<条件/预期>`，描述行为而非实现。
- **迁移测试**：`test_migration_<编号>_<语义>.py`，按 alembic 版本号定位。

## 5. 测试分层

项目测试按 mock 强度与被测边界分四层：

### 5.1 纯单元测试

无 DB、无 HTTP、无 LLM。直接测纯函数。

代表：`tests/test_language_policy.py`

```python
from app.language_policy import detect_language_from_text

def test_detect_language_from_text_supports_cjk_families():
    assert detect_language_from_text("Alice and Bob walked home.") == "en"
    assert detect_language_from_text("云澈看向远方。") == "zh"
```

特点：无 fixture、无 mock、无副作用，最快最稳。

### 5.2 真实 DB 单元测试

内存 SQLite + 真实业务逻辑，不碰 HTTP 与 LLM。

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

特点：直接调用内部函数（如 `_tool_find`、`apply_suggestions`），验证真实 DB 读写与业务逻辑。

### 5.3 API 集成测试

`TestClient` + `dependency_overrides` 注入测试 session，走完整 HTTP 栈。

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

### 5.4 真实 LLM 端到端测试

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

## 6. 共享基础设施（conftest.py）

仅一个根级 `tests/conftest.py`，两个 **autouse** fixture 提供全局确定性：

### 6.1 `_force_selfhost_settings`（autouse）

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

### 6.2 `_bypass_auth`（autouse）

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

### 6.3 `allow_public_llm_url_resolution`（按需）

BYOK 场景把测试 host 解析到稳定公网 IP，不跳过校验。返回 `_install` 闭包供测试按需调用。

## 7. DB 测试模式

### 7.1 内存 SQLite + StaticPool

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

### 7.2 function scope 隔离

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

### 7.3 链式数据 fixture

```python
@pytest.fixture
def novel(db): ...
@pytest.fixture
def entities(db, novel): ...
@pytest.fixture
def relationships(db, novel, entities): ...
```

数据按依赖链构造，测试按需取用，避免每个测试重复造数据。

## 8. mock 策略

项目对 mock 持克制态度——**只 mock 不确定性源和环境依赖，保留真实业务逻辑**。

### 8.1 mock 边界原则

| mock 对象 | 何时 mock | 理由 |
|-----------|----------|------|
| LLM (`generate_with_tools`) | 涉及 agent loop 的测试 | 不确定性源，需确定性断言 |
| LLM 槽位 (`acquire_llm_slot`) | agent loop 测试 | 环境依赖，测试无需限流 |
| `ensure_ai_available` | hosted client | 避免 AI 可用性检查阻塞 |
| 鉴权依赖 | 全局 autouse | 测试不应依赖 token |

**不 mock** 的：DB、业务逻辑（`gather_evidence`、`compile_suggestions`、`apply_suggestions`、`_tool_find` 等）、SQLAlchemy session。这些是确定性逻辑，真实执行才能覆盖业务路径。

### 8.2 双轮 mock 计数器模式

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

### 8.3 `_noop_coro` 辅助

```python
async def _noop_coro():
    pass
```

mock 异步的 `acquire_llm_slot` 时返回它，绕过槽位控制。文件级定义，跨测试复用。

### 8.4 monkeypatch 而非全局 patch

统一用 `monkeypatch.setattr`（pytest 内置，测试结束自动还原），不用 `unittest.mock.patch` 装饰器，保持 fixture 风格一致。

## 9. 测试类组织范式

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

## 10. 契约测试与回归测试

### 10.1 contract marker

`@pytest.mark.contract`（`pytestmark = pytest.mark.contract`）标记未实现模块的契约测试，默认跳过。模块实现后移除 marker 即纳入主套件。代表：`test_explorations.py`、`test_keyword_update_detector.py`。

### 10.2 迁移回归测试

`test_migration_<编号>_<语义>.py` 系列，针对 alembic 迁移做回归。代表 `test_migration_016_sqlite_novels_autoincrement_preserves_schema.py`：

- 用 `importlib.util` 动态加载迁移脚本
- 用 `sqlite3` + `alembic.migration.MigrationContext` + `Operations` 在真实 SQLite 上执行迁移
- 断言迁移不破坏既有 index/trigger/constraint

这类测试不依赖 `Base.metadata`，而是验证迁移脚本本身的 DDL 正确性。

### 10.3 并发/原子性回归

`test_quota_atomicity.py` 用**两个独立 session** 模拟「lost update」，验证配额扣减的原子性。`test_indexing/test_freshness_contract.py` 用 `threading` 验证并发场景下的索引新鲜度。

## 11. i18n 测试

多处测试验证本地化契约：同一逻辑在 `zh`/`en` locale 下产出正确文案。模式是同一测试传不同 `interaction_locale` 参数，断言本地化字符串。

代表：`tests/copilot/test_i18n.py`、`test_runtime.py` 中 `test_compile_suggestions_localizes_preview_to_english` 等。

## 12. 关键文件索引

| 文件 | 职责 |
|------|------|
| `tests/conftest.py` | 根级 autouse fixture：selfhost 强制、鉴权绕过、BYOK URL 解析 |
| `tests/copilot/test_runtime.py` | Copilot 主工作流测试，测试组织标杆 |
| `tests/copilot/test_e2e_llm.py` | 真实 LLM 端到端测试 |
| `tests/dagster_pipeline/test_graphiti_pipeline.py` | Graphiti 工作流测试（InMemory 单测 + network 烟测） |
| `tests/dagster_pipeline/test_pipeline.py` | window-index PoC 测试 |
| `tests/graphiti/test_neo4j_smoke.py` | Graphiti Neo4j 连通性 + CRUD 烟测（network） |
| `tests/test_quota_atomicity.py` | 配额原子性回归（双 session lost update） |
| `tests/test_migration_016_*.py` | 迁移回归测试范式 |
| `tests/indexing/test_freshness_contract.py` | 并发新鲜度契约 |
| `pyproject.toml` | pytest marker 与 addopts 配置 |
| `scripts/backend_checks.sh` | 提交前门禁：ruff + pytest |

## 13. 编写新测试的默认路径

1. **纯函数** → 纯单元测试，无 fixture。
2. **DB 业务逻辑** → 内存 SQLite + `db` fixture，直接调内部函数。
3. **HTTP 端点** → `TestClient` + `dependency_overrides[get_db]`，断言响应 + `db.refresh` 验证副作用。
4. **agent loop / LLM 编排** → mock `generate_with_tools`（双轮计数器）+ `_noop_coro` 绕过槽位，保留真实 DB 与工具分发。
5. **未实现模块** → `@pytest.mark.contract`，写契约但不纳入默认运行。
6. **迁移变更** → 新增 `test_migration_<编号>_<语义>.py`，动态加载迁移脚本验证 DDL。
7. **外部服务依赖（Neo4j/LLM API）** → InMemory/Live 资源双轨 + `@pytest.mark.network` + env guard skip。单测用 InMemory 不标记 network，烟测用 Live 标记 network。
