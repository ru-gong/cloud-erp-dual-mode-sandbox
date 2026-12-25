"""Chronological average-cost replay, work-order pools and cross-period adjustments."""
from collections import defaultdict
from uuid import uuid4
from fastapi import APIRouter, Body
from .common import (check_open, execute, fail, get, money, one, period as current_period,
                     qty, rows, scalar, strict, update)
from . import stock

router = APIRouter()
LEDGER = 'inv_cost_ledger'
ORDER = ' ORDER BY l.bill_date,l.id'


def _period(value):
    p = value or current_period()
    if not scalar('SELECT 1 FROM sys_periods WHERE period=?', (p,)):
        fail('期间无效', status=400)
    return p


def _split(l, src, delta, day):
    # Proportional flow model for fungible parts. Use the actual work-material and
    # completed-product quantities, capping each bucket at the quantity still open.
    weights = {'1403': 1., '1408': 0., '1405': 0., '6401': 0.}
    if strict():
        m = l['material_id']
        remain = abs(src['qty'])
        if not remain:
            fail('源单数量为零，无法计算补差', 'EMPTY_SOURCE')
        weights['1403'] = 0.
        for w in rows("""SELECT w.*,x.in_out_qty AS completed,x.material_id AS product
                   FROM subm_work_order_material w JOIN erp_bill_line x ON w.product_line_id=x.id
                   JOIN erp_bill_header h ON h.id=w.bill_id
                   WHERE w.material_id=? AND h.bill_date BETWEEN ? AND ? AND h.audit_status='audited'
                   ORDER BY h.bill_date,w.id""", (m,src['bill_date'],day)):
            issued = min(remain,max(0,w['issued_qty']-w['returned_qty']))
            used = min(issued,w['consumed_qty'])
            sold = scalar("""SELECT sum(out_qty) FROM inv_cost_ledger WHERE material_id=?
                          AND bill_date BETWEEN ? AND ?""",(w['product'],src['bill_date'],day),0)
            share = min(1,max(0,sold/max(1,w['completed'])))
            weights['1408'] += issued-used
            weights['1405'] += used*(1-share)
            weights['6401'] += used*share
            remain -= issued
        on_hand = scalar('SELECT sum(in_qty-out_qty) FROM inv_cost_ledger WHERE material_id=? AND bill_date<=?',
                         (m,day),0)
        weights['1403'] = min(remain,max(0,on_hand))
        weights['6401'] += remain - weights['1403']
    total = sum(weights.values())
    amounts = {k:money(v*delta/total) for k,v in weights.items()}
    key = max(weights, key=weights.get)
    amounts[key] = money(amounts[key]+delta-sum(amounts.values()))
    return amounts


def invoice_difference(h):
    for l in rows('SELECT * FROM erp_bill_line WHERE bill_id=? AND src_line_id IS NOT NULL',(h['id'],)):
        src = one("""SELECT l.*,h.bill_date,h.bill_type FROM erp_bill_line l JOIN erp_bill_header h ON h.id=l.bill_id
                     WHERE l.id=?""",(l['src_line_id'],))
        if not src or src['bill_type'] not in ('pur_inbound','pur_return') or not src['qty']:
            continue
        delta = money(l['amount_excl'] - src['amount_excl']*abs(l['qty']/src['qty']))
        if not delta:
            continue
        split = _split(l,src,delta,h['bill_date'])
        msg = f"到票补差 {delta:.2f} 元，" + '，'.join(f'{k} {v:.2f}' for k,v in split.items())
        stock.record(h,l,src['warehouse_id'],'adjust',0,split['1403'],msg,
                     wip_in=money(split['1408']+split['1405']),fixed=True,split=split)


def _anomaly(n, amount):
    if not n and amount:
        return 'zero_qty_nonzero_amount'
    if n < 0 or amount < 0:
        return 'negative_balance'


