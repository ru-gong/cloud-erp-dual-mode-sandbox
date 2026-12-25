"""Unified bill lifecycle. A saved downstream draft already occupies its source."""
from collections import defaultdict, deque
from datetime import date
import math
from uuid import uuid4

from fastapi import APIRouter

from .common import (
    check_open, execute, fail, get, insert, money, now, one, period, qty, rows, scalar, strict, update,
)

# Keep the explicit enumeration in section 5.3, including all AR/AP subtypes.
_DOMAINS = {
    'purchase': {
        'pur_req': '采购申请单', 'pur_order': '采购订单', 'pur_receive_notice': '收料通知单',
        'pur_inbound': '采购入库单', 'pur_return': '采购退货单',
    },
    'sales': {
        'sal_forecast': '销售预测单', 'sal_order': '销售订单', 'sal_outbound': '销售出库单',
        'sal_return': '销售退货单', 'sal_exchange': '销售换货单',
    },
    'inventory': {
        'inv_transfer': '调拨移仓单', 'inv_other_in': '其他入库单', 'inv_other_out': '其他出库单',
        'inv_count_gain': '盘盈单', 'inv_count_loss': '盘亏单', 'inv_cost_adjust': '入库成本调整单',
    },
    'production': {
        'eng_ecn': '工程变更单', 'prd_mo': '生产任务单', 'prd_issue': '生产领料单',
        'prd_return_mat': '生产退料单', 'prd_inbound': '产品入库单',
    },
    'subcontract': {
        'sub_order': '委外加工单', 'sub_issue': '委外发料单', 'sub_return_mat': '委外退料单',
        'sub_scrap': '材料报废单', 'sub_receive_notice': '委外收料通知单',
        'sub_inbound': '委外产品入库单', 'sub_return_notice': '委外退料通知单',
        'sub_return': '委外产品退货单', 'sub_fee': '委外加工费用单',
        'sub_fee_return': '委外加工费(退货)', 'oem_order': '受托加工单',
        'oem_mat_in': '客供料入库单', 'oem_mat_out': '客供料退回单',
    },
    'quality': {'qms_iqc': '采购质检单', 'qms_sub_qc': '委外质检单', 'qms_fqc': '生产质检单'},
    'arap': {
        'ap_invoice': '采购发票', 'ap_red_invoice': '采购红字发票', 'ar_invoice': '销售发票',
        'ar_red_invoice': '销售红字发票', 'ap_pay_apply': '付款申请单', 'ap_payment': '付款单',
        'ap_refund': '采购退款单', 'ar_receipt': '收款单', 'ar_refund': '销售退款单',
        'ap_verify': '应付核销单', 'ar_verify': '应收核销单',
    },
}
LABELS = {k: v for domain in _DOMAINS.values() for k, v in domain.items()}
WORK = {'sub_order', 'prd_mo'}
ISSUE = {'sub_issue', 'prd_issue'}
RETURN_MAT = {'sub_return_mat', 'prd_return_mat'}
COMPLETION = {'sub_inbound', 'prd_inbound'}
INVOICE = {'ap_invoice', 'ap_red_invoice', 'ar_invoice', 'ar_red_invoice'}
REFUND = {'sub_fee_return', 'ap_red_invoice', 'ar_red_invoice', 'ap_refund', 'ar_refund'}
RETURNS = {'pur_return', 'sal_return', 'sub_return', 'sub_fee_return', 'sub_return_mat', 'prd_return_mat'}
_PAYMENT = {'ap_payment', 'ar_receipt', 'ap_refund', 'ar_refund'}
_VERIFY = {'ap_verify', 'ar_verify'}
_TARGETS = {
    'pur_req': 'pur_order',
    'pur_order': 'pur_receive_notice pur_inbound ap_pay_apply',
    'pur_receive_notice': 'qms_iqc pur_inbound pur_return',
    'qms_iqc': 'pur_inbound pur_return',
    'pur_inbound': 'pur_return ap_invoice qms_iqc',
    'pur_return': 'ap_red_invoice',
    'sal_forecast': 'sal_order prd_mo sub_order',
    'sal_order': 'sal_outbound prd_mo sub_order pur_req',
    'sal_outbound': 'sal_return sal_exchange ar_invoice',
    'sal_return': 'ar_red_invoice sal_exchange',
    'sal_exchange': 'sal_return sal_outbound ar_invoice ar_red_invoice',
    'prd_mo': 'prd_issue prd_return_mat prd_inbound qms_fqc',
    'prd_issue': 'prd_return_mat',
    'prd_inbound': 'qms_fqc',
    'qms_fqc': 'prd_inbound',
    'sub_order': 'sub_issue sub_return_mat sub_scrap sub_receive_notice sub_inbound',
    'sub_issue': 'sub_return_mat sub_scrap',
    'sub_receive_notice': 'qms_sub_qc sub_inbound sub_return_notice',
    'qms_sub_qc': 'sub_inbound sub_return_notice sub_return',
    'sub_inbound': 'qms_sub_qc sub_return_notice sub_return sub_fee',
    'sub_return_notice': 'sub_return',
    'sub_return': 'sub_fee_return',
    'sub_fee': 'sub_fee_return ap_invoice ap_payment',
    'sub_fee_return': 'ap_red_invoice ap_refund',
    'oem_order': 'oem_mat_in sal_outbound',
    'oem_mat_in': 'oem_mat_out',
    'ap_invoice': 'ap_red_invoice ap_pay_apply ap_payment',
    'ap_pay_apply': 'ap_payment',
    'ap_red_invoice': 'ap_refund',
    'ar_invoice': 'ar_red_invoice ar_receipt',
    'ar_red_invoice': 'ar_refund',
}
TARGETS = {k: _TARGETS.get(k, '').split() for k in LABELS}


def _partner(t):
    if t.startswith(('sal_', 'ar_', 'oem_')):
        return 'customer'
    if t.startswith(('pur_', 'ap_', 'sub_')) or t in ('qms_iqc', 'qms_sub_qc'):
        return 'supplier'
    return 'none'


def _pushes(t):
    return [dict(target_type=v, label=LABELS[v]) for v in TARGETS[t]]


META = {
    t: dict(bill_type=t, label=label, domain=domain, partner_type=_partner(t),
            source_types=[k for k, choices in TARGETS.items() if t in choices],
            push_targets=_pushes(t), has_work_materials=t in WORK)
    for domain, types in _DOMAINS.items() for t, label in types.items()
}

router = APIRouter()
HEADER = 'erp_bill_header'
LINE = 'erp_bill_line'
MAT = 'subm_work_order_material'
EPS = 0.0000005


def _lines(bill_id):
    return rows('SELECT * FROM erp_bill_line WHERE bill_id=? ORDER BY seq,id', (bill_id,))


