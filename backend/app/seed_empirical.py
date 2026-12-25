"""Reproducible two-period teaching account, including summarized historical movements."""
from .common import execute, get, insert, money, one, rows, scalar, update
from . import bills, finance, stock

JAN, FEB = '2026-01', '2026-02'
ACCOUNTS = {
    '资产': '1001库存现金 1002银行存款 1122应收账款 1123预付账款 1403原材料 1405库存商品 1408委托加工物资 1601固定资产',
    '负债': '2202应付账款 2202.01暂估应付 2202.02应付账款-正式 2203预收账款 2221.01.01进项税额 2221.01.02销项税额',
    '权益': '4001实收资本 4103本年利润',
    '成本': '5301研发支出',
    '损益': '6001主营业务收入 6401主营业务成本 6602管理费用 6603财务费用'
}


def seed(preset, mode):
    import re
    empirical = preset == 'six_round_empirical'
    insert('sys_sandbox_meta', dict(id=1, account_name='六轮实测经典账套' if empirical else '空白练习账套',
                                    current_period=JAN, mode=mode, preset=preset))
    for i, p in enumerate([JAN, FEB], 1):
        insert('sys_periods', dict(period=p, label=f'2026年第{i}期'))
    for key, group, name, value, lock, note in [
        ('update_inv_when_save','库存','保存时更新库存',True,False,'原版可选审核时更新，严谨模式草稿只预占。'),
        ('enable_serial','库存','启用序列号管理',True,True,'启用后不可关闭，序列号忽略大小写。'),
        ('enable_batch','库存','启用批次管理',False,True,'启用后不可关闭。'),
        ('ap_baselines','internal','历史往来汇总',
         {JAN: dict(invoiced=28, full=60), FEB: dict(invoiced=133.03, full=732.33)} if empirical else
         {p: dict(invoiced=0, full=0) for p in [JAN,FEB]},True,'导入时点的期末基线')
    ]:
        insert('sys_parameters', dict(param_key=key, group=group, name=name, value_json=value,
                                       irreversible_once_enabled=lock, description=note))
    for code, name in zip(['PCS','EA','CHIP','SET','REEL','KG','PCB'], ['件','个','颗','套','盘','千克','块']):
        insert('bd_uom', dict(code=code, name=name, precision=4 if code=='KG' else 0))
    for cat, accounts in ACCOUNTS.items():
        for pair in accounts.split():
            code, name = re.fullmatch(r'([\d.]+)(.+)', pair).groups()
            credit = (cat in ('负债','权益') and code != '2221.01.01') or code == '6001'
            insert('gl_account', dict(code=code, name=name, category=cat, balance_dir='credit' if credit else 'debit'))
    finance.seed_templates()
    if empirical:
        _masters()
        _bills()
        _history()
        _finance()
        finance.seed_ap_basis()
        stock.recompute_expected()


