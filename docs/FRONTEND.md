# 前端协作说明

`web/` 目录已经是一个完整的 React SPA，而不是占位前端。本文记录实际结构、运行方式和协作约束。

## 技术栈

- React 19 + TypeScript
- React Router 7
- TanStack Query 5
- Vite 7
- Tailwind CSS 3
- Radix UI
- Vitest + Testing Library
- Playwright（mock / integration 双配置）

## 本地命令

```bash
cd web
npm ci
npm run dev
npm run lint
npm run test:run
npm run test:e2e:mock
npm run test:e2e:integration
```

`npm run dev` 启动 Vite dev server（默认 `http://localhost:5173`）。它会反向代理 `/api/*` 到后端（`vite.config.ts` 中 `proxy` 配置，目标 `NOVWR_DEV_API_TARGET ?? http://127.0.0.1:8000`），所以**前端开发时后端必须同时运行**，浏览器只需访问 `:5173`。后端若换了端口，设 `NOVWR_DEV_API_TARGET` 环境变量再启动前端。

## 路由结构

`web/src/App.tsx` 当前定义了以下核心路由：

- 公开页：`/`、`/login`、`/terms`、`/privacy`、`/copyright`
- 受保护页：`/settings`、`/library`、`/prompts`
- 小说工作流：
  - `/novel/:novelId`
  - `/world/:novelId`
  - `/novel/:novelId/pipeline`（绑定 novel_id 的 Dagster 流水线查看器）
  - `/novel/:novelId/chapter/:chapterNum/results`

`RequireAuth` 负责登录态拦截，`Layout` / `PageShell` / `NovelShell` 负责共享壳层和导航状态。

## 页面职责

- `Home.tsx`：公开首页、价值说明和 CTA
- `LibraryPage.tsx`：小说列表与入口
- `NovelStudioPage.tsx`：章节工作台、续写、注入摘要、Copilot workbench
- `NovelAtlasPage.tsx`：实体 / 关系 / 系统 / 草稿审查
- `PipelinePage.tsx`：Dagster 资产谱系 / 运行列表 / 运行详情，浅色主题，入口在 Studio / Atlas 内部导航（非全局）
- `PromptManagementPage.tsx`：prompt 模板浏览、编辑、回滚
- `Settings.tsx`：账户和运行配置

## 状态管理约定

- **服务端状态**：统一走 TanStack Query，query key 定义在 `src/hooks/**/keys.ts`
- **全局上下文**：
  - `AuthContext`：登录态
  - `PerformanceModeContext`：性能偏好
  - `UiLocaleContext`：界面语言
- **路由状态**：Studio / Atlas 的 stage、tab、entity、system、chapter 等通过 search params 保存
- **本地持久化**：dismissed onboarding、postcheck whitelist/warnings 等走浏览器存储

## 与后端的边界

- `src/services/apiClient.ts` 负责通用请求封装
- `src/services/api.ts`、`copilotApi.ts`、`llmProviderApi.ts` 等按领域拆分
- 前端只消费后端已校验的数据结构，不应自行编译 Copilot suggestions 语义

## 测试策略

- **Vitest**：组件与 hook 级别测试
- **Playwright mock**：固定 API 响应的确定性工作流回归
- **Playwright integration**：启动真实后端，验证前后端联动

CI 中已经接入 lint、Vitest、mock E2E 和 integration E2E；详情见 `docs/CICD.md`。

## 主题与视觉规范

所有前端页面与 UX 原型必须遵从浅色主题：色彩 / 字体 / 间距 / 圆角 / 阴影 token 及三种布局骨架的权威来源是 `docs/design-docs/light-theme-reference.md`（归档自 `/assets` 示意图）。新建组件不要散落硬编码色值，统一引用该 token 表。

## 协作约束

- 共享布局和壳层优先复用现有 `PageShell` / `NovelShell` / `AtlasShell`
- 新页面应优先沿用现有 query key 与 service 层，不要把 fetch 直接散落到组件里
- URL 可恢复状态是关键产品能力，修改 Studio / Atlas 路由时必须同步考虑深链与刷新恢复
