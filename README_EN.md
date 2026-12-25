# CloudERP Dual-Mode Sandbox

**[简体中文](./README.md)** | **English** | **License: [MIT](./LICENSE)**

A self-contained, 100% offline **PLM-SCM-ERP & Financial Accounting Desktop Web Sandbox** built with **FastAPI + SQLite + React 19 + TypeScript**.

It implements **10 end-to-end R&D, Supply Chain, Subcontracting, Manufacturing, Quality, and General Ledger modules (35 document types)** and features a live top-bar **Dual-Mode Engine Switcher (`Classic Commercial ERP Mode ⇄ Strict Financial-Operational Guard Mode`)** plus **SQLite Time-Machine Snapshots**—designed for ERP architecture research, edge-case accounting simulations, operational guard design, and hands-on offline testing.

![Business Process Panorama](./docs/screenshots/17-业务全景流程图.jpg)

---

## Key Highlights

- **Live Dual-Mode Engine Switcher (Zero Restart Required)**:
  - **`100% Classic ERP Native (classic_native)` (Default)**: Reproduces standard commercial cloud ERP workflows—5 parallel document status dimensions, BOTP source-pulling / push-down / multi-hop upstream & downstream trace, chronological moving-average & subcontract WIP (`1408`) cost recalculation, 4-domain reconciliation, and 8-card period-end closing wizard—along with **10 real-world operational & accounting edge cases (`M-01 .. M-10`)**.
  - **`Strict Guard Comparison Mode (strict_guard)`**: Toggle instantly in the top header to compare hardened guardrails side by side: audit-only physical stock posting, 5-stage quarantine/scrap outbound lock, safe numerator scrap formula, mandatory 4-way WIP residual disposition on partial subcontract close, free rework replacement quota on QC rejection, deterministic net-price supplier ranking, automatic zero-qty penny-residual clearing, voucher-exempt zero-cash AP/AR netting, same-side red-ink storno reversals, 3-basis AP accrual bridge, and watermark-locked period closing.
- **10 Integrated Modules & 35 Document Types**: Complete closed loop from multi-version BOM diffing & ECN upgrades, multi-level topological MRP net-demand explosion, supplier price recommendation, 5-strategy subcontract kitting & automatic backflushing, IQC/Sub-QC/FQC disposition, all the way to `1408` WIP detail ledger verification, multi-to-multi AR/AP verification, 4-domain GL-subledger reconciliation, P&L transfer, and period seal.
- **Pre-Seeded Empirical Test Ledger + Time-Machine Snapshots**: Ships out-of-the-box with a reproducible two-period empirical test dataset (`six_round_empirical`) and a `clean_starter` ledger. Save, restore, or reset SQLite snapshots in sub-second time.
- **Zero External Infrastructure**: Single-process FastAPI + local SQLite transactional database (`data/erp_sandbox.db`). No external DB server, Redis, or cloud account required.

---

## UI Screenshots

| Purchase Order & Supplier Comparison Sidebar | 4-Domain GL & Subledger Reconciliation | 8-Card Financial Closing Precheck |
|---|---|---|
| ![Purchase Order & Supplier Comparison](./docs/screenshots/15-采购订单与供应商比价.jpg) | ![4-Domain Reconciliation](./docs/screenshots/248-财务业务四域对账.jpg) | ![8-Card Financial Closing](./docs/screenshots/929-财务结账八宫格预检.jpg) |

---

## Quick Start

### Prerequisites
- **Python** `3.11+`
- **Node.js** `20+` & `npm`

### 1. Install Dependencies (First Clone)
```bash
# 1) Create backend Python virtualenv & install packages
python3 -m venv backend/.venv
./backend/.venv/bin/pip install fastapi uvicorn sqlalchemy pydantic httpx pytest

# 2) Install frontend dependencies & build production bundle
cd frontend && npm install && npm run build && cd ..
```

### 2. One-Command Offline Startup (Single-Port API + Static SPA)
```bash
./run_sandbox.sh
```
Open in browser: **http://127.0.0.1:8890/**

