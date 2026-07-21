# REQUIREMENT BOUNDARY DOCUMENT

> Change ID: dagster-workflow-ui-improve  
> Date: 2026-07-20  
> Strategy: fullstack-pipeline  

### 1. Problem Statement

小说 Graphiti 入图的 Dagster「运行详情」页目前以扁平事件 + checkpoint 卡片为主，成功运行仍可误触重跑，节点产物不可读，事件噪音过大。需要在不引入可编辑编排器的前提下，提供类 Dify 的**只读**节点态视图、可解释的重跑门禁、产物查看与可切换的 debug 事件。

### 2. In-Scope Requirements

| # | Requirement | Priority | Source | Notes |
|---|-------------|----------|--------|-------|
| R1 | 未失败不允许重跑 | P0 | User | 失败类含 run 失败 + checkpoint failed/missing/stale（S1） |
| R2 | 节点持久化产物可查看（只读） | P0 | User + S5/S9/S10 | 无产物须空态 |
| R3 | 类 Dify 只读节点图：节点、状态、执行结果入口 | P0 | User + S8/S16 | 非拖拽编排 |
| R4 | Event 默认精简；debug 可开 | P0 | User + S7 | |
| R5 | 优先复用已有能力（@xyflow 等），不重复造轮子 | P1 | User | 无 Dify 套件可整搬 |
| R6 | 实施前用项目主题 + 既有样式 + 前后端设计生成 UX 原型图（作为工作流任务，非本轮阻塞执行） | P1 | User | skill: ux-prototype-generator |
| R7 | 重跑禁用须有可见原因 | P0 | S6 | |
| R8 | 排队中/运行中不可再重跑 | P0 | S4 | |
| R9 | 重跑对象限定 Graphiti 章节入图 | P0 | S3/S15 | |
| R10 | 重跑受理反馈（queued / 新 run 关联） | P0 | S11 | |
| R11 | 大 payload 截断预览 + 完整获取策略 | P1 | S12 | |
| R12 | 产物/事件遵循现有鉴权与小说边界 | P0 | S13 | |
| R13 | 默认事件列表可扫读 | P1 | S14 | |
| R14 | 本迭代不做「成功且全 completed」强制重跑 | P1 | S2 | 未来另开需求 |
| R15 | 节点图只读；不支持拖拽改依赖 | P0 | S16 | |

### 3. Out-of-Scope (Explicit)

| # | Exclusion | Reason |
|---|-----------|--------|
| X1 | Dify 可编辑编排器 / 引入 Dify 产品包 | 用户要的是运行态体验 |
| X2 | 成功路径 force 重跑 | S2 Accept |
| X3 | 非 graphiti asset_kind 同等节点图与重跑 | S15 |
| X4 | 产物在线编辑 | S9 |
| X5 | 本轮立即生成 UX PNG | 用户明确：先建任务，UX 仅作 task |

### 4. Deferred Items

| # | Item | Decision Needed By | Depends On |
|---|------|--------------------|------------|
| D1 | 节点级仅从失败 asset 起跑的产品开关 | 后端设计确认时 | resume 语义 |
| D2 | UX 三变体最终主选 | UX 任务 4.x 完成后 | R6 |

### 5. Open Questions

| # | Question | Blocking? | Suggested Resolution Path |
|---|----------|-----------|---------------------------|
| Q1 | 服务端 events 过滤 vs 纯前端过滤 | No | 后端设计阶段定 |
| Q2 | 产物 API 用 output_id 还是 asset+partition | No | 后端设计阶段定 |

### 6. Assumptions & Constraints

- 主验收工作流：Graphiti 章节分区入图（6 asset keys）
- 技术栈：FastAPI + Dagster + React/Vite + @xyflow/react + 现有 PipelinePage token
- 策略：fullstack-pipeline；写代码前须用户选执行模式
- UX PNG 依赖远程 image API；可失败重试，不阻塞任务清单与后端设计

### 7. Requirement Completeness Check

- [x] 核心场景
- [x] 失败/重跑边界
- [x] 数据可读性（产物）
- [x] 非功能（鉴权、扫读）
- [x] 集成范围（graphiti）
- [x] 演进（只读图、无 force）
