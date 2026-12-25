"""Inventory events. Persist the phase on the document so switches never double-post."""
from .common import (execute, fail, get, insert, money, one, param, qty, rows, scalar,
                     strict, update)

IN = {'pur_inbound', 'inv_other_in', 'inv_count_gain', 'sub_inbound', 'prd_inbound',
      'sal_return', 'sub_return_mat', 'prd_return_mat', 'oem_mat_in'}
OUT = {'pur_return', 'inv_other_out', 'sal_outbound', 'inv_count_loss', 'sub_issue',
       'prd_issue', 'sub_return', 'sub_scrap', 'oem_mat_out', 'inv_transfer'}
STOCK = IN | OUT | {'inv_cost_adjust'}
ISSUES = {'sub_issue', 'prd_issue'}
MAT_RETURNS = {'sub_return_mat', 'prd_return_mat'}


def pool(w, m):
    if not w or not m:
        fail('库存行须指定仓库和商品', 'MISSING_WAREHOUSE', status=400)
    execute('INSERT OR IGNORE INTO inv_balance(warehouse_id,material_id) VALUES(?,?)', (w, m))
    return one('SELECT * FROM inv_balance WHERE warehouse_id=? AND material_id=?', (w, m))


def recompute_expected():
    execute('UPDATE inv_balance SET expected_in_qty=0,expected_out_qty=0')
    for l in rows("""SELECT h.bill_type,l.warehouse_id,l.material_id,sum(l.un_in_out_qty) AS q
           FROM erp_bill_header h JOIN erp_bill_line l ON l.bill_id=h.id
           WHERE h.audit_status='audited' AND h.close_state='C' AND l.warehouse_id IS NOT NULL
           AND h.bill_type IN ('pur_order','sal_order','prd_mo','sub_order') GROUP BY 1,2,3"""):
        p = pool(l['warehouse_id'], l['material_id'])
        col = 'expected_out_qty' if l['bill_type'] == 'sal_order' else 'expected_in_qty'
        update('inv_balance', p['id'], {col: qty(p[col] + l['q'])})


def change(p, count, amount):
    n = qty(p['on_hand_qty'] + count)
    value = money(p['total_cost'] + amount)
    result = dict(on_hand_qty=n, total_cost=value, unit_cost=qty(value/n) if n else 0)
    update('inv_balance', p['id'], result)
    return result


def record(h, l, w, direction, count, amount, note, *, wip_in=0, wip_out=0, fixed=False, split=None):
    """Post a signed amount on its business side, including a zero-quantity correction."""
    inc = direction != 'out'
    p = pool(w, l['material_id'])
    bal = change(p, count if inc else -count, amount if inc else -amount)
    from .bills import META
    data = dict(period=h['period'], warehouse_id=w, material_id=l['material_id'],
                bill_id=h.get('id'), line_id=l.get('id'), bill_no=h['bill_no'],
                bill_type_label=META[h['bill_type']]['label'], bill_date=h['bill_date'],
                seq_order=l.get('seq', 1), direction=direction, formula_note=note,
                bal_qty=bal['on_hand_qty'], bal_amount=bal['total_cost'], bal_unit_cost=bal['unit_cost'],
                wip_in=wip_in, wip_out=wip_out, fixed_cost=fixed, split_json=split or {})
    prefix = 'in' if inc else 'out'
    data[prefix + '_qty'] = count
    data[prefix + '_amount'] = amount
    data[prefix + '_unit_cost'] = qty(amount/count) if count else 0
    from .cost import _anomaly
    reason = _anomaly(bal['on_hand_qty'],bal['total_cost'])
    data.update(is_anomaly=bool(reason),anomaly_type=reason)
    return insert('inv_cost_ledger', data)


