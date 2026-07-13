# 测试状态

> 状态：2026-07-08
> 项目测试规模、覆盖率、基础设施与运行方式的实时快照。方法论见[测试方法论](./testing-methodology.md)。

## 1. 测试规模

| 指标 | 数值 |
|------|------|
| 测试函数总数 | 954 (collected) / 933 (selected, 21 excluded) |
| 测试文件数 | 90 |
| 含 async 测试的文件 | 11 |
| 使用 TestClient 的文件 | 22 |
| conftest.py | 2（根级 `tests/conftest.py` + `tests/dagster_pipeline/conftest.py`） |
| 后端 app/ 覆盖率 | **84%** (12,792 statements, 2,079 missed) |
| 日构建工作流模块覆盖率 | dagster_pipeline 72% / graphiti 90% |

## 2. 运行入口

```bash
# 完整后端检查（lint + 全量测试）
scripts/backend_checks.sh

# 1. 单测 / 函数级逻辑
scripts/uv_run.sh pytest tests/test_chapter_update_unit.py -q

# 2. mock 测试（TestClient + mock 远端依赖）
scripts/uv_run.sh pytest tests

# 重建唯一《西游记》测试库模板（2/3/4 执行时复制副本并自动清理）
scripts/uv_run.sh python scripts/build_demo_test_db.py --force

# 3. 真实远端 API（Graphiti / LLM）
scripts/uv_run.sh pytest tests/dagster_pipeline/test_chapter_update_live_summary.py -m network -q

# 4. 启动服务后的真实接口多参数 + DB 落盘
scripts/chapter_update_api_smoke.sh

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

### 3.1 contract marker

针对未实现/延后模块的契约测试（如 `test_explorations.py`、`test_keyword_update_detector.py`）。默认跳过，避免未实现功能拖红主套件。模块实现后移除 marker 即可纳入。

### 3.2 e2e_llm marker

真实 LLM provider 端到端测试（`tests/copilot/test_e2e_llm.py`）。通过模块级 `pytest.skip`（运行时检测不到 API key 即跳过）自动适配，不依赖 marker 排除；有配置时纳入默认运行，无配置时静默跳过。

### 3.3 network marker

需要外部服务（Neo4j / LLM API）的测试。默认跳过。测试内通过 env guard 在配置缺失时 skip，手动 `-m network` 触发。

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

## 5. 测试分层项目实例

### 5.1 API 集成测试

代表：`tests/test_chapter_crud.py`、`tests/copilot/test_runtime.py::TestApplyContract`

```python
test_app = FastAPI()
test_app.include_router(copilot_api.router)
test_app.dependency_overrides[get_db] = override_get_db  # 注入测试 session
test_app.dependency_overrides[get_current_user] = lambda: fake_user
with TestClient(test_app) as c:
    yield c
```

### 5.2 纯单元测试

代表：`tests/test_language_policy.py`

```python
def test_detect_language_from_text_supports_cjk_families():
    assert detect_language_from_text("Alice and Bob walked home.") == "en"
    assert detect_language_from_text("云澈看向远方。") == "zh"
