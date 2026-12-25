import { useEffect, useRef, useState } from 'react'
import { api, items, Modal, useApp, money } from './core'
import type { FinPrecheckCard, ReconcileDomainCard } from './types/api'
import { Amount, BasisBridge, Grid, periodLabel, useOperation } from './FinShared'

const domains = [
  ['inventory','总账与库存对账','用于核对总账与进销存商品收发业务数据。','ledger'],
  ['arap','总账与应收应付对账','用于核对总账与应收应付、账户收支业务数据。','basis'],
  ['fa','总账与资产对账','用于核对总账与资产管理数据。','balance'],
  ['cash','总账与出纳对账','用于核对总账与出纳管理数据。','journal'],
] as const
const cardIcons = [
  'M9 5H5v34h19 M25 5h6v17M11 2h12v6H11z M10 13h16m-16 5h16m-16 5h10m-10 5h7',
  'M27 33H4V5h32v18M4 12h32M11 12v20M16 17h11m-11 5h7',
  'M22 25H4V4h26v11M9 9h15M9 15h6M9 20h5 M18 19h24v21H18z M23 24h13m-13 5h8 M5 31v6h8m-3-3 3 3-3 3M42 13V7h-7m3-3-3 3 3 3',
  'M2 15 22 3l20 12M6 17l16-9 16 9v7M10 16v22h15M18 17l4 6 4-6M18 23h8m-8 4h7m-3-4v8',
  'M23 39H5V12L15 2h16v20M5 12h10V2M14 17l4 6 4-6m-8 6h8m-8 4h6m-2-4v7',
  'M12 6H5v30h9M18 3h23v37H18V3zM11 8v23M38 20H24l4-4M24 25h14l-4 4',
  'M23 39H5V4h28v17M10 11h18M10 16h10M10 21h8M10 26h5M10 31h4',
  'M3 3h16v16H3zM3 25h16v16H3zM25 25h16v16H25zM41 11a8 8 0 1 1-16 0 8 8 0 1 1 16 0M29 11h.4m3.6 0h.4m3.6 0h.4'
]
function CardIcon({index, faded=false}:{index:number, faded?:boolean}) {
  const marks = [
    'M3 12 22 2l19 10-19 10L3 12Zm0 0v21l19 10 19-10V12M22 22v21',
    'M5 6h34v32H5zM15 12l7 7 7-7m-14 8h14m-14 5h14m-7-5v12',
    'M2 18 22 5l20 13M8 23l14-9 14 9v17H8zM18 24l4 5 4-5m-9 5h10m-5 0v6',
    'M5 15V7h31v8M4 15h36v25H4zM40 23H28v9h12M32 27h1'
  ]
  return <svg width={faded ? 86 : 44} height={faded ? 86 : 44} viewBox="0 0 46 46"
    fill="none" stroke="currentColor" strokeWidth={faded ? 3.5 : 1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <path d={faded ? marks[index] : cardIcons[index % cardIcons.length]}/>
    {!faded && [0,1,3,4,6].includes(index) && <path d="M38 33a8 8 0 1 1-16 0 8 8 0 1 1 16 0M36 39l6 5"/>}
  </svg>
}

const dimensions = ['opening', 'debit', 'credit', 'closing'] as const
function ReconcileResult({card}:{card:ReconcileDomainCard}) {
  const {open} = useApp()
  const option = domains.find(item=>item[0]===card.domain)
  return <section className="fin-section">
    <div className="fin-head">
      <strong>{card.title || option?.[1]}</strong>
      <span className={card.status==='diff'?'fin-alert':card.status==='ok'?'fin-good':'fin-warn'}>{card.status_text}</span>
      <span className="fin-spacer"/>
      {option && <button className="link" onClick={()=>open(option[3])}>查看明细</button>}
    </div>
    <Grid columns={['来源','期初余额','借方发生','贷方发生','期末余额']}>
      {(['gl','biz','diff'] as const).map((key,i)=><tr key={key}>
        <td>{['总账','业务账','差额'][i]}</td>
        {dimensions.map(dim=>{
          const amount = card[`${key}_${dim}`]
          return <td key={dim} className={i===2 && amount ? 'fin-flagged':''}><Amount value={amount} sign={i===2}/></td>
        })}
      </tr>)}
    </Grid>
    {card.explanation && <div className={'fin-note ' + (card.status==='diff'?'fin-warn-note':'')}>{card.explanation}</div>}
    {card.three_basis_bridge && <BasisBridge values={card.three_basis_bridge}/>}
  </section>
}

function Reconcile() {
  const {state, revision, refresh, notify} = useApp()
  const period = state.current_period
  const [selected, setSelected] = useState<string[]>(()=>domains.map(option=>option[0]))
  const [result, setResult] = useState<ReconcileDomainCard[]>([])
  const [scope,check] = useState<string[]>([])
  const [loading,setLoading] = useState(false)
  const operation = useOperation()
  const busy = loading || operation.busy
  useEffect(()=>{
    if (!scope.length) return
    const abort = new AbortController()
    setLoading(true)
    setResult([])
    api('/closing/reconcile-four-domains','POST',{period,domains:scope},abort.signal).then(data=>{
      if (abort.signal.aborted) return
      const cards = items<ReconcileDomainCard>(data,'cards').filter(card=>scope.includes(card.domain))
      if (!cards.length) throw Error('本期没有返回可对账的业务域')
      setResult(cards)
    }).catch(error=>{if (!abort.signal.aborted) notify(error)})
      .finally(()=>{if (!abort.signal.aborted) setLoading(false)})
    return ()=>abort.abort()
  },[scope,state.mode,period,revision,notify])
  return <>
    <div className="fin-reconcile">
      <h2>欢迎来到财务业务对账工作台</h2>
      <label className="fin-period"><span>期间</span>
        <select value={period} disabled={busy} onChange={e=>{
          const next = e.target.value
          operation.run(async()=>{await api('/system/period','POST',{period:next});refresh()})
        }}>{state.periods.map(p=><option key={p.period} value={p.period}>{periodLabel(p.period)}{p.fin_closed?'　已结账':''}</option>)}</select>
      </label>
      <div className="fin-domains">
        {domains.map(([key,title,desc],i)=>{
          const card = result.find(r=>r.domain===key)
          return <div className="fin-domain" key={key}>
            <label><input type="checkbox" checked={selected.includes(key)} disabled={busy}
              onChange={e=>setSelected(e.target.checked?[...selected,key]:selected.filter(k=>k!==key))}/>{title}</label>
            <p>{desc}</p><CardIcon index={i} faded/>
            <div className="fin-domain-bottom">
              <span className={card?.status==='ok'?'fin-good':card?.status==='diff'?'fin-alert':'fin-warn'}>{card?.status_text}</span>
              <button className="link" disabled={busy} onClick={()=>check([key])}>去对账</button>
            </div>
          </div>
        })}
      </div>
      <button className="primary fin-go" disabled={busy||!selected.length} onClick={()=>check([...selected])}>{busy?'对账中…':'开始对账'}</button>
    </div>
    <div className="fin-results">{result.map(card=><ReconcileResult card={card} key={card.domain}/>)}</div>
  </>
}

function CheckItems({card,transfer}:{card:FinPrecheckCard,transfer?:()=>void}) {
  const {open} = useApp()
  const targets:Record<string,string> = {
    vouchers:'vouchers', 'trial-balance':'balance', 'pending-bills':'generate', 'reconcile-four-domains':'reconcile',
    aging:'aging','income-statement':'income','biz-check':'bizclose'
  }
  return <section className="fin-section">
    <div className="fin-head"><strong>{card.title}</strong>
      <span className="fin-alert">{card.error_count} 项异常</span><span className="fin-warn">{card.warning_count} 项警告</span>
    </div>
    {card.items.map((entry,i)=>{
      const target = entry.action_target || ''
      const page = targets[target]
      const search = entry.message.match(/\[([^\]]+)\]/)?.[1]
      return <div key={i} className="fin-check-list">
        <span className={entry.level==='pass'?'fin-good':entry.level==='error'?'fin-alert':'fin-warn'}>
          {{pass:'正常',warning:'警告',error:'异常'}[entry.level]}
        </span>
        {entry.message}
        {page && <button className="link" onClick={()=>open(page,search)}>查看明细</button>}
        {target==='transfer-pl' && transfer && <button className="link" onClick={transfer}>结转损益</button>}
      </div>
    })}
  </section>
}

