"""End-to-end postings beyond the M-08/09/10 sample matrix."""


def post(client, path, **body):
    r = client.post("/api/" + path, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def bill(client, kind, amount, number):
    b = post(client, "bills", bill_type=kind, partner_id=1, bill_no=number,
             bill_date="2026-01-29", total_amount_incl=amount)
    return post(client, f"bills/{b['id']}/audit")


def test_payment_partial_offset_and_reversal(client):
    target = bill(client, "sub_fee", 31.27, "T-FEE")
    payment = bill(client, "ap_payment", 11.27, "T-CASH")
    journal = "/api/arap/cash-journal?period=2026-01&account_code=1002"
    last = client.get(journal).json()["items"][-1]
    assert last["source_bill_no"] == "T-CASH"
    assert last["credit_amount"] == 11.27 and last["balance_amount"] == 1388.73
    t, f = target["id"], payment["id"]
    failed = client.post("/api/arap/verify", json={"side": "AP", "bill_ids": [t, f]})
    assert failed.status_code == 409
    assert client.get(f"/api/bills/{t}").json()["settled_amount"] == 0
    verified = post(client, "arap/verify", side="AP", partner_id=1, fund_bill_id=f,
                    items=[dict(bill_id=t, verify_amount=11.27)])
    assert verified["is_zero_cash_offset"] is False
    assert verified["total_amount_incl"] == 11.27
    assert client.get(f"/api/bills/{t}").json()["unsettled_amount"] == 20
    assert client.get(f"/api/bills/{f}").json()["unsettled_amount"] == 0
    assert client.post(f"/api/bills/{f}/unaudit").json()["code"] == "VERIFY_LOCKED"
    trace = client.get(f"/api/bills/{verified['id']}/trace").json()
    assert {s["bill_id"] for s in trace["upstream"]} == {f, t}
    post(client, f"bills/{verified['id']}/unaudit")
    assert client.get(f"/api/bills/{t}").json()["unsettled_amount"] == 31.27
    post(client, f"bills/{verified['id']}/audit")
    assert client.get(f"/api/bills/{t}").json()["unsettled_amount"] == 20
    post(client, f"bills/{verified['id']}/unaudit")
    post(client, f"bills/{f}/unaudit")
    assert all(row["source_bill_no"] != "T-CASH" for row in client.get(journal).json()["items"])


def test_merge_and_unlink_multiple_voucher_sources(client):
    ids = [bill(client, "sub_fee", n, f"T-MERGE-{n}")["id"] for n in (10, 20)]
    assert any(x["bill_type"] == "sub_fee" for x in client.get("/api/gl/templates").json()["items"])
    pending = client.get("/api/gl/pending-bills?period=2026-01").json()["items"]
    assert set(ids) <= {row["id"] for row in pending}
    result = post(client, "gl/generate-vouchers", bill_ids=ids, merge=True)
    assert result["success_count"] == 1
    v, = result["vouchers"]
    assert v["total_debit"] == v["total_credit"] == 30
    assert {r["bill_id"] for r in v["source_bills"]} == set(ids)
    for i in ids:
        locked = client.post(f"/api/bills/{i}/unaudit")
        assert locked.status_code == 409 and v["display_no"] in locked.json()["detail"]
    assert client.get("/api/gl/detail-ledger?account_code=1408").json()["closing"] == 92.50
    assert client.delete(f"/api/gl/vouchers/{v['id']}").status_code == 200
    assert client.get("/api/gl/detail-ledger?account_code=1408").json()["closing"] == 62.50
    for i in ids:
        assert not client.get(f"/api/bills/{i}").json()["is_cost_locked"]
        post(client, f"bills/{i}/unaudit")


def test_temporary_voucher_repair_and_audit_lock(client):
    b = bill(client, "sub_fee", 0, "T-ZERO")
    v, = post(client, "gl/generate-vouchers", bill_ids=[b["id"]])["vouchers"]
    assert v["status"] == "temp" and v["error_reason"]
    route = f"/api/gl/vouchers/{v['id']}"
    assert client.post(route + "/audit").status_code == 409
    lines = [dict(account_code="1408", debit=6), dict(account_code="2202.02", credit=5)]
    assert client.put(route, json=dict(lines=lines)).status_code == 409
    lines[1]["credit"] = 6
    saved = client.put(route, json=dict(lines=lines)).json()
    assert saved["status"] == "saved" and saved["total_credit"] == 6
    assert client.get(f"/api/bills/{b['id']}").json()["voucher_no"] == saved["display_no"]
    assert client.post(route + "/audit").json()["status"] == "audited"
    assert client.put(route, json=dict(lines=lines)).status_code == 409
    assert client.delete(route).status_code == 409


def test_signed_aging_and_dynamic_ap_bases(client):
    before = client.get("/api/arap/aging?side=AP&partner_id=1").json()["items"][0]
    a = bill(client, "sub_fee", 7.68, "T-AGE")
    after = client.get("/api/arap/aging?side=AP&partner_id=1").json()["items"][0]
    assert round(after["days_0_30"] - before["days_0_30"], 2) == 7.68
    endpoint = "/api/arap/three-basis-ap?period=2026-01"
    assert client.get(endpoint).json()["invoiced_ap"] == 35.68
    post(client, "gl/generate-vouchers", bill_ids=[a["id"]])
    bridge = client.get(endpoint).json()
    assert bridge["gl_2202"] == bridge["full_estimated_ap"] == 67.68
    assert bridge["unbilled_estimate_gap"] == 32 and bridge["unexplained_diff"] == 0
    assert client.get("/api/arap/three-basis-ap?period=2026-02").json()["invoiced_ap"] == 140.71


def test_strict_guards_distinguish_check_stages(client):
    post(client, "system/mode", mode="strict_guard")
    post(client, "closing/transfer-pl")
    pre = post(client, "closing/fin-precheck")
    assert pre["can_close"]
    assert client.post("/api/closing/biz-close", json={}).status_code == 409
    checked = post(client, "closing/biz-check")
    assert checked["watermark_hash"] != pre["watermark_hash"]
    assert post(client, "closing/biz-close", watermark_hash=checked["watermark_hash"])["biz_closed"]
    assert client.post("/api/closing/fin-close", json={}).status_code == 409
    current = post(client, "closing/fin-precheck")
    assert post(client, "closing/fin-close", watermark_hash=current["watermark_hash"])["fin_closed"]
    assert client.post("/api/closing/biz-reopen", json={}).status_code == 409
    assert not post(client, "closing/fin-reopen")["fin_closed"]
    assert not post(client, "closing/biz-reopen")["biz_closed"]


def test_cross_period_invoice_prorates_accrual_and_distributes_price_difference(client):
    post(client, "system/mode", mode="strict_guard")
    src, = client.get("/api/bills?bill_type=pur_inbound&keyword=TEST-INXA24").json()["items"]
    data = post(client, f"bills/{src['id']}/push-preview", target_type="ap_invoice", bill_date="2026-02-20")
    data["lines"][0].update(qty=16, price_excl=14, tax_rate=0.13)
    invoice = post(client, "bills", **data)
    post(client, f"bills/{invoice['id']}/audit")
    rows = client.get("/api/cost/ledger?period=2026-02").json()["items"]
    delta, = [r for r in rows if r["bill_id"] == invoice["id"]]
    assert sum(delta["split_json"].values()) == 16
    v, = post(client, "gl/generate-vouchers", bill_ids=[invoice["id"]])["vouchers"]
    debit = {l["account_code"]: l["debit"] for l in v["lines"] if l["debit"]}
    assert debit["2202.01"] == 208
    assert debit["2221.01.01"] == 29.12
    assert v["total_debit"] == v["total_credit"] == 253.12
    for code, expected in delta["split_json"].items():
        assert debit.get(code, 0) == expected
    item, = [b for b in client.get("/api/arap/open-items?side=AP").json()["items"] if b["id"] == src["id"]]
    assert item["open_amount"] == 208


def test_sale_recognition_and_cost_lock_until_last_voucher_deleted(client):
    src, = client.get("/api/bills?bill_type=sal_outbound&keyword=TEST-SAL-OUT24").json()["items"]
    r = post(client, "gl/generate-vouchers", bill_ids=[src["id"]])
    first, second = r["vouchers"]
    assert first["total_debit"] == 49 and second["total_credit"] == 10
    assert client.delete(f"/api/gl/vouchers/{first['id']}").is_success
    b = client.get(f"/api/bills/{src['id']}").json()
    assert b["voucher_no"] == second["display_no"] and b["is_cost_locked"]
    assert client.delete(f"/api/gl/vouchers/{second['id']}").is_success
    assert client.get(f"/api/bills/{src['id']}").json()["voucher_id"] is None
