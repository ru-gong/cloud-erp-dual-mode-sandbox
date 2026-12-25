"""SQLite schema. Money is rounded at posting boundaries in common.money."""
SCHEMA = """
CREATE TABLE sys_sandbox_meta (
 id INTEGER PRIMARY KEY CHECK(id=1), account_name TEXT NOT NULL, current_period TEXT NOT NULL,
 mode TEXT CHECK(mode IN ('classic_native','strict_guard')), preset TEXT NOT NULL);
CREATE TABLE sys_parameters (
 param_key TEXT PRIMARY KEY, "group" TEXT, name TEXT, value_json TEXT NOT NULL,
 irreversible_once_enabled INTEGER DEFAULT 0, description TEXT);
CREATE TABLE sys_periods (
 period TEXT PRIMARY KEY, label TEXT, biz_closed INTEGER DEFAULT 0, fin_closed INTEGER DEFAULT 0,
 pl_transferred INTEGER DEFAULT 0, watermark_hash TEXT, closed_at TEXT);
CREATE TABLE bd_uom (id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT NOT NULL, precision INTEGER DEFAULT 0);
CREATE TABLE bd_warehouse (
 id INTEGER PRIMARY KEY, number TEXT NOT NULL UNIQUE, name TEXT NOT NULL, wh_type TEXT DEFAULT 'normal',
 is_allow_neg INTEGER DEFAULT 0, is_costed INTEGER DEFAULT 1, status TEXT DEFAULT 'active');
CREATE TABLE bd_supplier (
 id INTEGER PRIMARY KEY, number TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
 settle_supplier_id INTEGER REFERENCES bd_supplier, tax_rate REAL DEFAULT 0, invoice_type TEXT DEFAULT '普通发票',
 credit_limit REAL DEFAULT 0, auto_offset_prepay INTEGER DEFAULT 0, ap_balance REAL DEFAULT 0);
CREATE TABLE bd_customer (
 id INTEGER PRIMARY KEY, number TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
 settle_customer_id INTEGER REFERENCES bd_customer, tax_rate REAL DEFAULT 0, credit_limit REAL DEFAULT 0,
 auto_offset_advance INTEGER DEFAULT 0, ar_balance REAL DEFAULT 0);
CREATE TABLE bd_material (
 id INTEGER PRIMARY KEY, number TEXT NOT NULL UNIQUE, name TEXT NOT NULL, model TEXT DEFAULT '',
 category TEXT DEFAULT '原材料', base_unit TEXT DEFAULT '件', aux_unit TEXT, conversion_rate REAL DEFAULT 1,
 is_serial INTEGER DEFAULT 0, is_batch INTEGER DEFAULT 0, is_kf_period INTEGER DEFAULT 0, kf_days INTEGER DEFAULT 0,
 is_purchase INTEGER DEFAULT 1, is_sale INTEGER DEFAULT 1, is_produce INTEGER DEFAULT 0, is_outsource INTEGER DEFAULT 0,
 is_key_piece INTEGER DEFAULT 0, is_backflushed INTEGER DEFAULT 0, backflush_wh_id INTEGER REFERENCES bd_warehouse,
 round_issue_up INTEGER DEFAULT 0, is_ecn_controlled INTEGER DEFAULT 0, iqc_exempt INTEGER DEFAULT 0,
 cost_method TEXT DEFAULT 'moving_average', tax_rate REAL DEFAULT 0, purchase_price REAL DEFAULT 0,
 max_purchase_price REAL DEFAULT 0, ref_cost REAL DEFAULT 0, outsource_price REAL DEFAULT 0, sale_price REAL DEFAULT 0,
 moq REAL DEFAULT 1, lead_time_days INTEGER DEFAULT 0, min_stock REAL DEFAULT 0, safe_stock REAL DEFAULT 0,
 max_stock REAL DEFAULT 0, default_wh_id INTEGER REFERENCES bd_warehouse, default_supplier_id INTEGER REFERENCES bd_supplier);
CREATE TABLE bd_supplier_price (
 id INTEGER PRIMARY KEY, supplier_id INTEGER NOT NULL REFERENCES bd_supplier,
 material_id INTEGER NOT NULL REFERENCES bd_material, min_qty REAL DEFAULT 1, price_excl REAL DEFAULT 0,
 tax_rate REAL DEFAULT 0, tax_price REAL DEFAULT 0, lead_time_days INTEGER DEFAULT 0,
 is_special_deal INTEGER DEFAULT 0, remark TEXT DEFAULT '');
CREATE TABLE bd_bom (
 id INTEGER PRIMARY KEY, bom_number TEXT NOT NULL UNIQUE, parent_material_id INTEGER REFERENCES bd_material,
 version_label TEXT, sys_version INTEGER DEFAULT 1, yield_rate REAL DEFAULT 1,
 audit_status TEXT DEFAULT 'unaudited', is_default INTEGER DEFAULT 0, remark TEXT DEFAULT '');
CREATE TABLE bd_bom_line (
 id INTEGER PRIMARY KEY, bom_id INTEGER NOT NULL REFERENCES bd_bom ON DELETE CASCADE, seq INTEGER,
 child_material_id INTEGER NOT NULL REFERENCES bd_material, numerator REAL DEFAULT 1, denominator REAL DEFAULT 1,
 unit_qty REAL DEFAULT 1, scrap_rate REAL DEFAULT 0, fixed_loss REAL DEFAULT 0, position_no TEXT DEFAULT '',
 issue_pattern TEXT DEFAULT 'direct', issue_wh_id INTEGER REFERENCES bd_warehouse, is_key_piece INTEGER DEFAULT 0);
CREATE TABLE erp_bill_header (
 id INTEGER PRIMARY KEY AUTOINCREMENT, bill_type TEXT NOT NULL, bill_no TEXT NOT NULL UNIQUE,
 bill_date TEXT NOT NULL, period TEXT NOT NULL REFERENCES sys_periods, partner_type TEXT, partner_id INTEGER,
 settle_partner_id INTEGER, warehouse_id INTEGER REFERENCES bd_warehouse, in_warehouse_id INTEGER REFERENCES bd_warehouse,
 currency TEXT DEFAULT 'CNY', exchange_rate REAL DEFAULT 1, invoice_type TEXT DEFAULT '普通发票',
 audit_status TEXT DEFAULT 'unaudited', close_state TEXT DEFAULT 'C', exec_status TEXT DEFAULT '未执行',
 inbound_status TEXT DEFAULT '未入库', pay_status TEXT DEFAULT '未结算', total_qty REAL DEFAULT 0,
 total_amount_excl REAL DEFAULT 0, total_tax REAL DEFAULT 0, total_amount_incl REAL DEFAULT 0,
 settled_amount REAL DEFAULT 0, unsettled_amount REAL DEFAULT 0, discount_amount REAL DEFAULT 0,
 src_bill_id INTEGER REFERENCES erp_bill_header, src_bill_no TEXT, src_bill_type TEXT,
 auto_generated_by_id INTEGER REFERENCES erp_bill_header, voucher_id INTEGER, voucher_no TEXT,
 is_cost_locked INTEGER DEFAULT 0, extra_json TEXT DEFAULT '{}', remark TEXT DEFAULT '',
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
 stock_state TEXT DEFAULT 'none');
CREATE INDEX bill_search ON erp_bill_header(period,bill_type,audit_status);
CREATE TABLE erp_bill_line (
 id INTEGER PRIMARY KEY AUTOINCREMENT, bill_id INTEGER NOT NULL REFERENCES erp_bill_header ON DELETE CASCADE,
 seq INTEGER, material_id INTEGER REFERENCES bd_material, warehouse_id INTEGER REFERENCES bd_warehouse,
 in_warehouse_id INTEGER REFERENCES bd_warehouse, unit TEXT DEFAULT '件', qty REAL DEFAULT 0,
 in_out_qty REAL DEFAULT 0, un_in_out_qty REAL DEFAULT 0, ivc_qty REAL DEFAULT 0, un_ivc_qty REAL DEFAULT 0,
 rtn_qty REAL DEFAULT 0, qualify_qty REAL DEFAULT 0, reject_qty REAL DEFAULT 0, rework_qty REAL DEFAULT 0,
 scrap_qty REAL DEFAULT 0, price_excl REAL DEFAULT 0, tax_price REAL DEFAULT 0, tax_rate REAL DEFAULT 0,
 discount_rate REAL DEFAULT 0, amount_excl REAL DEFAULT 0, tax_amount REAL DEFAULT 0, all_amount REAL DEFAULT 0,
 unit_cost REAL DEFAULT 0, cost_amount REAL DEFAULT 0, lot_no TEXT, serial_nos_json TEXT DEFAULT '[]',
 bom_id INTEGER REFERENCES bd_bom, bom_version TEXT, position_no TEXT, src_bill_id INTEGER REFERENCES erp_bill_header,
 src_bill_no TEXT, src_bill_type TEXT, src_line_id INTEGER, src_seq INTEGER, line_close_state TEXT DEFAULT 'C',
 extra_json TEXT DEFAULT '{}', remark TEXT DEFAULT '', stock_before_json TEXT DEFAULT '[]');
CREATE INDEX line_bill ON erp_bill_line(bill_id);
CREATE INDEX line_source ON erp_bill_line(src_line_id);
CREATE TABLE subm_work_order_material (
 id INTEGER PRIMARY KEY, bill_id INTEGER NOT NULL REFERENCES erp_bill_header ON DELETE CASCADE,
 product_line_id INTEGER REFERENCES erp_bill_line ON DELETE CASCADE, seq INTEGER, material_id INTEGER REFERENCES bd_material,
 bom_line_id INTEGER REFERENCES bd_bom_line ON DELETE SET NULL, unit_qty REAL DEFAULT 0, scrap_rate REAL DEFAULT 0,
 fixed_loss REAL DEFAULT 0, std_qty REAL DEFAULT 0, loss_qty REAL DEFAULT 0, plan_qty REAL DEFAULT 0,
 issued_qty REAL DEFAULT 0, returned_qty REAL DEFAULT 0, consumed_qty REAL DEFAULT 0, unissued_qty REAL DEFAULT 0,
 issue_pattern TEXT DEFAULT 'direct', warehouse_id INTEGER REFERENCES bd_warehouse, position_no TEXT DEFAULT '',
 is_key_piece INTEGER DEFAULT 0, line_close_state TEXT DEFAULT 'C');
CREATE TABLE botp_link (
 id INTEGER PRIMARY KEY, src_bill_id INTEGER NOT NULL REFERENCES erp_bill_header ON DELETE CASCADE,
 src_bill_type TEXT, src_bill_no TEXT, src_line_id INTEGER, src_seq INTEGER,
 dst_bill_id INTEGER NOT NULL REFERENCES erp_bill_header ON DELETE CASCADE, dst_bill_type TEXT, dst_bill_no TEXT,
 dst_line_id INTEGER, dst_seq INTEGER, linked_qty REAL DEFAULT 0, linked_amount REAL DEFAULT 0,
 link_kind TEXT DEFAULT 'push', active INTEGER DEFAULT 1);
CREATE INDEX link_source ON botp_link(src_bill_id,active);
CREATE INDEX link_target ON botp_link(dst_bill_id,active);
CREATE TABLE arap_verify_item (
 id INTEGER PRIMARY KEY, verify_bill_id INTEGER REFERENCES erp_bill_header ON DELETE CASCADE,
 side TEXT, partner_id INTEGER, fund_bill_id INTEGER REFERENCES erp_bill_header, target_bill_id INTEGER REFERENCES erp_bill_header,
 verify_amount REAL DEFAULT 0, discount_amount REAL DEFAULT 0, is_zero_cash_offset INTEGER DEFAULT 0,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE mrp_run_record (
 id INTEGER PRIMARY KEY, period TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, input_json TEXT,
 items_json TEXT, released_json TEXT DEFAULT '[]');
CREATE TABLE inv_balance (
 id INTEGER PRIMARY KEY, warehouse_id INTEGER NOT NULL REFERENCES bd_warehouse,
 material_id INTEGER NOT NULL REFERENCES bd_material, on_hand_qty REAL DEFAULT 0, reserved_qty REAL DEFAULT 0,
 expected_in_qty REAL DEFAULT 0, expected_out_qty REAL DEFAULT 0, unit_cost REAL DEFAULT 0,
 total_cost REAL DEFAULT 0, frozen_qty REAL DEFAULT 0, draft_occupied_qty REAL DEFAULT 0,
 UNIQUE(warehouse_id,material_id));
CREATE TABLE inv_serial_unit (
 id INTEGER PRIMARY KEY, serial_no TEXT, serial_no_norm TEXT NOT NULL UNIQUE, material_id INTEGER REFERENCES bd_material,
 warehouse_id INTEGER REFERENCES bd_warehouse, status TEXT, in_bill_id INTEGER, out_bill_id INTEGER, unit_cost REAL DEFAULT 0);
CREATE TABLE inv_cost_ledger (
 id INTEGER PRIMARY KEY, period TEXT NOT NULL REFERENCES sys_periods, calc_batch_id TEXT,
 warehouse_id INTEGER REFERENCES bd_warehouse, material_id INTEGER REFERENCES bd_material,
 bill_id INTEGER REFERENCES erp_bill_header ON DELETE CASCADE, bill_no TEXT, bill_type_label TEXT, bill_date TEXT,
 seq_order INTEGER DEFAULT 0, direction TEXT, in_qty REAL DEFAULT 0, in_unit_cost REAL DEFAULT 0,
 in_amount REAL DEFAULT 0, out_qty REAL DEFAULT 0, out_unit_cost REAL DEFAULT 0, out_amount REAL DEFAULT 0,
 bal_qty REAL DEFAULT 0, bal_unit_cost REAL DEFAULT 0, bal_amount REAL DEFAULT 0, formula_note TEXT DEFAULT '',
 is_anomaly INTEGER DEFAULT 0, anomaly_type TEXT, wip_in REAL DEFAULT 0, wip_out REAL DEFAULT 0,
 line_id INTEGER, fixed_cost INTEGER DEFAULT 0, auto_tail REAL DEFAULT 0, split_json TEXT DEFAULT '{}');
CREATE INDEX cost_pool ON inv_cost_ledger(warehouse_id,material_id,bill_date,id);
CREATE TABLE cash_journal (
 id INTEGER PRIMARY KEY, period TEXT REFERENCES sys_periods, journal_date TEXT, account_code TEXT,
 source_bill_id INTEGER, source_bill_no TEXT, summary TEXT, debit_amount REAL DEFAULT 0,
 credit_amount REAL DEFAULT 0, balance_amount REAL DEFAULT 0, voucher_id INTEGER);
CREATE TABLE fa_asset_card (
 id INTEGER PRIMARY KEY, number TEXT UNIQUE, name TEXT, period TEXT REFERENCES sys_periods,
 original_value REAL DEFAULT 0, residual_value REAL DEFAULT 0, useful_life INTEGER, method TEXT, voucher_id INTEGER);
CREATE TABLE gl_account (
 code TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT, balance_dir TEXT);
CREATE TABLE gl_voucher_template (
 id INTEGER PRIMARY KEY, template_code TEXT UNIQUE, name TEXT, bill_type TEXT, match_condition TEXT, lines_spec_json TEXT);
CREATE TABLE gl_voucher (
 id INTEGER PRIMARY KEY AUTOINCREMENT, period TEXT REFERENCES sys_periods, voucher_word TEXT DEFAULT '记',
 voucher_num INTEGER, display_no TEXT, voucher_date TEXT, status TEXT DEFAULT 'saved', error_reason TEXT,
 total_debit REAL DEFAULT 0, total_credit REAL DEFAULT 0, source_summary TEXT DEFAULT '',
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, is_reversal INTEGER DEFAULT 0, UNIQUE(period,display_no));
CREATE TABLE gl_voucher_line (
 id INTEGER PRIMARY KEY, voucher_id INTEGER REFERENCES gl_voucher ON DELETE CASCADE, seq INTEGER, summary TEXT,
 account_code TEXT REFERENCES gl_account, account_name TEXT, debit REAL DEFAULT 0, credit REAL DEFAULT 0,
 is_red_negative INTEGER DEFAULT 0, is_red_storno INTEGER DEFAULT 0, partner_id INTEGER,
 material_id INTEGER, warehouse_id INTEGER);
CREATE TABLE gl_voucher_source (
 id INTEGER PRIMARY KEY, voucher_id INTEGER REFERENCES gl_voucher ON DELETE CASCADE,
 bill_id INTEGER REFERENCES erp_bill_header, UNIQUE(voucher_id,bill_id));
"""
