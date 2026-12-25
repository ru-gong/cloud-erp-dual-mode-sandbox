"""Public HTTP contracts for the six-round account. Every case uses a fresh local DB."""
from concurrent.futures import ThreadPoolExecutor
import pytest

from backend.app import database as db

NATIVE, STRICT = 'classic_native', 'strict_guard'
JAN, FEB = '2026-01', '2026-02'


def call(c, path, method='POST', expected=200, **body):
    r = c.request(method, '/api/'+path, **({'json':body} if method!='GET' else {'params':body}))
    assert r.status_code == expected, (path, r.status_code, r.text)
    return r.json()


def query(c, path, **kwargs):
    return call(c,path,'GET',**kwargs)


def doc(c, no):
    item = next(x for x in query(c,'bills',keyword=no)['items'] if x['bill_no']==no)
    return query(c,f"bills/{item['id']}")


def switch(c, mode):
    assert call(c,'system/mode',mode=mode)['mode']==mode


def inv(c, m, w):
    return query(c,'inventory/summary',warehouse_id=w,material_id=m)['items'][0]


def test_schema_seed_and_periods(client):
    s = query(client,'system/state')
    assert s['mode']==NATIVE and s['current_period']==JAN
    assert [p['period'] for p in s['periods']]==[JAN,FEB]
    assert [d['id'] for d in s['mode_diffs']]==[f'M-{n:02}' for n in range(1,11)]
    assert [s['counts'][k] for k in ['materials','warehouses','suppliers','customers']]==[6,5,3,1]
    assert call(client,'system/period',period=FEB)['current_period']==FEB
    assert query(client,'gl/vouchers')['items']
    assert query(client,'cost/ledger')['items']
    with db.transaction() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert set("""sys_sandbox_meta sys_parameters sys_periods bd_uom bd_warehouse bd_supplier bd_customer
        bd_material bd_supplier_price bd_bom bd_bom_line erp_bill_header erp_bill_line subm_work_order_material
        botp_link arap_verify_item mrp_run_record inv_balance inv_serial_unit inv_cost_ledger cash_journal
        fa_asset_card gl_account gl_voucher_template gl_voucher gl_voucher_line gl_voucher_source""".split()) <= tables
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        asset = conn.execute("""SELECT original_value,residual_value,useful_life,display_no FROM fa_asset_card a
                         JOIN gl_voucher v ON v.id=a.voucher_id WHERE number='TEST-JIG24'""").fetchone()
        assert tuple(asset)==(3600,180,36,'记-7')


@pytest.mark.parametrize('mode',[NATIVE,STRICT])
def test_botp_block_close_and_reopen(client,mode):
    switch(client,mode)
    po, receipt = doc(client,'TEST-PO1223A'),doc(client,'TEST-R1223A')
    assert (po['total_qty'],po['total_amount_incl'],receipt['total_qty'],receipt['total_amount_incl'])==(10,100,4,40)
    assert receipt['audit_status']=='unaudited' and receipt['lines'][0]['src_line_id']==po['lines'][0]['id']
    path = f"bills/{po['id']}/"
    lock = call(client,path+'unaudit',expected=409)
    assert lock['code']=='BOTP_DOWNSTREAM_LOCKED' and '[TEST-R1223A]' in lock['detail']
    assert lock['mode']==mode
    assert query(client,path+'trace')['downstream'][0]['bill_id']==receipt['id']
    assert po['lines'][0]['un_in_out_qty']==6
    assert call(client,path+'close')['lines'][0]['un_in_out_qty']==0
    assert call(client,path+'reopen')['lines'][0]['un_in_out_qty']==6