def _materials(bill_id):
    return rows('SELECT * FROM subm_work_order_material WHERE bill_id=? ORDER BY seq,id', (bill_id,))


def _name(table, key):
    return scalar(f'SELECT name FROM {table} WHERE id=?', (key,)) if key else None


def summary(header):
    h = header.copy()
    h.pop('stock_state', None)
    kind = h.get('partner_type')
    h['partner_name'] = _name('bd_' + kind, h.get('partner_id')) if kind in ('customer', 'supplier') else None
    h['warehouse_name'] = _name('bd_warehouse', h.get('warehouse_id'))
    h['bill_type_label'] = LABELS.get(h['bill_type'], h['bill_type'])
    h['is_cost_locked'] = bool(h.get('is_cost_locked'))
    return h


def _line_dto(row, work=False):
    m = get('bd_material', row['material_id'])
    row.update(material_name=m['name'], material_number=m['number'],
               warehouse_name=_name('bd_warehouse', row['warehouse_id']))
    if work:
        row.update(unit=m['base_unit'], is_key_piece=bool(row['is_key_piece']))
    else:
        row.pop('stock_before_json', None)
        row.update(material_model=m['model'], serial_nos=row.pop('serial_nos_json') or [],
                   in_warehouse_name=_name('bd_warehouse', row['in_warehouse_id']))
    return row


def detail(id):
    h = summary(get(HEADER, id))
    h['lines'] = [_line_dto(l) for l in _lines(id)]
    h['work_materials'] = [_line_dto(w, True) for w in _materials(id)]
    h['available_pushes'] = (_pushes(h['bill_type']) if h['close_state'] == 'C'
                             and h['audit_status'] == 'audited' else [])
    for prefix, suffix, key in [('src', 'dst', 'upstream_count'), ('dst', 'src', 'downstream_count')]:
        h[key] = scalar(f'SELECT count(distinct {prefix}_bill_id) FROM botp_link '
                        f'WHERE {suffix}_bill_id=? AND active=1', (id,))
    return h


@router.get('/bills/meta')
def metadata():
    return {'items': list(META.values())}


@router.get('/bills')
def list_bills(bill_type: str = '', period: str = '', audit_status: str = '',
               close_state: str = '', keyword: str = '', partner_id: int | None = None):
    query = dict(bill_type=bill_type, period=period, audit_status=audit_status, close_state=close_state,
                 partner_id=partner_id)
    filters = {k: v for k, v in query.items() if v}
    where = ' AND '.join(f'{field}=?' for field in filters) or '1'
    bills = [summary(h) for h in rows(f'SELECT * FROM erp_bill_header WHERE {where} '
                                     'ORDER BY bill_date DESC,id DESC', tuple(filters.values()))]
    if keyword.strip():
        key = keyword.strip().casefold()
        matching = {l['bill_id'] for l in rows(
            'SELECT l.bill_id,m.name,m.number,m.model FROM erp_bill_line l '
            'JOIN bd_material m ON l.material_id=m.id')
            if any(key in str(l[field]).casefold() for field in ('name', 'number', 'model'))}
        bills = [h for h in bills if h['id'] in matching or any(
            key in (h.get(field) or '').casefold() for field in
            ('bill_no', 'bill_type_label', 'partner_name', 'warehouse_name', 'remark', 'src_bill_no'))]
        # A reference to the searched number on another bill must not hide the original.
        bills.sort(key=lambda h: h['bill_no'].casefold() != key)
    audited = sum(h['audit_status'] == 'audited' for h in bills)
    return dict(items=bills,
                summary=dict(total_count=len(bills), audited_count=audited,
                             unaudited_count=len(bills) - audited,
                             closed_count=sum(h['close_state'] == 'H' for h in bills),
                             total_amount_incl=money(sum(h['total_amount_incl'] for h in bills))))


def _walk(bill_id, up):
    src, dst = ('dst', 'src') if up else ('src', 'dst')
    seen, todo, result = {bill_id}, deque([(bill_id, 0)]), []
    while todo:
        key, hop = todo.popleft()
        for link in rows(f'SELECT {dst}_bill_id AS bill_id, sum(linked_qty) AS q, sum(linked_amount) AS a '
                         f'FROM botp_link WHERE {src}_bill_id=? AND active=1 GROUP BY {dst}_bill_id', (key,)):
            tip = link['bill_id']
            if tip not in seen:
                seen.add(tip)
                node = summary(get(HEADER, tip))
                node.update(bill_id=tip, hop=hop+1, linked_qty=qty(link['q'] or 0),
                            linked_amount=money(link['a'] or 0))
                result.append(node)
                todo.append((tip, hop+1))
    return result


@router.get('/bills/{id}/trace')
def trace(id: int):
    current = summary(get(HEADER, id))
    return dict(current=dict(current, bill_id=id, hop=0),
                upstream=_walk(id, True), downstream=_walk(id, False))


def _number(value, name='数量'):
    try:
        n = float(value or 0)
    except (TypeError, ValueError):
        fail(name+'格式不正确', status=400)
    if not math.isfinite(n) or abs(n) > 1e14:
        fail(name+'超出范围', status=400)
    return n


def _rate(value):
    n = _number(value, '比率')
    if not 0 <= n <= 100:
        fail('税率或折扣率超出范围', status=400)
    return n / 100 if n > 1 else n


