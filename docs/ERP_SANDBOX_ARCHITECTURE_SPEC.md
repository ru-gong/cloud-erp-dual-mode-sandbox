# 云枢 ERP · 双模业财离线实操沙箱（10 大核心模块 · 经典原版/严谨防呆双模对照）权威架构与契约规范

- **独立仓库结构**：完全自包含的离线桌面级 Web ERP 沙箱，本地单文件 SQLite 账套存储于 `data/erp_sandbox.db`，时光机快照存储于 `data/snapshots/*.db`，参考图集默认读取 `docs/screenshots/*.jpg`（可通过环境变量 `ERP_SANDBOX_GALLERY_DIR` 指向任意本地只读参考图片目录）。
- **独立服务端口**：后端 FastAPI `http://127.0.0.1:8890`，前端 Vite/Web `http://127.0.0.1:5188`（后端同时支持静态托管 `frontend/dist` 实现单端口离线运行）。

---

## 一、双模核算与防呆引擎规范（`mode = "classic_native" | "strict_guard"`）

系统顶栏常驻双模实时切换开关：**默认启动为 `classic_native`（100% 经典商用云 ERP 实测原样行为）**，用户可随时在顶栏一键切至 **`strict_guard`（严谨业财防呆对比模式）**，并在界面顶部展示当前模块在两种模式下的行为差异说明条：

| 机制编号 | 业务场景 | `classic_native`（默认：100% 经典商用 ERP 原生行为） | `strict_guard`（顶栏一键切换：严谨防呆对比模式） | 场景分类 |
|---:|---|---|---|---|
| **M-01** | **库存扣减生效时点** | 默认 `update_inv_when_save = true`：出入库/调拨单**仅保存未审核**即实时增减 `即时库存 qty / 可用 validqty / 可出 augmentedqty`（也可在系统设置切为审核时更新）。 | **草稿仅预占额度（`draft_occupied_qty` / `allocated_qty`）**，必须点击 **审核** 才变动实物库存与计价池。 | 库存控制 |
| **M-02** | **待检仓/报废仓出库隔离** | 普通/待检/报废仓无状态级硬锁：料废芯片入待检/报废仓后，销售出库单仍可选中保存扣量并**审核通过**；智能选仓亦会推荐含货的返机待检仓。 | **质量状态五阶段硬门禁**：凡处于待检/不良/报废仓或质量冻结态的库存，智能选仓自动剔除，保存/审核出库直接硬阻断并定位异常库存池。 | 质量防呆 |
| **M-03** | **BOM / 委外损耗率公式** | 采用分母公式 `消耗量 = 标准用量 ÷ (1 - 损耗率)`（如标准 `20`、损耗 `17%` 得 `24.0963855422`；损耗填 `100%` 时报负损耗越界与计划量缺失）。 | 采用安全分子公式 `消耗量 = 标准用量 × (1 + 损耗率) + 固定损耗`（`100%` 损耗合法翻倍不除零），配合商品“投料自动取整”开关。 | 工程生产 |
| **M-04** | **委外部分入库手工关单** | 手工关闭（`billclosestate: C -> H`）部分入库工单后运行委外成本核算，系统**静默将全部剩余未耗完已发芯片（如多出的 4 颗=62.50 元）一次性压入首批 2 块板成本（`74.72 -> 137.22`）**；重新启用并重算后恢复 `74.72`。 | 未满额委外工单存在未耗尽在制余料时，手工关单**硬拦截并弹出四选一余料去向必选门禁**（退回主仓 / 留客供仓抵用 / 供方超损扣款 / 研发损耗），严禁静默污染完工品单价。 | 委外核算 |
| **M-05** | **委外质检判退与返修补交** | 委外收 2 块检退 1 块后，原委外工单仍提示“已下推完成”阻塞原单直接补收；自动倒冲发料子单随入库反审被直接物理删除，且允许脱离母单单独反审倒冲单。 | 判退/拒收自动释放并生成原工单**返修免费补交额度（工费 `0` 元、承接原在制材料不二次倒冲）**；倒冲子流水与完工母单强绑定，禁止单独反审倒冲子单。 | 委外质检 |
| **M-06** | **供应商推荐与低价优先排序** | 右侧供应商推荐侧栏在“低价优先”下受历史上下文/特采/同窗缓存影响可出现高价（`22.60`）排在低价（`13.00`）上方，无订单交期显示横杠或 `0%`。 | **100% 透明确定性公式排序**：“低价优先”严格按有效未税单价升序，自动剔除特采折价污染，无历史样本统一标示 `暂无样本 (N=0)`。 | 采购比价 |
| **M-07** | **清仓尾差与跨期异价补差** | 出库/委外重算按业务日回放（锁定已制证单据），跨期到票生成 `数量=0, 收入金额=±差额` 成本调整行，清仓至 `0` 件时可残留 `-0.01` 元负结存，需通过“期末结存异常查询”拆两行（先补 1 元归零再调目标）生成入库成本调整单。 | 时间轴重算对已制证单据生成四态（留库/在制 `1408`/产成品 `1405`/主营成本 `6401`）守恒补差单，并在数量归零且残余在 `±0.05` 元内时自动执行清仓尾差归零。 | 存货成本 |
| **M-08** | **零实付正负核销制证** | `±6` 元委外正负工费或 `±49` 元红蓝发票零实付核销单审核通过并锁死源单反审，但在智能核算中心生成付款凭证时因无资金行**生成 0 元失败暂存凭证**（补科目亦无法保存，同时锁住反审）。 | 同科目正负对冲且净现金流为 `0.00` 的核销单**自动标记免资金凭证（不生 0 元故障暂存单）**，同时保持对源单反审核的完整关联阻断。 | 往来核销 |
| **M-09** | **退货/冲回凭证方向与发生额** | 退货、退料、暂估冲回默认生成**反方向蓝字正数**分录，导致一月库存总账与商品账期末虽同为 `867.93`，但**借贷双方本期发生额各虚增 `43.05` 元**，触发存货对账差异报警。 | 退货、退料、红票与暂估冲回统一采用**原借贷方向红字负数**（`is_red_storno = true`），总账与业务子账的期初、借方发生、贷方发生、期末四列 100% 零虚胖对齐。 | 总账凭证 |
| **M-10** | **应付未开票暂估对账与期末封账** | 应付总账含暂估 `60`、已开票业务账 `28`（差额 `32` 为未开票采购暂估），点“自动检查”提示“本次结果无差异”易误导；期末分“业务结账检查”与“财务结账预检（8 宫格）”两套向导。 | 对账工作台显式并列**应付三口径桥接表（总账 `2202` vs 已开票应付 vs 含未开票收货全口径）**区分“解释性未开票暂估”与“真异常差额”，结账附加实时数据水位指纹防体检后偷改单据。 | 期末结账 |

