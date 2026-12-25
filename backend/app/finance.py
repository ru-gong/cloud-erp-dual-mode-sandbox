"""往来核销、凭证、四域对账及双阶段封账。所有操作与业务单据共用请求事务。"""
from calendar import monthrange
from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
from uuid import uuid4

from fastapi import APIRouter, Body
from .common import (
    check_open, execute, fail, get, insert, money, now, one, param,
    period as current_period, rows, scalar, strict, update,
)

router = APIRouter()

AP = {"ap_invoice", "ap_red_invoice", "sub_fee", "sub_fee_return",
      "ap_payment", "ap_refund", "pur_inbound", "pur_return", "sub_inbound", "sub_return"}
AR = {"ar_invoice", "ar_red_invoice", "ar_receipt", "ar_refund", "sal_outbound", "sal_return"}
CASH = {"ap_payment", "ar_receipt", "ap_refund", "ar_refund"}
ESTIMATES = {"pur_inbound", "pur_return", "sub_inbound", "sub_return"}
RED = {"ap_red_invoice", "ar_red_invoice", "pur_return", "sal_return",
       "prd_return_mat", "sub_return_mat", "sub_return", "sub_fee_return", "ap_refund", "ar_refund"}


def _period(value=None):
    p = value or current_period()
    if not scalar("SELECT 1 FROM sys_periods WHERE period=?", (p,)):
        fail("会计期间未启用", status=400)
    return p


def _end(p):
    return f"{p}-{monthrange(*map(int, p.split('-')))[1]}"


def _side(side):
    side = side.upper()
    if side not in ("AP", "AR"):
        fail("请选择 AP 或 AR", status=400)
    return side


def _party(h):
    return h["settle_partner_id"] or h["partner_id"]


def _signed(h, field="total_amount_incl"):
    """正数表示待收或待付，红字与资金单冲减对应往来。"""
    if h["bill_type"] in RED | {"ar_receipt", "ap_payment"}:
        return abs(h[field]) * (1 if h["bill_type"] in {"ar_refund", "ap_refund"} else -1)
    return h[field]


def _open(h):
    value = abs(h["unsettled_amount"])
    if h["bill_type"] in ESTIMATES | {"sal_outbound", "sal_return"}:
        # 收货转开票部分已经由发票列示，不应重复出现在候选金额中。
        invoiced = scalar("""SELECT SUM(ABS(l.qty)) FROM erp_bill_line l
             JOIN erp_bill_header b ON b.id=l.bill_id WHERE l.src_bill_id=?
             AND b.bill_type IN ('ap_invoice','ap_red_invoice','ar_invoice','ar_red_invoice')
             AND b.audit_status='audited'""", (h["id"],), 0)
        if h["total_qty"]:
            value = max(0, value - abs(h["total_amount_incl"] * invoiced / h["total_qty"]))
    return money(-value if _signed(h) < 0 else value)


def _accrual(h):
    """逐行追溯发票对应收货金额，按本次开票数量分摊原价和税额。"""
    if not h["bill_type"].endswith("invoice"):
        return 0, 0
    sources = rows("""SELECT i.qty invoiced_qty, s.qty, s.all_amount, s.tax_amount, b.bill_type
                      FROM erp_bill_line i JOIN erp_bill_line s ON s.id=i.src_line_id
                      JOIN erp_bill_header b ON b.id=s.bill_id WHERE i.bill_id=?""", (h["id"],))
    total = tax = 0
    for src in sources:
        if src["bill_type"] in ESTIMATES | {"sal_outbound", "sal_return"} and src["qty"]:
            ratio = min(1, abs(src["invoiced_qty"]/src["qty"]))
            total += money(abs(src["all_amount"]) * ratio)
            tax += money(abs(src["tax_amount"]) * ratio)
    return money(total), money(tax)


def _movement(h):
    """开票前已入账的收发货只增加发票与暂估的差额。"""
    total, _ = _accrual(h)
    return money(_signed(h) - (-total if h["bill_type"] in RED else total))


def _post(h, sign):
    t, pid = h["bill_type"], _party(h)
    value = _movement(h)
    if pid:
        table, balance = ("bd_supplier", "ap_balance") if t in AP else ("bd_customer", "ar_balance")
        execute(f"UPDATE {table} SET {balance}=ROUND({balance}+?,2) WHERE id=?", (money(value * sign), pid))
    if t in CASH:
        account = h["extra_json"].get("account_code") or "1002"
        if account not in ("1001", "1002"):
            fail("资金科目必须是库存现金或银行存款")
        if sign > 0:
            incoming = t in {"ar_receipt", "ap_refund"}
            amount = abs(h["total_amount_incl"])
            insert("cash_journal", dict(period=h["period"], journal_date=h["bill_date"], account_code=account,
                    source_bill_id=h["id"], source_bill_no=h["bill_no"], summary=h["remark"] or h["bill_no"],
                    debit_amount=amount if incoming else 0, credit_amount=0 if incoming else amount,
                    balance_amount=0))
        else:
            execute("DELETE FROM cash_journal WHERE source_bill_id=?", (h["id"],))
        execute("""WITH running AS (
                   SELECT id, SUM(debit_amount-credit_amount) OVER (ORDER BY journal_date,id) AS balance
                   FROM cash_journal WHERE account_code=?)
                   UPDATE cash_journal SET balance_amount=ROUND((SELECT balance FROM running
                   WHERE running.id=cash_journal.id),2) WHERE account_code=?""", (account, account))


def _settle(h, signed_amount):
    amount = money(abs(h["settled_amount"]) + signed_amount)
    left = money(abs(h["total_amount_incl"]) - amount)
    if min(amount, left) < 0:
        fail(f"单据 [{h['bill_no']}] 核销金额越界", "VERIFY_EXCEEDED")
    direction = -1 if h["total_amount_incl"] < 0 else 1
    status = ("未" if not amount else "部分" if left else "已") + ("付款" if h["bill_type"] in AP else "收款")
    update("erp_bill_header", h["id"], dict(settled_amount=amount*direction, unsettled_amount=left*direction,
                                          pay_status=status, updated_at=now()))