def build_materials(bill_id, manual=None):
    """Expand BOM lines per product, retaining issued buckets on ECN synchronization."""
    from .operations import loss
    old = defaultdict(deque)
    for row in _materials(bill_id):
        old[row['product_line_id'], row['material_id']].append(row)
    products = _lines(bill_id)
    product_ids = {p['id'] for p in products}
    if manual is not None and len(products) > 1 and any(w.get('product_line_id') not in product_ids for w in manual):
        fail('多产品用料明细须指定本单产品分录')
    seq = 0
    for product in products:
        if manual is not None:
            children = [w for w in manual if w.get('product_line_id') in (None, product['id'])]
        else:
            children = rows('SELECT * FROM bd_bom_line WHERE bom_id=? AND issue_pattern<>? ORDER BY seq',
                            (product['bom_id'], 'no_issue'))
        for w in children:
            child = get('bd_material', w.get('child_material_id') or w.get('material_id'))
            key = (product['id'], child['id'])
            seq += 1
            unit = _number(w.get('unit_qty')) if 'unit_qty' in w else _number(w.get('std_qty'))/product['qty']
            rate = _number(w.get('scrap_rate'))
            fixed = _number(w.get('fixed_loss'))
            std = qty(unit * product['qty'])
            if unit < 0 or fixed < 0 or rate < 0:
                fail('用量、损耗率与固定损耗不能为负数', guard_id='M-03')
            plan = loss(std, rate, fixed, child['round_issue_up'])
            wh = (w.get('issue_wh_id') or w.get('warehouse_id') or child.get('backflush_wh_id')
                  or child['default_wh_id'] or product['warehouse_id'])
            if wh:
                get('bd_warehouse', wh)
            pattern = w.get('issue_pattern') or ('backflush' if child['is_backflushed'] else 'direct')
            if pattern not in ('direct', 'backflush'):
                fail('用料明细的发料方式应为直领或倒冲')
            data = dict(bill_id=bill_id, product_line_id=product['id'], seq=seq,
                        material_id=child['id'], bom_line_id=w.get('bom_line_id') if manual is not None else w['id'],
                        unit_qty=unit, scrap_rate=rate, fixed_loss=fixed, std_qty=std,
                        loss_qty=qty(plan-std), plan_qty=plan, issue_pattern=pattern,
                        warehouse_id=wh, position_no=w.get('position_no') or '',
                        is_key_piece=bool(w.get('is_key_piece', child['is_key_piece'])))
            if old[key]:
                prev = old[key].popleft()
                data['unissued_qty'] = max(0, qty(plan-prev['issued_qty']+prev['returned_qty']))
                update(MAT, prev['id'], data)
            else:
                insert(MAT, dict(data, unissued_qty=plan))
    for group in old.values():
        for orphan in group:
            if orphan['issued_qty'] or orphan['consumed_qty']:
                fail('工程变更移除了已有发料或消耗记录的子件，须先办理退料')
            execute('DELETE FROM subm_work_order_material WHERE id=?', (orphan['id'],))


def _ancestors(line):
    """Direct line ancestry, never cross-reference other rows of a merged bill."""
    visited = set()
    while line.get('src_line_id') and line['src_line_id'] not in visited:
        visited.add(line['src_line_id'])
        line = get(LINE, line['src_line_id'])
        yield get(HEADER, line['bill_id']), line


def _downstream(line_id):
    return rows('SELECT l.*,h.bill_type,h.audit_status FROM botp_link b '
                'JOIN erp_bill_line l ON b.dst_line_id=l.id JOIN erp_bill_header h ON h.id=l.bill_id '
                'WHERE b.src_line_id=? AND b.active=1 AND b.dst_bill_id=l.bill_id', (line_id,))


def _progress(line, kind):
    """Compute independent execution, invoice, return and repair counters from active edges."""
    result = defaultdict(float)
    targets = {
        'sub_order': {'sub_inbound'}, 'prd_mo': {'prd_inbound'},
        'pur_order': {'pur_inbound'}, 'sal_order': {'sal_outbound'},
        'sub_receive_notice': {'sub_inbound'}, 'pur_receive_notice': {'pur_inbound'},
        'oem_order': {'sal_outbound'},
    }.get(kind, set(TARGETS.get(kind, [])) - RETURNS - INVOICE)
    pending = deque(_downstream(line['id']))
    seen = set()
    while pending:
        dst = pending.popleft()
        if dst['id'] in seen or dst['material_id'] != line['material_id']:
            continue
        seen.add(dst['id'])
        t, n = dst['bill_type'], abs(dst['qty'])
        if t in targets:
            key = 'replacement' if (dst.get('extra_json') or {}).get('free_rework') else 'done'
            result[key] += n
            if kind == 'sub_order' and key == 'done':
                result['received_material_cost'] += max(0, dst['cost_amount']-abs(dst['amount_excl']))
        if t in RETURNS:
            result['returned'] += n
            if t == 'sub_return' and dst['audit_status'] == 'audited':
                result['approved_return'] += n
        if t in INVOICE:
            result['invoiced'] += n
        if t == 'qms_sub_qc' and dst['audit_status'] == 'audited':
            result['rejected'] += max(dst['reject_qty'], dst['rework_qty'])
        if t in {'sub_receive_notice', 'pur_receive_notice', 'qms_iqc', 'qms_sub_qc',
                 'sub_return_notice', 'qms_fqc'} or (t in COMPLETION | {'pur_inbound', 'sal_outbound'}
                                                    and kind in WORK | {'pur_order', 'sal_order'}):
            pending.extend(_downstream(dst['id']))
    return result


def _remaining_repair(src, line):
    if src['bill_type'] != 'sub_order':
        return 0
    p = _progress(line, 'sub_order')
    # An inspection and its physical return describe the same rejected units.
    return max(0, qty(max(p['approved_return'], p['rejected']) - p['replacement']))


def _refresh(bill_id, visited=None):
    """Rebuild from edges on edit, deletion, audit, close and reopen."""
    if visited is None:
        visited = set()
    if bill_id in visited:
        return
    visited.add(bill_id)
    h = get(HEADER, bill_id)
    t, closed = h['bill_type'], h['close_state'] == 'H'
    done, total = 0, 0
    for line in _lines(bill_id):
        p = _progress(line, t)
        n = abs(line['qty'])
        finished = qty(p['done'])
        if t in WORK | {'pur_order', 'sal_order'} and finished > n+EPS:
            fail(f"源单 [{h['bill_no']}] 累计执行量超过订购数量", 'BOTP_OVERDRAW')
        if t == 'sub_order' and p['replacement'] > max(p['approved_return'], p['rejected']) + EPS:
            fail(f"委外加工单 [{h['bill_no']}] 已使用返修额度，请先删除对应的免费补交单！",
                 'REWORK_LOCKED', 'M-05')
        update(LINE, line['id'], dict(
            in_out_qty=finished, un_in_out_qty=0 if closed else max(0, qty(n-finished)),
            ivc_qty=qty(p['invoiced']), un_ivc_qty=0 if closed else max(0, qty(n-p['invoiced'])),
            rtn_qty=qty(p['returned']), line_close_state=h['close_state']))
        done += finished
        total += n
    state = 0 if done <= EPS else (1 if done+EPS < total else 2)
    verb = '出库' if t.startswith('sal_') else '入库'
    update(HEADER, bill_id, dict(exec_status='已关闭' if closed else ('未执行', '部分执行', '已完成')[state],
                                 inbound_status=('未', '部分', '全部')[state]+verb, updated_at=now()))
    for link in rows('SELECT DISTINCT src_bill_id FROM botp_link WHERE dst_bill_id=? AND active=1', (bill_id,)):
        _refresh(link['src_bill_id'], visited)


