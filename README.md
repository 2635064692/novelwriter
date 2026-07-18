# novelwriter

`novelwriter`（运行名 `novwr`）是一个面向长篇小说创作的 AI 写作系统。项目以 **世界模型驱动的上下文编排** 为核心：在续写、设定整理和研究辅助时，把章节上下文、Lorebook、世界实体关系和提示词模板一起送入 LLM，以降低长篇创作中的设定漂移。

## 当前能力

- **章节写作工作台**：上传小说、浏览章节、编辑章节、发起续写和查看结果。
- **世界模型 Atlas**：管理实体、关系、系统，支持草稿确认、世界包导入和从正文触发世界生成。
- **Lorebook 注入**：维护关键词触发的设定片段，在续写前动态注入上下文。
- **Copilot 研究助手**：围绕单本小说做证据驱动的研究和建议，建议需要用户显式采纳后才落库。
- **提示词模板管理**：提供 prompt 浏览、编辑、回滚和版本化入口。
- **双运行模式**：支持 `selfhost` BYOK 部署，也支持 `hosted` 的配额 / 登录 / 服务端 LLM 模式。

## 技术栈

- **后端**：FastAPI、SQLAlchemy、Alembic、Pydantic Settings、uv
- **前端**：React 19、React Router 7、TanStack Query、Vite、Tailwind、Radix UI
- **测试**：pytest、Vitest、Playwright
- **交付**：Docker / docker-compose、`novwr` CLI、自托管 smoke 脚本

## 仓库结构

- `app/`：FastAPI API、领域逻辑、世界模型、Copilot、认证与提示词系统
- `web/`：React SPA，包含 Library / Studio / Atlas / Prompt 管理等页面
- `alembic/`：数据库迁移
- `tests/`：后端单测、集成测试与世界模型 / Copilot / bootstrap 回归
- `scripts/`：环境准备、后端检查、自托管 smoke、导入与辅助脚本
- `docs/`：架构、协作、质量、稳定性与扫描文档

## 本地启动

### 后端

首次准备环境与配置：

```bash
cp .env.example .env
./scripts/setup_python_env.sh   # 建立 .venv 并安装依赖
```

启动开发服务器（二选一，`--reload` 热重载）：

```bash
# 方式 A：直接用 uv（推荐，复用项目 .venv）
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 方式 B：经仓库封装脚本
./scripts/uv_run.sh uvicorn app.main:app --reload --port 8000
```

### Graphiti 自动入图（Dagster daemon）

M7 后，章节 create/update/delete 只在 FastAPI 事务中写入
`graphiti_change_events` outbox；真正的 Graphiti 工作流由常驻
`dagster-daemon` 消费 sensor 后提交。只启动 Uvicorn 时，接口会返回 200，
但工作流不会自动执行。

本机开发需另开一个终端：

```bash
export DAGSTER_HOME="$PWD/.dagster_home"
./scripts/uv_run.sh dagster-daemon run \
  -m dagster_pipeline.definitions \
  -d "$PWD"
```

若使用非默认数据库，Uvicorn 和 daemon 必须继承相同的 `DATABASE_URL`；
不要只把 DB 写进 `.env` 后让两个进程各走不同默认值。
完整启动、验收与排障见
`docs/runbooks/dagster-native-orchestration.md`。

### 前端

```bash
cd web
npm ci
npm run dev
```

前端默认访问 `http://localhost:5173`，后端默认访问 `http://localhost:8000`。

Vite dev server 会把 `/api/*` 反向代理到后端（`web/vite.config.ts`，目标 `NOVWR_DEV_API_TARGET ?? http://127.0.0.1:8000`），因此前后端需同时运行，浏览器只访问 `:5173` 即可。

### 启动排障

- **端口被占用**：`Address already in use` 多为上一轮残留进程。用 `ss -tlnp | grep :8000`（或 `:5173`）定位 PID 后终止；若 `kill` 无效，残留进程可能是卡死的 reload watcher，用 `kill -9` 强制结束。
- **查看实时日志**：前台运行时日志直接输出到终端；后台运行（如脱离会话）时输出到对应进程的日志文件，可用 `tail -f` 跟踪。
- **前端代理目标**：后端不在 `:8000` 时，设 `NOVWR_DEV_API_TARGET=http://127.0.0.1:<端口>` 再启动前端。

### Docker

```bash
docker compose up --build
```

Compose 会同时包含 API、Dagster code-server 和 Dagster daemon；不要把宿主机
Uvicorn 与默认 Compose daemon 混用到不同数据库。

## 常用验证

```bash
./scripts/backend_checks.sh
cd web && npm run lint && npm run test:run
cd web && npm run test:e2e:mock
```

## 文档入口

- `docs/ARCHITECTURE.md`：系统结构、模块边界、运行模式
- `docs/DESIGN.md`：产品与交互设计原则
- `docs/FRONTEND.md`：前端结构、路由和测试策略
- `docs/runbooks/dagster-native-orchestration.md`：Graphiti Dagster daemon 本地/Compose 启动、验收与排障
- `docs/CICD.md`：当前 CI/CD 现状与风险
- `docs/generated/repo-scan.md`：本轮仓库深度扫描快照
- `docs/learning.md`：更长篇的源码学习指南

## 许可证

仓库根目录当前提供 `LICENSE`，请以该文件为准。