def _masters():
    for n, name, kind in [('W1223A','主普通仓','normal'),('WB24','二号普通仓','normal'),
                          ('WN24','负库存实验仓','normal'),('QW24','来料待检与报废隔离仓','quarantine'),
                          ('CW24','客供不核算成本仓','non_cost_oem')]:
        insert('bd_warehouse', dict(number='TEST-'+n,name=name,wh_type=kind,
                                    is_allow_neg=n=='WN24',is_costed=n!='CW24'))
    for n, name, tax, balance in [('S1223A','常规主力厂',0.13,28),('IC24','芯片首供',0,26),('EMS24','总装委外厂',0,6)]:
        insert('bd_supplier', dict(number='TEST-'+n,name=name,tax_rate=tax,
                                  ap_balance=balance,auto_offset_prepay=n=='IC24'))
    insert('bd_customer', dict(number='TEST-CUST24',name='B 端整机客户'))
    materials = [
        ('M1223A','首轮标准测试件','件',dict(purchase_price=10,ref_cost=10,sale_price=49,default_supplier_id=1)),
        ('X24','QFN 芯片','颗',dict(model='MCU-QFN48-A1',purchase_price=10,max_purchase_price=12,ref_cost=9,
                                 moq=20,lead_time_days=7,is_key_piece=True,default_supplier_id=2)),
        ('Y24','0402 贴片电阻','颗',dict(model='0402',purchase_price=.05,max_purchase_price=.08,ref_cost=.04,
                                  moq=50,round_issue_up=True,default_supplier_id=1,lead_time_days=3)),
        ('Z24','控制板 PCBA','块',dict(category='半成品',is_purchase=False,is_produce=True,is_outsource=True,
                                   outsource_price=6,is_ecn_controlled=True,default_supplier_id=3,lead_time_days=4)),
        ('SN24','激光测距传感器','个',dict(is_serial=True,purchase_price=25,ref_cost=25,default_supplier_id=1)),
        ('HOST24','智能巡检终端整机','套',dict(category='产成品',is_serial=True,is_produce=True,is_purchase=False,
                                       sale_price=499,lead_time_days=2))]
    for n, name, unit, fields in materials:
        insert('bd_material', dict(number='TEST-'+n,name=name,base_unit=unit,default_wh_id=1,**fields))
    for supplier, price, tax, lead in [(1,20,.13,5),(2,13,0,7)]:
        insert('bd_supplier_price', dict(supplier_id=supplier, material_id=2,price_excl=price,tax_rate=tax,
                                        tax_price=money(price*(1+tax)),lead_time_days=lead))
    for num, parent, ver, children in [
        ('BOM-Z24-V1',4,1,[(2,2,0,'U1,U2','direct'),(3,2,0,'R1,R2','direct')]),
        ('BOM00001',4,2,[(2,2,0,'U1,U2','direct'),(3,2,.17,'R1,R2','direct')]),
        ('BOM-HOST24',6,1,[(4,1,0,'PCB1','direct'),(3,1,0,'R3','backflush')])]:
        bom = insert('bd_bom',dict(bom_number=num,parent_material_id=parent,version_label=f'V{ver}.0',
                                  sys_version=ver,is_default=num!='BOM-Z24-V1',audit_status='audited'))
        for i, (child, n, loss, pos, pattern) in enumerate(children,1):
            insert('bd_bom_line',dict(bom_id=bom,seq=i,child_material_id=child,numerator=n,unit_qty=n,
                                      scrap_rate=loss,position_no=pos,issue_pattern=pattern,issue_wh_id=1,
                                      is_key_piece=child==2))


def _bill(no, typ, day, mid, n, price=0, partner=None, *, source=None, audited=True, wh=1, tax=0,
          cost=0, extra=None, **line):
    """Insert a historical source row and its line-level BOTP edge."""
    src, ref = {}, {}
    if source:
        s = get('erp_bill_header',source)
        src = dict(src_bill_id=source,src_bill_no=s['bill_no'],src_bill_type=s['bill_type'])
        ref = dict(src_line_id=scalar('SELECT id FROM erp_bill_line WHERE bill_id=?',(source,)),src_seq=1)
    date = JAN + f'-{day:02d}'
    amount, gross = money(n*price), money(n*price*(1+tax))
    h = dict(bill_no='TEST-'+no,bill_type=typ,period=JAN,bill_date=date,
             partner_type=bills.META[typ]['partner_type'],partner_id=partner,settle_partner_id=partner,
             warehouse_id=wh,total_qty=n,total_amount_excl=amount,total_tax=money(gross-amount),
             total_amount_incl=gross,unsettled_amount=gross,audit_status='audited' if audited else 'unaudited',
             extra_json=dict(seed=audited,**(extra or {})),**src)
    bid = insert('erp_bill_header',h)
    lid = insert('erp_bill_line',dict(bill_id=bid,seq=1,material_id=mid,warehouse_id=wh,
                 unit=get('bd_material',mid)['base_unit'],qty=n,un_in_out_qty=abs(n),un_ivc_qty=abs(n),
                 price_excl=price,tax_price=money(price*(1+tax)),tax_rate=tax,
                 amount_excl=amount,all_amount=gross,tax_amount=money(gross-amount),
                 unit_cost=cost,cost_amount=money(abs(n)*cost),**src,**ref,**line))
    if source:
        insert('botp_link',dict(**src,**ref,dst_bill_id=bid,dst_line_id=lid,dst_seq=1,dst_bill_type=typ,
                                dst_bill_no=h['bill_no'],linked_qty=n,linked_amount=gross))
    if typ in stock.STOCK:
        stock.stock_event(bid, 'audit' if audited else 'save')
    return bid