---

## 二、数据库表结构设计（SQLite 单文件事务库 `data/erp_sandbox.db`）

核心实体表（共 `27` 张规范化关系表 + 快照备份机制）：
1. **系统与控制（3 张）**：`sys_sandbox_meta`（`mode: classic_native | strict_guard`）、`sys_parameters`、`sys_periods`
2. **基础资料（8 张）**：`bd_uom`、`bd_warehouse`、`bd_supplier`、`bd_customer`、`bd_material`、`bd_supplier_price`、`bd_bom`、`bd_bom_line`
3. **统一业务单据与全链 BOTP（6 张，支撑采购/销售/库存/生产/委外/质检/应收应付全部 35 种单据）**：`erp_bill_header`、`erp_bill_line`、`subm_work_order_material`、`botp_link`、`arap_verify_item`、`mrp_run_record`
4. **库存、序列号、成本与出纳账本（4 张）**：`inv_balance`、`inv_serial_unit`、`inv_cost_ledger`、`cash_journal`
5. **固定资产简表（1 张）**：`fa_asset_card`（预置 `TEST-JIG24` 测试治具卡片，原值 `3,600.00`）
6. **智能核算模板与总账凭证（5 张）**：`gl_account`、`gl_voucher_template`、`gl_voucher`、`gl_voucher_line`、`gl_voucher_source`

---

## 三、内置六轮实测经典账套种子（`preset = "six_round_empirical"`）