def _verify_post(h, reverse=False):
    side = "AP" if h["bill_type"] == "ap_verify" else "AR"
    if reverse:
        for item in rows("SELECT * FROM arap_verify_item WHERE verify_bill_id=?", (h["id"],)):
            _settle(get("erp_bill_header", item["target_bill_id"]), -abs(item["verify_amount"]))
        execute("DELETE FROM arap_verify_item WHERE verify_bill_id=?", (h["id"],))
        execute("DELETE FROM botp_link WHERE dst_bill_id=? AND link_kind='verify'", (h["id"],))
        return
    allocations = h["extra_json"].get("allocations", [])
    if len(allocations) < 2 or money(sum(a["verify_amount"] for a in allocations)):
        fail("请选择可对冲的正负往来或资金单，分配净额必须为零", "VERIFY_UNBALANCED")
    sources = {}
    for a in allocations:
        src = get("erp_bill_header", a["bill_id"])
        if (src["id"] in sources or src["bill_type"] not in (AP if side == "AP" else AR)
                or src["audit_status"] != "audited" or _party(src) != _party(h)
                or a["verify_amount"] * _open(src) <= 0 or abs(a["verify_amount"]) > abs(_open(src))
                or src["period"] > h["period"] or src["currency"] != h["currency"]):
            fail(f"核销源单 [{src['bill_no']}] 重复、未审核、期间或往来方向不匹配")
        sources[src["id"]] = src
    funds = [i for i, src in sources.items() if src["bill_type"] in CASH]
    if len(funds) == len(sources):
        fail("不能只核销收付款单")
    for a in allocations:
        src, amount = sources[a["bill_id"]], a["verify_amount"]
        _settle(src, abs(amount))
        insert("arap_verify_item", dict(verify_bill_id=h["id"], side=side, partner_id=_party(h),
               target_bill_id=src["id"], fund_bill_id=funds[0] if len(funds) == 1 else None,
               verify_amount=amount, discount_amount=0, is_zero_cash_offset=not funds, created_at=now()))
        insert("botp_link", dict(src_bill_id=src["id"], src_bill_type=src["bill_type"], src_bill_no=src["bill_no"],
               dst_bill_id=h["id"], dst_bill_type=h["bill_type"], dst_bill_no=h["bill_no"],
               linked_amount=amount, linked_qty=0, link_kind="verify", active=True))


def on_audit(bill: dict, reverse=False):
    if bill["bill_type"] in ("ap_verify", "ar_verify"):
        _verify_post(bill, reverse)
    elif bill["bill_type"] in AP | AR:
        _post(bill, -1 if reverse else 1)


@router.get("/arap/open-items")
def open_items(side: str = "AP", partner_id: int | None = None):
    from .bills import summary
    allowed = AP if _side(side) == "AP" else AR
    items = []
    for h in rows("""SELECT * FROM erp_bill_header WHERE audit_status='audited'
                    AND ABS(unsettled_amount)>0.004 ORDER BY bill_date,id"""):
        if h["bill_type"] not in allowed or (partner_id and _party(h) != partner_id):
            continue
        if not _open(h):
            continue
        items.append({**summary(h), "bill_id": h["id"], "open_amount": _open(h),
                      "is_fund": h["bill_type"] in CASH})
    return {"items": items, "total": money(sum(i["open_amount"] for i in items))}


@router.post("/arap/verify")
def verify(body: dict):
    from .bills import detail
    side = _side(body.get("side", "AP"))
    p = _period(body.get("period") or (body.get("bill_date") or "")[:7])
    check_open(p)
    selected = list(body.get("items") or body.get("allocations") or body.get("bill_ids")
                    or body.get("target_bill_ids") or body.get("target_ids") or [])
    selected += body.get("fund_bill_ids") or []
    if body.get("fund_bill_id"):
        selected.append(body["fund_bill_id"])
    if len(selected) < 2:
        fail("核销至少需要两张源单")
    allocations, funds, accounts = [], [], set()
    party = body.get("partner_id")
    for selection in selected:
        a = selection if isinstance(selection, dict) else {"bill_id": selection}
        src = get("erp_bill_header", a.get("bill_id") or a.get("target_bill_id") or a.get("id"))
        party = party or _party(src)
        amt = abs(money(a.get("verify_amount", a.get("amount", _open(src)))))
        if src["bill_type"] in CASH:
            funds.append(src["id"])
        else:
            accounts.add("2202.01" if src["bill_type"] in ESTIMATES else "2202.02" if side == "AP" else "1122")
        allocations.append(dict(bill_id=src["id"], verify_amount=amt if _open(src) > 0 else -amt))
    if not party:
        fail("核销需要指定结算往来单位")
    if not funds and len(accounts) != 1:
        fail("零实付对冲需选择同一往来科目的正负单据", "OFFSET_ACCOUNT_MISMATCH", "M-08")
    exempt = not funds and strict()
    extra = dict(allocations=allocations, is_zero_cash_offset=not funds, voucher_exempt=exempt)
    amount = money(abs(sum(a["verify_amount"] for a in allocations if a["bill_id"] in funds)))
    day = body.get("bill_date") or _end(p)
    try:
        day = date.fromisoformat(day).isoformat()
    except (TypeError, ValueError):
        fail("核销日期无效", status=400)
    if day[:7] != p:
        fail("核销日期与核销期间不符")
    bid = insert("erp_bill_header", dict(bill_type=f"{side.lower()}_verify",
                 bill_no=body.get("bill_no") or f"{side}-HX-{uuid4().hex[:10].upper()}",
                 bill_date=day, period=p, partner_type="supplier" if side == "AP" else "customer",
                 partner_id=party, settle_partner_id=party, audit_status="audited", total_amount_excl=amount,
                 total_amount_incl=amount, settled_amount=amount, pay_status="已核销", extra_json=extra,
                 remark="正负对冲，免资金凭证" if exempt else "往来核销", created_at=now(), updated_at=now()))
    _verify_post(get("erp_bill_header", bid))
    result = detail(bid)
    return {**result, **extra, "verify_bill_id": bid, "bill_id": bid, "bill": result}


