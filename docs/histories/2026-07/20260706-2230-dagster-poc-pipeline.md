## [2026-07-06 22:30] | Task: 构建 Dagster PoC 工作流与单测

### 🤖 Execution Context

- **Agent ID**: `root-lead`
- **Base Model**: `Claude Opus 4.8`
- **Runtime**: `Claude Code / bash`

### 📥 User Query

> 基于 `docs/design-docs/graphiti-dagster-evaluation.md` 构建简易 Dagster 工作流；基于测试文档构建单测。

### 🛠 Changes Overview

**Scope:** 与 `app/` 解耦的 Dagster PoC 工作流 + 单测 + 文档同步

**Key Actions:**

- **环境与依赖**: 通过 `uv sync` 建立 Python 3.13 虚拟环境；将 `dagster>=1.10.0` 加入 `pyproject.toml` 的 dev 依赖组（不进主依赖，与"暂不引入运行时"约束一致），生成 `uv.lock`。实测 dagster 1.13.12。
- **PoC 工作流**（`dagster_pipeline/`，不在 `app*` 打包范围、不进 FastAPI 运行时）:
  - `resources.py`: `ChapterSource` 基类 + `InMemoryChapterSource`（自包含）/ `SessionFactoryChapterSource`（镜像 `DerivedAssetJobAdapter` 的 `session_factory: Callable[[], Session]` 契约）；`InMemoryIOManager`（`ConfigurableIOManager`，类级 store 演示 compute/persistence 分离）。
  - `assets.py`: `raw_chapters -> window_index -> index_summary` 资产 lineage；`window_index` 复用 `app.core.indexing.build_window_index_artifacts` 作为计算内核（与生产 `WINDOW_INDEX_JOB_ADAPTER.build` 同源）。
  - `jobs.py`: `full_index_job` / `index_only_job`（`define_asset_job` + `AssetSelection`）+ `nightly_index_schedule`（`ScheduleDefinition`）。
  - `definitions.py`: `Definitions` 顶层聚合，默认资源自包含可启动。
  - `README.md`: 概念映射、运行、测试、对接生产 DB 的方式，以及 `dagster dev` gRPC 受 protobuf 6.x vs dagster 1.13 gencode 冲突限制的如实说明。
- **单测**（`tests/dagster_pipeline/`，12 项全过）: 覆盖资产 lineage、资源注入（含空源/空白章节过滤/SQLAlchemy 源直读）、IOManager 持久化与下游 load_input、job 资产选择、schedule 目标、Definitions 完整性、失败传播。
- **文档同步**: `graphiti-dagster-evaluation.md` 在 Dagster 判断表后补 PoC 脚手架说明（不推翻"暂不引入"结论，定位为再评估触发时的现成脚手架）。

### 🧠 Design Intent (Why)

设计文档结论为"Dagster 暂不引入"，`DerivedAssetJob` 已覆盖 SDA 核心能力。本次任务经需求对齐后定位为 **PoC**（非推翻结论）：以与运行时解耦的方式 hands-on 验证该判断，并为"≥3 类异构派生资产 / 接 dbt / 多团队自服务"等再评估条件触发时提供脚手架。复用真实索引内核而非 stub，使 PoC 有实质计算内容；通过 in-process `materialize` 验证，规避常驻 daemon 与 gRPC 依赖。遵循 `core-beliefs.md`「优先小而清晰抽象」「能机械检查的约束不靠加依赖解决」——dagster 严格限定在 dev 组、独立包、不污染应用启动路径。

### ⚠️ 已知限制

- `dagster dev` / `dagster definitions validate`（gRPC code-server 路径）受 protobuf runtime 6.x 与 dagster 1.13 gencode 不兼容影响无法运行；in-process `materialize` 路径（单测所用）完全可用，README 已记。
- 窗口索引在 PoC 短文本上常产出空索引（`build_window_index` 面向长篇小说，window_size=500 字符）；这是 indexing 模块的真实特性，PoC 测试断言编排行为而非索引算法。

### 📁 Files Modified

- `pyproject.toml`（dev 依赖新增 dagster）
- `uv.lock`（新增）
- `dagster_pipeline/__init__.py`、`resources.py`、`assets.py`、`jobs.py`、`definitions.py`、`README.md`、`VERIFICATION.md`（执行情况与测试结果报告）
- `tests/dagster_pipeline/conftest.py`、`test_pipeline.py`
- `docs/design-docs/graphiti-dagster-evaluation.md`（PoC 标注）

### ✅ 验证结果（2026-07-06 22:30 复核）

- PoC 测试 `tests/dagster_pipeline/`：**12 passed**（lineage / 资源注入 / IOManager / Job 选择 / Schedule / Definitions 完整性 / 失败传播）
- 回归测试 `tests/indexing/`：**21 passed**（无副作用）
- 环境：Python 3.13.12，dagster 1.13.12，in-process `materialize` 路径
- 可复现验证证据与已知限制详见 `dagster_pipeline/VERIFICATION.md`