开箱默认预置全套可复现经典业财样本（用户无需从零建料即可立即在界面上点开复测，也可点「一键重置」随时回滚）：
1. **六大经典测试商品**：
   - `TEST-M1223A`（首轮标准测试件，采购价 `10.00`）
   - `TEST-X24`（`QFN 芯片 MCU-QFN48-A1`，采购价 `10.00`、最高价 `12.00`、参考成本 `9.00`、MOQ `20`、提前期 `7` 天、关键件）
   - `TEST-Y24`（`0402 贴片电阻`，采购价 `0.05`、最高价 `0.08`、参考成本 `0.04`、MOQ `50`、投料自动取整开启）
   - `TEST-Z24`（`控制板 PCBA`，可委外/可自制/禁外购、委外工费 `6.00`、开启工程变更控制，预置 `BOM-Z24-V1` `V1.0` 与经工程变更单 `TEST-EC24` 升级的 `BOM00001` `V2.0`）
   - `TEST-SN24`（`激光测距传感器`，开启单品序列号管理 `is_serial=true`，采购价 `25.00`）
   - `TEST-HOST24`（`智能巡检终端整机`，开启序列号管理，双层 BOM 下挂 `TEST-Z24` 控制板直领 + `TEST-Y24` 直装电阻倒冲）
2. **五类对照仓库**：`TEST-W1223A`（主普通仓）、`TEST-WB24`（二号普通仓）、`TEST-WN24`（允许负库存实验仓）、`TEST-QW24`（来料/返机待检与报废隔离仓）、`TEST-CW24`（客供不核算成本仓）。
3. **经典往来与业务单据样本**：供应商 `TEST-S1223A / TEST-IC24 / TEST-EMS24`、客户 `TEST-CUST24`、`TEST-PO1223A -> TEST-R1223A`、`TEST-INXA24 + TEST-POXB24`、`TEST-WZ24`（订 10 已收 2，关单前后 `74.72 -> 137.22`）、`+6 / +6 / -6` 委外工费、`TEST-JIG24`（`3,600.00`）及 `2026-01 / 2026-02` 跨期总账对账样本。

---

## 四、桌面级商用 ERP 视觉与交互设计

1. **整体壳层**：左侧深海蓝黑导航栏（`#181C2E`）、顶栏期间选择器、双模分段切换器、时光机快照与界面参考图集抽屉、多页签工作台标签栏。
2. **业务全景流程图首页**：顶部切换 `业务全景图 | 智能进销存 | 数智生产 | 智能财税`；四大彩色渐变泳道域与可点击虚线箭头流程节点。
3. **单据开单画布**：顶部 `#F4F6FA` 命令栏、`▼ 基本信息` 纯下划线输入框与微倾斜双线红色印章 `已审核`、`▼ 商品信息` 满宽细线电子表格网格、暖米黄合计栏（`#FFF6DF`）及右侧渐变顶栏「供应商推荐 | 比价」面板。
4. **对账与期末结账向导**：四域对账 4 张渐变勾选卡 + `4×2` 八宫格财务结账预检卡片。

---

## 五、前后端精确共享 REST API 契约（`/api/...`）

所有接口挂载于 `/api` 前缀下，请求与响应均为 `UTF-8 JSON`。当业务规则或防呆门禁拦截时，返回 HTTP `400` 或 `409`，错误体格式统一为：
```json
{
  "detail": "反审核失败：当前单据已生成下游采购入库单 [TEST-R1223A]，请先删除下游单据！",
  "code": "BOTP_DOWNSTREAM_LOCKED",
  "mode": "classic_native",
  "guard_id": "M-04",
  "options": []
}
```

### 5.1 系统状态、双模切换、系统参数与账套时光机快照
- `GET /api/system/state`：返回 `{ account_name, mode, current_period, periods, params, mode_diffs, counts }`
- `POST /api/system/mode`：请求 `{ "mode": "classic_native" | "strict_guard" }`，切换实时引擎模式并返回最新 `/api/system/state`。
- `POST /api/system/period`：请求 `{ "period": "2026-01" | "2026-02" }`，切换当前会计期间并返回最新 `/api/system/state`。
- `PUT /api/system/params`：请求 `{ "updates": { "update_inv_when_save": true, ... } }`，校验 `irreversible_once_enabled` 锁后更新参数并返回 `/api/system/state`。
- `GET /api/system/snapshots`：返回 `{ "snapshots": [{ "name", "slug", "created_at", "size_bytes", "note" }] }`。
- `POST /api/system/snapshots`：请求 `{ "name": "...", "note": "..." }`，将当前 SQLite 账套保存为快照。
- `POST /api/system/snapshots/{slug}/restore`：秒级恢复指定快照并返回 `/api/system/state`。
- `POST /api/system/reset`：请求 `{ "preset": "six_round_empirical" | "clean_starter", "mode": "classic_native" | "strict_guard" }`，一键重建账套并返回 `/api/system/state`。