@router.get("/arap/aging")
def aging(side: str = "AP", partner_id: int | None = None, as_of: str | None = None):
    day = date.fromisoformat(as_of or _end(current_period()))
    grouped = {}
    for item in open_items(side, partner_id)["items"]:
        days = (day - date.fromisoformat(item["bill_date"])).days
        if days < 0:
            continue
        key = item["partner_id"]
        row = grouped.setdefault(key, dict(partner_id=key, partner_name=item["partner_name"],
                  days_0_30=0, days_31_60=0, days_61_90=0, days_over_90=0, total=0))
        bucket = "days_0_30" if days <= 30 else "days_31_60" if days <= 60 else "days_61_90" if days <= 90 else "days_over_90"
        row[bucket] = money(row[bucket] + item["open_amount"])
        row["total"] = money(row["total"] + item["open_amount"])
    return {"items": list(grouped.values()), "as_of": day}


@router.get("/arap/cash-journal")
def cash_journal(period: str | None = None, account_code: str | None = None):
    return {"items": rows("""SELECT * FROM cash_journal WHERE period=? AND (? IS NULL OR account_code=?)
                          ORDER BY journal_date,id""", (_period(period), account_code, account_code))}


# 模板按一借一贷拆分，来源金额字段参与实际制证。销售出库同时生成收入凭证和成本凭证。
_PURCHASE = [("1403", "2202.01", "amount_excl"), ("2221.01.01", "2202.01", "tax")]
_SALES = [("1122", "6001", "amount_excl"), ("1122", "2221.01.02", "tax")]
_SUB = [("1405", "1408", "consumed"), ("1405", "2202.01", "amount_excl"),
        ("2221.01.01", "2202.01", "tax")]
_TEMPLATES = {
    "pur_inbound": _PURCHASE, "pur_return": _PURCHASE,
    "ap_invoice": [("1403", "2202.02", "amount_excl"), ("2221.01.01", "2202.02", "tax")],
    "ar_invoice": _SALES, "sal_outbound": _SALES, "sal_return": _SALES,
    "sub_issue": [("1408", "1403", "cost")], "sub_inbound": _SUB, "sub_return": _SUB,
    "sub_fee": [("1408", "2202.02", "amount_excl"), ("2221.01.01", "2202.02", "tax")],
    "sub_scrap": [("6602", "1408", "cost")],
    "prd_issue": [("5001", "1403", "cost")], "prd_inbound": [("1405", "5001", "cost")],
    "inv_cost_adjust": [("1403", "2202.01", "cost")],
    "inv_other_in": [("1403", "6602", "cost")], "inv_other_out": [("6602", "1403", "cost")],
    "inv_count_gain": [("1403", "6602", "cost")], "inv_count_loss": [("6602", "1403", "cost")],
    "ap_payment": [("1123", "1002", "amount_incl")], "ar_receipt": [("1002", "2203", "amount_incl")],
    "ap_verify": [("2202.02", "1123", "amount_incl")], "ar_verify": [("2203", "1122", "amount_incl")],
}
for _normal, _reverse in (("sub_issue", "sub_return_mat"), ("prd_issue", "prd_return_mat"),
                          ("ap_invoice", "ap_red_invoice"), ("ar_invoice", "ar_red_invoice"),
                          ("sub_fee", "sub_fee_return"), ("ap_payment", "ap_refund"),
                          ("ar_receipt", "ar_refund")):
    _TEMPLATES[_reverse] = _TEMPLATES[_normal]


def seed_templates():
    from .bills import META
    if not scalar("SELECT 1 FROM gl_account WHERE code='5001'"):
        insert("gl_account", dict(code="5001", name="生产成本", category="成本", balance_dir="debit"))
    for typ, specs in _TEMPLATES.items():
        insert("gl_voucher_template", dict(template_code=f"GL-{typ.upper()}", name=META[typ]["label"] + "制证",
               bill_type=typ, match_condition="已审核且未制证",
               lines_spec_json=[dict(debit_account=d, credit_account=c, amount_field=k) for d, c, k in specs]))


@router.get("/gl/templates")
def templates():
    return {"items": rows("SELECT * FROM gl_voucher_template ORDER BY template_code")}


@router.get("/gl/pending-bills")
def pending_bills(period: str | None = None):
    from .bills import summary
    return {"items": [summary(h) for h in rows("""SELECT * FROM erp_bill_header
        WHERE period=? AND audit_status='audited' AND voucher_id IS NULL
        AND bill_type IN (SELECT bill_type FROM gl_voucher_template) ORDER BY bill_date,id""", (_period(period),))
        if not h["extra_json"].get("voucher_exempt")]}