def _bills():
    po = _bill('PO1223A','pur_order',2,1,10,10,1)
    _bill('R1223A','pur_inbound',3,1,4,10,1,source=po,audited=False)
    _bill('INXA24','pur_inbound',4,2,32,13,2)
    _bill('POXB24','pur_order',5,2,8,20,1,tax=.13)
    _bill('IQC24','qms_iqc',6,2,32,partner=2,qualify_qty=30,reject_qty=2,scrap_qty=2)
    _movement('TEST-X-ADJ',7,1,2,0,84,'两批芯片历史采购价差分摊')
    _bill('X-TRANSFER','inv_transfer',8,2,2,in_warehouse_id=4)
    _bill('INY24','inv_other_in',9,3,50,cost=.044)
    for i, wh in [(1,1),(4,2)]:
        serials = [f'SN-202601-{j:03d}' for j in (range(1,4) if i==1 else [4])]
        _bill(f'SN-IN-{i}','inv_other_in',10,5,len(serials),cost=25,wh=wh,serial_nos_json=serials)
    _bill('EC24','eng_ecn',11,4,1,bom_id=2,bom_version='V2.0',
          extra=dict(old_bom_id=1,new_bom_id=2,applied=True))
    wz = _bill('WZ24','sub_order',12,4,10,6,1,bom_id=2,bom_version='V2.0')
    bills.build_materials(wz)
    consumption = {}
    for i, (mat, n, used) in enumerate([(2,8,4),(3,5,5)], 1):
        work = one('SELECT * FROM subm_work_order_material WHERE bill_id=? AND material_id=?',(wz,mat))
        consumption[work['id']] = used
        update('subm_work_order_material',work['id'],dict(issued_qty=n,consumed_qty=used,
                                                        unissued_qty=work['plan_qty']-n))
        _bill(f'WZ-ISSUE-{i}','sub_issue',13,mat,n,partner=1,source=wz,
              extra_json=dict(work_material_id=work['id']))
    inbound = _bill('SUBIN24','sub_inbound',14,4,2,6,1,source=wz,cost=37.36,
                    extra_json={'consumption':consumption})
    execute("UPDATE inv_cost_ledger SET wip_out=62.72,formula_note='材料 62.72 + 工费 12.00' WHERE bill_id=?", (inbound,))
    qc = _bill('WZ-QC24','sub_order',15,4,2,6,3,wh=2)
    receipt = _bill('SUBIN-QC24','sub_inbound',16,4,2,6,3,source=qc,wh=2)
    rejected = _bill('QC24','qms_sub_qc',17,4,2,partner=3,source=receipt,wh=2,qualify_qty=1,reject_qty=1)
    _bill('RET-QC24','sub_return',18,4,-1,6,3,source=rejected,wh=2)
    for code in ['A','B','RET']:
        ret = code=='RET'
        _bill('FEE-'+code,'sub_fee_return' if ret else 'sub_fee',19,4,-1 if ret else 1,6,3)
    _bill('NOCOST24','inv_other_in',20,1,2,wh=3)
    _movement('TEST-M-OPEN',1,1,1,1,10,'期初测试商品入库')
    so = _bill('SO24','sal_order',20,1,1,49,1)
    out = _bill('SAL-OUT24','sal_outbound',21,1,1,49,1,source=so)
    exchange = _bill('EX24','sal_exchange',22,1,1,49,1,source=out)
    _bill('AR-BLUE24','ar_invoice',23,1,1,49,1,source=exchange)
    _bill('AR-RED24','ar_red_invoice',23,1,-1,49,1,source=exchange)
    for h in rows('SELECT DISTINCT dst_bill_id FROM botp_link'):
        bills._refresh(h['dst_bill_id'])


