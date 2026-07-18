# Copilot ScopeSnapshot 预载改为章概要 — Implementation Tasks

> Change ID: copilot-snapshot-chapter-summaries
> currentPhase: 6-verify

---

### Phase 1: 共享 loader

- **current_phase**: `5-implement`
- **task_phase**: `1`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **1.1** 新增 `app/core/chapter_summary_history.py`（DTO + load_recent_chapter_summaries 返回 DESC） — depends-on: 无
- [x] **1.2** 改造 `query_history_records`：to_thread+session→loader→close，保持 DESC dict — depends-on: 1.1
- [x] **1.3** 单测：loader DESC 选取/空白过滤 + writer history DESC 兼容 — depends-on: 1.2

---

### Phase 2: Snapshot 与渲染

- **current_phase**: `5-implement`
- **task_phase**: `2`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **2.1** `ScopeSnapshot.chapter_summaries field(default_factory=list)` + broad/focused reverse ASC，draft 空 — depends-on: 1.1
- [x] **2.2** formatter + preload + broad/focused world overview + system 不可执行声明 — depends-on: 2.1
- [x] **2.3** `tool_load_scope_snapshot` + tool_loop 标签 — depends-on: 2.2
- [x] **2.4** 单测：preload/one-shot/标签/resume/恶意 summary/evidence 不变 — depends-on: 2.3

---

### Phase 3: 验证

- **current_phase**: `6-verify`
- **task_phase**: `3`
- **Parallel ID**: ``
- **depends-on**: 无

- [x] **3.1** 跑单测/mock 相关 pytest 并通过 — depends-on: 2.4
- [x] **3.2** Live DB 读：app DATABASE_URL 或 data/novels.db 真查 chapters.summary — depends-on: 3.1
- [x] **3.3** 更新 docs/histories — depends-on: 3.2

---

## 总计

**Total Tasks**: 10 (done)