def _entries(h):
    typ = h["bill_type"]
    template = one("SELECT * FROM gl_voucher_template WHERE bill_type=?", (typ,))
    if not template:
        fail(f"单据 [{h['bill_no']}] 未配置凭证模板")
    lines = rows("SELECT * FROM erp_bill_line WHERE bill_id=? ORDER BY seq", (h["id"],))
    cost = money(sum(line["cost_amount"] for line in lines))
    if typ == "inv_cost_adjust" and not cost:
        cost = h["total_amount_excl"]
    base = abs(h["total_amount_excl"])
    fields = dict(cost=abs(cost), consumed=max(0, money(abs(cost) - base)), amount_excl=base,
                  tax=abs(h["total_tax"]), amount_incl=abs(h["total_amount_incl"]))
    specs = template["lines_spec_json"]
    if typ in {"ap_verify", "ar_verify"} and not h["extra_json"].get("is_zero_cash_offset"):
        # 实付款先记预付，核销时转回实际暂估或正式应付，避免再次扣减银行存款。
        by_account = defaultdict(float)
        for item in rows("""SELECT v.verify_amount,b.bill_type FROM arap_verify_item v
                           JOIN erp_bill_header b ON b.id=v.target_bill_id WHERE v.verify_bill_id=?""", (h["id"],)):
            if item["bill_type"] not in CASH:
                account = "2202.01" if item["bill_type"] in ESTIMATES else "2202.02" if typ=="ap_verify" else "1122"
                by_account[account] += item["verify_amount"]
        specs = []
        for account, value in by_account.items():
            fields[account] = money(value)
            d, c = (account, "1123") if typ == "ap_verify" else ("2203", account)
            specs.append(dict(debit_account=d, credit_account=c, amount_field=account))
    # 按原暂估金额转正式应付。未税补差跟随成本计算表四态分配，增值税差额单列。
    accrued, accrued_tax = _accrual(h)
    if typ in {"ap_invoice", "ap_red_invoice"} and accrued:
        fields["estimate"] = accrued
        fields["tax_delta"] = money(fields["tax"] - accrued_tax)
        specs = [dict(debit_account="2202.01", credit_account="2202.02", amount_field="estimate"),
                 dict(debit_account="2221.01.01", credit_account="2202.02", amount_field="tax_delta")]
        allocation = defaultdict(float)
        if strict():
            for row in rows("""SELECT split_json FROM inv_cost_ledger WHERE bill_id=? AND line_id IN
                         (SELECT id FROM erp_bill_line WHERE bill_id=?)""", (h["id"], h["id"])):
                for code, amount in row["split_json"].items():
                    if code in ("1403", "1408", "1405", "6401"):
                        allocation[code] += -amount if typ in RED else amount
        # 无跨期拆分的部分仍计原材料，包括按分摊比例计算产生的分币差。
        allocation["1403"] += money(base - accrued + accrued_tax - sum(allocation.values()))
        for code, value in allocation.items():
            fields[code] = money(value)
            specs.append(dict(debit_account=code, credit_account="2202.02", amount_field=code))
    result = [[], []]

    def pair(debit, credit, value, group):
        if not value:
            return
        if (typ in RED or (typ == "inv_cost_adjust" and cost < 0)) != (value < 0):
            if strict():
                value = -abs(value)
            else:
                debit, credit, value = credit, debit, abs(value)
        else:
            value = abs(value)
        account = h["extra_json"].get("account_code") or "1002"
        for code, side in ((debit, "debit"), (credit, "credit")):
            group.append({"account_code": account if code == "1002" and typ in CASH else code,
                          side: value, "summary": template["name"] + " " + h["bill_no"], "partner_id": h["partner_id"],
                          "material_id": lines[0]["material_id"] if len(lines) == 1 else None, "warehouse_id": h["warehouse_id"]})

    for spec in specs:
        pair(spec["debit_account"], spec["credit_account"], fields[spec["amount_field"]], result[0])
    if typ in ("sal_outbound", "sal_return"):
        pair("6401", "1405", fields["cost"], result[1])
    return [group for group in result if group] or [[]]


def _voucher(v):
    from .bills import META
    result = dict(v)
    sources = rows("""SELECT b.id bill_id,b.bill_no,b.bill_type FROM gl_voucher_source s
                    JOIN erp_bill_header b ON b.id=s.bill_id WHERE s.voucher_id=?""", (v["id"],))
    result["source_bills"] = [dict(s, bill_type_label=META[s["bill_type"]]["label"]) for s in sources]
    result["lines"] = rows("""SELECT l.*,m.number material_number FROM gl_voucher_line l
                             LEFT JOIN bd_material m ON m.id=l.material_id
                             WHERE l.voucher_id=? ORDER BY l.seq""", (v["id"],))
    party_table = "bd_customer" if sources and sources[0]["bill_type"] in AR else "bd_supplier"
    for line in result["lines"]:
        if line["partner_id"]:
            line["partner_name"] = scalar(f"SELECT name FROM {party_table} WHERE id=?", (line["partner_id"],))
        # 实测账套保存原版蓝字底稿。严谨模式统一以同向红字展示和计算，原始底稿不变。
        if strict() and v["is_reversal"] and not line["is_red_negative"]:
            line.update(debit=-line["credit"], credit=-line["debit"], is_red_negative=True, is_red_storno=True)
    result["total_debit"] = money(sum(l["debit"] for l in result["lines"]))
    result["total_credit"] = money(sum(l["credit"] for l in result["lines"]))
    return result


def _number(p):
    return scalar("SELECT coalesce(max(voucher_num),0)+1 FROM gl_voucher WHERE period=?", (p,))


