export type EngineMode = 'classic_native' | 'strict_guard';

export interface PeriodInfo {
  period: string;
  label: string;
  biz_closed: boolean;
  fin_closed: boolean;
  pl_transferred: boolean;
  watermark_hash?: string | null;
  closed_at?: string | null;
}

export interface SysParamItem {
  param_key: string;
  group: string;
  name: string;
  value: boolean | number | string;
  irreversible_once_enabled: boolean;
  description: string;
}

export interface ModeDiffItem {
  id: string; // M-01 .. M-10
  module: string;
  title: string;
  classic_native: string;
  strict_guard: string;
  evidence: string;
}

export interface SystemState {
  account_name: string;
  mode: EngineMode;
  current_period: string;
  periods: PeriodInfo[];
  params: SysParamItem[];
  mode_diffs: ModeDiffItem[];
  counts: {
    materials: number;
    warehouses: number;
    suppliers: number;
    customers: number;
    bills: number;
    vouchers: number;
  };
}

export interface SnapshotItem {
  name: string;
  slug: string;
  created_at: string;
  size_bytes: number;
  note: string;
}

export interface UomItem {
  id: number;
  code: string;
  name: string;
  precision: number;
}

export interface WarehouseItem {
  id: number;
  number: string;
  name: string;
  wh_type: 'normal' | 'quarantine' | 'scrap' | 'non_cost_oem';
  is_allow_neg: boolean;
  is_costed: boolean;
  status: string;
}

export interface SupplierItem {
  id: number;
  number: string;
  name: string;
  settle_supplier_id?: number | null;
  tax_rate: number;
  invoice_type: string;
  credit_limit: number;
  auto_offset_prepay: boolean;
  ap_balance: number;
}

export interface CustomerItem {
  id: number;
  number: string;
  name: string;
  settle_customer_id?: number | null;
  tax_rate: number;
  credit_limit: number;
  auto_offset_advance: boolean;
  ar_balance: number;
}

export interface MaterialItem {
  id: number;
  number: string;
  name: string;
  model: string;
  category: string;
  base_unit: string;
  aux_unit?: string | null;
  conversion_rate: number;
  is_serial: boolean;
  is_batch: boolean;
  is_kf_period: boolean;
  kf_days: number;
  is_purchase: boolean;
  is_sale: boolean;
  is_produce: boolean;
  is_outsource: boolean;
  is_key_piece: boolean;
  is_backflushed: boolean;
  backflush_wh_id?: number | null;
  round_issue_up: boolean;
  is_ecn_controlled: boolean;
  iqc_exempt: boolean;
  cost_method: string;
  tax_rate: number;
  purchase_price: number;
  max_purchase_price: number;
  ref_cost: number;
  outsource_price: number;
  sale_price: number;
  moq: number;
  lead_time_days: number;
  min_stock: number;
  safe_stock: number;
  max_stock: number;
  default_wh_id?: number | null;
  default_supplier_id?: number | null;
}

export interface SupplierPriceItem {
  id: number;
  supplier_id: number;
  supplier_name?: string;
  material_id: number;
  material_number?: string;
  min_qty: number;
  price_excl: number;
  tax_rate: number;
  tax_price: number;
  lead_time_days: number;
  is_special_deal: boolean;
  remark?: string;
}

export interface BomLineItem {
  id?: number;
  seq: number;
  child_material_id: number;
  child_number?: string;
  child_name?: string;
  unit?: string;
  numerator: number;
  denominator: number;
  unit_qty: number;
  scrap_rate: number; // e.g. 0.17 for 17%
  fixed_loss: number;
  effective_qty?: number;
  position_no: string;
  issue_pattern: 'direct' | 'backflush' | 'no_issue';
  issue_wh_id?: number | null;
  is_key_piece: boolean;
}

export interface BomItem {
  id: number;
  bom_number: string;
  parent_material_id: number;
  parent_number?: string;
  parent_name?: string;
  version_label: string;
  sys_version: number;
  yield_rate: number;
  audit_status: 'unaudited' | 'audited';
  is_default: boolean;
  remark?: string;
  lines: BomLineItem[];
}