const actions = {
  'biz-close':'完成业务结账','biz-reopen':'业务反结账','fin-close':'完成财务结账',
  'fin-reopen':'财务反结账','transfer-pl':'一键结转本期损益'
}
type ClosingAction = keyof typeof actions

type CheckItem = {level:'pass'|'warning'|'error',message:string}
type CheckResult = {cards?:FinPrecheckCard[],items?:CheckItem[],watermark_hash:string,error_count:number,warning_count:number,can_close:boolean}
function Closing({financial}:{financial:boolean}) {
  const {state, revision, notify,open} = useApp()
  const period = state.current_period
  const current = state.periods.find(p=>p.period===period)
  const [result,setResult] = useState<CheckResult>()
  const checked = useRef(-1)
  const ownChange = useRef(false)
  const [checkedRevision,setCheckedRevision] = useState(-1)
  const [transfer,setTransfer] = useState<{voucher_no?:string,amount:number}>()
  const [loading,setLoading] = useState(true)
  const [rerun,recheck] = useState(0)
  const [expanded,setExpanded] = useState('')
  const [confirm,setConfirm] = useState<ClosingAction>()
  const {busy,run} = useOperation()
  const closed = financial ? current?.fin_closed : current?.biz_closed
  const label = financial ? '财务结账预检' : '业务结账检查'
  useEffect(()=>{
    if (ownChange.current) {
      ownChange.current=false
      recheck(n=>n+1)
    }
  },[revision])
  useEffect(()=>{
    // A tab switch must not silently replace the fingerprint shown to the operator.
    if (checked.current===rerun) return
    let live = true
    setLoading(true)
    setResult(undefined)
    api<CheckResult>(financial?'/closing/fin-precheck':'/closing/biz-check','POST',{period})
      .then(data=>{if (live) {setResult(data);checked.current=rerun;setCheckedRevision(revision)}})
      .catch(err=>{if (live) notify(err)})
      .finally(()=>{if (live) setLoading(false)})
    return ()=>{live=false}
  },[period,financial,rerun,notify,revision])
  const cards = result?.cards || []
  const errors = result?.error_count ?? 0
  const warnings = result?.warning_count ?? 0
  const needsTransfer = !current?.pl_transferred || cards.some(c=>c.key==='pl' && c.status==='error')
  const currentCard = cards.find(c=>c.key===expanded)
  const hash = result?.watermark_hash
  function execute(action:ClosingAction) {
    run(async()=>{
      setConfirm(undefined)
      const outcome = await api('/closing/'+action,'POST',{period,watermark_hash:hash})
      if (action==='transfer-pl') setTransfer(outcome)
      ownChange.current = true
    }, actions[action]+'成功')
  }
  return <>
    {transfer && <div className="fin-note">本期损益已结转　{money(transfer.amount)} 元　
      {transfer.voucher_no && <button className="link" onClick={()=>open('vouchers',transfer.voucher_no)}>{transfer.voucher_no}</button>}</div>}
    {loading && <div className="fin-state">正在检查 {periodLabel(period)}…</div>}
    {!loading && !result && <div className="fin-note fin-err-note">未取得{label}结果，请重新检查。</div>}
    {result && <>
      <div className="fin-banner">已检查{periodLabel(period)}，发现异常项目（数量：{errors}）和警告项目（数量：{warnings}），
        {closed?'本期已结账。':errors?'需处理后才能进行结账。':warnings?'请核实警告项目。':'检查通过。'}</div>
      {checkedRevision!==revision && <div className="fin-note fin-warn-note">检查后账套已刷新。请重新检查以获取最新结果。</div>}
      {financial && <div className="fin-checks">
        {cards.map((card,i)=><button type="button" key={card.key} className={'fin-check fin-'+card.status}
          aria-expanded={expanded===card.key} onClick={()=>setExpanded(expanded===card.key?'':card.key)}>
          <CardIcon index={i}/>{card.title}
          <span className={'fin-'+card.status}>
            <i>{{pass:'✓',warning:'!',error:'×'}[card.status]}</i>
            <span>{card.status==='pass'?'正常':card.items[0]?.message}{card.items.length>1?' 等 '+card.items.length+' 项':''}</span>
          </span>
        </button>)}
      </div>}
      {financial && currentCard && <CheckItems card={currentCard} transfer={closed ? undefined : ()=>setConfirm('transfer-pl')}/>}
      {!financial && <BusinessChecks result={result}/>}
      {state.mode==='strict_guard' && <div className="fin-lock">
        <b>严谨防呆 · 水位指纹</b><code>{hash || current?.watermark_hash || '尚未返回指纹'}</code>预检后若数据发生变化，请重新检查。
      </div>}
    </>}
    <div className="fin-tools">
      <strong>{periodLabel(period)}　{label}</strong><span className="fin-dim">{closed?'已结账':'未结账'}</span>
      <span className="fin-spacer"/>
      <button onClick={()=>recheck(n=>n+1)} disabled={busy||loading}>重新检查</button>
      {financial && <button disabled={busy||closed||loading||!needsTransfer} onClick={()=>setConfirm('transfer-pl')}>
        {needsTransfer?'一键结转本期损益':'已结转本期损益'}</button>}
      <button className="primary" disabled={busy||closed||loading||!result?.can_close||errors>0} onClick={()=>setConfirm(financial?'fin-close':'biz-close')}>
        {financial?'完成财务结账':'完成业务结账'}</button>
      <button disabled={busy||!closed} onClick={()=>setConfirm(financial?'fin-reopen':'biz-reopen')}>反结账</button>
    </div>
    {confirm && <Modal title={actions[confirm]} onClose={()=>setConfirm(undefined)} width={430} footer={<>
      <button disabled={busy} onClick={()=>setConfirm(undefined)}>取消</button>
      <button className="primary" disabled={busy} onClick={()=>execute(confirm)}>确定</button></>}>
      确认对 {periodLabel(period)} 执行「{actions[confirm]}」？
    </Modal>}
  </>
}

