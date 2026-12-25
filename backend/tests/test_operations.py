"""Exercise dynamic BOM, MRP, ECN, quality, serial and kitting paths over HTTP."""
import pytest


def api(client, path, body=None, method=None):
    response = client.request(method or ("POST" if body is not None else "GET"), "/api/" + path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def master(client, kind, number, **values):
    return api(client, f"master/{kind}", dict(number=number, name=number, **values))["id"]


def bill(client, kind, lines, **values):
    created = api(client, "bills", dict(bill_type=kind, lines=lines, **values))
    return api(client, f"bills/{created['id']}/audit", {})


def bom(client, parent, code, lines):
    created = api(client, "master/boms", dict(bom_number=code, parent_material_id=parent,
                                             is_default=True, lines=lines))
    return api(client, f"master/boms/{created['id']}/audit", {})


@pytest.fixture
def plant(client):
    wh = master(client, "warehouses", "M-W")
    partner = master(client, "suppliers", "M-S")
    child = master(client, "materials", "M-X", default_wh_id=wh, moq=10, safe_stock=2,
                   lead_time_days=5, default_supplier_id=partner)
    aux = master(client, "materials", "M-Y", default_wh_id=wh)
    board = master(client, "materials", "M-Z", default_wh_id=wh, is_purchase=False,
                   is_outsource=True, default_supplier_id=partner, lead_time_days=3)
    host = master(client, "materials", "M-H", default_wh_id=wh, is_purchase=False,
                  is_produce=True, lead_time_days=2)
    components = [dict(child_material_id=child, unit_qty=2, position_no="U1,U2"),
                  dict(child_material_id=aux, unit_qty=1, issue_pattern="backflush")]
    version = bom(client, board, "M-Z-1", components)
    bom(client, host, "M-H-1", [dict(child_material_id=board), dict(child_material_id=child)])
    bill(client, "inv_other_in", [dict(material_id=child, qty=5, unit_cost=2),
                                  dict(material_id=aux, qty=2, unit_cost=1)])
    return wh, partner, child, aux, board, host, version


def test_master_crud_and_tier_pricing(client):
    customer = master(client, "customers", "C")
    supplier = master(client, "suppliers", "S")
    warehouse = master(client, "warehouses", "W")
    mid = master(client, "materials", "M", default_wh_id=warehouse)
    for kind, pk, key, value in [
        ("customers", customer, "auto_offset_advance", True),
        ("suppliers", supplier, "tax_rate", 0.13),
        ("warehouses", warehouse, "is_allow_neg", True),
        ("materials", mid, "is_ecn_controlled", True),
    ]:
        changed = api(client, f"master/{kind}/{pk}", {key: value}, method="PUT")
        assert changed[key] == value
    tiers = [dict(material_id=mid, supplier_id=supplier, min_qty=n, price_excl=p, is_special_deal=s)
             for n, p, s in ((1, 100, False), (20, 80, False), (80, 40, True))]
    for row in tiers:
        api(client, "master/supplier-prices", row)
    revised = api(client, "master/supplier-prices", tiers[1] | {"price_excl": 75})
    assert revised["tax_price"] == 84.75
    api(client, "system/mode", {"mode": "strict_guard"})
    for requested, expected in [(10, 100), (100, 75)]:
        cards = api(client, f"purchase/recommend-suppliers?material_id={mid}&req_qty={requested}")["items"]
        assert cards[0]["effective_price_excl"] == expected
        assert cards[0]["on_time_rate_display"] == "暂无样本 (N=0)"
    bootstrap = api(client, "master/bootstrap")
    assert len([r for r in bootstrap["supplier_prices"] if r["material_id"] == mid]) == 3


def test_mrp_shared_component_netted_once_and_partial_release(client, plant):
    wh, partner, child, aux, board, host, _ = plant
    plan = api(client, "production/mrp/run", {"material_id": host, "qty": 15, "due_date": "2026-01-26"})
    items = {i["material_id"]: i for i in plan["items"]}
    x = items[child]
    assert len(items) == 4
    assert x["gross_qty"] == 45  # 15 on the host plus 30 on 15 boards
    assert (x["available_qty"], x["safe_stock"], x["net_qty"], x["plan_qty"]) == (5, 2, 42, 50)
    assert x["release_date"] == "2026-01-16"
    release = f"production/mrp/{plan['run_id']}/release"
    first = api(client, release, {"material_ids": [host, board]})["bills"]
    assert {b["bill_type"] for b in first} == {"prd_mo", "sub_order"}
    rest = api(client, release, {})["bills"]
    assert {b["bill_type"] for b in rest} == {"pur_order", "pur_req"}
    assert all(b["audit_status"] == "unaudited" for b in first + rest)
    assert client.post("/api/" + release, json={}).status_code == 409


def test_ecn_revises_open_order_but_preserves_prior_version(client, plant):
    wh, partner, child, aux, board, host, version = plant
    order = bill(client, "sub_order", [dict(material_id=board, qty=2)], partner_id=partner)
    change = bill(client, "eng_ecn", [dict(material_id=board, qty=1)], extra_json={"old_bom_id": version["id"]})
    lines = [dict(child_material_id=child, unit_qty=3, position_no="U1,U2,U3"),
             dict(child_material_id=aux, unit_qty=1, issue_pattern="backflush")]
    result = api(client, f"production/ecn/{change['id']}/apply", {"new_lines": lines, "sync_open_orders": True})
    assert result["synced_bill_ids"] == [order["id"]]
    assert result["bom"]["sys_version"] == version["sys_version"] + 1
    comparison = api(client, f"master/boms/compare?left_id={version['id']}&right_id={result['new_bom_id']}")
    assert [r["status"] for r in comparison["items"]] == ["changed", "unchanged"]
    assert comparison["left"]["lines"][0]["unit_qty"] == 2
    refreshed = api(client, f"bills/{order['id']}")
    assert refreshed["lines"][0]["bom_id"] == result["new_bom_id"]
    assert refreshed["work_materials"][0]["plan_qty"] == 6


def test_five_kitting_strategies_and_merged_issue(client, plant):
    wh, partner, child, aux, board, host, _ = plant
    orders = [bill(client, "sub_order", [dict(material_id=board, qty=n)], partner_id=partner)["id"]
              for n in (3, 4)]
    for strategy, expected in [("unissued", [6, 3]), ("sets", [4, 2]), ("pack", [10, 5]),
                               ("available", [5, 2]), ("direct", [6])]:
        plan = api(client, "subcontract/kitting-calc", {
            "order_ids": orders[:1], "strategy": strategy, "sets": 2, "pack_size": 5})
        assert [r["issue_qty"] for r in plan["items"]] == expected
    bill(client, "inv_other_in", [dict(material_id=child, qty=9, unit_cost=2)])
    args = {"order_ids": orders, "strategy": "direct"}
    issued = api(client, "subcontract/kitting-issue", args)["bills"]
    assert len(issued) == 1
    assert issued[0]["total_qty"] == 14
    assert {r["src_bill_id"] for r in issued[0]["lines"]} == set(orders)
    assert api(client, "subcontract/kitting-calc", args)["total_qty"] == 0
    api(client, f"bills/{issued[0]['id']}/audit", {})
    assert [api(client, f"bills/{i}")["work_materials"][0]["issued_qty"] for i in orders] == [6, 8]


def test_quality_analysis_of_fresh_inspection(client, plant):
    _, _, child, *_ = plant
    bill(client, "qms_fqc", [dict(material_id=child, qty=10, qualify_qty=7, reject_qty=2,
                                  scrap_qty=1, extra_json={"scrap_type": "process"})], bill_date="2026-02-03")
    analysis = api(client, "quality/analytics?period=2026-02")
    row = next(i for i in analysis["items"] if i["bill_type"] == "qms_fqc")
    assert (row["batch_count"], row["pass_rate"], row["reject_qty"], row["process_scrap_qty"]) == (1, 0, 2, 1)


def test_serial_fix_is_a_real_transfer(client):
    path = "inventory/serials?keyword=SN-202601-004"
    before = api(client, path)["items"][0]
    dest = next(w["id"] for w in api(client, "master/bootstrap")["warehouses"] if w["number"] == "TEST-W1223A")
    assert before["warehouse_id"] != dest
    fixed = api(client, "inventory/serials/transfer-fix", {"serial_no": "sn-202601-004", "to_warehouse_id": dest})
    assert (fixed["bill_type"], fixed["audit_status"]) == ("inv_transfer", "audited")
    after = api(client, path)["items"][0]
    assert (after["warehouse_id"], after["in_bill_no"]) == (dest, fixed["bill_no"])
    assert before["unit_cost"] == after["unit_cost"]


def test_bom_edit_rollback_and_mrp_cycle_detection(client, plant):
    _, _, child, aux, board, host, version = plant
    endpoint = f"master/boms/{version['id']}"
    bad = client.put("/api/" + endpoint, json={"lines": [dict(child_material_id=child, denominator=0)]})
    assert bad.status_code == 400
    original = next(b for b in api(client, "master/bootstrap")["boms"] if b["id"] == version["id"])
    assert original == version
    revised = api(client, endpoint, {"lines": [dict(child_material_id=host, numerator=1, denominator=2)]},
                  method="PUT")
    assert revised["lines"][0]["unit_qty"] == 0.5
    api(client, endpoint + "/audit", {})
    blocked = client.post("/api/production/mrp/run", json={"material_id": host, "qty": 1})
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "BOM_CYCLE"


def test_mrp_switch_options_and_source_bills_and_zero_req_smart_warehouse(client, plant):
    _, _, child, _, _, host, _ = plant
    cust = master(client, "customers", "M-CUST")
    so = bill(client, "sal_order", [dict(material_id=host, qty=3, price_excl=100)], partner_id=cust)
    plan = api(client, "production/mrp/run", {
        "source_bill_ids": [so["id"]],
        "gross_only": True,
        "use_safe_stock": False,
        "use_moq": False,
    })
    by_id = {i["material_id"]: i for i in plan["items"]}
    assert by_id[child]["gross_qty"] == 9
    assert by_id[child]["safe_stock"] == 0
    assert by_id[child]["net_qty"] == 9
    assert by_id[child]["plan_qty"] == 9
    sw = api(client, f"inventory/smart-warehouse?material_id={child}&req_qty=0")
    assert sw["recommended_warehouse_id"] is not None