export interface AccountItem {
  code: string;
  name: string;
  category: string;
  balance_dir: 'debit' | 'credit';
}

export interface MasterBootstrap {
  uoms: UomItem[];
  warehouses: WarehouseItem[];
  suppliers: SupplierItem[];
  customers: CustomerItem[];
  materials: MaterialItem[];
  supplier_prices: SupplierPriceItem[];
  boms: BomItem[];
  accounts: AccountItem[];
}

export interface BillTypeMeta {
  bill_type: string;
  label: string;
  domain: 'purchase' | 'sales' | 'inventory' | 'production' | 'subcontract' | 'quality' | 'arap';
  partner_type: 'supplier' | 'customer' | 'none';
  source_types: string[];
  push_targets: { target_type: string; label: string }[];
  has_work_materials?: boolean;
}

export interface BillLineDto {
  id?: number;
  seq: number;
  material_id: number;
  material_number?: string;
  material_name?: string;
  material_model?: string;
  warehouse_id?: number | null;
  warehouse_name?: string | null;
  in_warehouse_id?: number | null;
  in_warehouse_name?: string | null;
  unit: string;
  qty: number;
  in_out_qty?: number;
  un_in_out_qty?: number;
  ivc_qty?: number;
  un_ivc_qty?: number;
  rtn_qty?: number;
  qualify_qty?: number;
  reject_qty?: number;
  rework_qty?: number;
  scrap_qty?: number;
  price_excl: number;
  tax_price: number;
  tax_rate: number;
  discount_rate?: number;
  amount_excl: number;
  tax_amount: number;
  all_amount: number;
  unit_cost?: number;
  cost_amount?: number;
  lot_no?: string | null;
  serial_nos?: string[];
  bom_id?: number | null;
  bom_version?: string | null;
  position_no?: string | null;
  src_bill_id?: number | null;
  src_bill_no?: string | null;
  src_bill_type?: string | null;
  src_line_id?: number | null;
  src_seq?: number | null;
  line_close_state?: 'C' | 'H';
  remark?: string;
}

export interface WorkOrderMaterialDto {
  id?: number;
  seq: number;
  product_line_id?: number | null;
  material_id: number;
  material_number?: string;
  material_name?: string;
  unit?: string;
  unit_qty: number;
  scrap_rate: number;
  fixed_loss: number;
  std_qty: number;
  loss_qty: number;
  plan_qty: number;
  issued_qty: number;
  returned_qty: number;
  consumed_qty: number;
  unissued_qty: number;
  issue_pattern: 'direct' | 'backflush';
  warehouse_id?: number | null;
  warehouse_name?: string | null;
  position_no?: string;
  is_key_piece: boolean;
  line_close_state?: 'C' | 'H';
}

export interface BillSummaryRow {
  id: number;
  bill_type: string;
  bill_type_label: string;
  bill_no: string;
  bill_date: string;
  period: string;
  partner_type?: string | null;
  partner_id?: number | null;
  partner_name?: string | null;
  warehouse_id?: number | null;
  warehouse_name?: string | null;
  audit_status: 'unaudited' | 'audited';
  close_state: 'C' | 'H';
  exec_status: string;
  inbound_status: string;
  pay_status: string;
  total_qty: number;
  total_amount_excl: number;
  total_tax: number;
  total_amount_incl: number;
  settled_amount: number;
  unsettled_amount: number;
  src_bill_no?: string | null;
  voucher_id?: number | null;
  voucher_no?: string | null;
  remark?: string;
}

export interface BillDetailDto extends BillSummaryRow {
  settle_partner_id?: number | null;
  in_warehouse_id?: number | null;
  currency: string;
  exchange_rate: number;
  invoice_type: string;
  discount_amount: number;
  src_bill_id?: number | null;
  src_bill_type?: string | null;
  auto_generated_by_id?: number | null;
  is_cost_locked: boolean;
  extra_json?: Record<string, unknown>;
  lines: BillLineDto[];
  work_materials: WorkOrderMaterialDto[];
  available_pushes: { target_type: string; label: string }[];
  upstream_count: number;
  downstream_count: number;
}

