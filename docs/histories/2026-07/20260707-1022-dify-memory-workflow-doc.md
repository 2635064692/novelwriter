## [2026-07-07 10:22] | Task: 文档化 Dify 记忆库流程

### 🤖 Execution Context

- **Agent ID**: `root-lead`
- **Base Model**: `OpenAI Codex session model (具体型号未在运行时暴露)`
- **Runtime**: `Codex / bash / WSL`

### 📥 User Query

> 分析 Windows 路径下的《记忆库内容提取.yml》Dify 工作流源文件，并将流程文档化落盘；补充提取其中涉及到的代码块与提示词并记录到文档。

### 🛠 Changes Overview

**Scope:** 外部 Dify workflow 的仓库内参考文档 + references 索引 + history 记录

**Key Actions:**

- **工作流解析**: 基于 YAML 静态分析梳理了 14 个节点、3 条 AI 支路、4 个外部 HTTP 接口及关键数据契约。
- **主参考文档**: 新增 `docs/references/dify/memory-content-extraction-workflow.md`，记录拓扑、节点职责、提示词目标、请求/响应契约与治理建议。
- **源码/提示词提取**: 新增 `docs/references/dify/memory-content-extraction-workflow-source-extracts.md`，完整收录 5 个代码节点源码与 3 个 LLM 节点的 prompt 原文。
- **索引与留痕**: 更新 `docs/references/README.md` 收录入口，并维护同一任务 history。

### 🧠 Design Intent (Why)

这个工作流来自仓库外部的 Dify 导出文件，不适合把理解过程只留在聊天上下文里。除了解析执行链路，本次还把代码节点与提示词原文一并转成仓库内可检索文档，便于后续 Agent/开发者直接复盘 prompt 设计、解析逻辑与接口契约，降低再次反向解析 YAML 的成本。

### 📁 Files Modified

- `.ccg/tasks/dify-memory-workflow-doc/task.json`
- `docs/references/README.md`
- `docs/references/dify/memory-content-extraction-workflow.md`
- `docs/references/dify/memory-content-extraction-workflow-source-extracts.md`
- `docs/histories/2026-07/20260707-1022-dify-memory-workflow-doc.md`
