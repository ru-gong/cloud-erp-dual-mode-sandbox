# 工程架构接续与后续独立开发指南 (Development & Continuation Guide)

本文档为后续单独打开本仓库进行二次开发、扩展新业务模块或新增双模对比算例提供完整接续指引。

---

## 一、本地运行环境与一键启动

本目录已预置完整的本地隔离运行环境，开箱无需重新拉取依赖即可直接开发：

- **Python 虚拟环境**：`./backend/.venv`（Python 3.11 + FastAPI + Uvicorn + SQLAlchemy 2.x + Pydantic v2 + Pytest；若在新机器克隆，执行 `python3 -m venv backend/.venv && ./backend/.venv/bin/pip install -r backend/requirements.txt`）。
- **前端依赖与构建产物**：`./frontend/node_modules` 与 `./frontend/dist`（React 19 + TypeScript + Vite 6）。
- **本地离线账套数据**：`./data/erp_sandbox.db` 与快照目录 `./data/snapshots/`（均已被 `.gitignore` 忽略，首次启动若不存在会自动按 `six_round_empirical` 经典双期样本种子初始化）。

### 常用命令
```bash
# 1. 单端口一体化离线启动（访问 http://127.0.0.1:8890/）
./run_sandbox.sh

# 2. 前后端双端口热更新联调启动（前端 http://127.0.0.1:5188/ -> 代理后端 8890）
./run_sandbox.sh --dev

# 3. 运行全量 61 项后端双模回归与前后端 DTO/OpenAPI 契约测试
./backend/.venv/bin/python -m pytest -v

# 4. 运行前端 TypeScript 严格类型检查与生产构建
cd frontend && npm run build
```

---

## 二、全栈代码模块地图

### 1. 后端模块（`backend/app/`）
| 文件 | 核心职责 |
|---|---|
| `main.py` | FastAPI 入口、单写锁请求级 SQLite 事务中间件、系统状态/期间/模式切换（`classic_native` ⇄ `strict_guard`）、时光机快照路由、参考图集只读流式路由、以及 `frontend/dist` 静态 SPA 托管兜底。 |
| `models.py` | 27 张 SQLite 关系表 DDL（系统控制 3 张、基础资料与多版本 BOM 8 张、统一单据与 BOTP 关联边 6 张、库存/序列号/成本/出纳台账 4 张、固定资产 1 张、智能凭证模板与总账 5 张）。 |
| `database.py` | SQLite 连接池管理、`engine.dispose()` 安全无锁快照备份/校验恢复、账套一键重置（`six_round_empirical` / `clean_starter`）。 |
| `common.py` | 请求上下文连接 `ContextVar`、金额四舍五入 `money()`、数量精度 `qty()`、当前模式判定 `strict()`、期间结账检查 `check_open()`、标准业务异常 `fail()`（携带 `code`, `guard_id`, `mode`, `options`）。 |
| `seed_empirical.py` | 预置双会计期间（`2026-01`、`2026-02`）经典业财样本账套数据（6 类典型商品、5 类对照仓库、35 类单据链样本、固定资产卡片与总账凭证底稿）。 |
| `bills.py` | 覆盖 7 大业务域 35 种 `bill_type` 的统一单据生命周期引擎（新增、修改、删除、审核、反审核四重锁校验、手工关闭/启用 `M-04` 余料门禁、BOTP 选源单、下推草稿预览 `M-05` 返修免费补交、自动倒冲子单与多跳上下查 `trace`）。 |
| `stock.py` | 库存即时/可用/可出多维台账、草稿预占与保存扣库双模切换状态机（`M-01` `rephase_drafts`）、待检与报废质量冻结门禁（`M-02`）、序列号忽略大小写防重与调拨追踪。 |
| `operations.py` | 基础资料 CRUD、供应商阶梯价、BOM 多版本损耗计算（`M-03`）与逐行差异对比、采购供应商推荐比价（`M-06`）、智能选仓、序列号错仓一键调拨纠错、拓扑序多级 BOM 展开 MRP 运算与投放、ECN 升版及在途工单同步、委外五策略齐套计算与合并发料、质检分析表。 |
| `cost.py` | 时间轴移动平均成本回放（保护已制证锁定单据）、委外/生产工单在制材料池分摊（`M-04` 关单成本跳变对比）、跨期到票四态补差分摊与清仓尾差处理（`M-07`）、无成本单据批量补价、期末结存异常两行拆解调整单。 |
| `finance.py` | 应收应付多对多与零实付正负对冲核销（`M-08`）、应付三口径桥接表、往来账龄、出纳日记账、业务凭证模板引擎、智能生成凭证与暂存补正、同向红字 vs 反向蓝字冲回（`M-09`）、科目余额表、`1408` 明细账、利润表、四域对账工作台、业务结账检查与财务 `4×2` 八宫格结账预检及水位指纹封账（`M-10`）。 |