def _serials(h, l, apply, unit):
    t, w, m = h['bill_type'], l['warehouse_id'], l['material_id']
    sns = [str(v).strip() for v in l['serial_nos_json']]
    norms = [s.casefold() for s in sns]
    if not all(norms) or len(sns) != abs(l['qty']) or len(set(norms)) != len(sns):
        fail('序列号数量与实物不符、为空或重复（忽略大小写）', 'SERIAL_INVALID')
    for other in rows("""SELECT l.serial_nos_json FROM erp_bill_line l JOIN erp_bill_header h ON h.id=l.bill_id
                          WHERE h.stock_state='reserved' AND h.id<>? AND l.material_id=?""", (h['id'], m)):
        if set(norms).intersection(s.strip().casefold() for s in other['serial_nos_json']):
            fail('序列号已被其他草稿占用', 'SERIAL_RESERVED')
    before = []
    for sn, norm in zip(sns, norms):
        old = one('SELECT * FROM inv_serial_unit WHERE serial_no_norm=?', (norm,))
        if t in IN:
            if old and (old['status'] != 'shipped' or old['material_id'] != m or
                        t not in {'sal_return','prd_return_mat','sub_return_mat'}):
                fail(f'序列号 [{sn}] 重复入库', 'SERIAL_DUPLICATE')
            data = dict(serial_no=sn, serial_no_norm=norm, warehouse_id=w, material_id=m,
                        status='in_stock', in_bill_id=h['id'], out_bill_id=None, unit_cost=unit)
        else:
            if not old or old['status'] != 'in_stock' or old['material_id'] != m or old['warehouse_id'] != w:
                fail(f'序列号 [{sn}] 不在指定仓库或已出库', 'SERIAL_UNAVAILABLE')
            data = (dict(warehouse_id=l['in_warehouse_id'], in_bill_id=h['id'])
                    if t == 'inv_transfer' else dict(status='shipped', out_bill_id=h['id']))
        if apply:
            before.append(dict(norm=norm, previous=old))
            if old:
                update('inv_serial_unit', old['id'], data)
            else:
                insert('inv_serial_unit', data)
    update('erp_bill_line', l['id'], {'stock_before_json': before})


def _unpost(h, lines):
    for l in reversed(lines):
        for item in l['stock_before_json']:
            current = one('SELECT * FROM inv_serial_unit WHERE serial_no_norm=?', (item['norm'],))
            if not current or (current['out_bill_id'] or current['in_bill_id']) != h['id']:
                fail('该序列号已有后续收发记录，不能冲销', 'SERIAL_LOCKED')
            if item['previous']:
                update('inv_serial_unit', current['id'], item['previous'])
            else:
                execute('DELETE FROM inv_serial_unit WHERE id=?', (current['id'],))
        update('erp_bill_line', l['id'], {'stock_before_json': []})
    for row in rows('SELECT * FROM inv_cost_ledger WHERE bill_id=? ORDER BY id DESC', (h['id'],)):
        p = pool(row['warehouse_id'], row['material_id'])
        b = change(p, row['out_qty'] - row['in_qty'], row['out_amount'] - row['in_amount'])
        if b['on_hand_qty'] < p['reserved_qty'] and not get('bd_warehouse', p['warehouse_id'])['is_allow_neg']:
            fail('撤销后库存不足，已有后续出库或预占', 'NEGATIVE_STOCK')
    execute('DELETE FROM inv_cost_ledger WHERE bill_id=?', (h['id'],))


def _reserve(p, count):
    update('inv_balance', p['id'], dict(reserved_qty=qty(p['reserved_qty'] + count),
                                       draft_occupied_qty=qty(p['draft_occupied_qty'] + count)))


def _post(h, l, physical):
    t, w, m = h['bill_type'], l['warehouse_id'], l['material_id']
    mat, wh = get('bd_material', m), get('bd_warehouse', w)
    p = pool(w, m)
    n = abs(l['qty'])
    if wh['status'] != 'active':
        fail('仓库已停用', 'WAREHOUSE_DISABLED')
    if mat['is_batch'] and not l['lot_no'] and n:
        fail('批次商品必须填写批号', 'LOT_REQUIRED')
    if t in OUT:
        free = qty(p['on_hand_qty'] - p['reserved_qty'])
        if strict() and (wh['wh_type'] in ('quarantine', 'scrap') or
                         (p['frozen_qty'] and free - p['frozen_qty'] < n)):
            fail(f"禁止出库：[{wh['number']}] [{mat['number']}] 待检、报废或质量冻结库存",
                 'QUALITY_FROZEN', 'M-02')
        if not wh['is_allow_neg'] and free < n:
            fail(f"库存不足 [{wh['number']}] [{mat['number']}] 可出 {free}，需要 {n}", 'NEGATIVE_STOCK')
    if t == 'inv_transfer':
        dest = get('bd_warehouse', l['in_warehouse_id'])
        if dest['id'] == w or dest['status'] != 'active' or wh['is_costed'] != dest['is_costed']:
            fail('调拨仓库相同、已停用或核算属性不一致', 'TRANSFER_INVALID')
    if t in OUT:
        unit = p['unit_cost'] or l['unit_cost'] or mat['ref_cost']
    else:
        unit = l['unit_cost'] or qty(l['price_excl']*(1-l['discount_rate']))
    if not wh['is_costed']:
        unit = 0
    if mat['is_serial'] and n:
        _serials(h, l, physical, unit)
    if not physical:
        if t in OUT:
            _reserve(p, n)
        return
    cost = money(unit * n) if t != 'inv_cost_adjust' else money(l['cost_amount'])
    if not wh['is_costed']:
        cost = 0
    update('erp_bill_line', l['id'], dict(unit_cost=unit, cost_amount=cost))
    if t == 'inv_cost_adjust':
        record(h, l, w, 'adjust', 0, cost, '入库成本调整', fixed=True)
    elif t in {'pur_return', 'sub_return'}:
        record(h, l, w, 'in', -n, -cost, '退货冲减收入')
    elif t == 'sal_return' or t in MAT_RETURNS:
        record(h, l, w, 'out', -n, -cost, '退回冲减发出', wip_in=-cost if t in MAT_RETURNS else 0)
    elif t in IN:
        record(h, l, w, 'in', n, cost, '按入库成本计价')
    else:
        record(h, l, w, 'out', n, cost, '移动平均发出', wip_in=cost if t in ISSUES else 0)
        if t == 'inv_transfer':
            record(h, l, l['in_warehouse_id'], 'in', n, cost, '调入承接调出成本')


