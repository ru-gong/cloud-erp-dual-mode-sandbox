import { Fragment, useState } from 'react'
import { api, items, money, num, useApp, useData } from './core'
import type { BillSummaryRow, BillDetailDto, CostLedgerRow } from './types/api'
import { Amount, BillLink, Grid, periodLabel, ReportTitle, useOperation } from './FinShared'

type LedgerRow = CostLedgerRow & {
  material_id:number, warehouse_id:number, split_json?:Record<string,number>
}
type RecalcResult = {
  anomaly_count:number
  subcontract:Array<{order_id:number, order_no:string, bill_no:string, bill_id:number, material_cost:number,
    fee:number, total_cost:number, unit_cost:number, remaining_wip_cost:number}>
  tail_adjustments:Array<{material_id:number,warehouse_id:number,amount:number,voucher_no:string}>
}
const hasTail = (r:LedgerRow)=>r.bal_qty===0 && Math.abs(r.bal_amount)>=.005

function Formula({quantity,price,amount}:{quantity:number,price:number,amount:number}) {
  const product = Math.round(quantity*price*100)
  return <span>{num(quantity)} × {num(price)} {product===Math.round(amount*100)?'=':'　金额'} <Amount value={amount}/></span>
}

function CostLedger() {
  const {state,master,open,tab} = useApp()
  const period = state.current_period
  const [material,selectMaterial] = useState('')
  const [warehouse,selectWarehouse] = useState('')
  const [exceptionOnly,toggleExceptions] = useState(false)
  const [search,setSearch] = useState(tab.filter || '')
  const path = '/cost/ledger?period='+period+(material?'&material_id='+material:'')+(warehouse?'&warehouse_id='+warehouse:'')
  const {data,loading,error,reload} = useData(path)
  const all = items<LedgerRow>(data)
  const flagged = (r:LedgerRow)=>hasTail(r)||r.is_anomaly||r.formula_note?.includes('清仓尾差归零')
  const rows = all.filter(r=>(!exceptionOnly||flagged(r)) && (r.bill_no+r.material_number+r.material_name).toLowerCase().includes(search.trim().toLowerCase()))
  return <>
    <div className="fin-tools">
      <select aria-label="筛选商品" value={material} onChange={e=>selectMaterial(e.target.value)}>
        <option value="">全部商品</option>{master.materials.map(m=><option key={m.id} value={m.id}>{m.number}　{m.name}</option>)}
      </select>
      <select aria-label="筛选仓库" value={warehouse} onChange={e=>selectWarehouse(e.target.value)}>
        <option value="">全部仓库</option>{master.warehouses.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}
      </select>
      <input placeholder="搜索单据编号 / 商品" value={search} onChange={e=>setSearch(e.target.value)}/>
      <label><input type="checkbox" checked={exceptionOnly} onChange={e=>toggleExceptions(e.target.checked)}/>只看异常及尾差（{all.filter(flagged).length}）</label>
      <span className="fin-spacer"/><button className="link" onClick={()=>open('anomalies')}>期末异常调整</button><button onClick={reload}>刷新</button>
    </div>
    <section className="fin-section"><ReportTitle title="成本计算表"/>
      <Grid columns={['事务类型','单据编号','单据日期','本期收入','本期发出','期末结存']} loading={loading} error={error}
        empty={!rows.length && '当前条件下无成本流水'} className="fin-ledger">
        {rows.map(r=><Fragment key={r.id}>
          <tr>
            <td>{r.bill_type_label}</td><td><BillLink id={r.bill_id} no={r.bill_no}/></td><td>{r.bill_date}</td>
            <td className="fin-calc">{r.direction!=='out' && (r.in_qty?
              <Formula quantity={r.in_qty} price={r.in_unit_cost} amount={r.in_amount}/>:
              <>收入金额 <Amount value={r.in_amount}/>　数量 0</>)}</td>
            <td className="fin-calc">{r.direction==='out' && <Formula quantity={r.out_qty} price={r.out_unit_cost} amount={r.out_amount}/>}</td>
            <td className="fin-calc">{r.formula_note?.includes('清仓尾差归零') && <span className="fin-good">自动归零</span>}</td>
          </tr>
          <tr className="fin-balance-line">
            <td colSpan={2}>{r.material_number}　{r.material_name}</td>
            <td>{r.warehouse_name}</td>
            <td colSpan={2} className="fin-wrap">{r.formula_note}
              {r.split_json && Object.keys(r.split_json).length>0 && <details>
                <summary>查看跨期补差分摊</summary>
                {Object.entries(r.split_json).map(([code,value])=><div key={code}>
                  <button className="link" onClick={()=>open('detail',code)}>{code} {master.accounts.find(a=>a.code===code)?.name}</button>　
                  <Amount value={value}/>
                </div>)}
              </details>}
            </td>
            <td className={hasTail(r)||r.is_anomaly?'fin-flagged':''}>
              <Formula quantity={r.bal_qty} price={r.bal_unit_cost} amount={r.bal_amount}/>
              {hasTail(r) && <div>清仓尾差　{money(r.bal_amount)}</div>}
            </td>
          </tr>
        </Fragment>)}
      </Grid>
    </section>
  </>
}