### 3. Dual-Port Hot-Reload Development Mode
```bash
./run_sandbox.sh --dev
```
- Frontend Workbench: **http://127.0.0.1:5188/** (proxies `/api` to `127.0.0.1:8890`)
- Backend API State: **http://127.0.0.1:8890/api/system/state**

### 4. Run Automated Verification Suite (61 Dual-Mode & Contract Tests)
```bash
./backend/.venv/bin/python -m pytest -v
cd frontend && npm run build
```

---

## 10 Core Modules Overview

1. **Business Process Panorama**: Interactive domain swimlanes (Wholesale, Digital Retail, Smart Manufacturing, Inventory & Supply Chain, Smart Finance & Tax) with clickable dashed-arrow process nodes and 1-click experiment shortcuts.
2. **Master Data & System Parameters**: Items (multi-UoM, serial tracking, batch/shelf-life, backflush, rounding, ECN-controlled), 5 warehouse types (Normal, Negative-Allowed, Quarantine/Scrap, Non-Costed Customer-Supplied OEM), Suppliers/Customers, tiered supplier price lists, **Multi-Version BOM Manager & Side-by-Side Diff Viewer**, and irreversible parameter locks.
3. **Procurement Management**: Purchase Requisition, Purchase Order, Receipt Notice, Purchase Inbound, Purchase Return, plus an auto-sliding **Supplier Recommendation & Price Comparison Sidebar**.
4. **Sales Management**: Sales Forecast, Sales Order, Sales Outbound, Sales Return, and Equal-Value Sales Exchange.
5. **Inventory Management**: Multi-dimension Stock Query (On-Hand, Available, Shippable, Reserved, Draft-Occupied, Expected In/Out, Unit & Total Cost), **Serial Lifecycle Tracker & 1-Click Wrong-Warehouse Transfer Fix**, Smart Warehouse Picker, Stock Transfer, Miscellaneous In/Out, Cycle Count Gain/Loss, and Inbound Cost Adjustment.
6. **Production & Engineering Change (MRP / ECN)**: **Multi-Level BOM MRP Workbench** (gross/net demand, safety stock, MOQ rounding, lead-time backward scheduling, 1-click order release), Engineering Change Order (ECN) with open work-order sync, Manufacturing Order, Material Issue/Return, and Finished Goods Inbound.
7. **Subcontracting & Customer-Supplied OEM**: Subcontract Work Order (header + child component material table), **5-Strategy Subcontract Kitting Workbench** (merged supplier issue generation), Subcontract Material Issue/Return/Scrap, Subcontract Receipt Notice/Inbound/Return, Subcontract Processing Fee (+ / -), and OEM Order / Customer-Supplied Material In & Out.
8. **Quality Management (QMS)**: IQC, Subcontract QC, and FQC inspection bills (pass, reject, concession accept, rework, material scrap vs. process scrap) and **Quality Analytics Dashboard**.
9. **AR/AP & Cash Management**: Blue/Red Purchase & Sales Invoices, Payment Application, Payment/Receipt/Refund bills, **Multi-to-Multi & Zero-Cash (`±6 / ±49`) Offset Verification Workbench**, **3-Basis AP Summary Bridge**, Aging Report, and Cash/Bank Deposit Journals (`1001` / `1002`).
10. **Costing, Smart Vouchers, General Ledger & Period-End Closing**: Chronological Outbound & Subcontract Cost Recalculation Wizard, **Cost Calculation Sheet**, Zero-Cost Bill Batch Pricing, **Ending Balance Anomaly 2-Line Split Adjustment**, Smart Voucher Center (with template preview & temporary voucher repair), Trial Balance, **`1408` Subcontract WIP Detail Ledger Verification**, Income Statement, **4-Domain GL-Business Reconciliation Workbench**, Business Closing Check, and **8-Card (`4×2`) Financial Closing Precheck Wizard**.

---

## 10 Dual-Mode Comparison Experiments (`M-01 .. M-10`)