```

### 5.3 真实 DB 单元测试

代表：`tests/copilot/test_runtime.py::TestToolDispatch`、`tests/test_quota_atomicity.py`

### 5.4 真实 LLM 端到端测试

代表：`tests/copilot/test_e2e_llm.py`，用《西游记》demo 数据验证 prompt 质量、tool-loop 行为、JSON 解析、建议编译全链路。

### 5.5 外部服务烟测

`tests/dagster_pipeline/test_graphiti_pipeline.py` 中的 `@pytest.mark.network` 测试，验证 Live LLM 提取和 Live Graphiti 写入。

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

### 6.3 工作流模块覆盖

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
- **dagster 入口注册**：`all_defs.py` 依赖完整 Dagster runtime

## 7. 异步测试配置

`pytest-asyncio`，配置为 `Mode.STRICT`：

```toml
asyncio_mode = "strict"
```

- 所有 async 测试函数显式标记 `@pytest.mark.asyncio`
- 标记集中在含 LLM/Neo4j/Graphiti 调用的模块（~40+ 处）
- `asyncio_default_test_loop_scope = "function"`：每个测试独立 event loop

## 8. 耗时与快速反馈

全量测试 ~29 分钟，开发时按需缩小范围：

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

## 9. 共享基础设施

根级 `tests/conftest.py` + 模块级 `tests/dagster_pipeline/conftest.py`，两个 **autouse** fixture：

### 9.1 `_force_selfhost_settings`（autouse）

```python
@pytest.fixture(autouse=True)
def _force_selfhost_settings():
    if os.getenv("DEPLOY_MODE", "").strip().lower() == "hosted":
        yield; return
    config_mod._settings_instance = Settings(deploy_mode="selfhost", _env_file=None)
    yield
```

- 强制 selfhost 模式（无 auth token、无 owner_id 隔离），忽略开发者本地 `.env`
- 测试需 hosted 模式时，设 `DEPLOY_MODE=hosted` 环境变量并 `reload_settings()`

### 9.2 `_bypass_auth`（autouse）

```python
@pytest.fixture(autouse=True)
def _bypass_auth():
    fake_user = User(id=1, username="testuser", role="admin", generation_quota=999, ...)
    app.dependency_overrides[get_current_user] = lambda: fake_user
    app.dependency_overrides[get_current_user_or_default] = lambda: fake_user
    app.dependency_overrides[require_admin] = lambda: fake_user
    app.dependency_overrides[check_generation_quota] = lambda: fake_user
    yield
```

- 全局绕过 JWT 鉴权，所有测试默认以 admin 身份运行
- hosted 配额测试用专用 `hosted_client` fixture（`generation_quota=2`）覆盖

### 9.3 `allow_public_llm_url_resolution`（按需）

BYOK 场景把测试 host 解析到稳定公网 IP，不跳过校验。

## 10. DB 测试模式

### 10.1 内存 SQLite + StaticPool

```python
engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},  # 允许跨线程（TestClient 在线程池跑同步端点）
    poolclass=StaticPool,                        # 单连接共享，保证 :memory: 不丢
)
```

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

每个测试建全表 → 跑 → 销毁全表，测试间零状态泄漏。

### 10.3 链式数据 fixture

```python
@pytest.fixture
def novel(db): ...
@pytest.fixture
def entities(db, novel): ...
@pytest.fixture
def relationships(db, novel, entities): ...
```

按依赖链构造，测试按需取用。

## 11. 项目 mock 惯例

### 11.1 当前 mock 对象

| mock 对象 | 何时 mock | 理由 |
|-----------|----------|------|
| LLM (`generate_with_tools`) | 涉及 agent loop 的测试 | 不确定性源，需确定性断言 |
| LLM 槽位 (`acquire_llm_slot`) | agent loop 测试 | 环境依赖，测试无需限流 |
| `ensure_ai_available` | hosted client | 避免 AI 可用性检查阻塞 |
| 鉴权依赖 | 全局 autouse | 测试不应依赖 token |

### 11.2 `_noop_coro` 辅助

```python
async def _noop_coro():
    pass