function Recalculate() {
  const {state,open,master} = useApp()
  const period = state.current_period
  const [outcome,setOutcome] = useState<RecalcResult>()
  const [scope,setScope] = useState('all')
  const [before,setBefore] = useState<LedgerRow[]>()
  const [computed,setComputed] = useState('')
  const {busy,run} = useOperation()
  const {data,loading,error,reload} = useData('/cost/ledger?period='+period)
  const orders = useData('/bills?bill_type=sub_order&period='+period)
  const receipts = useData('/bills?bill_type=sub_inbound&period='+period)
  const target = items<BillSummaryRow>(orders.data).find(r=>r.bill_no==='TEST-WZ24')
  const linked = items<BillSummaryRow>(receipts.data).find(r=>r.src_bill_no===target?.bill_no && target)
  const rows = items<LedgerRow>(data)
  const sample = rows.find(r=>linked?.id===r.bill_id && linked)
  const sampleBefore = before?.find(r=>linked?.id===r.bill_id && linked)
  function recalc() {
    run(async()=>{
      setOutcome(await api<RecalcResult>('/cost/recalculate','POST',{period,scope}))
      setBefore(rows)
      setComputed(scope==='all'?'出库与委外成本':scope==='outbound'?'出库成本':'委外成本')
    },'成本重算完成')
  }
  return <>
    <div className="fin-tools"><strong>成本核算向导</strong><span className="fin-dim">{periodLabel(period)}</span>
      <span className="fin-spacer"/><button className="link" onClick={()=>open('zero')}>无成本单据补价</button>
      <button className="link" onClick={()=>open('anomalies')}>期末异常调整</button>
      <button onClick={()=>{reload();orders.reload();receipts.reload()}}>刷新</button></div>
    <section className="fin-section">
      <div className="fin-flow"><span data-index="1">核对成本来源</span><i/><span data-index="2">选择核算范围</span><i/><span data-index="3">重算并复核成本变化</span></div>
      <div className="fin-head">
        <label>核算范围<select value={scope} disabled={busy} onChange={e=>setScope(e.target.value)}>
          <option value="all">全部重算</option><option value="outbound">出库成本</option><option value="subcontract">委外成本</option>
        </select></label>
        <button className="primary" onClick={recalc} disabled={busy||loading||!!error}>{busy?'正在重算…':'一键重算'}</button>
        <button onClick={()=>open('ledger')}>查看成本计算表</button>
        {computed && <span className="fin-good">{computed}已重算</span>}
      </div>
      <div className="fin-note">已制证单据的成本受锁定保护。重算后请复核跨期价差和清仓尾差。</div>
    </section>
    {target && <section className="fin-section"><div className="fin-head">
      <strong>委外部分入库</strong><BillLink id={target.id} type="sub_order" no={target.bill_no}/>
      <span className="fin-tag">{target.close_state==='H'?'已关闭':'未关闭'}</span>
      <span className="fin-dim">首批入库</span><BillLink id={linked?.id} type="sub_inbound" no={linked?.bill_no}/>
    </div>
    <div className="fin-kpis">
      <div>首批入库数量<b>{sample?num(sample.in_qty):'—'}</b></div>
      <div>上次重算前金额<b><Amount value={sampleBefore?.in_amount}/></b></div>
      <div>当前入库金额<b><Amount value={sample?.in_amount}/></b></div>
      <div>本次变化<b>{sample && sampleBefore ? <Amount value={sample.in_amount-sampleBefore.in_amount} sign/>:'—'}</b></div>
    </div>
    <div className="fin-note">{sample?.formula_note}　点击工单号关闭或重新启用工单，再回此页重算委外成本。</div>
    </section>}
    {outcome && <section className="fin-section">
      <div className="fin-head"><strong>上次重算结果</strong>
        <span className={outcome.anomaly_count?'fin-warn':'fin-good'}>期末结存异常 {outcome.anomaly_count} 项</span>
        <span>自动归零 {outcome.tail_adjustments.length} 项</span>
      </div>
      {outcome.tail_adjustments.map((a,i)=><div key={i} className="fin-note">
        {master.materials.find(m=>m.id===a.material_id)?.name}　{master.warehouses.find(w=>w.id===a.warehouse_id)?.name}　
        调整金额 <Amount value={a.amount} sign/>　<button className="link" onClick={()=>open('vouchers',a.voucher_no)}>{a.voucher_no}</button>
      </div>)}
      {!!outcome.subcontract.length && <Grid columns={['工单编号','完工单据','>耗用材料','>工费','>入库总成本','>入库单位成本','>剩余在制']}>
        {outcome.subcontract.map((row,i)=><tr key={i}>
          <td><BillLink id={row.order_id} no={row.order_no}/></td><td><BillLink id={row.bill_id} no={row.bill_no}/></td>
          <td className="fin-num"><Amount value={row.material_cost}/></td>
          <td className="fin-num"><Amount value={row.fee}/></td>
          <td className="fin-num"><Amount value={row.total_cost}/></td>
          <td className="fin-num">{num(row.unit_cost)}</td>
          <td className="fin-num"><Amount value={row.remaining_wip_cost}/></td>
        </tr>)}
      </Grid>}
    </section>}
    <section className="fin-section">
      <div className="fin-head"><strong>本期核算流水</strong><span className="fin-dim">金额单位　元</span></div>
      <Grid columns={['日期','单据编号','仓库','商品','方向','>重算前金额','>当前金额','>变化','计算依据']}
        loading={loading} error={error} empty={!rows.length && '本期没有成本流水'}>
        {rows.map(r=>{
          const previous = before?.find(o=>o.id===r.id)
          const old = previous && (previous.direction==='out'?previous.out_amount:previous.in_amount)
          const now = r.direction==='out'?r.out_amount:r.in_amount
          return <tr key={r.id} className={r===sample?'fin-selected':''}>
            <td>{r.bill_date}</td><td><BillLink no={r.bill_no} id={r.bill_id}/></td>
            <td>{r.warehouse_name}</td><td>{r.material_number}</td>
            <td>{{in:'收入',out:'发出',adjust:'调整'}[r.direction]}</td>
            <td className="fin-num"><Amount value={old}/></td><td className="fin-num"><Amount value={now}/></td>
            <td className="fin-num"><Amount value={old===undefined?null:now-old} sign/></td>
            <td className="fin-wrap">{r.formula_note}</td>
          </tr>
        })}
      </Grid>
    </section>
  </>
}