Click the experiment bar on the home page or **`双模差异 (10项)`** in the top bar to jump directly to each pre-seeded scenario:

| ID | Scenario Entry | `Classic ERP Native (classic_native)` | `Strict Guard Mode (strict_guard)` |
|---|---|---|---|
| **M-01** | `TEST-PO1223A` (pushed to unaudited receipt `TEST-R1223A`) | Saving an unaudited draft immediately mutates physical on-hand stock (`update_inv_when_save=true`); source unaudit blocked by downstream BOTP link. | Drafts only occupy `draft_occupied_qty` / `reserved_qty`; physical inventory & valuation pool change strictly upon **Audit**. |
| **M-02** | Quarantine warehouse `TEST-QW24` (`TEST-X24` rejected stock) | Smart warehouse picker recommends stocked quarantine warehouse; sales outbound can be saved and audited. | Quarantine/scrap/frozen stock is excluded from smart picker and hard-blocked on both save and audit. |
| **M-03** | BOM Manager -> Scrap Calculator | Denominator formula `20 / (1 - 17%) = 24.0964`; `100%` scrap rate throws out-of-range division error. | Safe numerator formula `20 * (1 + 17%) + fixed_loss = 23.4`; `100%` scrap rate cleanly doubles to `40`. |
| **M-04** | Subcontract Order `TEST-WZ24` (10 ordered, 2 received @ `74.72`) -> Close & Recalculate | Closing the partial order silently dumps remaining `62.50` unconsumed issued chips into the 2 received boards (`74.72 -> 137.22`). | Closing with unconsumed issued WIP returns HTTP `409` and prompts a **mandatory 4-way residual disposition modal**; board cost stays `74.72`. |
| **M-05** | Subcontract Order `TEST-WZ-QC24` (2 received, 1 QC-rejected & returned) -> Push Inbound | Blocks replacement receipt ("order already fully pushed"); auto-backflush child bill can be unaudited independently of parent. | Releases `1` unit of **`0.00`-fee rework replacement quota** carrying original WIP material share; backflush child lifecycle is locked to parent. |
| **M-06** | New Purchase Order (`TEST-X24`) -> Right Supplier Sidebar (`Low Price`) | Historical context ranks `22.60` supplier above `13.00` supplier; zero-sample metrics show `—`. | Deterministic ascending effective net price (`13.00` ranked #1), excludes special-deal distortion, and labels `N=0` samples explicitly. |
| **M-07** | Cost Calculation Sheet / Ending Anomalies | Reproduces `0`-qty `-0.01` penny residual requiring a 2-line (`+1.00 / -0.99`) inbound cost adjustment bill. | Automatically clears zero-qty residuals within `±0.05` via auditable adjustment and allocates cross-period invoice price variances across 4 inventory/COGS buckets. |
| **M-08** | Verification Workbench -> `±6` Zero-Cash Offset -> Generate Vouchers | Generates a failed `0.00`-amount temporary voucher (`暂存-1`) that cannot be saved even after adding accounts while locking source bills. | Same-account `0.00` net-cash offsets are automatically marked **voucher-exempt** while preserving source unaudit locks. |
| **M-09** | 4-Domain Reconciliation -> GL vs. Inventory | Closing balances match at **`867.93`**, but reverse-side positive blue reversals inflate both debit and credit turnovers by **`+43.05`**. | Reversals use **same-side negative red-ink storno**, aligning opening, debit turnover, credit turnover, and closing with `0.00` variance. |
| **M-10** | 3-Basis AP Summary & 8-Card Financial Closing Precheck | GL AP `60` vs. invoiced AP `28` (`32` unbilled receipt accrual); 8-card precheck flags untransferred P&L in red. | Displays explicit 3-basis AP bridge and enforces a cryptographic **data watermark hash (`watermark_hash`)** preventing post-precheck tampering before closing. |

---

## License

Released under the [MIT License](./LICENSE). All pre-seeded items, partners, documents, and financial figures are synthetic test fixtures created for software architecture and accounting verification, containing zero real corporate data or third-party proprietary assets.