def replay(p, recalc):
    """Always rebuild running columns. Reprice only unvouchered outflows in p."""
    balances = defaultdict(lambda: (0,0))
    transfers = {}
    batch = uuid4().hex[:12]
    entries = rows("""SELECT l.*,h.bill_type,h.is_cost_locked,h.voucher_id,h.audit_status,
                      w.is_costed,m.ref_cost FROM inv_cost_ledger l
                      LEFT JOIN erp_bill_header h ON h.id=l.bill_id
                      JOIN bd_warehouse w ON w.id=l.warehouse_id
                      JOIN bd_material m ON m.id=l.material_id""" + ORDER)
    for r in entries:
        key = r['warehouse_id'],r['material_id']
        n,value = balances[key]
        changed = {}
        unlocked = not (r['is_cost_locked'] or r['voucher_id'])
        if recalc and r['period'] == p and unlocked and not r['fixed_cost'] and r['is_costed']:
            if r['out_qty'] > 0:
                unit = qty(value/n) if n > 0 else (r['out_unit_cost'] or r['ref_cost'])
                amount = money(r['out_qty']*unit)
                changed.update(out_unit_cost=unit,out_amount=amount,formula_note=f'移动平均 {value} ÷ {n}，发出 {r["out_qty"]}')
                if r['bill_type'] in stock.ISSUES:
                    changed['wip_in'] = amount
                if r['bill_type']=='inv_transfer':
                    transfers[r['line_id']] = (unit,amount)
                if r['line_id']:
                    update('erp_bill_line',r['line_id'],dict(unit_cost=unit,cost_amount=amount))
            elif r['in_qty'] and r['line_id'] in transfers:
                unit,amount = transfers[r['line_id']]
                changed.update(in_unit_cost=unit,in_amount=amount)
        r.update(changed)
        n = qty(n+r['in_qty']-r['out_qty'])
        value = money(value+r['in_amount']-r['out_amount'])
        balances[key] = n,value
        anomaly = _anomaly(n,value)
        if r['period'] >= p:
            changed.update(bal_qty=n,bal_amount=value,bal_unit_cost=qty(value/n) if n else 0,
                           is_anomaly=bool(anomaly),anomaly_type=anomaly)
            if recalc and r['period']==p and unlocked:
                changed['calc_batch_id'] = batch
            update(LEDGER,r['id'],changed)
    for (w,m),(n,amount) in balances.items():
        update('inv_balance',stock.pool(w,m)['id'],dict(on_hand_qty=n,total_cost=amount,unit_cost=qty(amount/n) if n else 0))


def _work_cost(p):
    from .bills import _work_source
    orders = defaultdict(lambda: dict(issues=defaultdict(float),receipts=[]))
    for l in rows("""SELECT l.*,h.bill_type,h.bill_no,h.period,h.is_cost_locked,h.voucher_id
                  FROM erp_bill_line l JOIN erp_bill_header h ON h.id=l.bill_id
                  WHERE h.bill_type IN ('sub_issue','sub_return_mat','sub_inbound','prd_issue','prd_return_mat','prd_inbound')
                  AND h.audit_status='audited' AND h.period<=? ORDER BY h.bill_date,l.id""",(p,)):
        order, product = _work_source(l)
        if not product or l['extra_json'].get('free_rework'):
            continue
        group = orders[product['id']]
        group['order'] = order
        if l['bill_type'].endswith('inbound'):
            group['receipts'].append(l)
        else:
            sign = -1 if l['bill_type'] in stock.MAT_RETURNS else 1
            group['issues'][l['material_id']] += sign*l['cost_amount']
    results = []
    for product, group in orders.items():
        order, receipts = group['order'],group['receipts']
        if not receipts or not any(l['period']==p for l in receipts):
            continue
        children = rows('SELECT * FROM subm_work_order_material WHERE product_line_id=?',(product,))
        if not children:
            continue
        absorb = order['close_state']=='H' and not strict() and not order['extra_json'].get('residual_disposition')
        net = defaultdict(float)
        used = defaultdict(float)
        for w in children:
            net[w['material_id']] += w['issued_qty'] - w['returned_qty']
            used[w['material_id']] += w['consumed_qty']
        issued = money(sum(group['issues'].values()))
        consumed = issued if absorb else money(sum(
            cost*min(1,used[mid]/net[mid]) for mid,cost in group['issues'].items() if net[mid]>0))
        pending = money(issued - consumed)
        if order['extra_json'].get('residual_disposition') in ('return_to_main','rd_scrap_expense','deduct_supplier'):
            pending = 0
        mutable = []
        for l in receipts:
            if l['voucher_id'] or l['is_cost_locked'] or l['period']!=p:
                consumed = money(consumed - (l['cost_amount']-l['amount_excl']))
            else:
                mutable.append(l)
        remaining = sum(abs(l['qty']) for l in mutable)
        for l in mutable:
            amount = money(consumed*abs(l['qty'])/remaining)
            consumed = money(consumed-amount)
            remaining -= abs(l['qty'])
            cost = money(l['amount_excl']+amount)
            unit = qty(cost/abs(l['qty']))
            note = f"材料 {amount:.2f} + 工费 {l['amount_excl']:.2f}，剩余在制 {pending:.2f}"
            if absorb:
                note += '，手工关闭，结转发出余料'
            update('erp_bill_line',l['id'],dict(unit_cost=unit,cost_amount=cost))
            execute('UPDATE inv_cost_ledger SET in_unit_cost=?,in_amount=?,wip_out=?,formula_note=? WHERE line_id=?',
                    (unit,cost,amount,note,l['id']))
            results.append(dict(order_id=order['id'],order_no=order['bill_no'],bill_no=l['bill_no'],
                                bill_id=l['bill_id'],material_cost=amount,fee=l['amount_excl'],total_cost=cost,
                                unit_cost=unit,remaining_wip_cost=pending,formula_note=note,
                                residual_disposition=order['extra_json'].get('residual_disposition')))
    return results