def _save_voucher(p, day, summary, lines, sources=(), vid=None, status="saved", reason=None):
    check_open(p, financial=True)
    if date.fromisoformat(day).isoformat()[:7] != p:
        fail("凭证日期必须在当前会计期间内")
    debit = credit = 0
    entries = []
    for seq, line in enumerate(lines, 1):
        code = line.get("account_code")
        account = scalar("SELECT name FROM gl_account WHERE code=?", (code,))
        if not account:
            fail(f"未找到科目 [{code}]")
        d, c = money(line.get("debit") or 0), money(line.get("credit") or 0)
        if bool(d) == bool(c):
            fail("每行必须且只能填写借方或贷方金额", "VOUCHER_AMOUNT")
        debit += d
        credit += c
        red = min(d, c) < 0
        entries.append(dict(seq=seq, account_code=code, account_name=account, debit=d, credit=c,
                            summary=line.get("summary") or summary, is_red_negative=red, is_red_storno=red,
                            partner_id=line.get("partner_id"), material_id=line.get("material_id"),
                            warehouse_id=line.get("warehouse_id")))
    if not reason and (not entries or money(debit-credit)):
        fail("凭证金额不能为空，借贷必须平衡", "VOUCHER_UNBALANCED")
    old = get("gl_voucher", vid) if vid else None
    num = None if reason else (old and old["voucher_num"]) or _number(p)
    if reason:
        next_temp = scalar("""SELECT coalesce(max(CAST(substr(display_no,4) AS INTEGER)),0)+1
                            FROM gl_voucher WHERE period=? AND status='temp'""", (p,))
        display = f"暂存-{next_temp}"
    else:
        display = f"记-{num}"
    data = dict(period=p, voucher_word="记", voucher_num=num, display_no=display, voucher_date=day,
                status="temp" if reason else status, error_reason=reason, total_debit=money(debit),
                total_credit=money(credit), source_summary=summary, is_reversal=False)
    if old:
        execute("DELETE FROM gl_voucher_line WHERE voucher_id=?", (vid,))
        update("gl_voucher", vid, data)
    else:
        vid = insert("gl_voucher", {**data, "created_at": now()})
    for line in entries:
        insert("gl_voucher_line", dict(line, voucher_id=vid))
    for h in sources:
        insert("gl_voucher_source", dict(voucher_id=vid, bill_id=h["id"]))
        execute("""UPDATE erp_bill_header SET voucher_id=?,voucher_no=?,is_cost_locked=1
                  WHERE id=? AND (voucher_id IS NULL OR voucher_id=?)""", (vid, display, h["id"], vid))
        execute("UPDATE cash_journal SET voucher_id=? WHERE source_bill_id=?", (vid, h["id"]))
    if old:
        execute("UPDATE erp_bill_header SET voucher_no=? WHERE voucher_id=?", (display, vid))
    return _voucher(get("gl_voucher", vid))


@router.post("/gl/generate-vouchers")
def generate(body: dict):
    ids = body.get("bill_ids") or ([body["bill_id"]] if body.get("bill_id") else [])
    if not ids or len(ids) != len(set(ids)):
        fail("请勾选未制证的业务单据，不能重复选择")
    combined = body.get("merge") or body.get("merge_by_type") or body.get("combine")
    groups, created, exempt = {}, [], []
    for i in ids:
        h = get("erp_bill_header", i)
        p, t = h["period"], h["bill_type"]
        check_open(p, financial=True)
        if h["audit_status"] != "audited" or h["voucher_id"] or (body.get("period") and body["period"] != p):
            fail(f"单据 [{h['bill_no']}] 未审核、已制证或期间不符")
        offset = t.endswith("_verify") and h["extra_json"].get("is_zero_cash_offset")
        if offset and strict():
            exempt.append(i)
            update("erp_bill_header", i, {"extra_json": dict(h["extra_json"], voucher_exempt=True)})
            continue
        for index, entries in enumerate(_entries(h)):
            if not entries:
                reason = "零实付核销无资金行，0 元凭证无法保存" if offset else "缺少成本或金额，请补正凭证分录"
                created.append(_save_voucher(p, h["bill_date"], h["bill_no"], [], [h], reason=reason))
            else:
                sources, lines = groups.setdefault((p, t if combined else i, index), ([], []))
                sources.append(h)
                lines.extend(entries)
    for (p, _, _), (sources, lines) in groups.items():
        created.append(_save_voucher(p, max(h["bill_date"] for h in sources),
                      "、".join(h["bill_no"] for h in sources), lines, sources))
    failed = sum(v["status"] == "temp" for v in created)
    return dict(vouchers=created, items=created, exempt_bill_ids=exempt, exempt_count=len(exempt),
                temp_count=failed, success_count=len(created) - failed, generated_count=len(created))


@router.get("/gl/vouchers")
def vouchers(period: str | None = None, status: str | None = None):
    return {"items": [_voucher(v) for v in rows("""SELECT * FROM gl_voucher WHERE period=?
        AND (? IS NULL OR status=?) ORDER BY id""", (_period(period), status or None, status or None))]}


def _unlocked(vid):
    v = get("gl_voucher", vid)
    check_open(v["period"], financial=True)
    if v["status"] == "audited":
        fail("凭证已审核，不可直接修改或删除", "VOUCHER_AUDITED")
    return v


@router.put("/gl/vouchers/{vid}")
def edit_voucher(vid: int, body: dict):
    v = _unlocked(vid)
    if v["status"] == "temp" and scalar("""SELECT 1 FROM gl_voucher_source s JOIN arap_verify_item a
        ON a.verify_bill_id=s.bill_id WHERE s.voucher_id=? AND a.is_zero_cash_offset=1""", (vid,)):
        fail("零实付核销单缺少资金行，补录科目仍无法保存", "ZERO_CASH_VOUCHER", "M-08")
    return _save_voucher(v["period"], body.get("voucher_date") or v["voucher_date"],
                         body.get("source_summary") or v["source_summary"], body.get("lines", []), vid=vid)


@router.post("/gl/vouchers/{vid}/audit")
def audit_voucher(vid: int):
    v = _unlocked(vid)
    if v["status"] == "temp":
        fail("暂存凭证需要先补正并保存")
    update("gl_voucher", vid, {"status": "audited"})
    return _voucher(get("gl_voucher", vid))


