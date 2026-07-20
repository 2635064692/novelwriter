# 项目扫描快照

> 生成日期：2026-07-04  
> 范围：仓库代码结构、入口点、路由、测试、工作流与文档现状

## 1. 项目结论

当前仓库已经不是模板，而是一个真实的 **AI 长篇小说写作系统**：

- 后端：FastAPI + SQLAlchemy + Alembic
- 前端：React 19 + Vite + TanStack Query
- 运行模式：`selfhost` / `hosted`
- 关键主题：续写、世界模型、Lorebook、Copilot、Prompt 管理

## 2. 关键入口

### 后端

- 应用入口：`app.main:app`
- CLI 入口：`novwr -> app.cli:main`
- 健康检查：`GET /api/health`

### 前端

- 应用入口：`web/src/main.tsx`
- 顶层路由：`web/src/App.tsx`

## 3. 目录热点

| 目录 | 作用 |
| --- | --- |
| `app/api/` | HTTP 路由 |
| `app/core/` | 续写、Copilot、世界模型、提示词、配额与安全熔断 |
| `web/src/pages/` | Home / Library / Studio / Atlas / Prompt 管理等页面 |
| `tests/` | auth、quota、world、copilot、bootstrap、CLI 等测试 |
| `scripts/` | 环境、检查、自托管 smoke、导入辅助 |
| `alembic/versions/` | 38 个迁移文件 |

## 4. 主要 API 面

- `/api/auth`
  - 注册、邀请码、GitHub OAuth、登录、登出、quota、feedback、admin 视图
- `/api/novels`
  - 上传、列表、详情、章节 CRUD、续写、续写流
- `/api/novels/{novel_id}/lorebook`
  - Lorebook CRUD、关键词、match
- `/api/novels/{novel_id}/world`
  - 实体 / 关系 / 系统 CRUD
  - bootstrap 状态与触发
  - worldpack 导入
  - 从正文生成世界模型
- `/api/novels/{novel_id}/world/copilot`
  - session、run、interrupt、apply、dismiss
- `/api/novels/{novel_id}/outline`
  - outline 状态、生成、批准
- `/api/llm`
  - provider 管理与联通性测试
- `/api/prompts`
  - prompt 模板读取、编辑、版本、回滚
- `/api/usage`
  - 用量汇总与最近记录

## 5. 前端工作面

- `/`：公开首页
- `/library`：小说列表
- `/novel/:novelId`：章节工作台
- `/world/:novelId`：Atlas 世界模型工作面
- `/prompts`：Prompt 模板管理
- `/settings`：账户与设置

`NovelShell` 把 Studio、Atlas 和 Copilot 抽屉串成一个共享工作流容器。

## 6. 规模快照

- Python 代码文件：86
- 后端测试文件：75
- 数据库迁移：38
- 前端页面：11
- 前端 hooks：21

## 7. 现有验证能力

### 本地

- `./scripts/backend_checks.sh`
- `cd web && npm run lint && npm run test:run`
- `cd web && npm run test:e2e:mock`
- `cd web && npm run test:e2e:integration`

### GitHub Actions

- `ci.yml`
- `ci-selfhost-smoke.yml`
- `docker-publish.yml`

## 8. 本轮发现的漂移

1. 仓库已有大量真实代码，但 README 和多份 `docs/` 仍停留在模板文案。
2. `ci.yml` 监听 `master`，而当前仓库工作分支是 `main`。
3. 测试文件中引用的部分 release / deploy workflow 在当前仓库快照中缺失。
4. `scripts/selfhost_smoke.sh` 依赖的 `deploy/selfhost/docker-compose.yml` 当前不存在。

## 9. 推荐后续动作

1. 统一 CI / release / deploy 的分支与文件契约
2. 恢复或删除失效的 deploy 资产
3. 为 docs 引入更可重复的派生脚本，降低再次回到“模板文案”的风险
