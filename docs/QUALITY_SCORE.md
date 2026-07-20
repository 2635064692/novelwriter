# 质量评分

## 评分标准

- `A`：覆盖完整、行为稳定、文档清楚、运行风险低
- `B`：主路径可靠，局部仍有明确短板
- `C`：能用，但存在中等风险或明显漂移
- `D`：脆弱、约束不清，或关键能力仍未闭环

## 当前评估（2026-07-04）

| 区域 | 评分 | 现状 | 下一步 |
| --- | --- | --- | --- |
| 写作 / 世界模型主路径 | B | 后端分层明确，世界模型、Lorebook、Copilot、outline 都有独立入口。 | 持续补主路径验收文档，把“推荐路径”写成更机械的 smoke。 |
| 后端测试 | B | `tests/` 下已有 75 个测试文件，覆盖 auth、quota、bootstrap、world、copilot、CLI。 | 把当前失败风险最高的 release / deploy 合同测试和真实文件结构重新对齐。 |
| 前端工作流 | B- | Studio / Atlas / Prompt 管理已成体系，Mock 和 integration E2E 都接入了 CI。 | 补更多以用户任务为中心的端到端验收说明。 |
| 架构 / 运维文档 | B- | 本轮已把核心占位文档替换成项目说明。 | 继续把 deploy、release、provider 运营细节写回仓库。 |
| CI/CD | C | 已有 workflow，但分支触发、发布契约和文件清单之间存在漂移。 | 统一默认分支、修复 workflow / test / 文件系统不一致。 |
| 自托管交付 | C | CLI、自托管 smoke、Docker build 路径都在，但 smoke 依赖的 deploy manifest 缺失。 | 恢复或删除失效的 deploy 资产，保证 smoke 真能跑通。 |
| 可观测性 | C | 有健康检查、请求 ID、结构化日志切换。 | 增加更明确的指标 / trace / 故障排查路径。 |
| 安全 / 供应链 | C+ | 已有启动安全门、JWT / OAuth / 配额与 lockfile。 | 补 SBOM / provenance / 漏洞响应通道，并固定 workflow 依赖。 |

## 当前最薄弱的点

1. **CI 契约漂移**：workflow、测试断言和仓库实际文件不完全一致。
2. **自托管资产不完整**：脚本仍依赖缺失的 deploy 清单。
3. **供应链治理偏弱**：虽然有 lockfile，但还没有 SBOM、provenance 和 action pinning。