function BusinessChecks({result}:{result:CheckResult}) {
  const {open,bill,notify} = useApp()
  const rows = result.items || []
  async function locate(no:string) {
    try {
      const data = await api('/bills?keyword='+encodeURIComponent(no))
      const row = items(data).find(r=>r.bill_no===no)
      if (!row) return notify('未找到该单据，请重新检查。','info')
      bill(row.bill_type,row.id)
    } catch(err) { notify(err) }
  }
  return <section className="fin-section"><div className="fin-head"><strong>业务检查明细</strong></div>
    <Grid columns={['检查项目','检查结果','详情','操作']} empty={!rows.length && '业务检查通过，本期未发现异常或警告'}>
      {rows.map((row,i)=>{
        const no = row.message.match(/\[([^\]]+)\]/)?.[1]
        const cost = row.message.includes('结存异常')
        return <tr key={i}><td>{cost?'成本结存':'单据审核'}</td>
          <td className={row.level==='warning'?'fin-warn':'fin-alert'}>{row.level==='warning'?'警告':'异常'}</td>
          <td className="fin-wrap">{row.message}</td>
          <td>{cost?<button className="link" onClick={()=>open('anomalies')}>查看结存</button>
            :no && <button className="link" onClick={()=>locate(no)}>打开单据</button>}</td></tr>
      })}
    </Grid>
  </section>
}
export function ReconcileAndClosingView({page}:{page:string}) {
  return page==='reconcile'?<Reconcile/>:<Closing financial={page==='finclose'}/>
}