@router.delete("/gl/vouchers/{vid}")
def delete_voucher(vid: int):
    v = _unlocked(vid)
    sources = rows("SELECT bill_id FROM gl_voucher_source WHERE voucher_id=?", (vid,))
    execute("DELETE FROM gl_voucher_source WHERE voucher_id=?", (vid,))
    execute("DELETE FROM gl_voucher_line WHERE voucher_id=?", (vid,))
    execute("UPDATE cash_journal SET voucher_id=NULL WHERE voucher_id=?", (vid,))
    execute("UPDATE fa_asset_card SET voucher_id=NULL WHERE voucher_id=?", (vid,))
    for src in sources:
        other = one("""SELECT v.* FROM gl_voucher_source s JOIN gl_voucher v ON s.voucher_id=v.id
                       WHERE s.bill_id=? ORDER BY v.id LIMIT 1""", (src["bill_id"],))
        update("erp_bill_header", src["bill_id"], dict(voucher_id=other and other["id"],
               voucher_no=other and other["display_no"], is_cost_locked=bool(other)))
    execute("DELETE FROM gl_voucher WHERE id=?", (vid,))
    if v["source_summary"] == "结转本期损益":
        execute("UPDATE sys_periods SET pl_transferred=0 WHERE period=?", (v["period"],))
    return {"deleted": True, "id": vid}


def _journal(p):
    red = strict()
    lines = rows("""SELECT l.*,v.period,v.voucher_date,v.display_no,v.source_summary,v.is_reversal
                    FROM gl_voucher_line l JOIN gl_voucher v ON v.id=l.voucher_id
                    WHERE v.status!='temp' AND v.period<=? ORDER BY v.voucher_date,v.voucher_num,l.seq""", (p,))
    for line in lines:
        if red and line["is_reversal"] and not line["is_red_negative"]:
            line.update(debit=-line["credit"], credit=-line["debit"], is_red_negative=True, is_red_storno=True)
    return lines


def _totals(lines, p, credit=False):
    opening = debit = credits = 0
    sign = -1 if credit else 1
    for line in lines:
        if line["period"] < p:
            opening += sign * (line["debit"] - line["credit"])
        elif line["period"] == p:
            debit += line["debit"]
            credits += line["credit"]
    return dict(opening=money(opening), debit=money(debit), credit=money(credits),
                closing=money(opening + sign*(debit - credits)))


def _account(lines, *codes):
    return [l for l in lines if l["account_code"] in codes or l["account_code"].split(".")[0] in codes]


@router.get("/gl/trial-balance")
def trial_balance(period: str | None = None):
    p = _period(period)
    lines = _journal(p)
    result = []
    for a in rows("SELECT * FROM gl_account ORDER BY code"):
        totals = _totals(_account(lines, a["code"]), p, a["balance_dir"] == "credit")
        result.append(dict(a, **totals, account_code=a["code"], account_name=a["name"],
                           opening_balance=totals["opening"], closing_balance=totals["closing"]))
    return dict(period=p, items=result, summary=_totals(lines, p),
                inventory=_totals(_account(lines, "1403", "1405", "1408"), p))


@router.get("/gl/detail-ledger")
def detail_ledger(period: str | None = None, account_code: str = "1408"):
    p = _period(period)
    credit = scalar("SELECT balance_dir FROM gl_account WHERE code=?", (account_code,)) == "credit"
    lines = _account(_journal(p), account_code)
    totals = _totals(lines, p, credit)
    balance = totals["opening"]
    items = []
    for line in lines:
        if line["period"] == p:
            balance = money(balance + (-1 if credit else 1) * (line["debit"] - line["credit"]))
            items.append(dict(line, balance=balance, voucher_no=line["display_no"]))
    return dict(period=p, account_code=account_code, items=items, **totals)


_PL = {"6001": "主营业务收入", "6401": "主营业务成本", "6602": "管理费用", "6603": "财务费用"}


def _pl(p, include_transfer=False):
    lines = [l for l in _journal(p) if l["period"] == p and
             (include_transfer or l["source_summary"] != "结转本期损益")]
    return {code: _totals(_account(lines, code), p, code == "6001")["closing"] for code in _PL}


@router.get("/gl/income-statement")
def income_statement(period: str | None = None):
    p = _period(period)
    net = _pl(p)
    profit = money(net["6001"] - net["6401"] - net["6602"] - net["6603"])
    return dict(period=p, revenue=net["6001"], cost=net["6401"], management_expense=net["6602"],
                finance_expense=net["6603"], net_profit=profit,
                items=[dict(account_code=code, name=name, amount=net[code]) for code, name in _PL.items()]
                      + [dict(account_code="", name="净利润", amount=profit)])


def _ap_documents(p):
    inv = full = 0
    for h in rows("SELECT * FROM erp_bill_header WHERE period<=? AND audit_status='audited'", (p,)):
        if h["bill_type"] in AP:
            if h["bill_type"] not in ESTIMATES:
                inv += _signed(h)
            full += _movement(h)
    return money(inv), money(full)


def seed_ap_basis():
    """导入时从累计实测汇总扣除已逐笔录入的单据；后续删单也能保留准确的历史余额。"""
    base = param("ap_baselines", {})
    for p, values in base.items():
        inv, full = _ap_documents(p)
        values["historical_invoiced"] = money(values["invoiced"] - inv)
        values["historical_full"] = money(values["full"] - full)
    execute("UPDATE sys_parameters SET value_json=? WHERE param_key='ap_baselines'", (json.dumps(base),))


def _ap(p):
    base = param("ap_baselines", {}).get(p, {})
    inv, full = _ap_documents(p)
    return money(inv + base.get("historical_invoiced", 0)), money(full + base.get("historical_full", 0))


@router.get("/arap/three-basis-ap")
def ap_bridge(period: str | None = None):
    p = _period(period)
    inv, full = _ap(p)
    gl = _totals(_account(_journal(p), "2202"), p, True)["closing"]
    gap, remaining = money(full-inv), money(gl-full)
    return dict(period=p, gl_2202=gl, invoiced_ap=inv, full_estimated_ap=full,
                unbilled_estimate_gap=gap, unexplained_diff=remaining,
                items=[dict(key=k, title=label, amount=v, diff=money(gl-v)) for k, label, v in (
                    ("gl_2202", "应付总账（2202）", gl), ("invoiced_ap", "已开票应付", inv),
                    ("full_estimated_ap", "含未开票收货暂估", full))])


