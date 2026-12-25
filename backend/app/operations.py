"""基础资料、比价、库存查询、投放和质检工作台。所有写入共用请求事务。"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import math
from typing import Literal

from fastapi import APIRouter, Body

from .common import check_open, execute, fail, get, insert, now, one, period, qty, rows, scalar, strict, update

router = APIRouter()


# Only explicitly editable fields cross the DTO/storage boundary. In particular,
# customers' and suppliers' ledger balances must never be set by a master edit.
MATERIAL_FIELDS = """
    number name model category base_unit aux_unit conversion_rate
    is_serial is_batch is_kf_period kf_days is_purchase is_sale is_produce
    is_outsource is_key_piece is_backflushed backflush_wh_id round_issue_up
    is_ecn_controlled iqc_exempt cost_method tax_rate purchase_price
    max_purchase_price ref_cost outsource_price sale_price moq
    lead_time_days min_stock safe_stock max_stock default_wh_id default_supplier_id
""".split()

EDITABLE = {
    "bd_material": MATERIAL_FIELDS,
    "bd_warehouse": "number name wh_type is_allow_neg is_costed status".split(),
    "bd_supplier": "number name settle_supplier_id tax_rate invoice_type credit_limit auto_offset_prepay".split(),
    "bd_customer": "number name settle_customer_id tax_rate credit_limit auto_offset_advance".split(),
    "bd_supplier_price": "supplier_id material_id min_qty price_excl tax_rate tax_price lead_time_days is_special_deal remark".split(),
    "bd_bom": "bom_number parent_material_id version_label sys_version yield_rate is_default remark".split(),
    "bd_bom_line": "seq child_material_id numerator denominator unit_qty scrap_rate fixed_loss position_no issue_pattern issue_wh_id is_key_piece".split(),
}

FLAGS = {f for fields in EDITABLE.values() for f in fields if f.startswith(("is_", "auto_"))}
FLAGS.update({"round_issue_up", "iqc_exempt"})


def _fields(table, body):
    return {k: body[k] for k in EDITABLE[table] if k in body}

def _num(value, label="数量", positive=False):
    try:
        n = float(value)
    except (ValueError, TypeError):
        fail(f"{label}必须是数字", status=400)
    if not math.isfinite(n) or n > 1e14:
        fail(f"{label}超出范围", status=400)
    if n < 0 or (positive and not n):
        fail(f"{label}必须为{'正数' if positive else '非负数'}", status=400)
    return n


def _master(table, body, row_id=None):
    data = _fields(table, body)
    old = get(table, row_id) if row_id is not None else {}
    record = old | data
    for key in ("name", "number"):
        if not str(record.get(key) or "").strip():
            fail("编码、名称不能为空", status=400)
    if scalar(f"SELECT 1 FROM {table} WHERE number=? AND id<>?", (record["number"], row_id or 0)):
        fail("编码已存在，请重新填写", "DUPLICATE_NUMBER")
    for key in data.keys() & FLAGS:
        if data[key] not in (True, False):
            fail(f"{key} 需使用布尔值", status=400)
    for key in data.keys() & {
        "tax_rate", "purchase_price", "max_purchase_price", "ref_cost", "outsource_price", "sale_price",
        "moq", "min_stock", "safe_stock", "max_stock", "credit_limit", "kf_days", "conversion_rate", "lead_time_days",
    }:
        data[key] = _num(data[key], key, positive=key == "conversion_rate")
        if key.endswith("days") and not data[key].is_integer():
            fail("天数必须是整数", status=400)
    if table == "bd_warehouse":
        if record.get("wh_type", "normal") not in ("normal", "quarantine", "scrap", "non_cost_oem"):
            fail("仓库类型无效", status=400)
        if record.get("wh_type") == "non_cost_oem":
            data["is_costed"] = False
    if table == "bd_material" and old and record["is_serial"] != old["is_serial"]:
        if scalar("SELECT 1 FROM erp_bill_line WHERE material_id=?", (row_id,)):
            fail("商品已发生业务，不能直接切换序列号管理方式")
    for key, ref in (("backflush_wh_id", "bd_warehouse"), ("default_wh_id", "bd_warehouse"),
                     ("default_supplier_id", "bd_supplier"), ("settle_supplier_id", "bd_supplier"),
                     ("settle_customer_id", "bd_customer")):
        if data.get(key) is not None:
            get(ref, data[key])
    if old:
        if data:
            update(table, row_id, data)
    else:
        row_id = insert(table, data)
    return get(table, row_id)


def _master_routes(path, table):
    def add(body: dict):
        return _master(table, body)

    def edit(id: int, body: dict):
        return _master(table, body, id)

    router.add_api_route(f"/master/{path}", add, methods=["POST"])
    router.add_api_route(f"/master/{path}/{{id}}", edit, methods=["PUT"])


for _url, _table in (("materials", "bd_material"), ("warehouses", "bd_warehouse"),
                     ("suppliers", "bd_supplier"), ("customers", "bd_customer")):
    _master_routes(_url, _table)


PRICE_SELECT = """
    SELECT p.*, s.name supplier_name, s.number supplier_number, m.number material_number
    FROM bd_supplier_price p JOIN bd_supplier s ON s.id=p.supplier_id
    JOIN bd_material m ON m.id=p.material_id