@pytest.mark.parametrize('mode,when_save',[(NATIVE,True),(NATIVE,False),(STRICT,True)])
def test_m01_save_reserve_audit_delete(client,mode,when_save):
    switch(client,mode)
    call(client,'system/params','PUT',updates={'update_inv_when_save':when_save})
    before = inv(client,2,1)
    out = call(client,'bills',bill_type='inv_other_out',lines=[dict(material_id=2,qty=1)])
    path = f"bills/{out['id']}"
    saved = inv(client,2,1)
    immediate = mode==NATIVE and when_save
    assert saved['on_hand_qty']==before['on_hand_qty']-int(immediate)
    assert saved['draft_occupied_qty']==int(not immediate)
    assert saved['augmented_qty']==before['augmented_qty']-1
    assert saved['valid_qty']==before['valid_qty']-1
    if not immediate:
        assert saved['total_cost']==before['total_cost']
    call(client,path+'/audit')
    assert inv(client,2,1)['on_hand_qty']==before['on_hand_qty']-1
    assert inv(client,2,1)['reserved_qty']==0
    call(client,path+'/unaudit')
    call(client,path,'DELETE')
    assert inv(client,2,1)==before
    call(client,'system/params','PUT',updates={'enable_batch':True})
    assert call(client,'system/params','PUT',expected=409,updates={'enable_batch':False})['code']=='IRREVERSIBLE_PARAM'


def test_m02_smart_warehouse_and_save_audit_gate(client):
    def candidates():
        return query(client,'inventory/smart-warehouse',material_id=2,req_qty=1)
    line = dict(material_id=2,qty=1,warehouse_id=4,price_excl=49)
    assert inv(client,2,4)['on_hand_qty']==2
    assert 4 in [i['warehouse_id'] for i in candidates()['items']]
    d = call(client,'bills',bill_type='sal_outbound',partner_id=1,lines=[line])
    call(client,f"bills/{d['id']}/audit")
    assert inv(client,2,4)['on_hand_qty']==1
    draft = call(client,'bills',bill_type='sal_outbound',partner_id=1,lines=[line])
    switch(client,STRICT)
    assert 4 not in [i['warehouse_id'] for i in candidates()['items']]
    assert any(i['warehouse_id']==4 and i['freeze_reason'] for i in candidates()['excluded'])
    assert call(client,f"bills/{draft['id']}/audit",expected=409)['guard_id']=='M-02'
    assert call(client,'bills',expected=409,bill_type='sal_outbound',lines=[line])['guard_id']=='M-02'


def test_m03_formula_limits_and_comparison(client):
    def create(code,rate,status=200):
        return call(client,'master/boms',expected=status,bom_number=code,parent_material_id=4,
                    lines=[dict(child_material_id=2,unit_qty=20,scrap_rate=rate)])
    assert create('TEST-N',.17)['lines'][0]['effective_qty']==24.0964
    assert create('TEST-100',1,409)['guard_id']=='M-03'
    switch(client,STRICT)
    assert create('TEST-G',.17)['lines'][0]['effective_qty']==23.4
    assert create('TEST-100',1)['lines'][0]['effective_qty']==40
    diffs = query(client,'master/boms/compare',left_id=1,right_id=2)['items']
    assert any('scrap_rate' in r['changed_fields'] for r in diffs)


def test_m04_wip_pool_reversible_cost(client):
    order = doc(client,'TEST-WZ24')
    assert [(l['issued_qty'],l['consumed_qty']) for l in order['work_materials']]==[(8,4),(5,5)]
    path = f"bills/{order['id']}/"
    for step,total,wip in [(None,74.72,62.50),('close',137.22,0),('reopen',74.72,62.50)]:
        if step:
            call(client,path+step)
        result = call(client,'cost/recalculate',period=JAN,scope='all')
        row = next(r for r in result['items'] if r['order_no']=='TEST-WZ24')
        assert (row['total_cost'],row['remaining_wip_cost'],row['fee'])==(total,wip,12)
        receipt = doc(client,'TEST-SUBIN24')
        assert receipt['lines'][0]['cost_amount']==total and receipt['total_amount_excl']==12
        assert inv(client,4,1)['total_cost']==total
        assert call(client,'closing/reconcile-four-domains')['cards'][0]['biz_closing']==867.93
    switch(client,STRICT)
    rejected = call(client,path+'close',expected=409)
    assert rejected['guard_id']=='M-04'
    assert set(rejected['options'])=={'return_to_main','keep_in_oem_pool','deduct_supplier','rd_scrap_expense'}
    assert doc(client,'TEST-WZ24')['close_state']=='C'
    call(client,path+'close',residual_disposition='keep_in_oem_pool')
    assert call(client,'cost/recalculate',scope='subcontract')['items'][0]['total_cost']==74.72