def _normalize(p):
    # Post an explicit, auditable correction at the end of the period, never edit locked rows.
    from .finance import _save_voucher, _end
    fixed = []
    for r in _ending(p):
        value = r['bal_amount']
        if r['bal_qty'] or not 0 < abs(value) <= .05:
            continue
        diff = -value
        name = '清仓尾差归零 ' + r['bill_no']
        v = _save_voucher(p,_end(p),name,[dict(account_code='1403',debit=diff),dict(account_code='6602',credit=diff)])
        h = dict(bill_type='inv_cost_adjust',bill_no='AUTO-'+p+'-'+v['display_no'],bill_date=_end(p),period=p)
        stock.record(h,r | dict(id=None),r['warehouse_id'],'adjust',0,diff,name,fixed=True)
        fixed.append(dict(material_id=r['material_id'],warehouse_id=r['warehouse_id'],amount=diff,voucher_no=v['display_no']))
    if fixed:
        replay(p,False)
    return fixed


@router.post('/cost/recalculate')
def calculate(body: dict = Body(default_factory=dict)):
    p = _period(body.get('period'))
    check_open(p)
    scope = body.get('scope','all')
    if scope not in ('outbound','subcontract','all'):
        fail('未知核算范围',status=400)
    replay(p,scope!='subcontract')
    work = _work_cost(p) if scope!='outbound' else []
    if work:
        replay(p,scope=='all')
    tails = _normalize(p) if strict() and scope!='subcontract' else []
    return dict(period=p,scope=scope,items=work,subcontract=work,tail_adjustments=tails,
                anomaly_count=len(anomalies(p)['items']),message='成本重算完成')


def _ledger(p,material_id=None,warehouse_id=None):
    return rows("""SELECT l.*,w.name warehouse_name,m.number material_number,m.name material_name
        FROM inv_cost_ledger l JOIN bd_warehouse w ON w.id=l.warehouse_id JOIN bd_material m ON m.id=l.material_id
        WHERE l.period=? AND (? IS NULL OR l.material_id=?) AND (? IS NULL OR l.warehouse_id=?)""" + ORDER,
        (p,material_id,material_id,warehouse_id,warehouse_id))


@router.get('/cost/ledger')
def ledger(period: str | None=None, material_id: int | None=None, warehouse_id: int | None=None):
    p = _period(period)
    return dict(period=p,items=_ledger(p,material_id,warehouse_id))


def _ending(p):
    return list({(r['warehouse_id'],r['material_id']):r for r in _ledger(p)}.values())


@router.get('/cost/anomalies')
def anomalies(period: str | None=None):
    p = _period(period)
    return dict(period=p,items=[dict(r,ledger_id=r['id'],adjust_amount=-r['bal_amount'])
                                for r in _ending(p) if r['is_anomaly']])


@router.post('/cost/fix-anomaly')
def fix_anomaly(body: dict):
    from .bills import create_bill, audit_bill
    from .finance import _end
    p = _period(body.get('period'))
    check_open(p)
    lid = body.get('ledger_id') or body.get('id')
    matches = [r for r in anomalies(p)['items'] if (r['id']==lid if lid else
               (r['warehouse_id']==body.get('warehouse_id') and r['material_id']==body.get('material_id')))]
    if len(matches)!=1:
        fail('期末异常已变化，请重新查询','STALE_ANOMALY','M-07')
    r = matches[0]
    if r['bal_qty']<0:
        fail('数量为负，请先补录真实入库','NEGATIVE_STOCK','M-07')
    delta = money(body.get('target_amount',0)-r['bal_amount'])
    if not delta:
        fail('无需调整',status=400)
    amounts = [1,money(delta-1)] if delta!=1 else [2,-1]
    lines = [dict(material_id=r['material_id'],warehouse_id=r['warehouse_id'],qty=0,cost_amount=a) for a in amounts]
    bill = create_bill(dict(bill_type='inv_cost_adjust',bill_date=_end(p),lines=lines,remark='期末结存异常两行拆解调整'))
    detail = audit_bill(bill['id'])
    replay(p,False)
    return {**detail,'bill':detail,'adjust_amount':delta}