def _capacity(h, l, target):
    """Return the maximum available for one push and whether it is free rework."""
    t = h['bill_type']
    n = abs(l['qty'])
    if h['close_state'] != 'C' or l['line_close_state'] != 'C':
        return 0, False
    if t in WORK | {'sal_order', 'pur_order', 'pur_receive_notice', 'sub_receive_notice'} and target in (
            COMPLETION | {'pur_inbound', 'sal_outbound'}):
        p = _progress(l, t)
        avail = max(0, qty(n-max(l['in_out_qty'], p['done'])))
        if not avail and target == 'sub_inbound' and strict():
            return _remaining_repair(h, l), True
        return avail, False
    if target in INVOICE and t not in INVOICE | {'sal_exchange'}:
        return max(0, qty(n-_progress(l, t)['invoiced'])), False
    if t.startswith('qms_'):
        if target in RETURNS | {'sub_return_notice'}:
            n = min(n, max(l['reject_qty'], l['rework_qty'] + l['scrap_qty']))
        else:
            if l['src_bill_type'] in COMPLETION | {'pur_inbound'}:
                return 0, False
            n = min(n, l['qualify_qty'])
    used = sum(abs(d['qty']) for d in _downstream(l['id']) if d['bill_type'] == target)
    if target in RETURNS:
        used = max(used, _progress(l, t)['returned'])
    return max(0, qty(n-used)), False


def _source_fields(h, l):
    return dict(src_bill_id=h['id'], src_bill_no=h['bill_no'], src_bill_type=h['bill_type'],
                src_line_id=l['id'], src_seq=l['seq'])


def _source_candidates(h, target):
    for l in _lines(h['id']):
        if h['bill_type'] in WORK and target in (ISSUE | RETURN_MAT | {'sub_scrap'}):
            for work in rows('SELECT * FROM subm_work_order_material WHERE product_line_id=? '
                             "AND line_close_state='C' ORDER BY seq", (l['id'],)):
                if target in ISSUE:
                    if work['issue_pattern'] == 'backflush':
                        continue
                    draft_qty = scalar("""SELECT sum(l.qty) FROM erp_bill_line l
                        JOIN erp_bill_header h ON l.bill_id=h.id
                        WHERE h.audit_status='unaudited' AND h.bill_type=?
                        AND json_extract(l.extra_json,'$.work_material_id')=?""",
                                       (target, work['id']), 0)
                    n = qty(work['unissued_qty']-draft_qty)
                else:
                    n = qty(work['issued_qty'] - work['returned_qty'] - work['consumed_qty'])
                if n > 0:
                    yield l, dict(material_id=work['material_id'], warehouse_id=work['warehouse_id'],
                                  qty=n, price_excl=0, tax_rate=0, position_no=work['position_no'],
                                  extra_json={'work_material_id': work['id']})
            continue
        n, free = _capacity(h, l, target)
        if n > EPS:
            price = 0 if free else l['price_excl']
            if target in WORK:
                price = get('bd_material', l['material_id'])['outsource_price'] if target == 'sub_order' else 0
            yield l, dict(material_id=l['material_id'], warehouse_id=l['warehouse_id'],
                          unit=l['unit'], qty=n, price_excl=price, tax_rate=l['tax_rate'],
                          discount_rate=l['discount_rate'], lot_no=l['lot_no'], bom_id=l['bom_id'],
                          bom_version=l['bom_version'], position_no=l['position_no'],
                          extra_json={'free_rework': True} if free else {},
                          remark='判退返修免费补交，承接原在制材料' if free else '')


@router.get('/bills/sources')
def sources(target_type: str, partner_id: int | None = None):
    if target_type not in META:
        fail('请选择有效目标单据类型', status=400)
    items = []
    for h in rows("SELECT * FROM erp_bill_header WHERE audit_status='audited' AND close_state='C' "
                  'ORDER BY bill_date DESC,id DESC'):
        if h['bill_type'] not in META[target_type]['source_types'] or (partner_id and h['partner_id'] != partner_id):
            continue
        lines = []
        for l, proposed in _source_candidates(h, target_type):
            row = _line_dto(l.copy())
            row.update(proposed)
            row.update(_source_fields(h, l))
            row['un_in_out_qty'] = row['available_qty'] = proposed['qty']
            m = get('bd_material', proposed['material_id'])
            row.update(material_number=m['number'], material_name=m['name'], material_model=m['model'],
                       warehouse_name=_name('bd_warehouse', row['warehouse_id']), unit=m['base_unit'])
            lines.append(row)
        if lines:
            items.append(dict(summary(h), lines=lines))
    return {'items': items}


@router.get('/bills/{id}')
def get_bill(id: int):
    return detail(id)


def _unavailable(h, target):
    if h['bill_type'] == 'sub_order' and target == 'sub_inbound':
        fail('该委外加工单已全部入库，已下推完成，无可用补交额度！', 'BOTP_COMPLETE', 'M-05')
    fail(f"源单 [{h['bill_no']}] 已下推完成，或超出可下推数量！", 'BOTP_COMPLETE')


def _check_source(src, target, partner_id):
    if src['audit_status'] != 'audited' or src['close_state'] != 'C':
        fail('仅允许引用已审核、未关闭的源单', 'SOURCE_UNAVAILABLE')
    if target not in TARGETS.get(src['bill_type'], ()):
        fail(f"{LABELS[src['bill_type']]} 不可下推 {LABELS[target]}", 'INVALID_TARGET')
    if (partner_id and src['partner_id'] and src['partner_type'] == _partner(target)
            and src['partner_id'] != partner_id):
        fail('源单往来单位与当前单据不一致', 'SOURCE_PARTNER')


def _resolve_source(h, raw, mid, n, extra):
    target = h['bill_type']
    l = get(LINE, raw['src_line_id']) if raw.get('src_line_id') else None
    sid = raw.get('src_bill_id') or (l and l['bill_id']) or h.get('src_bill_id')
    if not sid:
        return {}, False
    src = get(HEADER, sid)
    if sid == h.get('id'):
        fail('单据不能关联自身')
    if not h['partner_id'] and src['partner_type'] == h['partner_type'] and src['partner_id']:
        h.update(partner_id=src['partner_id'], settle_partner_id=src['settle_partner_id'] or src['partner_id'])
    _check_source(src, target, h['partner_id'])
    component = src['bill_type'] in WORK and target in (ISSUE | RETURN_MAT | {'sub_scrap'})
    if not l:
        products = [r for r in _lines(sid) if (component or r['material_id'] == mid)
                    and (not raw.get('src_seq') or raw['src_seq'] == r['seq'])]
        if len(products) != 1:
            fail('请明确指定源单分录', 'SOURCE_LINE_REQUIRED')
        l = products[0]
    if l['bill_id'] != sid or (not component and l['material_id'] != mid) or l['line_close_state'] != 'C':
        fail('源单行已关闭、商品或单号不匹配', 'SOURCE_LINE_INVALID')
    if component:
        work = _component(l['id'], mid, extra.get('work_material_id'))
        extra['work_material_id'] = work['id']
        free = False
    else:
        avail, free = _capacity(src, l, target)
        if n > avail + EPS:
            _unavailable(src, target)
    return _source_fields(src, l), free