### 2. 前端模块（`frontend/src/`）
| 文件 | 核心职责 |
|---|---|
| `types/api.ts` | 前后端共享 TypeScript DTO 接口契约（由 `backend/tests/test_contract.py` 自动双向校验）。 |
| `core.tsx` | 全局工作台 Context、`fetch` 封装、`ApiError` 解析、自动刷新 Hook `useData`、原生 `<dialog>` 模态框与侧滑抽屉组件。 |
| `navigation.ts` | 左侧 10 大模块菜单树定义、单据/视图路由判定、`M-01 ~ M-10` 页签上下文关联映射。 |
| `App.tsx` | 桌面 ERP 主壳层（深海蓝导航栏、顶栏期间与双模切换器、多页签工作台标签栏、重复开单定位提示、全局通知气泡）。 |
| `SystemPanels.tsx` | 页签顶部动态双模差异对照条、`M-01 ~ M-10` 速览与一键实验跳转抽屉、SQLite 时光机快照管理弹窗、实操参考图集侧栏。 |
| `Home.tsx` | 《业务全景图》五大彩色渐变泳道域、可点击虚线箭头业务流程泳道图、经典实测实验导航栏。 |
| `Bills.tsx` | 35 种单据通用的五状态单据列表（`BillListCanvas`）、下划线单头+斜红章+电子表格开单画布（`BillFormCanvas`）、工单子件用料明细表、`M-04` 四选一余料门禁弹窗、供应商推荐与比价侧栏、选源单、智能选仓、序列号选择器、TSV 快速粘贴、拆行与全流程上下查视图（`TraceView`）。 |
| `Master*.tsx` | 基础资料管理（`MasterData.tsx`）、BOM 多版本并排对比与损耗试算器（`MasterBoms.tsx`）、库存/序列号/多级 MRP/ECN/委外五策略齐套/质检分析工作台（`MasterOperations.tsx`, `MasterPlan.tsx`, `MasterWidgets.tsx`）。 |
| `Fin*.tsx` | 往来核销/三口径应付/账龄/出纳日记账（`FinArap.tsx`）、成本重算/成本计算表/无成本补价/异常两行调整（`FinCost.tsx`）、智能制证与凭证编辑（`FinVouchers.tsx`）、科目余额表/`1408` 明细账/利润表（`FinLedger.tsx`）、四域对账与八宫格结账预检（`FinClosing.tsx`）。 |

---

## 三、如何扩展新单据或新双模对照机制（如 `M-11`）

1. **新增双模机制（例如 `M-11`）**：
   - 在 `backend/app/main.py` 的 `DIFFS` 与 `frontend/src/navigation.ts` 的 `guide` 中登记 `M-11` 的原版行为与严谨防呆行为；
   - 在对应业务模块（如 `bills.py` / `cost.py` / `finance.py`）中使用 `if strict(): ... else: ...` 实现双模分支，拦截时调用 `fail(..., code="...", guard_id="M-11")`；
   - 在 `backend/tests/test_empirical_parity.py` 中补充 `@pytest.mark.parametrize('mode', [NATIVE, STRICT])` 双模回归断言。
2. **新增单据或新 API 路由**：
   - 在 `docs/ERP_SANDBOX_ARCHITECTURE_SPEC.md` 第五章登记路由签名，并在 `frontend/src/types/api.ts` 补充对应 DTO；
   - 若为标准单据，直接在 `backend/app/bills.py` 的 `_DOMAINS` 与 `_TARGETS` 中注册单据名及上下游 BOTP 推单关系，并在 `frontend/src/navigation.ts` 挂入菜单组，`BillListCanvas` 与 `BillFormCanvas` 将自动支持该单据的列表、开单、选源单、下推与全流程跟踪。

---

## 四、后续独立演进建议路线（Roadmap）

1. **多计价方法同账套沙箱对比**：在现有移动平均法基础上扩展「全月一次加权平均 / 先进先出（FIFO） / 批号个别计价」实时重算对比。
2. **多币种与期末汇兑损益**：基于单据头已预留的 `currency` 与 `exchange_rate` 字段，扩展外币采购/销售原币本位币双栏核算与期末自动汇兑调汇凭证。
3. **RBAC 岗位权限与多级审批流模拟**：增加角色视角切换器（研发 / 采购 / 仓管 / 质检 / 成本会计 / 财务主管），模拟岗位职责分离（SoD）与超最高限价/超信用额度审批流。
4. **车间/仓库条码扫码模拟面板**：对接 `inv_serial_unit` 与批次字段，提供无线扫码枪/移动端 PDA 扫码出入库与防错校验模拟台。
5. **Excel / CSV 导入导出与凭证打印**：支持单据、BOM、科目余额表与成本计算表的一键导出与模板导入。