def _movement(no,day,w,m,n,value,note,month=JAN):
    h = dict(period=month,bill_no=no,bill_type='inv_other_in' if n>0 else 'inv_other_out' if n<0 else 'inv_cost_adjust',
             bill_date=f'{month}-{day:02d}')
    stock.record(h,dict(material_id=m),w,'in' if n>0 else 'out' if n<0 else 'adjust',
                 abs(n),value,note,fixed=True)


def _history():
    # The aggregate rows retain the report's turnovers in addition to the editable exercises.
    _movement('TEST-TAIL-IN',24,3,3,3,1,'三件分次出库前成本')
    _movement('TEST-TAIL-OUT',25,3,3,-3,1.01,'分次出库尾差 -0.01')
    _movement('TEST-OPEN-WB',1,2,1,60,711.58,'六轮其余历史入库汇总')
    _movement('TEST-STORNO',26,2,1,0,-43.05,'退货、退料及移仓影响净额，按原方向冲回')
    _movement('TEST-HIST-OUT',27,2,1,-42,420.79,'六轮其余已计价发出汇总')
    _movement('TEST-FEB-DIFF',2,2,1,0,7,'跨期到票价差，数量不变',FEB)
    _movement('TEST-FEB-OUT',3,2,1,-3,41.10,'二月已制证出库',FEB)
    from .cost import replay
    replay(JAN,False)
    replay(FEB,False)


def _finance():
    def voucher(day,summary,entries,month=JAN,reverse=False,source=None):
        doc = finance._save_voucher(month,f'{month}-{day:02d}',summary,
                [dict(account_code=k,debit=max(0,v),credit=max(0,-v)) for k,v in entries],
                sources=[get('erp_bill_header',source)] if source else [])
        if reverse:
            update('gl_voucher',doc['id'],dict(is_reversal=True))
        return doc['id']
    voucher(4,'原料及期初存货汇总',[('1403',1362.03),('2202.01',-32),('2202.02',-16),('4001',-1314.03)],
            source=scalar("SELECT id FROM erp_bill_header WHERE bill_no='TEST-INXA24'"))
    voucher(13,'委外发料转在制',[('1408',125.22),('1403',-125.22)])
    voucher(14,'两板完工入库',[('1405',74.72),('1408',-62.72),('2202.02',-12)])
    voucher(26,'退货冲回净影响',[('4001',43.05),('1403',-43.05)],reverse=True)
    voucher(27,'本期发出汇总',[('6401',463.05),('1403',-463.05)])
    vid = voucher(1,'银行存款转入',[('1002',5000),('4001',-5000)])
    insert('cash_journal',dict(period=JAN,journal_date=JAN+'-01',account_code='1002',source_bill_no='TEST-BANK',
                               summary='银行存款转入',debit_amount=5000,balance_amount=5000,voucher_id=vid))
    asset = voucher(8,'TEST-JIG24 测试治具购置',[('1601',3600),('1002',-3600)])
    insert('cash_journal',dict(period=JAN,journal_date=JAN+'-08',account_code='1002',source_bill_no='TEST-JIG24',
                               summary='测试治具购置',credit_amount=3600,balance_amount=1400,voucher_id=asset))
    insert('fa_asset_card',dict(period=JAN,number='TEST-JIG24',name='测试治具',original_value=3600,
                               residual_value=180,useful_life=36,method='年限平均法',voucher_id=asset))
    voucher(2,'跨期到票及历史暂估',[('1403',7),('6602',644.24),('2202.02',-651.24)],FEB)
    voucher(3,'二月出库',[('6401',41.10),('1403',-41.10)],FEB)
