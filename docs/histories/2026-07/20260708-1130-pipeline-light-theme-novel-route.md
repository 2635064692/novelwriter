## [2026-07-08 11:30] | Task: Pipeline 查看器浅色主题重构并集成到 novel 路由

### 🤖 Execution Context

- **Agent ID**: claude-code (opus)
- **Base Model**: opus
- **Runtime**: local WSL2

### 📥 User Query

> 把 Pipeline 查看器重构为浅色主题，并集成到 `/novel/:id/pipeline` 路由：绑定 novel_id、移除全局入口、入口移到 Studio / Atlas 内部导航。以 variant3 原型图为视觉基线，严格遵循 light-theme-reference.md 浅色 token。

### 🛠 Changes Overview

**Scope:** `web/src`（pages / components / hooks / services / index.css / App.tsx），前端

**Key Actions:**

- **[原型 HTML]**: 用 codeagent-wrapper(gemini --lite) 从 variant3 原型 PNG 生成自包含 `ux/pipeline-viewer/prototype.html`（双栏 + 三视图 + 四状态 + 浅色 token）。
- **[浅色 token 落地]**: `index.css` 在 `:root`(dark) 与 `.light` 各补一套 `--nw-*` surface token（surface/surface-hover/surface-active/text-*/accent-green/red/amber/border-subtle/radius-*/shadow-*），采用 HSL 三元组以对齐现有 `hsl(var(--*))` 体系，双主题不破。
- **[PipelinePage 重写]**: 去 GlassCard/GlassSurface，新增 token 驱动的 `SurfaceCard`；改双栏（左 NovelShellRail + 右 Tab 三视图）；四状态（empty/loading/success/incomplete）+ 状态色语义（success green / running primary / incomplete amber）对齐原型；从 `useParams` 读 novelId。
- **[路由集成]**: App.tsx 移除顶层 `/pipeline`，在 NovelShell 内新增 `/novel/:novelId/pipeline`（RequireAuth 保护，与 Studio/Atlas 同级）。
- **[novel_id 透传]**: `pipelineApi.getRuns` + `usePipelineRuns` 支持 `novel_id` 参数；PipelinePage 透传，query key 含 novelId 隔离缓存。资产谱系（全局）/ 事件订阅（按 run_id）保持不变。
- **[导航入口]**: Navbar 移除全局「流水线」；StudioNavigationRail 经 StudioModeRailSection 新增「流水线」入口（Workflow 图标）；NovelAtlasPage 顶栏加「流水线」按钮。三者均带 `?from=` origin 回跳，PipelinePage「返回 Studio」读 from 恢复深链。
- **[测试 + 文档]**: 新增 `PipelinePage.test.tsx`（novelId 读取、novel_id 透传、四状态、三 Tab，5/5 绿）；更新 `docs/FRONTEND.md` 路由清单与页面职责。

### 🧠 Design Intent (Why)

- **浅色 token 用 HSL 三元组而非 prototype 的 hex**：现有 shadcn 体系统一用 `hsl(var(--*))`，直接引入 hex 会双格式混用导致 `hsl(var(--nw-surface))` 失效；故把 light-theme-reference.md 的 hex 换算为 HSL，保持体系一致。
- **新建 SurfaceCard 而非改 GlassCard**：GlassCard 被 20+ Studio/WorldModel 组件复用，改动会波及无关功能；SurfaceCard 用 `--nw-*` token 实现轻量浅色卡片，作用域仅限 pipeline。
- **PipelinePage 自带 NovelShellLayout + Rail**：NovelShell 仅是 provider，左 rail 由各页面注入（同 Studio/Atlas 模式），故 PipelinePage 自己拼双栏。
- **origin 用轻量 `?from=`**：Studio↔Atlas 的 AtlasOriginState 较重（共享 shell 状态），Pipeline 是独立页，只需「能回到来源」即可，轻量 query 足够保深链可恢复。

### 📁 Files Modified

- `web/src/index.css`（浅色/dark 双套 `--nw-*` token）
- `web/src/pages/PipelinePage.tsx`（基于原型重写）
- `web/src/components/pipeline/SurfaceCard.tsx`（新增）
- `web/src/App.tsx`（路由迁移）
- `web/src/services/pipelineApi.ts`（getRuns 加 novel_id）
- `web/src/hooks/pipeline/usePipelineRuns.ts`（透传 novel_id）
- `web/src/components/layout/Navbar.tsx`（移除全局入口）
- `web/src/components/studio/rail/StudioModeRailSection.tsx`（加 Pipeline 入口）
- `web/src/components/studio/rail/StudioNavigationRail.tsx`（透传 novelId）
- `web/src/pages/NovelStudioPage.tsx`（传 novelId）
- `web/src/pages/NovelAtlasPage.tsx`（顶栏加 Pipeline 按钮）
- `web/src/__tests__/PipelinePage.test.tsx`（新增，5 测试）
- `ux/pipeline-viewer/prototype.html`（gemini 生成的设计稿）
- `docs/FRONTEND.md`（路由清单 + 页面职责）

### ✅ Validation

- `tsc --noEmit`：0 error
- 改动文件 `eslint`：0 error（既有 novel-copilot 4 error 与本任务无关）
- PipelinePage 单测：5/5 passed
- 全量 vitest：无回归（既有 5 file / 9 test 失败均为 `Invalid URL /api/llm/providers` jsdom 环境问题，stash 对比确认基线一致）

### 🚀 本地启动验证 + 启动期补充修复

启动方式（实测）：后端 `uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`（复用 `.venv`），前端 `cd web && npm run dev`（:5173，经 Vite proxy 转发 `/api/*` → :8000）。启动期发现并处理两点：

- **后端 `/runs` 未按 `novel_id` 过滤**：task 2.2 原声明「runs 已支持 `?novel_id=`」不准确——后端只反填 `novel_id` 字段、不过滤。已补 `app/api/pipeline.py::get_runs` 新增 `novel_id: int | None` Query 参数，对返回 runs 按 novel 过滤，使「绑定 novel_id」真正生效。否则前端传的 `novel_id` 被忽略，会显示全部 novel 的运行。后端日志确认 `/api/pipeline/runs?novel_id=1` 200 正常。
- **端口 8000 被僵死残留进程占用**：上一轮会话遗留的 uvicorn（已不响应 curl）占了端口，`kill` 无效后 `kill -9` 强制回收，再以 `uv run` 重启。

文档同步补充：

- `README.md`「本地启动」段：补 `uv run` 方式（推荐）、Vite proxy 说明、新增「启动排障」小节（端口占用定位/强杀、实时日志、`NOVWR_DEV_API_TARGET` 换端口）。
- `docs/FRONTEND.md`「本地命令」段：补 dev server proxy → :8000、前端开发需后端同跑、`NOVWR_DEV_API_TARGET` 说明。

### 📁 Files Modified（追加）

- `app/api/pipeline.py`（`get_runs` 加 `novel_id` 过滤）
- `README.md`（本地启动 + 启动排障）
- `docs/FRONTEND.md`（本地命令 proxy 说明）