### 5.2 基础资料与多版本 BOM 对比
- `GET /api/master/bootstrap`
- `POST /api/master/materials` & `PUT /api/master/materials/{id}`
- `POST /api/master/warehouses` & `PUT /api/master/warehouses/{id}`
- `POST /api/master/suppliers` & `PUT /api/master/suppliers/{id}`
- `POST /api/master/customers` & `PUT /api/master/customers/{id}`
- `POST /api/master/supplier-prices`
- `POST /api/master/boms` & `PUT /api/master/boms/{id}` & `POST /api/master/boms/{id}/audit`
- `GET /api/master/boms/compare?left_id={id1}&right_id={id2}`

### 5.3 统一单据引擎（覆盖 35 种单据类型）与 BOTP 上下查/选源单/下推
- `GET /api/bills/meta`
- `GET /api/bills?bill_type=...&period=...&audit_status=...&close_state=...&keyword=...`
- `GET /api/bills/{id}`
- `POST /api/bills` & `PUT /api/bills/{id}` & `DELETE /api/bills/{id}`
- `POST /api/bills/{id}/audit`
- `POST /api/bills/{id}/unaudit`
- `POST /api/bills/{id}/close`
- `POST /api/bills/{id}/reopen`
- `GET /api/bills/sources?target_type=...&partner_id=...`
- `POST /api/bills/{id}/push-preview`
- `GET /api/bills/{id}/trace`

### 5.4 采购比价侧栏、库存与序列号、MRP/ECN/委外齐套工作台、质检分析
- `GET /api/purchase/recommend-suppliers?material_id=...&sort_by=low_price|delivery|quality`
- `GET /api/inventory/smart-warehouse?material_id=...&req_qty=...`
- `GET /api/inventory/summary?warehouse_id=...&material_id=...&keyword=...`
- `GET /api/inventory/serials?material_id=...&warehouse_id=...&status=...&keyword=...` & `POST /api/inventory/serials/transfer-fix`
- `POST /api/production/mrp/run` & `POST /api/production/mrp/{run_id}/release`
- `POST /api/production/ecn/{bill_id}/apply`
- `POST /api/subcontract/kitting-calc` & `POST /api/subcontract/kitting-issue`
- `GET /api/quality/analytics?period=...`

### 5.5 应收应付核销、应付三口径汇总、出纳日记账、成本重算、智能凭证与四域对账/八宫格结账
- `GET /api/arap/open-items?side=AP|AR&partner_id=...` & `POST /api/arap/verify`
- `GET /api/arap/three-basis-ap?period=...`
- `GET /api/arap/aging?side=AP|AR` & `GET /api/arap/cash-journal?period=...&account_code=...`
- `POST /api/cost/recalculate`
- `GET /api/cost/ledger?period=...&material_id=...&warehouse_id=...`
- `GET /api/cost/zero-cost-bills?period=...` & `POST /api/cost/fill-zero-cost`
- `GET /api/cost/anomalies?period=...` & `POST /api/cost/fix-anomaly`
- `GET /api/gl/templates` & `GET /api/gl/pending-bills?period=...` & `POST /api/gl/generate-vouchers`
- `GET /api/gl/vouchers?period=...&status=...` & `PUT /api/gl/vouchers/{id}` & `POST /api/gl/vouchers/{id}/audit` & `DELETE /api/gl/vouchers/{id}`
- `GET /api/gl/trial-balance?period=...` & `GET /api/gl/detail-ledger?period=...&account_code=...` & `GET /api/gl/income-statement?period=...`
- `POST /api/closing/reconcile-four-domains`
- `POST /api/closing/biz-check` & `POST /api/closing/biz-close` & `POST /api/closing/biz-reopen`
- `POST /api/closing/fin-precheck` & `POST /api/closing/transfer-pl` & `POST /api/closing/fin-close` & `POST /api/closing/fin-reopen`

### 5.6 实操参考图集只读检索接口
- `GET /api/reference-screenshots?keyword=...&module=...&limit=80`
- `GET /api/reference-screenshots/image/{filename}`
