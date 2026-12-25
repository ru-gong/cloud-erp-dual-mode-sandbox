import { useEffect, useState } from 'react'
import { api, items, money, useApp, useData } from './core'
import type { BillSummaryRow } from './types/api'
import { Amount, BasisBridge, BillLink, Grid, ReportTitle, periodLabel, useOperation } from './FinShared'

type OpenItem = BillSummaryRow & {bill_id:number, open_amount:number, is_fund:boolean}
type Offset = BillSummaryRow & {voucher_exempt:boolean, is_zero_cash_offset:boolean}
type Allocation = Record<number,string>
const asCents = (amount:string|number)=>Math.round(Math.abs(Number(amount))*100)
const emptyMessage = '本期无符合条件的单据'

function Verify() {
  const {state,master,open,tab,notify} = useApp()
  const period = state.current_period
  const ems = master.suppliers.find(s=>s.number==='TEST-EMS24')
  const [side,setSide] = useState(tab.filter==='AR'||tab.filter==='+49'?'AR':'AP')
  const payable = side==='AP'
  const parties = payable ? master.suppliers : master.customers
  const [party,setParty] = useState(payable?ems?.id:undefined)
  const partner = party || parties[0]?.id
  const [amounts,setAmounts] = useState<Allocation>({})
  const [result,setResult] = useState<Offset>()
  const [autoPick,setAutoPick] = useState(tab.filter==='+6' || tab.filter==='+49')
  const {data,loading,error,reload} = useData(partner?`/arap/open-items?side=${side}&partner_id=${partner}`:null)
  const rows = items<OpenItem>(data).filter(r=>r.period<=period)
  const selected = rows.filter(r=>r.bill_id in amounts)
  const net = selected.reduce((n,r)=>n+Math.sign(r.open_amount)*asCents(amounts[r.bill_id]),0)
  const invalid = selected.some(r=>!asCents(amounts[r.bill_id])||asCents(amounts[r.bill_id])>asCents(r.open_amount)||Number(amounts[r.bill_id])<0)
  const cash = selected.filter(r=>r.is_fund)
  const cashCents = cash.reduce((n,r)=>n+Math.sign(r.open_amount)*asCents(amounts[r.bill_id]),0)
  const {busy,run} = useOperation()
  const top = (r:OpenItem)=>r.is_fund || r.open_amount<0
  function chooseSample() {
    const positive = payable?'TEST-FEE-A':'TEST-AR-BLUE24'
    const negative = payable?'TEST-FEE-RET':'TEST-AR-RED24'
    const amount = payable?6:49
    const pos = rows.find(r=>r.bill_no===positive && r.open_amount===amount)
    const neg = rows.find(r=>r.bill_no===negative && r.open_amount===-amount)
    if (!pos || !neg) {
      notify('没有找到可配对的 '+positive+' 和 '+negative+'，请检查期间和核销记录。','info')
      return
    }
    setAmounts({[pos.bill_id]:amount.toFixed(2),[neg.bill_id]:amount.toFixed(2)})
  }
  useEffect(()=>{
    if (!autoPick || loading || !data) return
    chooseSample()
    setAutoPick(false)
  },[autoPick,data,loading])
  function startSample() {
    const target = payable?ems:master.customers.find(c=>c.number==='TEST-CUST24')
    if (!target) return notify('当前账套没有对应的往来单位，请在六轮实测账套中打开此实验。','info')
    setParty(target.id);setAmounts({});setResult(undefined);setAutoPick(true)
  }
  function verify() {
    run(async()=>{
      const allocations = selected.map(r=>({bill_id:r.bill_id,verify_amount:Math.sign(r.open_amount)*asCents(amounts[r.bill_id])/100}))
      const outcome = await api<Offset>('/arap/verify','POST',{side,partner_id:partner,period,items:allocations})
      setAmounts({})
      setResult(outcome)
    },'核销成功')
  }
  function pane(above:boolean) {
    const list = rows.filter(r=>top(r)===above)
    const subset = selected.filter(r=>top(r)===above)
    const subtotal = subset.reduce((n,r)=>n+Math.sign(r.open_amount)*asCents(amounts[r.bill_id]),0)
    return <section className="fin-section">
      <div className="fin-head"><strong>{above?'收付款与红字对冲单':'发票、委外加工费及其他往来单'}</strong>
        <span className="fin-dim">已选 {subset.length} / {list.length} 张</span><span className="fin-spacer"/>
        本次分配 <b><Amount value={subtotal/100} sign/></b>
      </div>
      <Grid columns={['选择','单据日期','单据类型','单据编号','>原单金额','>未核销金额','>本次核销（绝对值）']} className="fin-matches"
        loading={loading} error={error} empty={!list.length && emptyMessage}>
        {list.map(r=>{
          const checked = r.bill_id in amounts
          return <tr key={r.bill_id} className={checked?'fin-selected':''}>
            <td className="fin-center"><input aria-label={'选择'+r.bill_no} type="checkbox" checked={checked} disabled={busy}
              onChange={()=>{
                const next = {...amounts}
                if (checked) delete next[r.bill_id]
                else next[r.bill_id] = Math.abs(r.open_amount).toFixed(2)
                setAmounts(next)
              }}/></td>
            <td>{r.bill_date}</td><td>{r.bill_type_label}</td>
            <td><BillLink id={r.bill_id} type={r.bill_type} no={r.bill_no}/></td>
            <td className="fin-num"><Amount value={r.total_amount_incl}/></td>
            <td className="fin-num"><Amount value={r.open_amount} sign/></td>
            <td className="fin-num"><input aria-label={r.bill_no+'本次核销'} type="number" min={0} step=".01" max={Math.abs(r.open_amount)}
              disabled={!checked || busy} value={amounts[r.bill_id] ?? ''} onChange={e=>setAmounts({...amounts,[r.bill_id]:e.target.value})}/></td>
          </tr>
        })}
      </Grid>
    </section>
  }
  return <>
    <div className="fin-tools">
      <label>方向<select disabled={busy} value={side} onChange={e=>{setSide(e.target.value);setAmounts({});setParty(undefined);setResult(undefined);setAutoPick(false)}}>
        <option value="AP">应付核销</option><option value="AR">应收核销</option></select></label>
      <label>往来单位<select disabled={busy} value={partner || ''} onChange={e=>{setParty(Number(e.target.value));setAmounts({});setResult(undefined);setAutoPick(false)}}>
        {!parties.length && <option value="">请先新增往来单位</option>}
        {parties.map(p=><option key={p.id} value={p.id}>{p.number}　{p.name}</option>)}
      </select></label><span className="fin-dim">{periodLabel(period)}</span>
      <span className="fin-spacer"/><button disabled={busy} onClick={startSample}>{payable?'±6':'±49'} 零实付对冲实验</button>
      <button disabled={busy} onClick={()=>{setAmounts({});reload()}}>刷新</button>
    </div>
    {result && <div className="fin-note">已审核核销单　<BillLink id={result.id} type={result.bill_type} no={result.bill_no}/>
      {result.is_zero_cash_offset && '　零实付对冲'}　{result.voucher_exempt?'严谨模式免资金凭证':<button className="link" onClick={()=>open('generate',result.bill_no)}>去生成凭证</button>}</div>}
    {pane(true)}{pane(false)}
    <div className="fin-footer">
      <span>实收付　<b>{money(Math.abs(cashCents)/100)}</b></span>
      <span>分配净额　<b className={net!==0?'fin-alert':'fin-good'}>{money(net/100)}</b></span>
      <span className="fin-dim">{invalid?'分配金额必须大于零且不超过未核销金额':net!==0?'正负分配净额须为零':selected.length&&!cash.length?'零实付对冲':'支持多对多或部分核销'}</span>
      <span className="fin-spacer"/>
      <button disabled={busy} onClick={()=>setAmounts({})}>清空选择</button>
      <button className="primary" onClick={verify} disabled={loading||busy||invalid||selected.length<2||net!==0||cash.length===selected.length}>确认核销并审核</button>
    </div>
  </>
}