type CostSource = {
  bill_id:number, bill_no:string, line_id:number, bill_type:string, ref_cost:number,
  material_id:number, warehouse_id:number, material_number:string, material_name:string, qty:number
}
function ZeroCost() {
  const {state,master,open,meta} = useApp()
  const period = state.current_period
  const {data,loading,error,reload} = useData('/cost/zero-cost-bills?period='+period)
  const rows = items<CostSource>(data)
  const [prices,setPrices] = useState<Record<number,string>>({})
  const {busy,run} = useOperation()
  const selected = rows.filter(r=>Number(prices[r.line_id])>0)
  const invalid = rows.some(r=>prices[r.line_id] && Number(prices[r.line_id])<=0)
  function fill() {
    run(async()=>{
      const entries = selected.map(r=>({bill_id:r.bill_id,line_id:r.line_id,unit_cost:Number(prices[r.line_id])}))
      await api('/cost/fill-zero-cost','POST',{period,items:entries})
      setPrices({})
    },'补价处理完成')
  }
  function fillFromReference() {
    const next = {...prices}
    for (const r of rows) {
      const ref = r.ref_cost
      if (ref && !next[r.line_id]) next[r.line_id]=String(ref)
    }
    setPrices(next)
  }
  return <>
    <div className="fin-tools">
      <strong>无成本单据补价</strong><span className="fin-dim">{periodLabel(period)}</span>
      <span className="fin-spacer"/>
      <button className="link" onClick={()=>open('recalc')}>成本重算</button>
      <button disabled={busy||!rows.length} onClick={fillFromReference}>带入商品参考成本</button>
      <button className="primary" disabled={!selected.length||loading||busy||invalid} onClick={fill}>批量补价（{selected.length}）</button>
      <button disabled={busy} onClick={reload}>刷新</button>
    </div>
    {invalid && <div className="fin-note fin-err-note">补录单位成本须大于零，留空的行不参与补价。</div>}
    <Grid columns={['事务类型','单据编号','仓库','商品编码','商品名称','>数量','>参考成本','>补录单位成本','>补价金额']}
      loading={loading} error={error} empty={!rows.length && '本期未查到需要补价的单据'}>
      {rows.map(r=><tr key={r.line_id}>
        <td>{meta.find(m=>m.bill_type===r.bill_type)?.label}</td><td><BillLink id={r.bill_id} type={r.bill_type} no={r.bill_no}/></td>
        <td>{master.warehouses.find(w=>w.id===r.warehouse_id)?.name}</td><td>{r.material_number}</td><td>{r.material_name}</td>
        <td className="fin-num">{num(r.qty)}</td><td className="fin-num">{num(r.ref_cost)}</td>
        <td className="fin-num"><input type="number" min="0" step="any" value={prices[r.line_id] ?? ''}
          aria-label={r.bill_no+'补录单位成本'} placeholder="请输入单价" onChange={e=>setPrices({...prices,[r.line_id]:e.target.value})}/></td>
        <td className="fin-num"><Amount value={Number(prices[r.line_id])>0?Math.abs(r.qty)*Number(prices[r.line_id]):null}/></td>
      </tr>)}
    </Grid>
  </>
}