@router.get('/cost/zero-cost-bills')
def zero_cost(period: str | None=None):
    p = _period(period)
    return dict(items=rows("""SELECT l.*,l.id line_id,b.bill_no,b.bill_type,m.name material_name,
           m.number material_number,m.ref_cost FROM erp_bill_line l JOIN erp_bill_header b ON b.id=l.bill_id
           JOIN bd_material m ON m.id=l.material_id JOIN bd_warehouse w ON w.id=l.warehouse_id
           WHERE b.period=? AND b.stock_state='posted' AND b.voucher_id IS NULL AND b.is_cost_locked=0
           AND w.is_costed=1 AND l.qty<>0 AND l.cost_amount=0""",(p,)))


@router.post('/cost/fill-zero-cost')
def fill(body: dict):
    p = _period(body.get('period'))
    check_open(p)
    eligible = {r['id']:r for r in zero_cost(p)['items']}
    items = body.get('items') or body.get('lines') or [body]
    count = 0
    for item in items:
        lid = item.get('line_id') or item.get('id')
        line = eligible.pop(lid,None)
        unit = qty(item.get('unit_cost',item.get('price',0)))
        if not line or unit<=0:
            fail('请选择尚未制证的无成本分录并提供正单价','INVALID_FILL')
        amount = money(unit*abs(line['qty']))
        update('erp_bill_line',lid,dict(unit_cost=unit,cost_amount=amount))
        for r in rows('SELECT * FROM inv_cost_ledger WHERE line_id=?',(lid,)):
            side = 'in' if r['in_qty'] else 'out'
            signed = money(r[side+'_qty']*unit)
            update(LEDGER,r['id'],{side+'_unit_cost':unit,side+'_amount':signed,'fixed_cost':True})
        count += 1
    replay(p,False)
    return dict(updated_count=count,items=zero_cost(p)['items'])


def residual_posting(order, choice, materials, reverse=False):
    """Carry the disposition separately, leaving historical issued/consumed counts intact."""
    from .bills import _work_source, DISPOSITIONS
    if reverse:
        stock._unpost(order, [])
        replay(order['period'],False)
        return
    from .finance import _end
    h = dict(order,bill_date=_end(order['period']))
    issue_values = defaultdict(float)
    for l in rows("""SELECT l.*,h.bill_type FROM erp_bill_line l JOIN erp_bill_header h ON h.id=l.bill_id
                     WHERE h.bill_type IN ('sub_issue','sub_return_mat') AND h.audit_status='audited'"""):
        src, product = _work_source(l)
        if src and src['id']==order['id']:
            key = (product['id'],l['material_id'])
            issue_values[key] += l['cost_amount'] * (-1 if l['bill_type']=='sub_return_mat' else 1)
    for residual in materials:
        work = get('subm_work_order_material',residual['work_material_id'])
        m = get('bd_material',work['material_id'])
        key = (work['product_line_id'],m['id'])
        issued = scalar("""SELECT sum(issued_qty-returned_qty) FROM subm_work_order_material
                           WHERE product_line_id=? AND material_id=?""",key)
        amount = money(issue_values[key]*residual['qty']/issued) if issued else 0
        residual['amount'] = amount
        wh = work['warehouse_id']
        if choice=='return_to_main':
            wh = m['default_wh_id'] or wh
        elif choice=='keep_in_oem_pool':
            wh = scalar("SELECT id FROM bd_warehouse WHERE wh_type='non_cost_oem' AND status='active' ORDER BY id")
            if not wh:
                fail('请先设置客供不核算成本仓','MISSING_OEM_POOL','M-04')
        movement = choice in ('return_to_main','keep_in_oem_pool')
        if movement and m['is_serial']:
            fail('请按序列号办理退料，再关单','SERIAL_RETURN_REQUIRED','M-04')
        if not wh or get('bd_warehouse',wh)['status']!='active':
            fail('请确认余料去向仓库可用','WAREHOUSE_DISABLED','M-04')
        if movement:
            residual['destination_warehouse_id'] = wh
        # An OEM pool is off the warehouse valuation ledger. Its value remains
        # in 1408. A proposed supplier deduction does not create a cash payment.
        target = {'return_to_main':'1403','keep_in_oem_pool':'1408',
                  'deduct_supplier':'2202.02','rd_scrap_expense':'5301'}[choice]
        residual['account_code'] = target
        stock.record(h,residual,wh,'in' if movement else 'adjust',
                     residual['qty'] if movement else 0,amount if choice=='return_to_main' else 0,
                     f"余料{DISPOSITIONS[choice]}，{target} {amount:.2f}",
                     wip_out=0 if choice=='keep_in_oem_pool' else amount,
                     fixed=True,split={target:amount})
    replay(order['period'],False)