def _normalize(h, raw, seq):
    t = h['bill_type']
    if not raw.get('material_id'):
        fail(f'第 {seq} 行请选择商品', status=400)
    m = get('bd_material', raw['material_id'])
    quantity = qty(_number(raw.get('qty')))
    if t in REFUND | {'pur_return', 'sal_return', 'sub_return'}:
        quantity = -abs(quantity)
    elif t != 'sal_exchange' and quantity < 0:
        fail(f'第 {seq} 行数量必须为正数', status=400)
    n = abs(quantity)
    if (not n) != (t == 'inv_cost_adjust'):
        fail('成本调整数量应为零，其他商品分录的数量不能为零', status=400)
    if not isinstance(raw.get('extra_json') or {}, dict):
        fail('分录扩展字段格式错误', status=400)
    extra = dict(raw.get('extra_json') or {})
    extra.pop('free_rework', None)
    extra.pop('consumption', None)
    source, free = _resolve_source(h, raw, m['id'], n, extra)
    if free:
        extra['free_rework'] = True
    serials = raw.get('serial_nos') or []
    if not isinstance(serials, list) or any(not isinstance(s, str) or not s.strip() for s in serials):
        fail('序列号应为非空字符串列表', 'SERIAL_INVALID')
    serials = [s.strip() for s in serials]
    rate = _rate(raw.get('tax_rate', m['tax_rate']))
    discount = _rate(raw.get('discount_rate', 0))
    price = raw.get('price_excl')
    if price is None:
        if raw.get('tax_price') is not None:
            price = _number(raw.get('tax_price')) / (1+rate)
        elif t.startswith('pur_'):
            price = m['purchase_price']
        elif t.startswith('sal_'):
            price = m['sale_price']
        elif t in {'sub_order', 'sub_inbound', 'sub_fee', 'sub_fee_return'}:
            price = m['outsource_price']
        else:
            price = 0
    price = 0 if free else qty(_number(price, '单价'))
    if t in REFUND | RETURNS:
        price = abs(price)
    gross = money(quantity * price * (1-discount))
    tax = money(gross * rate)
    cost = abs(_number(raw.get('unit_cost'), '单位成本'))
    total_cost = money(n*cost)
    if free:
        # Carry the material share already consumed on the first receipt. No fee,
        # new component issue or arbitrary manual unit cost can enter this pool.
        prior = _progress(get(LINE, source['src_line_id']), 'sub_order')
        cost = qty(prior['received_material_cost']/prior['done']) if prior['done'] else 0
        total_cost = money(n*cost)
    elif t == 'inv_cost_adjust':
        total_cost = money(_number(raw.get('cost_amount', raw.get('amount_excl', price))))
        gross, tax = total_cost, 0
    elif not cost and raw.get('cost_amount'):
        total_cost = abs(money(_number(raw['cost_amount'])))
        cost = qty(total_cost/n)
    checks = {f: qty(_number(raw.get(f))) for f in ('qualify_qty', 'reject_qty', 'rework_qty', 'scrap_qty')}
    # Scrap/rework may subdivide the same rejected units (e.g. 30 pass, 2 reject, 2 scrap).
    checked = checks['qualify_qty'] + max(checks['reject_qty'], checks['scrap_qty']+checks['rework_qty'])
    if t.startswith('qms_') and (min(checks.values()) < 0 or checked > n+EPS):
        fail(f'第 {seq} 行质检各项数量不得为负，合计不得超过送检数', 'QUALITY_QTY')
    bom_id = raw.get('bom_id')
    if t in WORK and not bom_id:
        bom_id = scalar("SELECT id FROM bd_bom WHERE parent_material_id=? AND audit_status='audited' "
                        "ORDER BY is_default DESC,sys_version DESC LIMIT 1", (m['id'],))
    version = raw.get('bom_version')
    if bom_id:
        bom = get('bd_bom', bom_id)
        if bom['parent_material_id'] != m['id'] or (t in WORK and bom['audit_status'] != 'audited'):
            fail('BOM 未审核或母件与当前商品不符', 'BOM_INVALID')
        version = bom['version_label']
    wh = raw.get('warehouse_id') or h.get('warehouse_id') or m['default_wh_id']
    dest = raw.get('in_warehouse_id') or h.get('in_warehouse_id')
    if wh:
        get('bd_warehouse', wh)
    if dest:
        get('bd_warehouse', dest)
    if t == 'inv_transfer' and (not wh or not dest or wh == dest):
        fail('请指定两个不同的调出和调入仓库', 'TRANSFER_WAREHOUSE')
    return dict(seq=seq, material_id=m['id'], warehouse_id=wh, in_warehouse_id=dest,
                unit=raw.get('unit') or m['base_unit'], qty=quantity, un_in_out_qty=n, un_ivc_qty=n,
                price_excl=price, tax_rate=rate, tax_price=qty(price*(1+rate)), discount_rate=discount,
                amount_excl=gross, tax_amount=tax, all_amount=money(gross+tax),
                unit_cost=cost, cost_amount=total_cost, lot_no=raw.get('lot_no'),
                serial_nos_json=serials, position_no=raw.get('position_no'), bom_id=bom_id,
                bom_version=version, extra_json=extra, remark=raw.get('remark') or '', **checks, **source)


def _header(data):
    t = data.get('bill_type')
    if not isinstance(t, str) or t not in META:
        fail('单据类型无效', status=400)
    day = data.get('bill_date') or str(data.get('period') or period())+'-01'
    try:
        day = date.fromisoformat(day).isoformat()
    except (ValueError, TypeError):
        fail('单据日期无效', status=400)
    check_open(day[:7])
    kind = _partner(t)
    partner = data.get('partner_id') if kind != 'none' else None
    settle = data.get('settle_partner_id') if partner else None
    if partner:
        master = get('bd_'+kind, partner)
        settle = settle or master.get(f'settle_{kind}_id') or partner
        get('bd_'+kind, settle)
    if not isinstance(data.get('extra_json') or {}, dict):
        fail('单据扩展字段格式错误', status=400)
    extra = dict(data.get('extra_json') or {})
    for key in ('residual_disposition', 'residual_materials', 'voucher_exempt', 'is_zero_cash_offset',
                'free_rework', 'seed', 'allocations'):
        extra.pop(key, None)
    no = str(data.get('bill_no') or '').strip() or f"{t.upper()}-{uuid4().hex[:10].upper()}"
    return dict(bill_type=t, bill_no=no, bill_date=day, period=day[:7],
                partner_type=kind, partner_id=partner, settle_partner_id=settle,
                warehouse_id=data.get('warehouse_id') or None, in_warehouse_id=data.get('in_warehouse_id') or None,
                currency=data.get('currency') or 'CNY', exchange_rate=_number(data.get('exchange_rate', 1)),
                invoice_type=data.get('invoice_type') or '普通发票', src_bill_id=data.get('src_bill_id') or None,
                src_bill_type=None, src_bill_no=None, discount_amount=money(_number(data.get('discount_amount'))),
                extra_json=extra, remark=data.get('remark') or '', updated_at=now())


