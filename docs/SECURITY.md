# 安全默认约束

## 运行模式边界

- `selfhost`：默认本地 / 单租户模式，强调 BYOK 与简单部署
- `hosted`：启用邀请码、GitHub OAuth、用户配额、服务端 LLM 策略

`app.main` 当前已经把两条高风险配置写成启动硬失败：

- hosted 模式禁止默认 JWT secret
- 生产环境禁止 `DEPLOY_MODE=selfhost`

## 认证与授权

- JWT 会话由 `app/core/auth.py` 管理，默认 cookie 名是 `novwr_session`
- 当前登录路径包括：
  - 用户名密码
  - 邀请码注册 / 登录
  - GitHub OAuth
- 管理接口依赖 `require_admin`
- 绝大多数小说域接口通过 `verify_novel_access` 做小说级访问校验

## 密钥与配置

- 配置来源由 `app/config.py` 管理
- 本地 / selfhost 默认让 `.env` 覆盖 shell env，方便项目级配置
- production 或 hosted 模式下，OS 环境变量优先级高于 `.env`
- `.env`、真实 API key、OAuth secret 不应提交入库

## LLM 与配额防护

- AI 可用性由 `app/core/safety_fuses.py` 控制
- 支持人工停用、预算硬停和 hosted 用户容量限制
- 生成链路和 Copilot 运行都受配额与并发控制约束

## 数据与文件

- 业务核心数据保存在数据库；自托管模式还会依赖 `SCNGS_DATA_DIR` / data volume
- 上传文本、世界包和 prompt 修改都属于高价值业务数据，应优先保留可回溯元信息
- 当前仓库没有显式的静态敏感数据脱敏流水线，导出日志或 history 时必须人工脱敏

## 当前缺口

- 根目录 `SECURITY.md` 还没有明确公开的漏洞反馈联系人
- 供应链安全仍缺少 SBOM、provenance 与 action pinning，详见 `docs/SUPPLY_CHAIN_SECURITY.md`
