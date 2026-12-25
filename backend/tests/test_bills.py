"""Transaction-level coverage beyond the reference cases, using only public endpoints."""
import pytest

BILLS = '/api/bills'
NATIVE, STRICT = 'classic_native', 'strict_guard'


@pytest.fixture
def ids(client):
    master = client.get('/api/master/bootstrap').json()
    return {r['number']: r['id'] for k in ('materials', 'warehouses', 'suppliers', 'customers')
            for r in master[k]}


def post(client, url, **body):
    r = client.post(url, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def status(client, bid, action):
    return post(client, f'{BILLS}/{bid}/{action}')


def inventory(client, mid, wid):
    data = client.get('/api/inventory/summary', params={'material_id': mid, 'warehouse_id': wid}).json()
    return sum(row['on_hand_qty'] for row in data['items'])


def test_all_enumerated_types_and_dual_sided_metadata(client):
    meta = client.get(BILLS+'/meta').json()['items']
    kinds = {m['bill_type']: m for m in meta}
    assert len(kinds) == len(meta) == 48
    for m in meta:
        for target in m['push_targets']:
            assert m['bill_type'] in kinds[target['target_type']]['source_types']
            assert target['label'] == kinds[target['target_type']]['label']
    assert kinds['sub_order']['has_work_materials']
    assert kinds['ar_verify']['partner_type'] == 'customer'
    result = client.get(BILLS, params={'bill_type': 'pur_order', 'audit_status': 'audited',
                                       'period': '2026-01', 'keyword': 'TEST-POXB24'}).json()
    assert result['summary']['audited_count'] == result['summary']['total_count'] == 1
    assert result['summary']['total_amount_incl'] == 180.8
    assert {'audit_status', 'close_state', 'exec_status', 'inbound_status', 'pay_status'} <= result['items'][0].keys()


def test_linked_draft_edit_rolls_back_then_restores_source_quota(client, ids):
    mid, wid = ids['TEST-X24'], ids['TEST-W1223A']
    supplier = ids['TEST-IC24']
    po = post(client, BILLS, bill_type='pur_order', partner_id=supplier,
              lines=[dict(material_id=mid, qty=8, tax_rate=.13, price_excl=20)])
    assert (po['total_amount_excl'], po['total_tax'], po['total_amount_incl']) == (160, 20.8, 180.8)
    pid = po['id']
    status(client, pid, 'audit')
    candidates = client.get(BILLS+'/sources', params={'target_type': 'pur_inbound',
                                                     'partner_id': supplier}).json()['items']
    source = next(h for h in candidates if h['id'] == pid)
    assert source['lines'][0]['available_qty'] == 8
    initial = inventory(client, mid, wid)
    draft = post(client, f'{BILLS}/{pid}/push-preview', target_type='pur_inbound', auto_save=False)
    assert draft['lines'][0]['src_line_id'] == po['lines'][0]['id']
    assert inventory(client, mid, wid) == initial
    draft['lines'][0]['qty'] = 3
    created = post(client, BILLS, **draft)
    url = f"{BILLS}/{created['id']}"
    assert inventory(client, mid, wid) == initial + 3
    draft['lines'][0]['qty'] = 9
    assert client.put(url, json=draft).status_code == 409
    assert inventory(client, mid, wid) == initial + 3
    assert client.get(url).json()['lines'][0]['qty'] == 3
    draft['lines'][0]['qty'] = 4
    assert client.put(url, json=draft).json()['total_amount_incl'] == 90.4
    assert inventory(client, mid, wid) == initial + 4
    assert client.get(f'{BILLS}/{pid}').json()['lines'][0]['un_in_out_qty'] == 4
    assert client.delete(url).status_code == 200
    assert client.get(url).status_code == 404
    assert inventory(client, mid, wid) == initial
    original = client.get(f'{BILLS}/{pid}').json()
    assert original['lines'][0]['un_in_out_qty'] == 8 and original['downstream_count'] == 0
    status(client, pid, 'unaudit')
    assert client.delete(f'{BILLS}/{pid}').status_code == 200


def test_multi_hop_receiving_and_trace(client, ids):
    po = post(client, BILLS, bill_type='pur_order', partner_id=ids['TEST-IC24'],
              lines=[dict(material_id=ids['TEST-X24'], qty=4, price_excl=10)])
    tail = po['id']
    for t in ('pur_receive_notice', 'pur_inbound'):
        status(client, tail, 'audit')
        tail = post(client, f'{BILLS}/{tail}/push-preview', target_type=t, auto_save=True)['id']
    doc = client.get(f"{BILLS}/{po['id']}").json()
    assert doc['lines'][0]['un_in_out_qty'] == 0
    upstream = client.get(f'{BILLS}/{tail}/trace').json()['upstream']
    assert [(x['bill_type'], x['hop']) for x in upstream] == [('pur_receive_notice', 1), ('pur_order', 2)]
    assert upstream[-1]['linked_amount'] == 40
    assert client.post(f"{BILLS}/{po['id']}/push-preview", json={'target_type': 'pur_inbound'}).status_code == 409
    assert client.delete(f'{BILLS}/{tail}').status_code == 200
    assert client.get(f"{BILLS}/{po['id']}").json()['lines'][0]['un_in_out_qty'] == 4


@pytest.mark.parametrize('mode', (NATIVE, STRICT))
def test_negative_stock_permission_and_atomic_rollback(client, ids, mode):
    post(client, '/api/system/mode', mode=mode)
    normal, lab, mid = ids['TEST-W1223A'], ids['TEST-WN24'], ids['TEST-X24']
    start, lab_start = inventory(client, mid, normal), inventory(client, mid, lab)
    first = dict(material_id=mid, warehouse_id=lab, qty=123)
    r = client.post(BILLS, json=dict(bill_type='inv_other_out', bill_no='ROLLBACK-01',
                                     lines=[first, dict(material_id=mid, warehouse_id=normal, qty=start+1)]))
    assert r.status_code == 409 and r.json()['code'] == 'NEGATIVE_STOCK'
    assert inventory(client, mid, lab) == lab_start
    doc = post(client, BILLS, bill_type='inv_other_out', bill_no='ROLLBACK-01', lines=[first])
    status(client, doc['id'], 'audit')
    assert inventory(client, mid, lab) == lab_start - 123
    assert client.delete(f"{BILLS}/{doc['id']}").status_code == 409
    status(client, doc['id'], 'unaudit')
    assert client.delete(f"{BILLS}/{doc['id']}").status_code == 200
    assert inventory(client, mid, lab) == lab_start


@pytest.mark.parametrize('mode', (NATIVE, STRICT))
def test_serial_casefold_and_wrong_warehouse_fix_then_undo(client, ids, mode):
    post(client, '/api/system/mode', mode=mode)
    mid = ids['TEST-SN24']
    duplicate = client.post(BILLS, json=dict(
        bill_type='inv_other_in', lines=[dict(material_id=mid, qty=1, serial_nos=['sn-202601-004'])]))
    assert duplicate.status_code == 409 and duplicate.json()['code'] == 'SERIAL_DUPLICATE'

    def check_warehouse(wid):
        result = client.get('/api/inventory/serials?keyword=sn-202601-004').json()['items']
        assert len(result) == 1 and result[0]['warehouse_id'] == wid

    check_warehouse(ids['TEST-WB24'])
    doc = post(client, '/api/inventory/serials/transfer-fix', serial_no='SN-202601-004')
    assert doc['audit_status'] == 'audited' and doc['bill_type'] == 'inv_transfer'
    assert 'stock_before_json' not in doc['lines'][0]
    check_warehouse(ids['TEST-W1223A'])
    status(client, doc['id'], 'unaudit')
    assert client.delete(f"{BILLS}/{doc['id']}").status_code == 200
    check_warehouse(ids['TEST-WB24'])


@pytest.mark.parametrize('mode', (NATIVE, STRICT))
@pytest.mark.parametrize('prefix', ('sub', 'prd'))
def test_m05_backflush_child_lifetime(client, ids, mode, prefix):
    post(client, '/api/system/mode', mode=mode)
    y, main = ids['TEST-Y24'], ids['TEST-W1223A']
    start = inventory(client, y, main)
    mo = post(client, BILLS, bill_type='sub_order' if prefix == 'sub' else 'prd_mo',
              lines=[dict(material_id=ids['TEST-HOST24'], qty=1)])
    assert {w['issue_pattern'] for w in mo['work_materials']} == {'direct', 'backflush'}
    status(client, mo['id'], 'audit')
    receipt = post(client, f"{BILLS}/{mo['id']}/push-preview", target_type=prefix+'_inbound')
    receipt['lines'][0]['serial_nos'] = ['TEST-HOST-SERIAL-001']
    inbound = post(client, BILLS, **receipt)['id']
    assert status(client, inbound, 'audit')['downstream_count'] == 1
    child_id = client.get(f'{BILLS}/{inbound}/trace').json()['downstream'][0]['bill_id']
    child = client.get(f'{BILLS}/{child_id}').json()
    assert child['bill_type'] == prefix+'_issue' and child['auto_generated_by_id'] == inbound
    assert child['audit_status'] == 'audited' and child['lines'][0]['material_id'] == y
    assert inventory(client, y, main) == start-1
    r = client.post(f'{BILLS}/{child_id}/unaudit')
    if mode == STRICT:
        assert r.status_code == 409 and r.json()['guard_id'] == 'M-05'
    else:
        assert r.status_code == 200 and r.json()['audit_status'] == 'unaudited'
    assert status(client, inbound, 'unaudit')['downstream_count'] == 0
    assert client.get(f'{BILLS}/{child_id}').status_code == 404
    assert inventory(client, y, main) == start
    parent = client.get(f"{BILLS}/{mo['id']}").json()
    assert all(w['consumed_qty'] == w['issued_qty'] == 0 for w in parent['work_materials'])
    status(client, inbound, 'audit')
    assert inventory(client, y, main) == start-1


def test_free_rework_quota_enforced_even_for_edited_payload(client):
    post(client, '/api/system/mode', mode=STRICT)
    bid = client.get(BILLS+'?keyword=TEST-WZ-QC24').json()['items'][0]['id']
    url = f'{BILLS}/{bid}/push-preview'
    draft = post(client, url, target_type='sub_inbound')
    draft['lines'][0]['qty'] = 2
    assert client.post(BILLS, json=draft).json()['guard_id'] == 'M-05'
    draft['lines'][0].update(qty=1, price_excl=6, tax_price=6)
    doc = post(client, BILLS, **draft)
    assert doc['total_amount_incl'] == 0
    assert client.post(url, json={'target_type': 'sub_inbound'}).status_code == 409
    assert status(client, doc['id'], 'audit')['downstream_count'] == 0


def test_repair_allowance_depends_on_actual_return_and_blocks_its_reversal(client, ids):
    post(client, '/api/system/mode', mode=STRICT)
    order = post(client, BILLS, bill_type='sub_order', partner_id=ids['TEST-EMS24'],
                 lines=[dict(material_id=ids['TEST-Z24'], qty=1)])
    status(client, order['id'], 'audit')
    push = f"{BILLS}/{order['id']}/push-preview"
    draft = post(client, push, target_type='sub_inbound')
    draft['lines'][0]['unit_cost'] = 37.36
    received = post(client, BILLS, **draft)
    status(client, received['id'], 'audit')
    returned = post(client, f"{BILLS}/{received['id']}/push-preview", target_type='sub_return', auto_save=True)
    assert client.post(push, json=dict(target_type='sub_inbound')).status_code == 409
    status(client, returned['id'], 'audit')
    replacement = post(client, push, target_type='sub_inbound', auto_save=True)
    assert replacement['total_qty'] == 1 and replacement['total_amount_incl'] == 0
    assert replacement['lines'][0]['cost_amount'] == 31.36
    blocked = client.post(f"{BILLS}/{returned['id']}/unaudit")
    assert blocked.status_code == 409 and blocked.json()['code'] == 'REWORK_LOCKED'
    assert client.delete(f"{BILLS}/{replacement['id']}").status_code == 200
    status(client, returned['id'], 'unaudit')
    assert client.post(push, json=dict(target_type='sub_inbound')).status_code == 409


def test_repricing_native_receipt_and_posting_invoice_in_next_period(client, ids):
    bill = post(client, BILLS, bill_type='pur_inbound', partner_id=ids['TEST-IC24'],
                lines=[dict(material_id=ids['TEST-X24'], qty=3, price_excl=10)])
    url = f"{BILLS}/{bill['id']}"
    assert bill['lines'][0]['cost_amount'] == 30
    bill['lines'][0].update(price_excl=11)
    edited = client.put(url, json=bill).json()
    assert edited['lines'][0]['cost_amount'] == edited['total_amount_excl'] == 33
    status(client, bill['id'], 'audit')
    post(client, '/api/system/period', period='2026-02')
    preview = post(client, url+'/push-preview', target_type='ap_invoice')
    assert preview['period'] == '2026-02'
    assert preview['lines'][0]['src_line_id'] == edited['lines'][0]['id']
    assert client.get(url).json()['period'] == '2026-01'