def _totals(h, lines, data):
    if lines:
        net = money(sum(l['amount_excl'] for l in lines))
        tax = money(sum(l['tax_amount'] for l in lines))
        if len({l.get('src_bill_id') for l in lines}) == 1:
            h.update({k: lines[0].get(k) for k in ('src_bill_id', 'src_bill_no', 'src_bill_type')})
        else:
            h.update(src_bill_id=None, src_bill_no=None, src_bill_type=None)
        if any(l['extra_json'].get('free_rework') for l in lines):
            h['extra_json']['free_rework'] = True
            if h['discount_amount']:
                fail('返修免费补交单不允许额外调整工费', 'FREE_REWORK_FEE', 'M-05')
    else:
        tax = money(_number(data.get('total_tax')))
        if data.get('total_amount_excl') is None:
            net = money(_number(data.get('total_amount_incl', data.get('amount')))-tax+h['discount_amount'])
        else:
            net = money(_number(data['total_amount_excl']))
        if h['bill_type'] in REFUND:
            net, tax = -abs(net), -abs(tax)
    total = money(net+tax-h['discount_amount'])
    h.update(total_qty=qty(sum(l['qty'] for l in lines)), total_amount_excl=net,
             total_tax=tax, total_amount_incl=total, unsettled_amount=total)


@router.post('/bills/{id}/push-preview')
def push_preview(id: int, data: dict):
    src = get(HEADER, id)
    target = data.get('target_type')
    if not isinstance(target, str) or target not in META:
        fail('请选择有效的下推单据类型', status=400)
    _check_source(src, target, None)
    same = _partner(target) == src['partner_type']
    # Posting a February invoice against a January receipt must not re-enter January.
    day = data.get('bill_date') or max(src['bill_date'], (data.get('period') or period())+'-01')
    body = dict(bill_type=target, bill_date=day,
                partner_id=src['partner_id'] if same else None,
                settle_partner_id=src['settle_partner_id'] if same else None,
                warehouse_id=src['warehouse_id'], src_bill_id=id, lines=[])
    for l, proposed in _source_candidates(src, target):
        if data.get('line_ids') and l['id'] not in data['line_ids']:
            continue
        body['lines'].append(dict(proposed, **_source_fields(src, l)))
    if not body['lines']:
        _unavailable(src, target)
    if data.get('auto_save'):
        return create_bill(body)
    h = _header(body)
    lines = [_normalize(h, raw, i) for i, raw in enumerate(body['lines'], 1)]
    _totals(h, lines, body)
    return dict(summary(h), id=0, audit_status='unaudited', close_state='C',
                exec_status='未执行', inbound_status='未入库', pay_status='未结算', settled_amount=0,
                lines=[_line_dto(l) for l in lines], work_materials=[], available_pushes=[],
                upstream_count=1, downstream_count=0)


def _edge(src, dst, line=None, kind='push'):
    insert('botp_link', dict(
        src_bill_id=src['id'], src_bill_type=src['bill_type'], src_bill_no=src['bill_no'],
        src_line_id=line and line.get('src_line_id'), src_seq=line and line.get('src_seq'),
        dst_bill_id=dst['id'], dst_bill_type=dst['bill_type'], dst_bill_no=dst['bill_no'],
        dst_line_id=line and line['id'], dst_seq=line and line['seq'],
        linked_qty=line['qty'] if line else dst['total_qty'],
        linked_amount=line['all_amount'] if line else dst['total_amount_incl'], link_kind=kind))


def _parents(bid):
    return {r['src_bill_id'] for r in rows(
        'SELECT src_bill_id FROM botp_link WHERE dst_bill_id=? AND active=1', (bid,))}


def _refresh_parents(ids):
    from .stock import recompute_expected
    for parent in ids:
        _refresh(parent)
    recompute_expected()


def _editable(h, internal=False):
    check_open(h['period'])
    if h['audit_status'] != 'unaudited' or h['close_state'] != 'C':
        fail('仅可修改或删除未审核、未关闭的单据', 'BILL_STATE')
    if not internal and h['auto_generated_by_id']:
        fail('倒冲子单由入库单维护，请操作对应入库单', 'AUTO_CHILD', 'M-05')
    _locks(h, '修改或删除')


def _clear(h):
    from .stock import stock_event
    stock_event(h['id'], 'delete')
    parents = _parents(h['id'])
    execute('DELETE FROM botp_link WHERE dst_bill_id=?', (h['id'],))
    execute('DELETE FROM subm_work_order_material WHERE bill_id=?', (h['id'],))
    execute('DELETE FROM erp_bill_line WHERE bill_id=?', (h['id'],))
    _refresh_parents(parents)


def _save(data, editing=None, generated_by=None):
    from .stock import stock_event
    h = _header(data)
    t = h['bill_type']
    if t in _VERIFY:
        fail('请通过往来核销工作台分配核销金额', 'VERIFY_REQUIRED')
    inputs = data.get('lines') or []
    if not inputs and t not in INVOICE | _PAYMENT | {'ap_pay_apply', 'sub_fee', 'sub_fee_return', 'eng_ecn'}:
        fail('请录入至少一行商品明细', status=400)
    if not isinstance(inputs, list) or not all(isinstance(l, dict) for l in inputs):
        fail('商品明细格式错误', status=400)
    material_rows = data.get('work_materials') or []
    if not isinstance(material_rows, list) or not all(isinstance(w, dict) for w in material_rows):
        fail('用料明细格式错误', status=400)
    if scalar('SELECT count(*) FROM erp_bill_header WHERE bill_no=? AND id<>?', (h['bill_no'], editing or -1)):
        fail('单据编号重复，请重新输入', 'BILL_NO_DUPLICATE')
    if editing:
        update(HEADER, editing, h)
        h['id'] = editing
    else:
        h['id'] = insert(HEADER, dict(h, created_at=now(), auto_generated_by_id=generated_by))
    lines, parents = [], set()
    for seq, raw in enumerate(inputs, 1):
        line = _normalize(h, raw, seq)
        line['id'] = insert(LINE, dict(line, bill_id=h['id']))
        lines.append(line)
        if line.get('src_bill_id'):
            src = get(HEADER, line['src_bill_id'])
            parents.add(src['id'])
            _edge(src, h, line, 'free_rework' if line['extra_json'].get('free_rework') else 'push')
    _totals(h, lines, data)
    if not lines and h.get('src_bill_id'):
        src = get(HEADER, h['src_bill_id'])
        _check_source(src, t, h['partner_id'])
        if src['id'] == h['id']:
            fail('单据不能关联自身')
        h.update(src_bill_type=src['bill_type'], src_bill_no=src['bill_no'])
        parents.add(src['id'])
        _edge(src, h)
    if generated_by:
        _edge(get(HEADER, generated_by), h, kind='auto_backflush')
    update(HEADER, h['id'], h)
    if t in WORK:
        manual = material_rows or None
        if manual:
            # New row IDs are allocated for a saved copy or an edited draft.
            remap = {l['id']: r['id'] for l, r in zip(inputs, lines) if l.get('id')}
            manual = [dict(w, product_line_id=lines[0]['id'] if len(lines) == 1 else
                           remap.get(w.get('product_line_id'), w.get('product_line_id'))) for w in manual]
        build_materials(h['id'], manual)
    stock_event(h['id'], 'save')
    _refresh_parents(parents)
    return detail(h['id'])