function Anomalies() {
  const {state,open} = useApp()
  const period = state.current_period
  const {data,loading,error,reload} = useData('/cost/anomalies?period='+period)
  const rows = items<LedgerRow>(data)
  const [targets,setTargets] = useState<Record<number,string>>({})
  const [created,setCreated] = useState<BillDetailDto>()
  const {busy,run} = useOperation()
  function fix(r:LedgerRow) {
    run(async()=>{
      const response = await api('/cost/fix-anomaly','POST',{
        period,material_id:r.material_id,warehouse_id:r.warehouse_id,ledger_id:r.id,target_amount:Number(targets[r.id]||0)
      })
      setCreated(response.bill || response)
    },'已生成入库成本调整单')
  }
  return <>
    <div className="fin-tools">
      <strong>期末结存异常查询</strong><span className="fin-dim">{periodLabel(period)}</span>
      <span className="fin-spacer"/>
      <button className="link" onClick={()=>open('ledger')}>成本计算表</button>
      <button className="link" onClick={()=>open('inv_cost_adjust')}>入库成本调整单</button>
      <button disabled={busy} onClick={reload}>刷新</button>
    </div>
    {created && <div className="fin-note">{created.audit_status==='audited'?'已生成并审核':'已生成'}　
      <BillLink id={created.id} no={created.bill_no} type="inv_cost_adjust"/>　
      {created.lines.map((line,i)=><span key={i}>第 {i+1} 行　<Amount value={line.cost_amount} sign/>　</span>)}
    </div>}
    <Grid columns={['仓库','商品编码','商品名称','异常类型','>结存数量','>结存金额','>目标金额','>调整差额','操作']}
      loading={loading} error={error} empty={!rows.length && '本期期末未查到结存异常'}>
      {rows.map(r=><tr key={r.id}>
        <td>{r.warehouse_name}</td><td>{r.material_number}</td><td>{r.material_name}</td>
        <td className="fin-alert">{hasTail(r)?'数量为零，金额非零':'负结存'}</td>
        <td className="fin-num">{num(r.bal_qty)}</td><td className="fin-num fin-flagged"><Amount value={r.bal_amount}/></td>
        <td className="fin-num"><input type="number" step=".01" aria-label={r.material_number+'目标金额'} value={targets[r.id] ?? '0'}
          onChange={e=>setTargets({...targets,[r.id]:e.target.value})}/></td>
        <td className="fin-num"><Amount value={Number(targets[r.id]||0)-r.bal_amount} sign/></td>
        <td>{r.bal_qty<0?<span className="fin-warn">请先补录入库</span>:<button className="link"
          disabled={busy||loading||targets[r.id]===''||Number(targets[r.id]||0)===r.bal_amount} onClick={()=>fix(r)}>生成并审核两行拆解调整单</button>}</td>
      </tr>)}
    </Grid>
  </>
}

export function CostAccountingView({page}:{page:string}) {
  switch(page) {
    case 'recalc': return <Recalculate/>
    case 'ledger': return <CostLedger/>
    case 'zero': return <ZeroCost/>
    default: return <Anomalies/>
  }
}