const buckets = ['days_0_30','days_31_60','days_61_90','days_over_90','total'] as const
type AgingRow = {partner_name:string,partner_id:number} & Record<typeof buckets[number],number>
function Aging() {
  const [side,setSide] = useState('AP')
  const {data,loading,error,reload} = useData('/arap/aging?side='+side)
  const rows = items<AgingRow>(data)
  return <>
    <div className="fin-tools"><label>往来方向<select value={side} onChange={e=>setSide(e.target.value)}>
      <option value="AP">应付账款</option><option value="AR">应收账款</option>
    </select></label><span className="fin-dim">截至 {data?.as_of || '—'}</span><span className="fin-spacer"/><button onClick={reload}>刷新</button></div>
    <section className="fin-section"><ReportTitle title="往来账龄分析表"/>
      <Grid columns={['往来单位','>0 ～ 30 天','>31 ～ 60 天','>61 ～ 90 天','>90 天以上','>合计']}
        loading={loading} error={error} empty={!rows.length && '无未核销往来款项'} footer={<tr><td>合计</td>
          {buckets.map(key=><td key={key} className="fin-num"><Amount value={rows.reduce((n,r)=>n+r[key],0)}/></td>)}</tr>}>
        {rows.map(r=><tr key={r.partner_id}><td>{r.partner_name}</td>{buckets.map(key=><td key={key} className="fin-num"><Amount value={r[key]}/></td>)}</tr>)}
      </Grid>
    </section>
  </>
}