def _card(key, title, gl, biz, explanation, bridge=None):
    diffs = {k: money(gl[k] - biz[k]) for k in gl}
    state = "diff" if any(diffs.values()) else "ok"
    if bridge and state == "diff" and not bridge["unexplained_diff"]:
        state = "explained_diff"
    return dict(domain=key, title=title, status=state,
                status_text={"ok": "无差异", "diff": "存在差异", "explained_diff": "暂估差异可解释"}[state],
                **{prefix + "_" + k: v for prefix, data in (("gl", gl), ("biz", biz), ("diff", diffs))
                   for k, v in data.items()}, explanation=explanation, three_basis_bridge=bridge)


@router.post("/closing/reconcile-four-domains")
def reconcile(body: dict = Body(default_factory=dict)):
    p = _period(body.get("period"))
    journal = _journal(p)
    inventory = _totals(_account(journal, "1403", "1405", "1408"), p)
    stock = _totals(rows("""SELECT period,in_amount+wip_in debit,out_amount+wip_out credit
          FROM inv_cost_ledger WHERE period<=? AND (bill_id IS NULL OR bill_id IN (
          SELECT id FROM erp_bill_header WHERE audit_status='audited'))""", (p,)), p)
    msg = "存货含原材料、库存商品和委托加工物资，按已审核业务计算。"
    if inventory["closing"] == stock["closing"] and inventory["debit"] != stock["debit"]:
        msg += f"期末相同，反方向蓝字冲回造成借贷发生额各差 {money(inventory['debit'] - stock['debit']):.2f} 元。"
    elif strict():
        msg += "退货冲回以同向红字计入。"
    prior = scalar("SELECT max(period) FROM sys_periods WHERE period<?", (p,))
    opening_ap = _ap(prior)[0] if prior else 0
    bridge = ap_bridge(p)
    closing_ap = bridge["invoiced_ap"]
    ap_text = (f"总账 {bridge['gl_2202']:.2f}，已开票 {closing_ap:.2f}，"
               f"未开票暂估 {bridge['unbilled_estimate_gap']:.2f}，剩余差额 {bridge['unexplained_diff']:.2f}。")
    if not strict() and not bridge["unexplained_diff"]:
        ap_text += "原版自动检查提示“本次结果无差异”。"
    cards = [
        _card("inventory", "总账与库存", inventory, stock, msg),
        _card("arap", "总账与应收应付", _totals(_account(journal, "2202"), p, True),
              dict(opening=opening_ap, closing=closing_ap, debit=max(0, money(opening_ap-closing_ap)),
                   credit=max(0, money(closing_ap-opening_ap))), ap_text, bridge),
        _card("fa", "总账与资产", _totals(_account(journal, "1601"), p),
              _totals(rows("SELECT period,original_value debit,0 credit FROM fa_asset_card"), p),
              "按固定资产卡片入账期间和原值核对 1601。"),
        _card("cash", "总账与出纳", _totals(_account(journal, "1001", "1002"), p),
              _totals(rows("SELECT period,debit_amount debit,credit_amount credit FROM cash_journal"), p),
              "按库存现金及银行存款日记账核对。"),
    ]
    selected = body.get("domains")
    if selected:
        cards = [c for c in cards if c["domain"] in selected]
    return dict(period=p, cards=cards, diff_count=sum(c["status"] == "diff" for c in cards))


# 水位只包含本期和期初相关记录，独立于前端是否回传指纹。
def _fingerprint(p, stage):
    digest = sha256()
    digest.update(f"{stage}/{p}/{strict()}".encode())
    for table, predicate in (
        ("sys_parameters", "1"),
        ("erp_bill_header", "period<=?"), ("inv_cost_ledger", "period<=?"),
        ("cash_journal", "period<=?"), ("fa_asset_card", "period<=?"), ("gl_voucher", "period<=?"),
        ("gl_voucher_line", "voucher_id IN (SELECT id FROM gl_voucher WHERE period<=?)"),
        ("gl_voucher_source", "voucher_id IN (SELECT id FROM gl_voucher WHERE period<=?)"),
        ("erp_bill_line", "bill_id IN (SELECT id FROM erp_bill_header WHERE period<=?)"),
        ("subm_work_order_material", "bill_id IN (SELECT id FROM erp_bill_header WHERE period<=?)"),
        ("arap_verify_item", "verify_bill_id IN (SELECT id FROM erp_bill_header WHERE period<=?)"),
    ):
        digest.update(table.encode())
        for r in execute(f"SELECT * FROM {table} WHERE {predicate} ORDER BY rowid", (p,) if "?" in predicate else ()):
            digest.update(json.dumps(tuple(r), separators=(",", ":")).encode())
    return digest.hexdigest()


def _status(p):
    return one("SELECT * FROM sys_periods WHERE period=?", (p,))


def _mark(p, stage):
    token = _fingerprint(p, stage)
    execute("UPDATE sys_periods SET watermark_hash=? WHERE period=?", (token, p))
    return token


def _require_fresh(p, body, stage):
    if not strict():
        return
    saved = _status(p)["watermark_hash"]
    if saved != _fingerprint(p, stage) or (body.get("watermark_hash") and body["watermark_hash"] != saved):
        fail("缺少有效预检或数据水位已变更，请重新检查后结账！", "STALE_WATERMARK", "M-10")