"""


@router.post("/master/supplier-prices")
def supplier_price(body: dict):
    data = _fields("bd_supplier_price", body)
    rid = body.get("id")
    if rid:
        data = _fields("bd_supplier_price", get("bd_supplier_price", rid)) | data
    mat = get("bd_material", data.get("material_id"))
    supplier = get("bd_supplier", data.get("supplier_id"))
    data["min_qty"] = _num(data.get("min_qty", 1))
    rate = data["tax_rate"] = _num(data.get("tax_rate", supplier["tax_rate"]), "税率")
    factor = 1 + (rate if rate <= 1 else rate / 100)
    if "tax_price" in body and "price_excl" not in body:
        data["price_excl"] = qty(_num(body["tax_price"], "含税单价") / factor)
    data["price_excl"] = _num(data.get("price_excl"), "未税单价")
    data["tax_price"] = qty(data["price_excl"] * factor)
    if not rid:
        rid = scalar("""SELECT id FROM bd_supplier_price
            WHERE supplier_id=? AND material_id=? AND min_qty=? AND is_special_deal=?""",
            (supplier["id"], mat["id"], data["min_qty"], data.get("is_special_deal", False)))
    if rid:
        update("bd_supplier_price", rid, data)
    else:
        rid = insert("bd_supplier_price", data)
    return one(PRICE_SELECT + " WHERE p.id=?", (rid,))


def loss(std, rate, fixed=0, round_up=False):
    """M-03. Perform a single rounding step on the whole product batch."""
    std, rate, fixed = map(lambda x: Decimal(str(x or 0)), (std, rate, fixed))
    guard = strict()
    if rate < 0 or (not guard and rate >= 1) or fixed < 0:
        fail("负损耗或损耗率越界，计划用量缺失。原版损耗率须小于 100%", "LOSS_RANGE", "M-03")
    result = std * (1 + rate) + fixed if guard else std / (1 - rate)
    if round_up:
        return float(result.to_integral_value(rounding=ROUND_CEILING))
    return float(result.quantize(Decimal(".0001"), rounding=ROUND_HALF_UP))


def bom_detail(id: int):
    bom = get("bd_bom", id)
    parent = get("bd_material", bom["parent_material_id"])
    lines = rows("""SELECT l.*,m.number child_number,m.name child_name,m.base_unit unit,m.round_issue_up
        FROM bd_bom_line l JOIN bd_material m ON m.id=l.child_material_id
        WHERE bom_id=? ORDER BY seq""", (id,))
    for line in lines:
        rounding = line.pop("round_issue_up")
        # A strict-only 100% loss version remains readable in native mode.
        # Execution/audit in native mode will still reject it.
        if not strict() and line["scrap_rate"] >= 1:
            line["calculation_error"] = "损耗率越界，无法计算计划用量"
        else:
            line["effective_qty"] = loss(line["unit_qty"], line["scrap_rate"], line["fixed_loss"], rounding)
    return dict(bom, parent_number=parent["number"], parent_name=parent["name"], lines=lines)


def _save_bom(body, row_id=None):
    old = bom_detail(row_id) if row_id is not None else {}
    data = _fields("bd_bom", old | body)
    parent = get("bd_material", data.get("parent_material_id"))
    if not data.get("bom_number"):
        fail("请填写 BOM 编码", status=400)
    data.setdefault("sys_version", scalar(
        "SELECT COALESCE(MAX(sys_version),0)+1 FROM bd_bom WHERE parent_material_id=?", (parent["id"],)))
    data.setdefault("version_label", f"V{data['sys_version']}.0")
    data["yield_rate"] = _num(data.get("yield_rate", 1), "良率", positive=True)
    data["audit_status"] = "unaudited"
    lines = body.get("lines", old.get("lines"))
    if not lines:
        fail("请填写子件明细", status=400)
    if row_id and old["audit_status"] == "audited" and get("bd_material", old["parent_material_id"])["is_ecn_controlled"]:
        fail("工程变更受控的已审核 BOM 请通过工程变更单升版", "ECN_REQUIRED")
    if row_id:
        update("bd_bom", row_id, data)
        execute("DELETE FROM bd_bom_line WHERE bom_id=?", (row_id,))
    else:
        row_id = insert("bd_bom", data)
    for i, src in enumerate(lines, 1):
        line = _fields("bd_bom_line", src)
        child = get("bd_material", line.get("child_material_id"))
        if child["id"] == parent["id"]:
            fail("BOM 不能以自身为子件", "BOM_CYCLE")
        if line.get("issue_wh_id") is not None:
            get("bd_warehouse", line["issue_wh_id"])
        line.setdefault("issue_pattern", "backflush" if child["is_backflushed"] else "direct")
        if line["issue_pattern"] not in ("direct", "backflush", "no_issue"):
            fail("发料方式无效", status=400)
        line.setdefault("is_key_piece", child["is_key_piece"])
        line.setdefault("seq", i)
        denominator = _num(line.get("denominator", 1), "分母", positive=True)
        if "unit_qty" in line:
            unit = _num(line["unit_qty"], "标准用量", positive=True)
            numerator = unit * denominator
        else:
            numerator = _num(line.get("numerator", 1), "分子", positive=True)
            unit = numerator / denominator
        line.update(numerator=numerator, denominator=denominator, unit_qty=unit, bom_id=row_id)
        line["fixed_loss"] = _num(line.get("fixed_loss", 0), "固定损耗")
        line["scrap_rate"] = _num(line.get("scrap_rate", 0), "损耗率")
        loss(unit, line["scrap_rate"], line["fixed_loss"], child["round_issue_up"])
        insert("bd_bom_line", line)
    return bom_detail(row_id)


@router.post("/master/boms")
def new_bom(body: dict):
    return _save_bom(body)


@router.put("/master/boms/{id}")
def edit_bom(id: int, body: dict):
    return _save_bom(body, id)


@router.post("/master/boms/{id}/audit")
def audit_bom(id: int):
    bom = bom_detail(id)
    for line in bom["lines"]:
        loss(line["unit_qty"], line["scrap_rate"], line["fixed_loss"])
    if bom["is_default"]:
        execute("UPDATE bd_bom SET is_default=0 WHERE parent_material_id=?", (bom["parent_material_id"],))
    update("bd_bom", id, {"audit_status": "audited", "is_default": bool(bom["is_default"])})
    return bom_detail(id)


@router.get("/master/boms/compare")
def compare_bom(left_id: int, right_id: int):
    left, right = bom_detail(left_id), bom_detail(right_id)
    if left["parent_material_id"] != right["parent_material_id"]:
        fail("请比较同一母件的两个版本", status=400)
    # Pair duplicate children by position first, then by occurrence, so a move
    # between slots still shows a change and never drops repeated components.
    remaining = right["lines"].copy()
    diffs = []
    fields = "unit_qty scrap_rate fixed_loss position_no issue_pattern issue_wh_id is_key_piece".split()
    for a in left["lines"]:
        candidates = [b for b in remaining if a["child_material_id"] == b["child_material_id"]]
        b = min(candidates, key=lambda r: r["position_no"] != a["position_no"], default=None)
        changes = [f for f in fields if b and a[f] != b[f]]
        status = "removed" if not b else "changed" if changes else "unchanged"
        diffs.append(dict(child_material_id=a["child_material_id"], child_number=a["child_number"],
                          child_name=a["child_name"], status=status, left=a, right=b, changed_fields=changes))
        if b:
            remaining.remove(b)
    for b in remaining:
        diffs.append(dict(child_material_id=b["child_material_id"], child_number=b["child_number"],
                          child_name=b["child_name"], status="added", left=None, right=b, changed_fields=[]))
    return dict(left=left, right=right, items=diffs, diffs=diffs)


@router.get("/master/bootstrap")
def bootstrap():
    result = {k: rows(f"SELECT * FROM {table}") for k, table in (
        ("uoms", "bd_uom"), ("warehouses", "bd_warehouse"), ("materials", "bd_material"),
        ("suppliers", "bd_supplier"), ("customers", "bd_customer"), ("accounts", "gl_account"))}
    result["supplier_prices"] = rows(PRICE_SELECT)
    result["boms"] = [bom_detail(b["id"]) for b in rows("SELECT id FROM bd_bom ORDER BY id")]
    return result


@router.get("/purchase/recommend-suppliers")
def recommend(material_id: int, sort_by: Literal["low_price", "delivery", "quality"] = "low_price",
              req_qty: float | None = None):
    material = get("bd_material", material_id)
    guard = strict()
    history = rows("""SELECT h.partner_id,h.bill_date,h.bill_type,h.extra_json,h.id,l.price_excl,l.tax_price,
        l.tax_rate,l.qty,l.qualify_qty,l.reject_qty,l.src_bill_id,s.name supplier_name,s.number supplier_number
        FROM erp_bill_header h JOIN erp_bill_line l ON h.id=l.bill_id
        JOIN bd_supplier s ON h.partner_id=s.id
        WHERE h.audit_status='audited' AND h.bill_type IN ('pur_order','pur_inbound','qms_iqc')
          AND l.material_id=? ORDER BY h.bill_date DESC,h.id DESC""", (material_id,))
    plans = defaultdict(list)
    for p in rows(PRICE_SELECT + " WHERE material_id=? ORDER BY p.min_qty,p.id", (material_id,)):
        if not (guard and p["is_special_deal"]):
            plans[p["supplier_id"]].append(p)
    for h in history:
        if h["bill_type"] != "qms_iqc" and not (guard and (h["extra_json"] or {}).get("is_special_deal")):
            if h["partner_id"] not in plans:
                plans[h["partner_id"]].append(dict(h, min_qty=0, lead_time_days=material["lead_time_days"]))
    cards = []
    for sid, offers in plans.items():
        applicable = [p for p in offers if req_qty is not None and req_qty >= p["min_qty"]]
        plan = applicable[-1] if applicable else offers[0]
        samples = [h for h in history if h["partner_id"] == sid]
        prices = [h for h in samples if h["bill_type"] != "qms_iqc"]
        latest = prices[0] if prices else plan
        orders = {h["id"]: (h["extra_json"] or {}).get("due_date") for h in samples if h["bill_type"] == "pur_order"}
        deliveries = [h["bill_date"] <= orders[h["src_bill_id"]] for h in samples
                      if h["bill_type"] == "pur_inbound" and orders.get(h["src_bill_id"])]
        quality = [h["reject_qty"] == 0 and h["qualify_qty"] >= h["qty"]
                   for h in samples if h["bill_type"] == "qms_iqc"]
        empty = "暂无样本 (N=0)" if guard else "—"
        delivery_rate = sum(deliveries) / len(deliveries) if deliveries else None
        quality_rate = sum(quality) / len(quality) if quality else None
        cards.append(dict(
            supplier_id=sid, supplier_number=plan["supplier_number"], supplier_name=plan["supplier_name"],
            latest_tax_price=latest["tax_price"], effective_price_excl=plan["price_excl"],
            tax_rate=plan["tax_rate"], lead_time_days=plan["lead_time_days"],
            sample_count=len(deliveries), quality_sample_count=len(quality),
            on_time_rate_display=f"{delivery_rate:.1%}" if deliveries else empty,
            quality_rate_display=f"{quality_rate:.1%}" if quality else empty,
            rank_reason={"delivery": "准时率优先，参考供货周期", "quality": "批次合格率优先",
                         "low_price": "按有效未税单价升序，排除特采" if guard else "沿用历史采购窗口的供应商顺序"}[sort_by],
            is_anomaly_highlight=False, delivery_rate=delivery_rate, quality_rate=quality_rate))
    # Native M-06 uses the prior purchasing context, even under “低价优先”.
    if sort_by == "low_price":
        cards.sort(key=lambda r: (r["effective_price_excl"] if guard else 0, r["supplier_id"]))
    else:
        metric = sort_by + "_rate"
        cards.sort(key=lambda r: (r[metric] is None, -(r[metric] or 0), r["lead_time_days"],
                                  r["effective_price_excl"], r["supplier_id"]))
    if cards and not guard and sort_by == "low_price":
        cards[0]["is_anomaly_highlight"] = any(c["latest_tax_price"] < cards[0]["latest_tax_price"] for c in cards)
    return {"items": cards}


def _inventory(warehouse_id=None, material_id=None, keyword=""):
    data = rows("""SELECT b.*, w.number warehouse_number,w.name warehouse_name,w.wh_type,w.status,
        w.is_allow_neg,w.is_costed,m.number material_number,m.name material_name,m.model material_model,
        m.base_unit unit FROM inv_balance b JOIN bd_warehouse w ON b.warehouse_id=w.id
        JOIN bd_material m ON b.material_id=m.id
        WHERE (? IS NULL OR warehouse_id=?) AND (? IS NULL OR material_id=?)
        ORDER BY material_id,warehouse_id""", (warehouse_id, warehouse_id, material_id, material_id))
    guard = strict()
    for r in data:
        if keyword and not any(keyword.casefold() in str(r[k]).casefold() for k in (
                "material_number", "material_name", "material_model", "warehouse_name", "warehouse_number")):
            continue
        reason = ""
        if r["status"] != "active":
            reason = "仓库已停用或被冻结"
        elif guard and r["wh_type"] in ("quarantine", "scrap"):
            reason = "待检或报废库存冻结，禁止直接出库"
        available = qty(r["on_hand_qty"] - r["reserved_qty"] - (r["frozen_qty"] if guard else 0))
        if guard and r["frozen_qty"] and available <= 0:
            reason = "质量冻结库存不可出库"
        r["allocated_qty"] = r["draft_occupied_qty"]
        r["freeze_reason"] = reason
        r["augmented_qty"] = 0 if reason else available
        r["valid_qty"] = 0 if reason else qty(available + r["expected_in_qty"] - r["expected_out_qty"])
        yield r


@router.get("/inventory/summary")
def inventory_summary(warehouse_id: int | None = None, material_id: int | None = None, keyword: str = ""):
    return {"items": list(_inventory(warehouse_id, material_id, keyword))}


@router.get("/inventory/smart-warehouse")
def smart_warehouse(material_id: int, req_qty: float = 1):
    effective_req = _num(req_qty) or 1
    items, excluded = [], []
    for r in _inventory(material_id=material_id):
        if r["freeze_reason"]:
            excluded.append(r)
        elif r["augmented_qty"] > 0:
            r.update(sufficient=r["augmented_qty"] >= effective_req,
                     suggested_qty=min(effective_req, r["augmented_qty"]))
            items.append(r)
    items.sort(key=lambda r: (-r["augmented_qty"], r["warehouse_id"]))
    return dict(items=items, excluded=excluded, recommended_warehouse_id=items[0]["warehouse_id"] if items else None)


@router.get("/inventory/serials")
def serials(material_id: int | None = None, warehouse_id: int | None = None, status: str = "", keyword: str = ""):
    items = rows("""SELECT s.*, m.number material_number,m.name material_name,w.name warehouse_name,w.wh_type,
        i.bill_no in_bill_no,o.bill_no out_bill_no FROM inv_serial_unit s
        JOIN bd_material m ON m.id=s.material_id JOIN bd_warehouse w ON w.id=s.warehouse_id
        LEFT JOIN erp_bill_header i ON i.id=s.in_bill_id LEFT JOIN erp_bill_header o ON o.id=s.out_bill_id
        WHERE (? IS NULL OR s.material_id=?) AND (? IS NULL OR s.warehouse_id=?) AND (?='' OR s.status=?)
        ORDER BY s.serial_no_norm""", (material_id, material_id, warehouse_id, warehouse_id, status, status))
    return {"items": [r for r in items if any(keyword.casefold() in str(r[k] or "").casefold() for k in (
        "serial_no", "material_number", "material_name", "warehouse_name", "in_bill_no", "out_bill_no"))]}


@router.post("/inventory/serials/transfer-fix")
def transfer_fix(body: dict):
    from .bills import create_bill, audit_bill
    sn = None
    if body.get("serial_id"):
        sn = get("inv_serial_unit", body["serial_id"])
    elif body.get("serial_no"):
        sn = one("SELECT * FROM inv_serial_unit WHERE serial_no_norm=?", (str(body["serial_no"]).strip().casefold(),))
    if not sn or sn["status"] != "in_stock":
        fail("请指定在库序列号", "SERIAL_UNAVAILABLE")
    dest = body.get("to_warehouse_id") or body.get("in_warehouse_id") or body.get("target_warehouse_id")
    if not dest:
        dest = get("bd_material", sn["material_id"])["default_wh_id"]
    get("bd_warehouse", dest)
    src = sn["warehouse_id"]
    if src == dest:
        fail("调出仓和调入仓必须不同", status=400)
    line = dict(material_id=sn["material_id"], warehouse_id=src, in_warehouse_id=dest,
                serial_nos=[sn["serial_no"]], qty=1, unit_cost=sn["unit_cost"])
    bill = create_bill(dict(bill_type="inv_transfer", bill_date=body.get("bill_date") or period()+"-28",
                            warehouse_id=src, in_warehouse_id=dest, remark="序列号错仓纠正", lines=[line]))
    return audit_bill(bill["id"])


def _active_bom(mid, bom_id=None):
    if not bom_id:
        bom_id = scalar("""SELECT id FROM bd_bom WHERE parent_material_id=? AND audit_status='audited'
            ORDER BY is_default DESC,sys_version DESC,id DESC LIMIT 1""", (mid,))
    if not bom_id:
        return None
    bom = bom_detail(bom_id)
    if bom["parent_material_id"] != mid or bom["audit_status"] != "audited":
        fail("请选用该商品已审核的 BOM 版本", "INVALID_BOM")
    return bom


def _iso_day(raw):
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        fail("请输入有效日期 YYYY-MM-DD", status=400)


@router.post("/production/mrp/run")
def mrp_run(body: dict):
    from .bills import detail
    current = period()
    check_open(current)
    gross_only = bool(body.get("gross_only", not body.get("consider_gross_stock", True)))
    use_safe_stock = bool(body.get("use_safe_stock", body.get("consider_safe_stock", True)))
    use_moq = bool(body.get("use_moq", body.get("apply_moq", True)))
    demands = list(body.get("demands") or body.get("lines") or [])
    if body.get("source_bill_ids"):
        for src_id in body["source_bill_ids"]:
            doc = detail(src_id)
            if doc["audit_status"] != "audited" or doc["close_state"] != "C":
                fail(f"需求源单 [{doc['bill_no']}] 未审核或已关闭", "SOURCE_UNAVAILABLE")
            for line in doc["lines"]:
                if line["line_close_state"] == "H":
                    continue
                rem = abs(line["qty"]) if gross_only else (line["un_in_out_qty"] or 0)
                if rem > 0:
                    demands.append(dict(material_id=line["material_id"], qty=rem,
                                        due_date=body.get("due_date") or current+"-28",
                                        bom_id=line.get("bom_id")))
    if not demands and any(k in body for k in ("material_id", "product_material_id", "parent_material_id")):
        demands = [body]
    if not demands:
        fail("请至少提供一条有效需求来源", status=400)
    requested = defaultdict(float)
    need_by, requested_boms = {}, {}
    for demand in demands:
        mid = demand.get("material_id") or demand.get("product_material_id") or demand.get("parent_material_id")
        material = get("bd_material", mid)
        mid = material["id"]
        requested[mid] += _num(demand.get("qty") or demand.get("demand_qty") or demand.get("gross_qty"),
                               "毛需求", positive=True)
        deadline = _iso_day(demand.get("due_date") or demand.get("demand_date") or body.get("due_date") or current+"-28")
        need_by[mid] = min(deadline, need_by.get(mid, deadline))
        if demand.get("bom_id"):
            requested_boms[mid] = demand["bom_id"]

    # Topological order is essential: a common resistor on the host AND its
    # PCBA is netted once, only after both parents have contributed demand.
    order, stack = [], set()
    materials, boms = {}, {}
    def walk(mid):
        if mid in stack:
            fail("BOM 存在循环引用，无法展开", "BOM_CYCLE")
        if mid in materials:
            return
        stack.add(mid)
        mat = materials[mid] = get("bd_material", mid)
        if mat["is_produce"] or mat["is_outsource"] or mid in requested_boms:
            bom = _active_bom(mid, requested_boms.get(mid))
            if bom:
                boms[mid] = bom
                for line in bom["lines"]:
                    if line["issue_pattern"] != "no_issue":
                        walk(line["child_material_id"])
        stack.remove(mid)
        order.append(mid)

    for mid in requested:
        walk(mid)
    inventories = defaultdict(list)
    for row in _inventory():
        if not row["freeze_reason"] and row["is_costed"]:
            inventories[row["material_id"]].append(row)
    items, depth = [], defaultdict(int)
    for mid in reversed(order):
        gross = qty(requested[mid])
        if not gross:
            continue
        mat, bom = materials[mid], boms.get(mid)
        pools = inventories[mid]
        available = qty(sum(r["augmented_qty"] for r in pools))
        inbound = qty(sum(r["expected_in_qty"] for r in pools))
        outbound = qty(sum(r["expected_out_qty"] for r in pools))
        safety = mat["safe_stock"] if use_safe_stock else 0
        uncovered = qty(max(0, gross + safety + (0 if gross_only else outbound - available - inbound)))
        moq = mat["moq"] or 1
        plan = qty(math.ceil(round(uncovered / moq, 10)) * moq) if use_moq else uncovered
        lead = int(mat["lead_time_days"])
        try:
            release = need_by[mid] - timedelta(days=lead)
        except OverflowError:
            fail("倒排日期超出范围", status=400)
        if mat["is_outsource"] and (not mat["is_produce"] or body.get("prefer_outsource", True)):
            action = "sub_order"
        elif mat["is_produce"]:
            action = "prd_mo"
        else:
            action = "pur_order" if mat["default_supplier_id"] else "pur_req"
        items.append(dict(
            seq=len(items)+1, level=depth[mid], material_id=mid, material_number=mat["number"],
            material_name=mat["name"], unit=mat["base_unit"], gross_qty=gross, available_qty=available,
            on_hand_qty=qty(sum(r["on_hand_qty"] for r in pools)), expected_in_qty=inbound,
            expected_out_qty=outbound, safe_stock=safety, net_qty=uncovered, moq=moq, plan_qty=plan,
            lead_time_days=lead, due_date=need_by[mid].isoformat(), release_date=release.isoformat(),
            bill_type=action, bom_id=bom["id"] if bom else None, supplier_id=mat["default_supplier_id"]))
        if bom and plan:
            y = bom["yield_rate"] or 1
            for line in bom["lines"]:
                if line["issue_pattern"] == "no_issue":
                    continue
                child = line["child_material_id"]
                requirement = line["unit_qty"] * plan / (y / 100 if y > 1 else y)
                requested[child] += loss(requirement, line["scrap_rate"], line["fixed_loss"],
                                         materials[child]["round_issue_up"])
                need_by[child] = min(release, need_by.get(child, release))
                depth[child] = max(depth[child], depth[mid]+1)
    rid = insert("mrp_run_record", dict(period=current, created_at=now(), input_json=body, items_json=items))
    return dict(run_id=rid, items=items)


@router.post("/production/mrp/{run_id}/release")
def mrp_release(run_id: int, body: dict = Body(default={})):
    from .bills import create_bill
    record = get("mrp_run_record", run_id)
    check_open(record["period"])
    selected = body.get("material_ids")
    released = record["released_json"]
    done = {r["material_id"] for r in released}
    bills = []
    for item in record["items_json"]:
        mid, action = item["material_id"], item["bill_type"]
        if not item["plan_qty"] or mid in done or (selected is not None and mid not in selected):
            continue
        mat = get("bd_material", mid)
        if item.get("bom_id"):
            _active_bom(mid, item["bom_id"])
        supplier = None if action == "prd_mo" else item["supplier_id"]
        if action == "sub_order":
            supplier = body.get("sub_supplier_id") or supplier
        p = 0 if action == "prd_mo" else mat["outsource_price"] if action == "sub_order" else mat["purchase_price"]
        # The suggested date may precede the opening period. Use the run's
        # period for the actual bill and retain the original dates on it.
        day = item["release_date"]
        if day[:7] != record["period"]:
            day = record["period"]+"-01"
        bill = create_bill(dict(
            bill_type=action, partner_id=supplier, warehouse_id=mat["default_wh_id"],
            bill_date=body.get("bill_date") or day, remark=f"MRP 运算 #{run_id} 投放",
            extra_json=dict(mrp_run_id=run_id, due_date=item["due_date"], release_date=item["release_date"]),
            lines=[dict(material_id=mid, qty=item["plan_qty"], bom_id=item["bom_id"], price_excl=p,
                        warehouse_id=mat["default_wh_id"], tax_rate=mat["tax_rate"])]))
        bills.append(bill)
        released.append(dict(material_id=mid, bill_id=bill["id"]))
    if not bills:
        fail("本次运算没有可投放的剩余计划", "NO_PENDING_PLAN")
    update("mrp_run_record", run_id, {"released_json": released})
    return dict(run_id=run_id, bills=bills, released_count=len(bills))


@router.post("/production/ecn/{bill_id}/apply")
def apply_ecn(bill_id: int, body: dict = Body(default={})):
    from .bills import build_materials
    header = get("erp_bill_header", bill_id)
    if header["bill_type"] != "eng_ecn" or header["audit_status"] != "audited" or header["close_state"] != "C":
        fail("仅可执行已审核未关闭的工程变更单")
    check_open(header["period"])
    extra = header["extra_json"] or {}
    params = extra | body
    product = one("SELECT * FROM erp_bill_line WHERE bill_id=? ORDER BY seq LIMIT 1", (bill_id,)) or {}
    mid = params.get("parent_material_id") or product.get("material_id")
    prior_id = params.get("old_bom_id") or params.get("bom_id") or product.get("bom_id")
    if prior_id:
        prior = bom_detail(prior_id)
        mid = prior["parent_material_id"]
    else:
        prior = _active_bom(mid)
    if not prior:
        fail("该产品没有可供升版的 BOM")
    target_id = params.get("new_bom_id") or params.get("target_bom_id")
    if target_id:
        target = bom_detail(target_id)
        if target["parent_material_id"] != mid:
            fail("新旧 BOM 的母件不一致")
    else:
        if extra.get("applied"):
            fail("工程变更已执行，不能重复升版")
        version = scalar("SELECT MAX(sys_version)+1 FROM bd_bom WHERE parent_material_id=?", (mid,))
        target = _save_bom(dict(
            parent_material_id=mid, bom_number=params.get("new_bom_number") or f"{header['bill_no']}-V{version}",
            version_label=params.get("new_version_label") or params.get("new_version") or f"V{version}.0",
            sys_version=version, is_default=True, yield_rate=params.get("yield_rate", prior["yield_rate"]),
            lines=params.get("new_lines") or params.get("lines") or prior["lines"], remark=header["bill_no"]))
    target_id = target["id"]
    update("bd_bom", target_id, {"is_default": True})
    target = audit_bom(target_id)
    synced = []
    if params.get("sync_open_orders") or params.get("sync_work_orders") or params.get("sync_unfinished"):
        products = rows("""SELECT l.id,l.bill_id,h.period FROM erp_bill_line l
            JOIN erp_bill_header h ON h.id=l.bill_id
            WHERE h.bill_type IN ('prd_mo','sub_order') AND h.close_state='C'
              AND l.material_id=? AND l.un_in_out_qty>0 AND coalesce(l.bom_id,0)<>?""", (mid, target_id))
        for line in products:
            check_open(line["period"])
            update("erp_bill_line", line["id"], {"bom_id": target_id, "bom_version": target["version_label"]})
            if line["bill_id"] not in synced:
                synced.append(line["bill_id"])
        for order_id in synced:
            build_materials(order_id)
    extra.update(applied=True, applied_at=now(), old_bom_id=prior["id"], new_bom_id=target_id)
    update("erp_bill_header", bill_id, dict(extra_json=extra, exec_status="已执行", updated_at=now()))
    return dict(bill_id=bill_id, bom=target, new_bom_id=target_id, synced_count=len(synced), synced_bill_ids=synced)


_STRATEGIES = {
    "unissued": ("1", "plan", "remaining", "plan_unissued", "按计划未发量"),
    "sets": ("2", "kit", "by_sets", "kit_sets", "按产品套数齐套"),
    "pack": ("3", "package", "pack_round", "min_pack", "按最小包装取整"),
    "available": ("4", "stock", "available_cap", "stock_cap", "按可用库存上限截断"),
    "direct": ("5", "direct_only", "exclude_backflush", "剔除倒冲件仅发直领件"),
}


@router.post("/subcontract/kitting-calc")
def kitting_calc(body: dict):
    from .bills import detail
    requested = str(body.get("strategy", "unissued"))
    strategy = next((k for k, names in _STRATEGIES.items() if requested == k or requested in names), None)
    if not strategy:
        fail("发料策略无效", status=400)
    ids = body.get("order_ids") or body.get("bill_ids") or body.get("work_order_ids")
    if not ids:
        selected = body.get("order_id") or body.get("bill_id") or body.get("work_order_id")
        ids = [selected] if selected else [h["id"] for h in rows("""SELECT id FROM erp_bill_header
            WHERE bill_type='sub_order' AND audit_status='audited' AND close_state='C'
            AND period=? ORDER BY bill_date,id""", (body.get("period") or period(),))]
    available = {(r["warehouse_id"], r["material_id"]): max(0, r["augmented_qty"]) for r in _inventory()}
    # A draft takes up a source allowance. The order's issued column, on the
    # other hand, records only audited movements. Avoid offering the same kit twice.
    drafts = defaultdict(float)
    for line in rows("""SELECT l.qty,l.extra_json FROM erp_bill_line l JOIN erp_bill_header h
            ON l.bill_id=h.id WHERE h.bill_type='sub_issue' AND h.audit_status='unaudited'"""):
        drafts[(line["extra_json"] or {}).get("work_material_id")] += line["qty"]
    items = []
    for order_id in dict.fromkeys(ids):
        order = detail(order_id)
        if order["bill_type"] != "sub_order" or order["audit_status"] != "audited" or order["close_state"] != "C":
            fail("仅可为已审核未关闭的委外加工单计算齐套")
        products = {line["id"]: line for line in order["lines"]}
        for wm in order["work_materials"]:
            if wm["line_close_state"] == "H" or (strategy == "direct" and wm["issue_pattern"] != "direct"):
                continue
            product = products[wm["product_line_id"]]
            if product["un_in_out_qty"] <= 0:
                continue
            mat = get("bd_material", wm["material_id"])
            whid = body.get("warehouse_id") or wm["warehouse_id"] or mat["default_wh_id"]
            key = (whid, mat["id"])
            remaining = max(0, qty(wm["unissued_qty"] - drafts[wm["id"]]))
            supply = available.get(key, 0)
            suggested = remaining
            if strategy == "sets":
                sets = _num(body.get("sets", body.get("set_qty", body.get("kit_qty", product["un_in_out_qty"]))),
                            "套数", positive=True)
                needed = loss(wm["unit_qty"] * min(sets, product["un_in_out_qty"]),
                              wm["scrap_rate"], wm["fixed_loss"], mat["round_issue_up"])
                suggested = min(remaining, needed)
            elif strategy == "pack":
                pack = _num(body.get("pack_size", body.get("pack_qty", mat["conversion_rate"])),
                            "最小包装量", positive=True)
                suggested = qty(math.ceil(round(remaining / pack, 10)) * pack)
            elif strategy == "available":
                suggested = min(remaining, supply)
            available[key] = max(0, qty(supply - suggested))
            items.append(dict(wm, order_id=order_id, order_no=order["bill_no"], work_material_id=wm["id"],
                              warehouse_id=whid, warehouse_name=scalar("SELECT name FROM bd_warehouse WHERE id=?", (whid,)),
                              partner_id=order["partner_id"], available_qty=supply, issue_qty=suggested,
                              draft_qty=drafts[wm["id"]], suggested_qty=suggested,
                              shortage_qty=max(0, qty((remaining if strategy == "available" else suggested) - supply))))
    return dict(strategy=strategy, items=items, total_qty=qty(sum(r["issue_qty"] for r in items)))


@router.post("/subcontract/kitting-issue")
def kitting_issue(body: dict):
    from .bills import create_bill, audit_bill
    requested = body.get("items") or body.get("lines") or []
    if requested:
        selected = {}
        source = []
        for item in requested:
            wid = item.get("work_material_id") or item.get("id")
            if not wid or wid in selected:
                fail("请指定唯一的用料明细行", status=400)
            work = get("subm_work_order_material", wid)
            source.append(work["bill_id"])
            selected[wid] = item
        body = body | {"order_ids": source}
    plan = kitting_calc(body)
    grouped = defaultdict(list)
    for r in plan["items"]:
        if requested and r["id"] not in selected:
            continue
        values = selected[r["id"]] if requested else {}
        amount = _num(values.get("issue_qty", values.get("qty", r["issue_qty"])))
        if amount > r["issue_qty"] + 1e-6:
            fail("发料数量超过当前策略建议，请重新计算齐套", "KITTING_STALE")
        if amount:
            grouped[r["partner_id"]].append(dict(
                material_id=r["material_id"], qty=amount, warehouse_id=r["warehouse_id"],
                src_bill_id=r["order_id"], src_line_id=r["product_line_id"],
                serial_nos=values.get("serial_nos") or [], lot_no=values.get("lot_no"),
                extra_json={"work_material_id": r["work_material_id"]}))
    bills = []
    if not grouped:
        fail("当前没有可发用料，请检查工单与可用库存", "NO_ISSUE_QTY")
    for supplier_id, lines in grouped.items():
        bill = create_bill(dict(
            bill_type="sub_issue", partner_id=supplier_id, bill_date=body.get("bill_date") or period()+"-28",
            warehouse_id=lines[0]["warehouse_id"], lines=lines, remark="委外发料工作台合并发料"))
        bills.append(audit_bill(bill["id"]) if body.get("auto_audit") else bill)
    return dict(bills=bills, items=bills, bill_ids=[b["id"] for b in bills])


@router.get("/quality/analytics")
def quality_analytics(period: str = ""):
    labels = {"qms_iqc": "来料质检", "qms_sub_qc": "委外质检", "qms_fqc": "生产质检"}
    items = []
    for kind, label in labels.items():
        batches = defaultdict(list)
        lines = rows("""SELECT l.*, h.extra_json header_json FROM erp_bill_header h
            JOIN erp_bill_line l ON l.bill_id=h.id
            WHERE h.audit_status='audited' AND h.bill_type=? AND (?='' OR h.period=?)""", (kind, period, period))
        for line in lines:
            batches[line["bill_id"]].append(line)
        passed = sum(all(r["qualify_qty"] >= r["qty"] and not r["reject_qty"] for r in group)
                     for group in batches.values())
        totals = {key: qty(sum(r[key] for r in lines)) for key in (
            "qty", "qualify_qty", "reject_qty", "rework_qty", "scrap_qty")}
        concession = material_loss = process_loss = 0
        for r in lines:
            flags = (r["header_json"] or {}) | (r["extra_json"] or {})
            disposition = flags.get("disposition", "")
            concession += flags.get("concession_qty", r["reject_qty"] if disposition in ("concession", "让步接收") else 0)
            is_process = flags.get("scrap_type", disposition) in ("process", "process_scrap", "工废")
            material_loss += flags.get("material_scrap_qty", 0 if is_process else r["scrap_qty"])
            process_loss += flags.get("process_scrap_qty", r["scrap_qty"] if is_process else 0)
        items.append(dict(
            bill_type=kind, label=label, batch_count=len(batches), pass_count=passed,
            pass_rate=qty(passed / len(batches)) if batches else None, **totals, concession_qty=qty(concession),
            material_scrap_qty=qty(material_loss), process_scrap_qty=qty(process_loss)))
    return {"items": items, "batch_count": sum(r["batch_count"] for r in items)}