def stock_event(bill_id, action):
    h = get('erp_bill_header', bill_id)
    t, state = h['bill_type'], h['stock_state']
    if t in ('ap_invoice', 'ap_red_invoice'):
        if action == 'audit':
            from .cost import invoice_difference
            invoice_difference(h)
        elif action == 'unaudit':
            _unpost(h, [])
        return
    if t not in STOCK:
        return
    lines = rows('SELECT * FROM erp_bill_line WHERE bill_id=? ORDER BY seq', (bill_id,))
    target = ('none' if action == 'delete' else
              'posted' if action == 'audit' or (not strict() and param('update_inv_when_save', True)) else 'reserved')
    if state == target:
        if action == 'audit' and strict() and t in OUT:
            for l in lines:
                wh = get('bd_warehouse', l['warehouse_id'])
                if wh['wh_type'] in ('quarantine','scrap') or pool(wh['id'], l['material_id'])['frozen_qty']:
                    fail('待检、报废或质量冻结库存禁止审核', 'QUALITY_FROZEN', 'M-02')
        return
    if state == 'posted':
        _unpost(h, lines)
    elif state == 'reserved' and t in OUT:
        for l in lines:
            _reserve(pool(l['warehouse_id'], l['material_id']), -abs(l['qty']))
    if target != 'none':
        seen = set()
        for l in lines:
            sns = {str(s).strip().casefold() for s in l['serial_nos_json']}
            if seen.intersection(sns):
                fail('单内序列号重复', 'SERIAL_DUPLICATE')
            seen.update(sns)
            _post(h, l, target == 'posted')
    update('erp_bill_header', bill_id, {'stock_state': target})


def rephase_drafts():
    """M-01 switching is atomic. Do not rewrite closed periods or audited movements."""
    immediate = not strict() and param('update_inv_when_save', True)
    drafts = rows("""SELECT h.* FROM erp_bill_header h JOIN sys_periods p ON p.period=h.period
                     WHERE h.audit_status='unaudited' AND h.stock_state=?
                     AND NOT p.biz_closed AND NOT p.fin_closed ORDER BY h.id""",
                  ('reserved' if immediate else 'posted',))
    if not drafts:
        return
    if immediate:
        for h in drafts:
            stock_event(h['id'], 'save')
    else:
        # Remove from the physical pool in reverse posting order. Existing quality
        # exceptions remain visible as drafts, and are checked again on audit.
        for h in reversed(drafts):
            stock_event(h['id'], 'delete')
        for h in drafts:
            if h['bill_type'] in OUT:
                for l in rows('SELECT * FROM erp_bill_line WHERE bill_id=?',(h['id'],)):
                    p = pool(l['warehouse_id'],l['material_id'])
                    n = abs(l['qty'])
                    if p['on_hand_qty']-p['reserved_qty'] < n and not get('bd_warehouse',p['warehouse_id'])['is_allow_neg']:
                        fail('存在依赖草稿入库的出库，请先处理关联草稿', 'DRAFT_DEPENDENCY','M-01')
                    _reserve(p,n)
            update('erp_bill_header',h['id'],dict(stock_state='reserved'))
    from .cost import replay
    replay(min(h['period'] for h in drafts),False)