@router.post('/bills')
def create_bill(data: dict):
    return _save(data)


@router.put('/bills/{id}')
def edit_bill(id: int, data: dict):
    h = get(HEADER, id)
    _editable(h)
    if data.get('bill_type', h['bill_type']) != h['bill_type']:
        fail('不允许修改单据类型')
    original = detail(id)
    if not original['lines'] and 'total_amount_excl' not in data:
        if 'amount' in data or 'total_amount_incl' in data:
            original.pop('total_amount_excl')
            original.pop('total_amount_incl')
    if 'lines' in data and 'work_materials' not in data:
        original.pop('work_materials', None)
    if h['bill_type'] == 'pur_inbound' and isinstance(data.get('lines'), list):
        # The editor round-trips our cost fields. A price change must invalidate
        # a previously derived cost, but retain an explicitly overridden cost.
        prior = {l['id']: l for l in original['lines']}
        for line in data['lines']:
            old = prior.get(line.get('id')) if isinstance(line, dict) else None
            if (old and old['unit_cost'] == abs(old['price_excl']) and
                    line.get('price_excl') != old['price_excl'] and
                    line.get('unit_cost') == old['unit_cost'] and
                    line.get('cost_amount') == old['cost_amount']):
                line.pop('unit_cost')
                line.pop('cost_amount')
    _clear(h)
    return _save({**original, **data}, editing=id)


def _remove(h, internal=False):
    _editable(h, internal)
    _clear(h)
    execute('DELETE FROM erp_bill_header WHERE id=?', (h['id'],))


@router.delete('/bills/{id}')
def delete_bill(id: int):
    _remove(get(HEADER, id))
    return {'ok': True, 'id': id}


def _component(product_id, material_id, preferred):
    candidates = rows('SELECT * FROM subm_work_order_material WHERE product_line_id=? AND material_id=?',
                      (product_id, material_id))
    if preferred:
        candidates = [w for w in candidates if w['id'] == preferred]
    if len(candidates) != 1:
        fail('未找到唯一的工单子件，请选择对应的用料明细行', 'WORK_MATERIAL_REQUIRED')
    return candidates[0]


def _work_source(line):
    return next(((a, p) for a, p in _ancestors(line) if a['bill_type'] in WORK), (None, None))


def _post_issue(bill, line, reverse):
    src, product = _work_source(line)
    if not src:
        return
    if src['close_state'] != 'C':
        fail('关联工单已关闭，须先启用', 'WORK_CLOSED')
    w = _component(product['id'], line['material_id'], (line.get('extra_json') or {}).get('work_material_id'))
    delta = abs(line['qty']) * (-1 if reverse else 1)
    issued, returned = w['issued_qty'], w['returned_qty']
    if bill['bill_type'] in ISSUE:
        issued = qty(issued + delta)
    else:
        returned = qty(returned + delta)
    if min(issued, returned) < 0 or returned > issued + EPS:
        fail('退料数量超出已发量或发料已退回', 'ISSUE_QTY')
    update(MAT, w['id'], dict(issued_qty=issued, returned_qty=returned,
                              unissued_qty=max(0, qty(w['plan_qty']-issued+returned))))


def _completion(line, reverse):
    """Return only those issues to be backflushed. Record exact increments for undo."""
    extra = line['extra_json'] or {}
    if extra.get('free_rework'):
        return []
    src, product = _work_source(line)
    if src and src['close_state'] != 'C':
        fail('关联工单已关闭，须先启用', 'WORK_CLOSED')
    if reverse:
        for key, amount in extra.pop('consumption', {}).items():
            w = get(MAT, int(key))
            update(MAT, w['id'], dict(consumed_qty=max(0, qty(w['consumed_qty']-amount))))
        update(LINE, line['id'], {'extra_json': extra})
        return []
    if not product:
        # A standalone completion may select a BOM without creating a work order.
        from .operations import loss
        bom = line['bom_id'] or scalar("SELECT id FROM bd_bom WHERE parent_material_id=? "
                                      "AND is_default=1 AND audit_status='audited'", (line['material_id'],))
        out = []
        for c in rows("SELECT * FROM bd_bom_line WHERE bom_id=? AND issue_pattern='backflush'", (bom,)):
            m = get('bd_material', c['child_material_id'])
            amount = loss(c['unit_qty'] * line['qty'], c['scrap_rate'], c['fixed_loss'], m['round_issue_up'])
            if amount:
                out.append(dict(material_id=m['id'], warehouse_id=c['issue_wh_id'] or m['backflush_wh_id']
                                or m['default_wh_id'], qty=amount))
        return out
    children, consumed = [], {}
    for w in rows('SELECT * FROM subm_work_order_material WHERE product_line_id=?', (product['id'],)):
        m = get('bd_material', w['material_id'])
        amount = qty(w['plan_qty']*line['qty']/product['qty'])
        if m['round_issue_up']:
            amount = math.ceil(amount)
        amount = max(0, min(amount, qty(w['plan_qty']-w['consumed_qty'])))
        if w['issue_pattern'] == 'backflush' and amount:
            children.append(dict(material_id=w['material_id'], qty=amount,
                                 warehouse_id=w['warehouse_id'], position_no=w['position_no'],
                                 extra_json={'work_material_id': w['id']}, **_source_fields(src, product)))
        else:
            amount = max(0, min(amount, qty(w['issued_qty']-w['returned_qty']-w['consumed_qty'])))
        consumed[w['id']] = amount
        update(MAT, w['id'], dict(consumed_qty=qty(w['consumed_qty']+amount)))
    update(LINE, line['id'], {'extra_json': dict(extra, consumption=consumed)})
    return children


