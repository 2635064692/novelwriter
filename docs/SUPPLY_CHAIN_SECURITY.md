# 供应链安全

## 当前基线

仓库已经具备一部分真实供应链资产：

- Python 依赖锁：`uv.lock`
- 前端依赖锁：`web/package-lock.json`
- 统一 Python 环境安装脚本：`scripts/setup_python_env.sh`
- Docker 构建：`Dockerfile`
- GHCR 发布工作流：`.github/workflows/docker-publish.yml`
- 本地 pre-commit：`.pre-commit-config.yaml`

## 已知不足

- GitHub Actions 仍大量使用浮动大版本 tag（如 `actions/checkout@v4`），尚未固定到 commit SHA
- 当前没有自动生成 SBOM
- 当前没有 build provenance / attestation
- 当前没有自动化依赖漏洞扫描
- release / deploy 工作流与测试契约存在漂移，说明供应链链路的“文档-测试-实现”还没完全闭环

## 最低维护要求

- 继续提交并维护 `uv.lock` 与 `web/package-lock.json`
- 不把 `.env`、私有证书、token 和 provider secret 放进仓库
- 任何新的 workflow、构建脚本或发布脚本都要同步更新 `docs/CICD.md`

## 推荐补强顺序

1. 为 GitHub Actions 改成 SHA pinning
2. 增加 dependency review / OSV 扫描
3. 生成 SPDX 或 CycloneDX SBOM
4. 为 Docker / release 产物增加 provenance
5. 在部署端校验 provenance 或至少保存可审计元数据