def test_m05_qc_repair_once(client):
    order = doc(client,'TEST-WZ-QC24')
    path = f"bills/{order['id']}/push-preview"
    lock = call(client,path,expected=409,target_type='sub_inbound')
    assert '已下推完成' in lock['detail'] and lock['guard_id']=='M-05'
    switch(client,STRICT)
    inbound = call(client,path,target_type='sub_inbound',auto_save=True)
    line, = inbound['lines']
    assert (line['qty'],line['price_excl'],line['all_amount'])==(1,0,0)
    assert call(client,f"bills/{inbound['id']}/audit")['downstream_count']==0
    assert call(client,path,expected=409,target_type='sub_inbound')['guard_id']=='M-05'


def test_m06_dual_sourcing_context(client):
    for mode,prices in [(NATIVE,[22.6,13]),(STRICT,[13,22.6])]:
        switch(client,mode)
        items = query(client,'purchase/recommend-suppliers',material_id=2,sort_by='low_price')['items']
        assert [r['latest_tax_price'] for r in items]==prices
        if mode==STRICT:
            assert [r['effective_price_excl'] for r in items]==[13,20]
            assert all(r['on_time_rate_display']=='暂无样本 (N=0)' for r in items)


@pytest.mark.parametrize('mode',[NATIVE,STRICT])
def test_m07_tail_fix_and_replay_idempotence(client,mode):
    switch(client,mode)
    result = call(client,'cost/recalculate',scope='outbound')
    anomalies = query(client,'cost/anomalies')['items']
    if mode==NATIVE:
        tail, = anomalies
        assert (tail['bal_qty'],tail['bal_amount'])==(0,-.01)
        adjust = call(client,'cost/fix-anomaly',ledger_id=tail['id'])
        assert adjust['bill_type']=='inv_cost_adjust'
        assert [(r['qty'],r['cost_amount']) for r in adjust['lines']]==[(0,1),(0,-.99)]
    else:
        assert anomalies==[] and result['tail_adjustments'][0]['amount']==.01
    assert call(client,'cost/recalculate')['tail_adjustments']==[]
    assert query(client,'cost/anomalies')['items']==[]


@pytest.mark.parametrize('mode',[NATIVE,STRICT])
def test_m07_invoice_cross_period_and_locked_cost(client,mode):
    switch(client,mode)
    inbound = doc(client,'TEST-INXA24')
    assert inbound['is_cost_locked']
    invoice = call(client,'bills',bill_type='ap_invoice',bill_date='2026-02-08',partner_id=2,
                   src_bill_id=inbound['id'],lines=[dict(material_id=2,qty=32,price_excl=14)])
    call(client,f"bills/{invoice['id']}/audit")
    row, = query(client,'cost/ledger',period=FEB,material_id=2)['items']
    assert row['direction']=='adjust' and row['in_qty']==0 and sum(row['split_json'].values())==32
    assert row['split_json']['1408']==(4 if mode==STRICT else 0)
    assert row['in_amount']==(24 if mode==STRICT else 32)
    assert doc(client,'TEST-INXA24')['lines'][0]['cost_amount']==416
    generated = call(client,'gl/generate-vouchers',bill_ids=[invoice['id']])['vouchers'][0]
    assert generated['total_credit']==generated['total_debit']==448
    assert any(l['account_code']=='1408' for l in generated['lines'])==(mode==STRICT)


@pytest.mark.parametrize('mode',[NATIVE,STRICT])
@pytest.mark.parametrize('side,blue,red,amount',[('AP','TEST-FEE-A','TEST-FEE-RET',6),
                                               ('AR','TEST-AR-BLUE24','TEST-AR-RED24',49)])
