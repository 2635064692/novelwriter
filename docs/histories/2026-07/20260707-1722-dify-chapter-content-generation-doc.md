## [2026-07-07 17:22] | Task: 提炼 Dify 工作流文档

### 🤖 Execution Context

- **Agent ID**: `Codex Lead Agent`
- **Base Model**: `OpenAI API assistant`
- **Runtime**: `WSL / bash / danger-full-access`

### 📥 User Query

> 当前 wsl 环境，获取 windows `D:\project\home\project\ai-writer\mcp-server\memory-server\docs\dify\基础版\写作助手-章节正文内容生成.yml` 中的 dify 工作流内容，参照 `docs/references/dify` 下的提炼格式，将其提炼出文档。

### 🛠 Changes Overview

**Scope:** `docs/references/dify`, `docs/histories`, `.ccg/tasks`

**Key Actions:**

- **新增工作流解析文档**: 静态解析外部 Dify YAML，整理《写作助手-章节正文内容生成》工作流的目标、拓扑、节点职责、数据流、HTTP 契约与风险点。
- **新增源码提取文档**: 把全部代码节点、控制节点配置、LLM prompt 原样提取到仓库文档，避免摘要化改写。
- **补充原样记录要求**: 根据用户追加要求，将先前摘要化的提示词部分改为原文完整落库。
- **补充任务留痕与历史记录**: 创建本轮 `.ccg/tasks/dify-chapter-content-generation-doc/task.json`，并补 `docs/histories` 记录。

### 🧠 Design Intent (Why)

把外部 Dify 工作流沉淀为仓库内可检索、可复用的参考资料，降低后续 Agent/开发者重复手工阅读超长 YAML 的成本，并延续已有 Dify 参考文档的组织风格；在用户补充要求后，进一步将提示词与代码处理逻辑按原样完整落库，避免摘要化丢失细节。

### 📁 Files Modified

- `.ccg/tasks/dify-chapter-content-generation-doc/task.json`
- `docs/references/dify/chapter-content-generation-workflow.md`
- `docs/references/dify/chapter-content-generation-workflow-source-extracts.md`
- `docs/histories/2026-07/20260707-1722-dify-chapter-content-generation-doc.md`
