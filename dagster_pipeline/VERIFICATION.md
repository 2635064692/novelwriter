# dagster_pipeline — 验证报告

> 记录 Dagster PoC 工作流的执行情况与验证测试结果。
> 配套 `README.md`（概念与运行）与 `docs/histories/2026-07/20260706-2230-dagster-poc-pipeline.md`（变更记录）。

## 1. 执行情况

| 项 | 值 |
|----|----|
| 环境 | `uv sync` 建立的 `.venv`，Python 3.13.12 |
| dagster | 1.13.12（dev 依赖组，`dagster>=1.10.0`） |
| 解耦约束 | `dagster_pipeline/` 不在 `app*` 打包范围（`pyproject.toml` `[tool.setuptools.packages.find]`），不进 FastAPI 运行时 |
| 任务定位 | PoC（与设计文档"Dagster 暂不引入"结论一致，非推翻） |

### 产物清单

- `dagster_pipeline/`: `__init__.py`、`resources.py`、`assets.py`、`jobs.py`、`definitions.py`、`README.md`
- `tests/dagster_pipeline/`: `conftest.py`、`test_pipeline.py`（12 个测试）
- `pyproject.toml` / `uv.lock`: dev 依赖新增 dagster
- `docs/design-docs/graphiti-dagster-evaluation.md`: Dagster 判断表后补 PoC 脚手架标注

### 资产 lineage

```
raw_chapters  ──(ChapterSource 资源注入)──▶  window_index  ──▶  index_summary
                                                 │
                              build_window_index_artifacts（app.core.indexing，生产同源内核）
```

## 2. 验证方法

in-process `materialize`（Dagster 单线程执行，无需常驻 daemon / gRPC code-server）。验证维度对应设计文档 §3.2 核心概念。

## 3. 测试结果

### 3.1 PoC 测试（`tests/dagster_pipeline/`）

**命令**：`uv run pytest tests/dagster_pipeline/ -q`

**结果**：`12 passed in 4.06s`

| # | 测试 | 覆盖维度 |
|---|------|---------|
| 1 | `test_full_lineage_materializes_all_assets` | SDA lineage 全链路物化 |
| 2 | `test_window_index_summary_shape_matches_window_index` | 下游资产投影契约 |
| 3 | `test_empty_chapter_source_yields_zero_candidates` | 资源注入边界（空源） |
| 4 | `test_chapter_source_skips_blank_chapters` | 资源注入边界（空白章节过滤） |
| 5 | `test_session_factory_chapter_source_reads_from_sqlalchemy` | DB 源契约（`DerivedAssetJobAdapter` 同构） |
| 6 | `test_in_memory_io_manager_persists_every_asset_output` | IOManager 持久化 |
| 7 | `test_in_memory_io_manager_load_input_links_downstream` | IOManager 下游 load_input |
| 8 | `test_full_index_job_selects_all_three_assets` | Job 资产选择（全选） |
| 9 | `test_index_only_job_excludes_summary` | Job 资产选择（子集） |
| 10 | `test_nightly_schedule_targets_full_job` | Schedule 目标与 cron |
| 11 | `test_definitions_register_assets_jobs_schedules` | Definitions 完整性 |
| 12 | `test_asset_failure_fails_run` | 失败传播 |

### 3.2 回归测试（`tests/indexing/`）

**命令**：`uv run pytest tests/indexing/ -q`

**结果**：`21 passed in 3.46s` —— 新增 dagster dev 依赖与 PoC 包未对既有派生资产/索引链路产生副作用。

### 3.3 在线冒烟（in-process materialize）

```
raw_chapters → window_index → index_summary  全链路 success=True
InMemoryIOManager.store keys = {raw_chapters, window_index, index_summary}
```

## 4. 已知限制（验证边界）

| 限制 | 影响 | 状态 |
|------|------|------|
| `dagster dev` / `dagster definitions validate`（gRPC code-server） | protobuf runtime 6.x 与 dagster 1.13 gencode 不兼容，UI/CLI 校验不可用 | **不影响** in-process `materialize`（单测路径）；README 已记。后续 pin `protobuf<6` 或升级 dagster 可解 |
| 窗口索引在短文本上产出空索引 | `build_window_index` 面向长篇小说（`window_size=500` 字符），PoC 示例文本不足形成窗口 | indexing 模块真实特性；PoC 测试断言**编排行为**而非索引算法 |

## 5. 结论

PoC 工作流的核心编排能力（SDA lineage / Resource / IOManager / Job / Schedule）经 12 项单测验证通过，既有 indexing 链路 21 项测试无回归。解耦约束满足（独立包、dev 依赖、不进运行时）。Dagster 引入判断仍维持设计文档"暂不引入"结论，本 PoC 作为再评估触发时的现成脚手架。