export interface TraceNodeDto {
  bill_id: number;
  bill_no: string;
  bill_type: string;
  bill_type_label: string;
  bill_date: string;
  partner_name?: string | null;
  audit_status: 'unaudited' | 'audited';
  close_state: 'C' | 'H';
  total_qty: number;
  total_amount_incl: number;
  linked_qty?: number;
  linked_amount?: number;
  voucher_no?: string | null;
  hop: number;
}

export interface BillTraceResponse {
  current: TraceNodeDto;
  upstream: TraceNodeDto[];
  downstream: TraceNodeDto[];
}

export interface SupplierRecommendCard {
  supplier_id: number;
  supplier_number: string;
  supplier_name: string;
  latest_tax_price: number;
  effective_price_excl: number;
  tax_rate: number;
  on_time_rate_display: string;
  quality_rate_display: string;
  sample_count: number;
  lead_time_days: number;
  rank_reason: string;
  is_anomaly_highlight?: boolean;
}

export interface InventorySummaryRow {
  warehouse_id: number;
  warehouse_number: string;
  warehouse_name: string;
  wh_type: string;
  material_id: number;
  material_number: string;
  material_name: string;
  material_model: string;
  unit: string;
  on_hand_qty: number;
  reserved_qty: number;
  expected_in_qty: number;
  expected_out_qty: number;
  valid_qty: number;
  augmented_qty: number;
  unit_cost: number;
  total_cost: number;
}

export interface SerialUnitRow {
  id: number;
  serial_no: string;
  material_id: number;
  material_number: string;
  material_name: string;
  warehouse_id: number;
  warehouse_name: string;
  wh_type: string;
  status: string;
  in_bill_no?: string | null;
  out_bill_no?: string | null;
  unit_cost: number;
}

export interface CostLedgerRow {
  id: number;
  period: string;
  warehouse_name: string;
  material_number: string;
  material_name: string;
  bill_id?: number | null;
  bill_no: string;
  bill_type_label: string;
  bill_date: string;
  direction: 'in' | 'out' | 'adjust';
  in_qty: number;
  in_unit_cost: number;
  in_amount: number;
  out_qty: number;
  out_unit_cost: number;
  out_amount: number;
  bal_qty: number;
  bal_unit_cost: number;
  bal_amount: number;
  formula_note: string;
  is_anomaly: boolean;
  anomaly_type?: string | null;
}

export interface VoucherLineDto {
  id?: number;
  seq: number;
  summary: string;
  account_code: string;
  account_name: string;
  debit: number;
  credit: number;
  is_red_negative: boolean;
  partner_name?: string | null;
  material_number?: string | null;
}

export interface VoucherDto {
  id: number;
  period: string;
  voucher_word: string;
  voucher_num?: number | null;
  display_no: string;
  voucher_date: string;
  status: 'temp' | 'saved' | 'audited';
  error_reason?: string | null;
  total_debit: number;
  total_credit: number;
  source_summary: string;
  source_bills: { bill_id: number; bill_no: string; bill_type_label: string }[];
  lines: VoucherLineDto[];
}

export interface ReconcileDomainCard {
  domain: 'inventory' | 'arap' | 'fa' | 'cash';
  title: string;
  status: 'ok' | 'diff' | 'explained_diff';
  status_text: string;
  gl_opening: number;
  gl_debit: number;
  gl_credit: number;
  gl_closing: number;
  biz_opening: number;
  biz_debit: number;
  biz_credit: number;
  biz_closing: number;
  diff_opening: number;
  diff_debit: number;
  diff_credit: number;
  diff_closing: number;
  explanation: string;
  three_basis_bridge?: {
    gl_2202: number;
    invoiced_ap: number;
    full_estimated_ap: number;
    unbilled_estimate_gap: number;
  } | null;
}

export interface FinPrecheckCard {
  key: string;
  title: string;
  status: 'pass' | 'warning' | 'error';
  error_count: number;
  warning_count: number;
  items: { level: 'pass' | 'warning' | 'error'; message: string; action_target?: string }[];
}

export interface ScreenshotRefItem {
  filename: string;
  seq_num: number;
  title: string;
  module_tag: string;
  featured: boolean;
  url: string;
}