def test_m08_zero_cash_verification(client,mode,side,blue,red,amount):
    switch(client,mode)
    docs = {r['bill_no']:r for r in query(client,'arap/open-items',side=side)['items']}
    assert [docs[k]['open_amount'] for k in [blue,red]]==[amount,-amount]
    ids = [docs[k]['id'] for k in [blue,red]]
    verify = call(client,'arap/verify',side=side,bill_ids=ids)
    assert verify['is_zero_cash_offset'] and verify['total_amount_incl']==0
    assert call(client,f'bills/{ids[0]}/unaudit',expected=409)['code']=='VERIFY_LOCKED'
    result = call(client,'gl/generate-vouchers',bill_ids=[verify['id']])
    if mode==NATIVE:
        v, = result['vouchers']
        assert (v['display_no'],v['status'],v['total_debit'],v['total_credit'])==('暂存-1','temp',0,0)
        assert call(client,f"bills/{verify['id']}/unaudit",expected=409)['code']=='VOUCHER_LOCKED'
        call(client,f"gl/vouchers/{v['id']}",'PUT',expected=409,lines=[])
    else:
        assert result['exempt_bill_ids']==[verify['id']] and not result['vouchers']
        assert verify['voucher_exempt'] and not query(client,'gl/vouchers',status='temp')['items']


def test_m09_inventory_turnovers_and_m10_bridge(client):
    for mode,diff in [(NATIVE,43.05),(STRICT,0),(NATIVE,43.05)]:
        switch(client,mode)
        cards = {c['domain']:c for c in call(client,'closing/reconcile-four-domains',period=JAN)['cards']}
        assert set(cards)=={'inventory','arap','fa','cash'}
        i = cards['inventory']
        assert i['gl_closing']==i['biz_closing']==867.93
        assert (i['biz_debit'],i['biz_credit'])==(1518.92,650.99)
        assert i['diff_debit']==i['diff_credit']==diff
        assert i['status']==('diff' if diff else 'ok')
        assert cards['fa']['gl_closing']==cards['fa']['biz_closing']==3600
        assert cards['fa']['status']==cards['cash']['status']=='ok'
        assert cards['arap']['status']=='explained_diff' and cards['arap']['diff_closing']==32
        assert query(client,'gl/trial-balance')['inventory']['closing']==867.93
        assert query(client,'gl/detail-ledger',account_code='1408')['closing']==62.5
        v = next(v for v in query(client,'gl/vouchers')['items'] if v['is_reversal'])
        assert all(l['is_red_negative']==(mode==STRICT) for l in v['lines'])
    for p,exp in [(JAN,(60,28,60,32)),(FEB,(711.24,133.03,732.33,599.30))]:
        result = query(client,'arap/three-basis-ap',period=p)
        assert tuple(result[k] for k in ['gl_2202','invoiced_ap','full_estimated_ap','unbilled_estimate_gap'])==exp


@pytest.mark.parametrize('mode',[NATIVE,STRICT])
def test_m10_financial_precheck_transfer_and_seal(client,mode):
    switch(client,mode)
    pre = call(client,'closing/fin-precheck',period=JAN)
    assert [x['title'] for x in pre['cards']]==['报表检查','凭证检查','期末结转','资产检查','负债检查','往来挂账','费用检查','其他']
    assert pre['cards'][2]['status']=='error' and pre['cards'][1]['status']=='warning'
    call(client,'closing/fin-close',expected=409)
    assert call(client,'closing/transfer-pl')['voucher']['total_debit']>0
    check = call(client,'closing/fin-precheck')
    assert check['can_close']
    call(client,'bills',bill_type='pur_order',lines=[dict(material_id=2,qty=4)])
    if mode==STRICT:
        assert call(client,'closing/fin-close',expected=409)['code']=='STALE_WATERMARK'
        call(client,'closing/fin-precheck')
    assert call(client,'closing/fin-close')['fin_closed']
    assert call(client,'bills',expected=409,bill_type='pur_order',lines=[dict(material_id=2,qty=1)])['code']=='PERIOD_CLOSED'
    call(client,'closing/fin-reopen')
    call(client,'closing/biz-reopen')
    call(client,'closing/biz-check')
    assert call(client,'closing/biz-close')['biz_closed']
    assert call(client,'closing/biz-reopen')['biz_closed'] is False


