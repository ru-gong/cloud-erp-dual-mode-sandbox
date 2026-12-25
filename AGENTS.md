# CloudERP Dual-Mode Sandbox — Agent & Developer Guide

本仓库是一个独立开源（MIT License）的**研产供销财一体化双模离线实操沙箱（云枢 ERP · CloudERP Dual-Mode Sandbox）**。后续单独打开本仓库推进新功能开发时，请先阅读以下核心文档：

1. [README.md](./README.md) / [README_EN.md](./README_EN.md)：项目定位、十大核心模块、启动方式与 `M-01 ~ M-10` 双模实操实验说明。
2. [docs/ERP_SANDBOX_ARCHITECTURE_SPEC.md](./docs/ERP_SANDBOX_ARCHITECTURE_SPEC.md)：27 张 SQLite 事务表结构、双模引擎规范（`classic_native` vs `strict_guard`）、预置经典样本账套与 77 条前后端共享 `/api/...` REST 契约。
3. [docs/DEVELOPMENT_GUIDE.md](./docs/DEVELOPMENT_GUIDE.md)：模块代码地图、扩展新单据/新防呆规则的标准步骤与后续演进路线图。

## 核心工程约束

1. **双模并存与实时切换**：
   - 所有新增或修改的业务/财务逻辑必须同时兼容 `classic_native`（默认：100% 经典商用云 ERP 原生行为）与 `strict_guard`（严谨业财防呆对比模式），通过 `backend/app/common.py` 中的 `strict()` 判定，严禁破坏顶栏无损热切换能力。
2. **前后端契约强一致**：
   - 前后端共享类型定义位于 `frontend/src/types/api.ts`。新增接口或字段时，须同步更新 `docs/ERP_SANDBOX_ARCHITECTURE_SPEC.md` 第五章与 `frontend/src/types/api.ts`，并运行 `backend/tests/test_contract.py` 校验 OpenAPI 与 DTO 一致性。
3. **单文件事务与快照兼容**：
   - 运行态 SQLite 数据库位于 `data/erp_sandbox.db`（已加入 `.gitignore`），所有请求级写操作共用 `backend/app/database.py` 的请求事务中间件，确保失败自动回滚且兼容时光机快照保存/恢复。
4. **开源脱敏红线（MIT 公开仓库）**：
   - 严禁在源码、种子数据、注释、截图或 Git 提交信息中引入任何第三方商业软件商标名、真实公司/员工/客商名称、内网 IP、密钥或本机个人主目录绝对路径。
5. **每次交付必跑校验**：
   - 后端测试：`./backend/.venv/bin/python -m pytest -v`
   - 前端类型与构建：`cd frontend && npm run build`