```

mock 异步的 `acquire_llm_slot` 时返回它，绕过槽位控制。

## 12. 契约测试与回归测试

### 12.1 contract marker

`@pytest.mark.contract` 标记未实现模块的契约测试，默认跳过。代表：`test_explorations.py`、`test_keyword_update_detector.py`。

### 12.2 迁移回归测试

`test_migration_<编号>_<语义>.py` 系列：
- 用 `importlib.util` 动态加载迁移脚本
- 用 `sqlite3` + `alembic.migration.MigrationContext` + `Operations` 在真实 SQLite 上执行迁移
- 断言迁移不破坏既有 index/trigger/constraint

### 12.3 并发/原子性回归

`test_quota_atomicity.py` 用**两个独立 session** 模拟「lost update」。`tests/indexing/test_freshness_contract.py` 用 `threading` 验证并发场景下的索引新鲜度。

## 13. i18n 测试

多处测试验证本地化契约：同一逻辑在 `zh`/`en` locale 下产出正确文案。代表：`tests/copilot/test_i18n.py`。

## 14. 关键文件索引

| 文件 | 职责 |
|------|------|
| `tests/conftest.py` | 根级 autouse fixture：selfhost 强制、鉴权绕过、BYOK URL 解析 |
| `tests/copilot/test_runtime.py` | Copilot 主工作流测试，测试组织标杆（~93 用例） |
| `tests/copilot/test_e2e_llm.py` | 真实 LLM 端到端测试（5 用例，e2e_llm） |
| `tests/dagster_pipeline/conftest.py` | InMemory/Live 双轨资源 fixture |
| `tests/dagster_pipeline/test_graphiti_pipeline.py` | Graphiti 工作流测试（InMemory 单测 + network 烟测） |
| `tests/dagster_pipeline/test_pipeline.py` | window-index PoC 测试 |
| `tests/graphiti/test_graphiti_service.py` | GraphitiService 核心服务测试（21 用例） |
| `tests/graphiti/test_graphiti_writer_context.py` | writer context 拼装流程测试（8 用例） |
| `tests/graphiti/test_neo4j_smoke.py` | Graphiti Neo4j 连通性 + CRUD 烟测（network，3 用例） |
| `tests/graphiti/test_lifecycle.py` | graphiti 生命周期测试（含 run_pipeline 框架边界集成测试） |
| `tests/test_quota_atomicity.py` | 配额原子性回归（双 session lost update） |
| `tests/test_migration_016_*.py` | 迁移回归测试范式 |
| `tests/test_prose_check.py` | 中文散文检测（30 用例，含 parametrize） |
| `tests/indexing/test_freshness_contract.py` | 并发新鲜度契约 |
| `pyproject.toml` | pytest marker 与 addopts 配置 |
| `scripts/backend_checks.sh` | 提交前门禁：ruff + pytest |

## 15. bug 案例

### 15.1 `ConfigurableResource._session_factory` 丢失（2026-07-08）

`run_pipeline` 将设置好 `_session_factory` 的 `SessionFactoryGraphitiChapterSource` 实例传入 `dagster.materialize()`。Dagster 内部对 `ConfigurableResource` 子类基于**类**重新实例化，`PrivateAttr(default=None)` 覆盖了已设置的值。三层测试全未发现：

| 测试 | mock 边界 | 为什么不触发 |
|------|----------|-------------|
| `test_session_factory_*_from_sqlalchemy` | 直调 `.load()`，绕过 `dagster.materialize` | 不走框架生命周期 |
| `test_run_pipeline_materializes_*` | mock `dagster.materialize` | 资源初始化契约被跳过 |
| `TestUpdateChapterGraphiti` | mock `_schedule_graphiti_ingest` | 整条后台链路未执行 |

**修复**：
1. `run_pipeline` 中 `ResourceDefinition.hardcoded_resource(chapter_source)` 包裹实例，跳过 Dagster 的 `get_resource_definition()` 路径
2. `run_pipeline` 新增 `extractor`/`episode_writer` 可选参数，允许测试注入 InMemory 资源
3. 新增 `test_run_pipeline_with_db_backed_source_through_materialize`：唯一覆盖 `SessionFactoryGraphitiChapterSource` → `dagster.materialize()` 全链路的测试

**教训**：任何实现框架基类的对象（`ConfigurableResource` 子类），必须有一条测试验证"框架拿到你的对象后，实际使用的是你期望的状态"。详见[测试方法论 §3.2](./testing-methodology.md#32-不应-mock-的边界)。
