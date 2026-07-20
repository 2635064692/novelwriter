# Pipeline 查看器重构浅色主题并集成到 /novel/:id/pipeline 路由 — Implementation Tasks

> Change ID: pipeline-novel-shell-integration
> currentPhase: 0
> 权威样式来源：docs/design-docs/light-theme-reference.md（浅色主题 token）
> 选定原型：ux/pipeline-viewer/20260707_231839_compact-tab-baseline.png（variant 3：双栏，左导航 + 中 Tab）

**工作流**：Phase 0 用 codeagent-wrapper(gemini) 从原型 PNG 生成 HTML 设计稿 → Phase 1+ 基于 HTML 落地 React。

---

### Phase 0: gemini 原型图 → HTML 设计稿（image-to-html）

- **current_phase**: `0`
- **task_phase**: `0`
- **Parallel ID**: `p0`
- **depends-on**: 无

- [×] **0.1** gemini 生成原型 HTML — 用 `codeagent-wrapper --backend gemini --lite`，workdir 设为只含 variant3 原型图的临时目录（gemini `--include-directories` 自动读图）；prompt 指示：严格遵循 light-theme-reference.md 浅色 token、双栏布局（左 novel 导航 + 中 Tab 三视图）、输出单个自包含 HTML（内联 CSS，含 empty/loading/success/incomplete 四状态）；产物落地 `ux/pipeline-viewer/prototype.html`。 — depends-on: 无
- [×] **0.2** 原型 HTML 人工确认 — 检查 prototype.html 是否覆盖三视图（资产谱系/运行列表/运行详情）+ 四状态 + 浅色 token；不足则迭代 prompt 重生成。确认后再进入 Phase 1。 — depends-on: 0.1

---

### Phase 1: 浅色主题 token 落地 + PipelinePage 基于 HTML 原型重写

- **current_phase**: `1`
- **task_phase**: `1`
- **Parallel ID**: `p1`
- **depends-on**: p0

- [×] **1.1** 浅色主题 token 落地 — `web/src/index.css` 在 `.light` 块新增 light-theme-reference.md 的语义变量（`--nw-surface` #F8F9FA、`--nw-surface-hover` #F3F4F6、`--nw-surface-active` #E8F0FE、`--nw-text-primary/secondary`、`--nw-accent-green` #34A853、`--nw-border` 等）；dark `:root` 块补对应值（双主题不破）。对齐 Phase 0 HTML 原型的命名。 — depends-on: 0.2
- [×] **1.2** PipelinePage 基于原型重写 — 以 `ux/pipeline-viewer/prototype.html` 为像素级参照，去 `GlassCard`/`--nw-glass-*`，改为浅色 surface 卡片；双栏（左 NovelShellRail 复用 + 中 Tab 三视图）；保留现有三视图数据逻辑与状态色（success green / running primary / incomplete amber）；四状态骨架屏对齐原型。 — depends-on: 1.1

---

### Phase 2: 路由集成到 NovelShell + 绑定 novel_id + 移除全局入口

- **current_phase**: `1`
- **task_phase**: `2`
- **Parallel ID**: `p2`
- **depends-on**: p1

- [×] **2.1** 新增路由 — `web/src/App.tsx`：`<NovelShell>` 内新增 `<Route path="/novel/:novelId/pipeline" element={<PipelinePage />} />`（与 Studio/Atlas 同级，RequireAuth 保护）；移除顶层 `<Route path="/pipeline">`。PipelinePage 从 `useParams` 读 novelId，标题体现「某小说的流水线」。 — depends-on: 1.2
- [×] **2.2** hooks 透传 novel_id — `web/src/hooks/pipeline/usePipelineRuns.ts`：`GET /api/pipeline/runs` 带 `?novel_id=`，query key 含 novelId 隔离缓存。资产谱系（全局定义）/ 事件订阅（按 run_id）保持不变。 — depends-on: 2.1
- [×] **2.3** 导航入口接入 — `web/src/components/layout/Navbar.tsx` 移除全局「流水线」入口；NovelStudioPage/NovelAtlasPage novel 内部导航（进入 Atlas 同级位置）加「流水线」入口，链 `/novel/:id/pipeline`，带 origin 回跳保深链可恢复。 — depends-on: 2.1

---

### Phase 3: 验证与交付

- **current_phase**: `1`
- **task_phase**: `3`
- **Parallel ID**: ``
- **depends-on**: p2

- [×] **3.1** 全量验证 — `cd web && npm run lint && npm run test:run` + `tsc --noEmit`；PipelinePage 单测覆盖 novelId 读取与 novel_id 透传；E2E mock 回归 `/novel/:id/pipeline` 渲染。按 docs/HISTORY_GUIDE.md 记 history；更新 docs/FRONTEND.md 路由清单（移除 /pipeline，新增 /novel/:id/pipeline）。 — depends-on: 2.3

---

## 总计

**Total Tasks**: 9（gemini 原型 2 + 主题重写 2 + 路由集成 3 + 验证 2）

**依赖关系**：
- p0（Phase0，0.1→0.2 串行）→ p1（Phase1，1.1→1.2 串行）→ p2（Phase2，2.1→2.2→2.3 串行）→ Phase3（3.1）

**关键约束**：
- Phase 0 必须用 codeagent-wrapper(gemini)，workdir 隔离只含目标图（gemini `--include-directories` 自动读图，绝对路径 `@` 语法不可靠）
- 严格遵循 light-theme-reference.md 浅色 token，禁止 glassmorphism / 深色 / 渐变
- 新路由绑定 novel_id，后端 API 无需改动（runs 已支持 ?novel_id=）
- URL 可恢复：Studio/Atlas ↔ Pipeline 互跳带 origin