def _work_event(h, reverse=False):
    children = []
    for l in _lines(h['id']):
        if h['bill_type'] in ISSUE | RETURN_MAT:
            _post_issue(h, l, reverse)
        if h['bill_type'] in COMPLETION:
            children.extend(_completion(l, reverse))
    if children:
        t = 'sub_issue' if h['bill_type'] == 'sub_inbound' else 'prd_issue'
        generated = _save(dict(bill_type=t, bill_date=h['bill_date'], partner_id=h['partner_id'],
                               warehouse_id=children[0]['warehouse_id'], lines=children,
                               remark=f"由 [{h['bill_no']}] 入库自动倒冲"), generated_by=h['id'])
        audit_bill(generated['id'])


def _locks(h, verb='反审核'):
    bid = h['id']
    voucher = h['voucher_no'] or scalar('SELECT v.display_no FROM gl_voucher_source s '
                                         'JOIN gl_voucher v ON v.id=s.voucher_id WHERE s.bill_id=?', (bid,))
    if voucher:
        fail(f'{verb}失败：当前单据已生成凭证 [{voucher}]，请先删除关联凭证！', 'VOUCHER_LOCKED')
    verified = scalar('SELECT b.bill_no FROM arap_verify_item v JOIN erp_bill_header b ON v.verify_bill_id=b.id '
                      'WHERE v.target_bill_id=? OR v.fund_bill_id=?', (bid, bid))
    if verified:
        fail(f'{verb}失败：当前单据已核销 [{verified}]，请先反审核核销单！', 'VERIFY_LOCKED')
    child = one('SELECT h.* FROM botp_link b JOIN erp_bill_header h ON h.id=b.dst_bill_id '
                'WHERE b.src_bill_id=? AND b.active=1 AND (h.auto_generated_by_id IS NULL OR '
                'h.auto_generated_by_id<>?) ORDER BY b.id LIMIT 1', (bid, bid))
    if child:
        fail(f"{verb}失败：当前单据已生成下游{LABELS[child['bill_type']]} [{child['bill_no']}]，请先删除下游单据！",
             'BOTP_DOWNSTREAM_LOCKED')


@router.post('/bills/{id}/audit')
def audit_bill(id: int):
    from .finance import on_audit
    from .stock import stock_event
    h = get(HEADER, id)
    check_open(h['period'])
    if h['audit_status'] != 'unaudited' or h['close_state'] != 'C':
        fail('仅可审核未关闭的未审核单据', 'BILL_STATE')
    if h['extra_json'].get('free_rework') and not strict():
        fail('原版模式下原单已全部入库，无法补收', 'BOTP_COMPLETE', 'M-05')
    update(HEADER, id, dict(audit_status='audited', updated_at=now()))
    stock_event(id, 'audit')
    h = get(HEADER, id)
    _work_event(h)
    on_audit(h)
    _refresh_parents(_parents(id))
    return detail(id)


def _unaudit(h, internal=False):
    from .finance import on_audit
    from .stock import stock_event
    bid = h['id']
    check_open(h['period'])
    if h['audit_status'] != 'audited':
        fail('单据尚未审核', 'BILL_STATE')
    if strict() and h['auto_generated_by_id'] and not internal:
        fail('自动倒冲单须与入库母单同步反审核，不能脱离母单单独反审核！', 'AUTO_CHILD', 'M-05')
    _locks(h)
    if h['close_state'] != 'C':
        fail('当前单据已关闭，请先手工启用', 'BILL_STATE')
    for child in rows('SELECT * FROM erp_bill_header WHERE auto_generated_by_id=?', (bid,)):
        if child['audit_status'] == 'audited':
            _unaudit(child, True)
        _remove(get(HEADER, child['id']), True)
    _work_event(h, True)
    on_audit(h, reverse=True)
    update(HEADER, bid, dict(audit_status='unaudited', updated_at=now()))
    stock_event(bid, 'unaudit')
    _refresh_parents(_parents(bid))
    return detail(bid)


@router.post('/bills/{id}/unaudit')
def unaudit_bill(id: int):
    return _unaudit(get(HEADER, id))


DISPOSITIONS = {
    'return_to_main': '退回主仓', 'keep_in_oem_pool': '留客供仓抵用',
    'deduct_supplier': '供方超损扣款', 'rd_scrap_expense': '研发损耗',
}


def _set_closed(bid, close, choice=None):
    from .stock import recompute_expected
    h = get(HEADER, bid)
    check_open(h['period'])
    if h['audit_status'] != 'audited' or (h['close_state'] == 'H') == close:
        fail('请检查审核和关闭状态', 'BILL_STATE')
    if h['auto_generated_by_id']:
        fail('自动倒冲单请通过母单操作', 'AUTO_CHILD', 'M-05')
    state = 'H' if close else 'C'
    extra = h['extra_json'] or {}
    if not close and extra.get('residual_disposition'):
        from .cost import residual_posting
        residual_posting(h,extra['residual_disposition'],extra['residual_materials'],reverse=True)
    extra.pop('residual_disposition', None)
    extra.pop('residual_materials', None)
    work = _materials(bid)
    if h['bill_type'] == 'sub_order' and close:
        residuals = []
        for w in work:
            amount = qty(w['issued_qty']-w['returned_qty']-w['consumed_qty'])
            if amount > EPS:
                residuals.append(dict(work_material_id=w['id'], material_id=w['material_id'],
                                      warehouse_id=w['warehouse_id'], qty=amount))
        if choice is not None and (not isinstance(choice, str) or choice not in DISPOSITIONS):
            fail('余料去向无效', 'RESIDUAL_REQUIRED', 'M-04', list(DISPOSITIONS), status=400)
        if strict() and residuals and any(l['un_in_out_qty'] > EPS for l in _lines(bid)):
            if not choice:
                fail('存在已发未耗在制余料，请先选择余料去向：'+'、'.join(DISPOSITIONS.values()),
                     'RESIDUAL_REQUIRED', 'M-04', list(DISPOSITIONS))
            from .cost import residual_posting
            residual_posting(h,choice,residuals)
            extra.update(residual_disposition=choice, residual_materials=residuals)
    update(HEADER, bid, dict(close_state=state, extra_json=extra, updated_at=now()))
    for w in work:
        remaining = max(0, qty(w['plan_qty']-w['issued_qty']+w['returned_qty']))
        update(MAT, w['id'], dict(line_close_state=state, unissued_qty=0 if close else remaining))
    _refresh(bid)
    recompute_expected()
    return detail(bid)


@router.post('/bills/{id}/close')
def close_bill(id: int, data: dict | None = None):
    return _set_closed(id, True, (data or {}).get('residual_disposition'))


@router.post('/bills/{id}/reopen')
def reopen_bill(id: int):
    return _set_closed(id, False)