@router.post("/closing/biz-check")
def biz_check(body: dict = Body(default_factory=dict)):
    p = _period(body.get("period"))
    drafts = rows("SELECT id,bill_no FROM erp_bill_header WHERE period=? AND audit_status='unaudited'", (p,))
    anomalies = rows("""SELECT bill_no FROM inv_cost_ledger WHERE id IN
                       (SELECT max(id) FROM inv_cost_ledger WHERE period=? GROUP BY warehouse_id,material_id)
                       AND is_anomaly=1""", (p,))
    items = [dict(level="warning", message=f"[{i['bill_no']}] 未审核，结账后将不可修改") for i in drafts]
    items += [dict(level="warning", message=f"[{i['bill_no']}] 结存异常，请核对成本") for i in anomalies]
    return dict(period=p, items=items, warning_count=len(items), error_count=0,
                can_close=not _status(p)["biz_closed"], watermark_hash=_mark(p, "biz"))


@router.post("/closing/biz-close")
def biz_close(body: dict = Body(default_factory=dict)):
    p = _period(body.get("period"))
    check_open(p)
    _require_fresh(p, body, "biz")
    execute("UPDATE sys_periods SET biz_closed=1,closed_at=?,watermark_hash=NULL WHERE period=?", (now(), p))
    return _status(p)


@router.post("/closing/biz-reopen")
def biz_reopen(body: dict = Body(default_factory=dict)):
    p = _period(body.get("period"))
    check_open(p, financial=True)
    execute("UPDATE sys_periods SET biz_closed=0,closed_at=NULL,watermark_hash=NULL WHERE period=?", (p,))
    return _status(p)


def _precheck(p):
    checks = [("report", "报表检查"), ("voucher", "凭证检查"), ("pl", "期末结转"), ("asset", "资产检查"),
              ("liability", "负债检查"), ("arap", "往来挂账"), ("expense", "费用检查"), ("other", "其他")]
    items = {key: [] for key, _ in checks}

    def issue(key, message, target, level="warning"):
        items[key].append(dict(message=message, action_target=target, level=level))

    if _totals(_journal(p), p)["closing"]:
        issue("report", "总账借贷不平衡", "trial-balance", "error")
    for v in rows("SELECT * FROM gl_voucher WHERE period=? AND status!='audited'", (p,)):
        is_temp = v["status"] == "temp"
        issue("voucher", f"[{v['display_no']}] " + ("暂存未补正" if is_temp else "凭证未审核"),
              "vouchers", "error" if is_temp else "warning")
    unposted = pending_bills(p)["items"]
    if unposted:
        issue("voucher", f"{len(unposted)} 张业务单据未生成凭证", "pending-bills")
    if not _status(p)["pl_transferred"] or any(_pl(p, include_transfer=True).values()):
        issue("pl", "未结转本期损益", "transfer-pl", "error")
    for c in reconcile(dict(period=p))["cards"]:
        if c["status"] != "ok":
            key = {"inventory": "report", "fa": "asset", "arap": "liability", "cash": "other"}[c["domain"]]
            issue(key, c["title"] + "，" + c["explanation"], "reconcile-four-domains")
    if scalar("""SELECT count(*) FROM erp_bill_header WHERE period<=? AND audit_status='audited'
                  AND unsettled_amount!=0 AND bill_type IN ('ap_invoice','ar_invoice','sub_fee')""", (p,)):
        issue("arap", "存在未核销往来，请核对账龄", "aging")
    if income_statement(p)["net_profit"] < 0:
        issue("expense", "本期净利润为负，请复核成本费用", "income-statement")
    if not _status(p)["biz_closed"]:
        issue("other", "本期业务尚未单独结账，财务结账将同时锁定业务", "biz-check")
    cards = []
    for key, title in checks:
        problems = items[key]
        errors = sum(i["level"] == "error" for i in problems)
        cards.append(dict(key=key, title=title, status="error" if errors else "warning" if problems else "pass",
                          error_count=errors, warning_count=len(problems)-errors,
                          items=problems or [dict(level="pass", message="检查通过")]))
    errors = sum(c["error_count"] for c in cards)
    return dict(period=p, cards=cards, can_close=not errors and not _status(p)["fin_closed"],
                error_count=errors, warning_count=sum(c["warning_count"] for c in cards))


@router.post("/closing/fin-precheck")
def fin_precheck(body: dict = Body(default_factory=dict)):
    p = _period(body.get("period"))
    return dict(_precheck(p), watermark_hash=_mark(p, "fin"))


@router.post("/closing/transfer-pl")
def transfer_pl(body: dict = Body(default_factory=dict)):
    p = _period(body.get("period"))
    check_open(p, financial=True)
    lines, total = [], 0
    for code, value in _pl(p, include_transfer=True).items():
        amount = value if code == "6001" else -value
        if amount:
            total += amount
            lines.append(dict(account_code=code, debit=max(0, amount), credit=max(0, -amount)))
    total = money(total)
    if total:
        lines.append(dict(account_code="4103", debit=max(0, -total), credit=max(0, total)))
    v = _save_voucher(p, _end(p), "结转本期损益", lines) if lines else None
    execute("UPDATE sys_periods SET pl_transferred=1,watermark_hash=NULL WHERE period=?", (p,))
    return dict(period=p, pl_transferred=True, voucher=v, voucher_no=v and v["display_no"], amount=total)


@router.post("/closing/fin-close")
def fin_close(body: dict = Body(default_factory=dict)):
    p = _period(body.get("period"))
    check_open(p, financial=True)
    _require_fresh(p, body, "fin")
    if _precheck(p)["error_count"]:
        fail("财务预检有异常，请先结转本期损益并补正暂存凭证", "FIN_PRECHECK_FAILED", "M-10")
    execute("UPDATE sys_periods SET fin_closed=1,biz_closed=1,closed_at=? WHERE period=?", (now(), p))
    return _status(p)


@router.post("/closing/fin-reopen")
def fin_reopen(body: dict = Body(default_factory=dict)):
    p = _period(body.get("period"))
    execute("UPDATE sys_periods SET fin_closed=0,closed_at=NULL,watermark_hash=NULL WHERE period=?", (p,))
    return _status(p)