type JournalRow = {
  id:number, journal_date:string, source_bill_id?:number, source_bill_no:string, summary:string,
  debit_amount:number, credit_amount:number, balance_amount:number
}
function Journal() {
  const {state} = useApp()
  const [code,setCode] = useState('1002')
  const {data,loading,error,reload} = useData(`/arap/cash-journal?period=${state.current_period}&account_code=${code}`)
  const rows = items<JournalRow>(data)
  return <>
    <div className="fin-tools"><label>资金科目<select value={code} onChange={e=>setCode(e.target.value)}>
      <option value="1001">1001　库存现金</option><option value="1002">1002　银行存款</option>
    </select></label><span className="fin-spacer"/><button onClick={reload}>刷新</button></div>
    <section className="fin-section"><ReportTitle title={code==='1001'?'现金日记账':'银行存款日记账'}/>
      <Grid loading={loading} error={error} columns={['业务日期','来源单据','摘要','>收入（借方）','>支出（贷方）','>余额']}
        empty={!rows.length && '本期没有资金收支记录'} footer={<tr><td colSpan={3}>本期合计</td>
          <td className="fin-num">{money(rows.reduce((n,r)=>n+r.debit_amount,0))}</td>
          <td className="fin-num">{money(rows.reduce((n,r)=>n+r.credit_amount,0))}</td>
          <td className="fin-num"><Amount value={rows.at(-1)?.balance_amount}/></td></tr>}>
        {rows.map(r=><tr key={r.id}>
          <td>{r.journal_date}</td><td><BillLink id={r.source_bill_id} no={r.source_bill_no}/></td>
          <td>{r.summary}</td><td className="fin-num"><Amount value={r.debit_amount}/></td>
          <td className="fin-num"><Amount value={r.credit_amount}/></td><td className="fin-num"><Amount value={r.balance_amount}/></td>
        </tr>)}
      </Grid>
    </section>
  </>
}

function ThreeBasis() {
  const {state,open} = useApp()
  const {data,loading,error,reload} = useData('/arap/three-basis-ap?period='+state.current_period)
  const rows = items<{key:string,title:string,amount:number,diff:number}>(data)
  return <>
    <div className="fin-tools"><strong>应付三口径对比汇总表</strong>{periodLabel(state.current_period)}<span className="fin-spacer"/><button onClick={reload}>刷新</button></div>
    {data && <BasisBridge values={data}/>}
    <section className="fin-section"><div className="fin-head"><strong>口径与差异明细</strong></div>
      <Grid columns={['应付口径','>期末金额','>总账减该口径','查看来源']}
        loading={loading} error={error} empty={!rows.length && '本期无往来明细'}>
        {rows.map(r=><tr key={r.key}><td>{r.title}</td>
          <td className="fin-num"><Amount value={r.amount}/></td>
          <td className="fin-num"><Amount sign value={r.diff}/></td>
          <td>{r.key==='gl_2202' ? <button className="link" onClick={()=>open('detail','2202')}>总账明细</button>
            :r.key==='invoiced_ap' ? <button className="link" onClick={()=>open('ap_invoice')}>采购发票</button>
            :<button className="link" onClick={()=>open('reconcile')}>财务业务对账</button>}</td>
        </tr>)}
      </Grid>
    </section>
  </>
}

export function ArApVerifyAndReportsView({page}:{page:string}) {
  switch(page) {
    case 'verify': return <Verify/>
    case 'basis': return <ThreeBasis/>
    case 'aging': return <Aging/>
    default: return <Journal/>
  }
}
