# UX Prototype Plan

> 权威章节：`plan.md` **§10**（与本文一致；实施/生图以 plan 为准）

 — graphiti-continue-halt

> Skill: ux-prototype-generator  
> Sketch: `assets/小说主页.png`（仅 style/density，禁止 Blind 抄业务内容）  
> 生图：chat completions（`use_images_api: false`，默认）  
> 输出目录：`ux/graphiti-continue-halt/`  
> 后端契约：`backend-design.md` · `GRAPHITI_LATEST_INGEST_HALTED` · `graphiti_halt`  
> 前端锚点：`NovelStudioPage` + rail + Continuation setup/results；暗色 HSL tokens（`web/src/index.css`）

## Feature
最新章 **ingest 硬失败熔断** 时：Studio **禁止续写** + **需手动重试** 标识 + 引导至 Pipeline 重试。

## UI Type
Novel Studio 主工作区（rail + 章节/续写舞台），非独立熔断大屏。

## Intent
**Layout selection batch**：N 张图 = N 种页面架构；每张图内为 **同一布局** 的 3–6 个 capability forms。

## Project Style Context（tokens）
- bg: `hsl(230 15% 7%)` · fg: 近白  
- accent: `hsl(217 91% 60%)`  
- danger: `hsl(0 84% 60%)` · warning: `hsl(38 92% 50%)`  
- glass: `--nw-glass-bg` / border  
- radius ~ `0.75rem` · 中文 UI · 桌面产品 mock  
- Sketch 提供小说主页密度/暗色 chrome 气质

## Backend → UI 映射
| 后端 | UI 必须可见 |
|------|-------------|
| `graphiti_halt.blocked` + latest ingest | 续写主 CTA **disabled** |
| `requires_manual_retry` | 文案「需手动重试入图」 |
| `chapter_number` / message | 展示失败章节与原因摘要 |
| `POST /pipeline/runs` | 次要 CTA「去重试入图 / 打开 Pipeline」 |
| 非最新章 / 仅 delete 熔断 | **不**禁续写（对照 form） |
| 无闸 | 正常可续写（对照 form） |

## Layout variants（3 图）

### 1. `studio-inline-banner`
- **架构**：保持现有 Studio shell（左 rail + 顶书名/阶段 + 主舞台）。熔断信息用 **主区顶栏横幅**；续写主按钮在舞台内原位变灰。
- **适合**：改动最小、贴近当前 `NovelStudioPage` 信息架构。
- **Functional forms（同布局）**：
  1) 正常可续写 — 无横幅，主 CTA 可点  
  2) 最新章 ingest 熔断 — 警告横幅 + CTA disabled + 原因  
  3) 熔断 + 次要「去 Pipeline 重试」  
  4) 409 点击尝试 — toast/内联错误复述 reason_code  
  5) 非最新章失败（对照）— 可续写，仅弱提示 optional  

### 2. `studio-gate-modal`
- **架构**：同 Studio shell；触发续写或进入续写阶段时弹出 **居中阻断模态**（主操作被截断），背后舞台 dimmed。
- **适合**：强阻断、防止误触；与 API 409 对齐。
- **Forms**：
  1) 门打开 — 无模态，可续写  
  2) 模态阻断 — 标题/章节/需手动重试  
  3) 模态主按钮「去重试入图」· 次按钮「关闭」  
  4) 重试已提交排队 — 模态变成功态「已排队，可稍后回来」  
  5) delete 熔断对照 — 无模态，续写仍可用  

### 3. `studio-rail-status-chip`
- **架构**：同 Studio shell；**rail 或顶栏常驻状态 chip**（入图异常）+ 主舞台内 disabled CTA；详情用 **右侧轻量抽屉** 展开 halt 信息与重试入口。
- **适合**：多状态可发现、不打断浏览章节，仍禁主 CTA。
- **Forms**：
  1) chip 绿/无 — 入图正常，可续写  
  2) chip 红/警告 — 熔断，CTA disabled  
  3) 打开抽屉 — 完整 message + 章节号 + 重试  
  4) 抽屉内 loading 提交重试  
  5) 长 message 截断 + 展开  

## Output
- 路径模式：`ux/graphiti-continue-halt/<timestamp>_<variant-name>.png`  
- 共 **3** 张（用户确认后按序 chat 生图，带 `--sketch assets/小说主页.png`）

## 非目标
- 不做熔断运维大屏（S8）  
- 不在一张图里拼三种页面架构 collage  
- 不抄 sketch 里无关业务文案/书名

## 选型后实施挂钩（tasks）
- 中选布局 → 指导 Phase3 前端 3.1–3.3 的信息架构  
- 文案与 reason_code 对齐 backend-design