def test_snapshot_restores_db_and_parallel_reads(client):
    switch(client,STRICT)
    call(client,'system/period',period=FEB)
    snap = call(client,'system/snapshots',name='一月对账后',note='保留模式及期间')
    assert snap in query(client,'system/snapshots')['snapshots'] and snap['size_bytes']>0
    empty = call(client,'system/reset',preset='clean_starter',mode=NATIVE)
    assert all(v==0 for v in empty['counts'].values())
    with ThreadPoolExecutor(4) as threads:
        reads = [threads.submit(query,client,'system/state') for _ in range(8)]
        state = call(client,'system/snapshots/'+snap['slug']+'/restore')
        assert all(r.result()['counts']['materials'] in (0,6) for r in reads)
    assert state['mode']==STRICT and state['current_period']==FEB and state['counts']['materials']==6
    call(client,'system/reset',preset='invalid',expected=400)
    assert query(client,'system/state')==state
    assert call(client,'system/reset',preset='six_round_empirical',mode=STRICT)['current_period']==JAN
    assert doc(client,'TEST-R1223A')['audit_status']=='unaudited'
    assert call(client,'closing/reconcile-four-domains')['cards'][0]['biz_closing']==867.93


def test_gallery_read_only_and_traversal(client):
    listing = query(client,'reference-screenshots')
    assert listing['total']>=1 and listing['items'][0]['featured']
    first_seq = str(listing['items'][0]['seq_num'])
    item = query(client,'reference-screenshots',keyword=first_seq)['items'][0]
    assert str(item['seq_num'])==first_seq
    image = client.get(item['url'])
    assert image.status_code==200 and image.headers['content-type']=='image/jpeg'
    assert image.content.startswith(b'\xff\xd8') and image.content.endswith(b'\xff\xd9')
    assert client.post(item['url']).status_code==405
    for name in ['..%2FREADME.md','%2Fetc%2Fpasswd','01.jpg%00','not-a-file.jpg','..%5Csample.jpg']:
        assert client.get('/api/reference-screenshots/image/'+name).status_code==404


def test_rephase_drafts_does_not_double_move(client):
    before = inv(client,2,1)
    draft = call(client,'bills',bill_type='inv_other_out',lines=[dict(material_id=2,qty=3)])
    original = inv(client,2,1)
    assert original['on_hand_qty']==before['on_hand_qty']-3
    switch(client,STRICT)
    assert inv(client,2,1)['on_hand_qty']==before['on_hand_qty']
    assert inv(client,2,1)['draft_occupied_qty']==3
    assert inv(client,1,1)['on_hand_qty']==0
    switch(client,NATIVE)
    assert inv(client,2,1)==original
    call(client,f"bills/{draft['id']}/audit")
    assert inv(client,2,1)==original


def test_fill_zero_cost_postings(client):
    zero = next(l for l in query(client,'cost/zero-cost-bills')['items'] if l['bill_no']=='TEST-NOCOST24')
    result = call(client,'cost/fill-zero-cost',items=[dict(line_id=zero['line_id'],unit_cost=5.12)])
    assert result['updated_count']==1 and all(l['id']!=zero['id'] for l in result['items'])
    assert doc(client,'TEST-NOCOST24')['lines'][0]['cost_amount']==10.24
    assert inv(client,1,3)['total_cost']==10.24


@pytest.mark.parametrize('choice,account',[
    ('return_to_main','1403'),('keep_in_oem_pool','1408'),
    ('deduct_supplier','2202.02'),('rd_scrap_expense','5301')])
def test_m04_each_residual_destination_and_reversal(client,choice,account):
    switch(client,STRICT)
    before = inv(client,2,1)
    order = doc(client,'TEST-WZ24')
    path = f"bills/{order['id']}/"
    closed = call(client,path+'close',residual_disposition=choice)
    item, = closed['extra_json']['residual_materials']
    assert (item['qty'],item['amount'],item['account_code'])==(4,62.50,account)
    if choice=='return_to_main':
        assert inv(client,2,1)['on_hand_qty']==before['on_hand_qty']+4
        assert inv(client,2,1)['total_cost']==before['total_cost']+62.50
    elif choice=='keep_in_oem_pool':
        assert inv(client,2,5)['on_hand_qty']==4 and inv(client,2,5)['total_cost']==0
    assert call(client,'cost/recalculate',scope='subcontract')['items'][0]['total_cost']==74.72
    call(client,path+'reopen')
    assert inv(client,2,1)==before
    if choice=='keep_in_oem_pool':
        assert inv(client,2,5)['on_hand_qty']==0
