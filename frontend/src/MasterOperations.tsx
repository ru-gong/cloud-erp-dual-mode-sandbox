import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Modal, useApp, useData, api, money } from './core'
import type { InventorySummaryRow, SerialUnitRow, BillSummaryRow, BillDetailDto, BillLineDto } from './types/api'
import { Grid, WhTag, FilterSelect, QtyInput, SelectAll, toggleRow, num, price, percent } from './MasterWidgets'
import { labels } from './navigation'
import { expandPlan, type Plan } from './MasterPlan'

type Stock = InventorySummaryRow & { draft_occupied_qty:number, frozen_qty:number, freeze_reason:string }
type Serial = SerialUnitRow & { in_bill_id?: number; out_bill_id?: number }
const serialStatus: Record<string,string> = {in_stock:'在库', shipped:'已出库', in_transit:'调拨在途', returned_quarantine:'退回待检'}

function FixSerial({ source, close }: { source: Serial, close: () => void }) {
  const { state, master, refresh, notify, bill } = useApp()
  const options = master.warehouses.filter(w => w.status === 'active' && w.id !== source.warehouse_id)
  const defaultId = master.materials.find(m => m.id === source.material_id)?.default_wh_id
  const [warehouse, choose] = useState(options.find(w => w.id === defaultId)?.id || 0)
  const [date, setDate] = useState(state.current_period+'-01')
  const [busy, setBusy] = useState(false)
  async function transfer() {
    setBusy(true)
    try {
      const result = await api<BillDetailDto>('/inventory/serials/transfer-fix','POST',{ serial_id:source.id, to_warehouse_id:warehouse, bill_date:date })
      notify('已生成并审核调拨移仓单 ' + result.bill_no,'success')
      close()
      refresh()
      bill('inv_transfer', result.id)
    } catch (e) { notify(e) } finally { setBusy(false) }
  }
  return <Modal title="序列号错仓纠正" onClose={close} width={580} footer={<>
    <button onClick={close}>取消</button><button className="primary" disabled={!warehouse || busy || !date} onClick={transfer}>生成并审核调拨单</button></>}>
    <div className="md-note">{source.material_name}　{source.serial_no}　当前仓库　{source.warehouse_name}</div>
    <div className="md-editor"><div className="md-fields md-pair">
      <label><span>调拨日期</span><input type="date" value={date} onChange={e => setDate(e.target.value)}/></label>
      <label><span>调入仓库</span><FilterSelect label="请选择调入仓库" list={options} value={warehouse} onChange={choose} /></label>
    </div></div>
  </Modal>
}

export function InventoryAndSerialView({ serial }: {serial: boolean}) {
  const { master, tab, open, bill, notify } = useApp()
  const [keyword, search] = useState(tab.filter || '')
  const [warehouse, chooseWh] = useState(0)
  const [material, chooseMat] = useState(0)
  const [status, chooseStatus] = useState('')
  const [fix, correct] = useState<Serial>()
  function reset(filter = '') { chooseWh(0); chooseMat(0); chooseStatus(''); search(filter) }
  const prior = useRef(tab.filter)
  useEffect(() => {
    if (prior.current !== tab.filter) reset(tab.filter)
    prior.current = tab.filter
  }, [tab.filter])
  const query = new URLSearchParams()
  if (keyword.trim()) query.set('keyword',keyword.trim())
  if (warehouse) query.set('warehouse_id',String(warehouse))
  if (material) query.set('material_id',String(material))
  if (status && serial) query.set('status',status)
  const { data, reload, loading } = useData<{items:Stock[] | Serial[]}>('/inventory/' + (serial?'serials':'summary') + '?' + query)
  const stock = serial ? [] : (data?.items ?? []) as Stock[]
  const units = serial ? (data?.items ?? []) as Serial[] : []
  const sample = master.warehouses.find(w => w.number === 'TEST-QW24')
  async function source(id: number) {
    try {
      const b = await api<BillDetailDto>('/bills/' + id)
      bill(b.bill_type,b.id)
    } catch (e) { notify(e) }
  }
  function sourceCell(id?:number, no?:string | null) {
    return id ? <button className="link" onClick={() => source(id)}>{no || id}</button> : no || '—'
  }
  function outbound(row: Stock) {
    const mat = master.materials.find(m => m.id === row.material_id)
    if (!mat) return
    const rate = mat.tax_rate > 1 ? mat.tax_rate / 100 : mat.tax_rate
    const tax = +((mat.sale_price || 0) * rate).toFixed(2)
    const line: BillLineDto = {
      seq:1, material_id:row.material_id, material_number:row.material_number, material_name:row.material_name,
      warehouse_id:row.warehouse_id, unit:row.unit, qty:1, unit_cost:row.unit_cost, price_excl:mat.sale_price, tax_rate:rate,
      tax_price:mat.sale_price * (1 + rate), amount_excl:mat.sale_price, tax_amount:tax, all_amount:mat.sale_price + tax,
    }
    bill('sal_outbound', undefined, { warehouse_id:row.warehouse_id, lines:[line] })
  }
  return <>
    <div className="toolbar">
      <input type="search" placeholder={serial?'搜索序列号 / 商品 / 来源单号':'搜索商品编码 / 名称 / 仓库'} value={keyword} onChange={e => search(e.target.value)}/>
      <FilterSelect label="全部仓库" list={master.warehouses} value={warehouse} onChange={chooseWh}/>
      <FilterSelect label="全部商品" list={serial ? master.materials.filter(m => m.is_serial) : master.materials} value={material} onChange={chooseMat}/>
      {serial ? <select value={status} onChange={e => chooseStatus(e.target.value)}><option value="">全部状态</option>
        {Object.entries(serialStatus).map(([k,v]) => <option value={k} key={k}>{v}</option>)}</select> :
        sample && <button className="link" onClick={() => reset(sample.number)}>M-02 待检仓</button>}
      <button onClick={() => reset()}>清空条件</button>
      <div className="spacer"/>
      <button onClick={() => open(serial?'inventory':'serials')}>{serial?'库存查询表':'序列号跟踪'}</button>
      <button onClick={reload}>刷新</button>
    </div>
    {!serial && sample && (keyword === sample.number || warehouse === sample.id) && stock.length > 0 &&
      <div className="md-note">M-02　{sample.name}　{stock[0].freeze_reason || '可打开销售出库单测试保存与审核。'}
        {stock.filter(r => r.on_hand_qty>0).map(r => <button key={r.material_id} className="link" onClick={() => outbound(r)}>销售出库 · {r.material_number}</button>)}
      </div>}
    {serial ? <Grid className="md-full" loading={loading} count={units.length}
      titles={['序列号','商品编码','商品名称','仓库','仓库类型','当前状态','入库单号','出库单号','单位成本','操作']}>
      {units.map(s => <tr key={s.id}><td>{s.serial_no}</td><td>{s.material_number}</td><td>{s.material_name}</td>
        <td>{s.warehouse_name}</td><td><WhTag type={s.wh_type}/></td>
        <td className={s.status === 'in_stock' ? 'md-yes' : ''}>{serialStatus[s.status] || s.status}</td>
        <td>{sourceCell(s.in_bill_id,s.in_bill_no)}</td><td>{sourceCell(s.out_bill_id,s.out_bill_no)}</td><td className="right">{price(s.unit_cost)}</td>
        <td><button className="link" disabled={s.status !== 'in_stock'} title="仅可调拨在库序列号" onClick={() => correct(s)}>错仓调拨纠错</button></td>
      </tr>)}
    </Grid> : <Grid className="md-full" count={stock.length} loading={loading}
      titles={['商品编码','商品名称','仓库名称','仓库类型','单位','即时库存','可用库存','可出库存','预留占用','草稿占用','预计入','预计出','单位成本','总成本','操作','冻结数量','冻结原因','规格型号']}
      foot={<tr><td colSpan={13}>共 {stock.length} 条　总成本合计</td><td className="right">{money(stock.reduce((n,r) => n+r.total_cost,0))}</td><td colSpan={4}/></tr>}>
      {stock.map(r => <tr key={r.material_id + '-' + r.warehouse_id} title={r.freeze_reason}>
        <td><button className="link" onClick={() => open('materials',r.material_number)}>{r.material_number}</button></td>
        <td>{r.material_name}</td><td>{r.warehouse_name}</td><td><WhTag type={r.wh_type}/></td><td>{r.unit}</td>
        {[r.on_hand_qty,r.valid_qty,r.augmented_qty,r.reserved_qty,r.draft_occupied_qty,r.expected_in_qty,r.expected_out_qty].map((v,i) =>
          <td key={i} className={'right ' + (v < 0 || (i===2 && r.freeze_reason) ? 'danger' : i===0?'md-blue':'')}>{num(v)}</td>)}
        <td className="right">{price(r.unit_cost)}</td><td className="right">{money(r.total_cost)}</td>
        <td><button className="link" onClick={() => outbound(r)}>销售出库</button>
          {master.materials.find(m => m.id === r.material_id)?.is_serial && <button className="link" onClick={() => open('serials',r.material_number)}>查序列号</button>}</td>
        <td className="right">{num(r.frozen_qty)}</td><td className="danger">{r.freeze_reason}</td><td>{r.material_model}</td>
      </tr>)}
    </Grid>}
    {fix && <FixSerial source={fix} close={() => correct(undefined)}/>}
  </>
}

function Generated({ docs }: {docs: BillSummaryRow[]}) {
  const { bill } = useApp()
  return docs.length ? <div className="md-generated">本次生成 {docs.length} 张单据
    {docs.map(d => <button className="link" key={d.id} onClick={() => bill(d.bill_type,d.id)}>{labels[d.bill_type]} {d.bill_no}</button>)}
  </div> : null
}

function SourceTable({ docs, value, choose, loading, empty, disabled = false }: {
  docs: BillSummaryRow[], value: number[], choose: (ids:number[]) => void, loading:boolean, empty:ReactNode, disabled?:boolean
}) {
  const { bill } = useApp()
  return <fieldset disabled={disabled}>
    <Grid className="md-sources" count={docs.length} loading={loading} empty={empty}
      titles={[<SelectAll ids={docs.map(d => d.id)} value={value} onChange={choose}/>,'单据日期','单据类型','单据编号','往来单位','数量','审核状态','执行状态','出入库状态','备注']}>
      {docs.map(d => <tr key={d.id} className={value.includes(d.id) ? 'md-selected':''} onClick={() => !disabled && choose(toggleRow(value,d.id))}>
        <td><input type="checkbox" aria-label={d.bill_no} checked={value.includes(d.id)} onClick={e => e.stopPropagation()} onChange={() => choose(toggleRow(value,d.id))}/></td>
        <td>{d.bill_date}</td><td>{d.bill_type_label}</td>
        <td><button className="link" onClick={e => { e.stopPropagation(); bill(d.bill_type,d.id) }}>{d.bill_no}</button></td>
        <td>{d.partner_name || '—'}</td><td className="right">{num(d.total_qty)}</td><td className="md-yes">已审核</td>
        <td className="md-blue">{d.exec_status}</td><td>{d.inbound_status}</td><td>{d.remark}</td>
      </tr>)}
    </Grid>
  </fieldset>
}

type Run = {run_id:number, items:Plan[], custom?:Plan[]}

function Mrp() {
  const { state, master, refresh, notify, bill } = useApp()
  const sales = useData<{items:BillSummaryRow[]}>('/bills?bill_type=sal_order&audit_status=audited&close_state=C')
  const forecasts = useData<{items:BillSummaryRow[]}>('/bills?bill_type=sal_forecast&audit_status=audited&close_state=C')
  const docs = [...(sales.data?.items ?? []), ...(forecasts.data?.items ?? [])]
  const [ids, choose] = useState<number[]>([])
  const [due, changeDue] = useState(state.current_period+'-28')
  const [manual, setManual] = useState(0)
  const [qty, setQty] = useState(1)
  const [supplier, setSupplier] = useState(0)
  const [options, setOptions] = useState({ gross_only:false, use_safe_stock:true, use_moq:true, prefer_outsource:true })
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Run>()
  const [selected, select] = useState<number[]>([])
  const [released, done] = useState<number[]>([])
  const [generated, setGenerated] = useState<BillSummaryRow[]>([])
  const [failed, setFailed] = useState('')
  const plans = result?.custom ?? result?.items ?? []
  const pending = plans.filter(p => p.plan_qty > 0 && !released.includes(p.material_id)).map(p => p.material_id)
  function invalidate() {
    setResult(undefined); select([]); done([]); setGenerated([]); setFailed('')
  }
  async function run() {
    setBusy(true)
    invalidate()
    try {
      const sources = await Promise.all(ids.map(id => api<BillDetailDto>('/bills/' + id)))
      if (sources.some(d => d.audit_status !== 'audited' || d.close_state === 'H')) throw Error('需求单据状态已变化，请刷新重选。')
      const demands = sources.flatMap(d => d.lines.filter(l => l.line_close_state !== 'H').map(l => ({
        material_id:l.material_id, qty:options.gross_only ? l.qty : l.un_in_out_qty ?? l.qty, due_date:due, bom_id:l.bom_id,
        src_bill_id:d.id, src_line_id:l.id
      }))).filter(line => line.qty>0)
      const data = [...demands, ...(manual ? [{material_id:manual, qty, due_date:due}] : [])]
      if (!data.length) throw Error('当前需求单已全部执行，请重选或录入追加需求。')
      const next = await api<Run>('/production/mrp/run','POST',{ demands:data, ...options })
      const incompatible = next.items.some(p => (!options.use_safe_stock && p.safe_stock > 0) ||
        (!options.use_moq && Math.abs(p.net_qty-p.plan_qty) > .000001) ||
        (options.gross_only && Math.abs(p.net_qty-p.gross_qty-(options.use_safe_stock?p.safe_stock:0)) > .000001))
      if (incompatible) {
        const balances = await api<{items:Stock[]}>('/inventory/summary')
        next.custom = expandPlan(data,options,master,balances.items,state.mode)
      }
      setResult(next)
      select((next.custom || next.items).filter(p => p.plan_qty>0).map(p => p.material_id))
    } catch (e) { notify(e) } finally { setBusy(false) }
  }
  async function release() {
    if (!result || busy || !selected.length) return
    setBusy(true); setFailed('')
    const created:BillSummaryRow[] = []
    const completed:number[] = []
    let current = ''
    try {
      if (!result.custom) {
        const response = await api<{bills:BillSummaryRow[]}>('/production/mrp/'+result.run_id+'/release','POST',{
          material_ids:selected, sub_supplier_id:supplier || undefined
        })
        created.push(...response.bills)
        completed.push(...selected)
      } else {
        for (const p of result.custom.filter(r => selected.includes(r.material_id) && !released.includes(r.material_id))) {
          current = p.material_number
          const m = master.materials.find(m => m.id === p.material_id)
          if (!m) throw Error('商品档案已变化，请刷新。')
          const partner = p.bill_type==='prd_mo' ? undefined : (p.bill_type==='sub_order' && supplier) || m.default_supplier_id
          const date = p.release_date.startsWith(state.current_period) ? p.release_date : state.current_period+'-01'
          // Deterministic bill numbers make retries safe if response delivery fails after a successful insert.
          const doc = await api<BillSummaryRow>('/bills','POST',{
            bill_no:'MRP-'+result.run_id+'-'+p.material_id, bill_type:p.bill_type, bill_date:date,
            partner_id:partner, warehouse_id:m.default_wh_id, remark:'MRP 运算 #'+result.run_id+' 自定义投放',
            extra_json:{mrp_run_id:result.run_id, settings:options, release_date:p.release_date, due_date:p.due_date},
            lines:[{material_id:p.material_id, qty:p.plan_qty, bom_id:p.bom_id, warehouse_id:m.default_wh_id, tax_rate:m.tax_rate}]
          })
          created.push(doc)
          completed.push(p.material_id)
        }
      }
      notify('投放成功，已生成 ' + created.length + ' 张单据','success')
    } catch (e) {
      if (current) setFailed('已生成 '+created.length+' 张，投放在 '+current+' 中止。请核对已生成单据后再继续剩余行。')
      notify(e)
    } finally {
      if (created.length) {
        setGenerated(prev => [...prev,...created])
        done(prev => [...prev,...completed])
        select(prev => prev.filter(id => !completed.includes(id)))
        refresh()
      }
      setBusy(false)
    }
  }
  const option = (key:keyof typeof options, text:string) => <label className="md-check"><input type="checkbox" checked={options[key]}
    onChange={e => { invalidate(); setOptions({...options,[key]:e.target.checked}) }}/> {text}</label>
  return <>
    <div className="toolbar"><strong>需求来源</strong><span className="muted">全部期间 · 已审核且未关闭　已选 {ids.length} 张</span><div className="spacer" />
      <button className="link" onClick={() => bill('sal_order')}>＋ 销售订单</button><button className="link" onClick={() => bill('sal_forecast')}>＋ 销售预测单</button>
      <button disabled={busy} onClick={() => { choose([]); invalidate(); sales.reload(); forecasts.reload() }}>刷新</button>
    </div>
    <SourceTable docs={docs} disabled={busy} loading={sales.loading || forecasts.loading} value={ids} choose={v => { choose(v); invalidate() }} empty="没有可用的销售需求单，可直接录入追加需求"/>
    <fieldset disabled={busy}>
      <div className="toolbar md-config">追加需求
        <FilterSelect list={master.materials} label="选择商品（可选）" value={manual} onChange={id => { setManual(id); invalidate() }}/>
        <label>数量 <QtyInput value={qty} label="追加需求数量" onChange={q => { setQty(q); invalidate() }}/></label>
        <label>需求日期 <input type="date" value={due} onChange={e => { changeDue(e.target.value); invalidate() }} /></label>
      </div>
      <div className="toolbar">
        {option('gross_only','按毛需求运算')}{option('use_safe_stock','计入安全库存')}{option('use_moq','按 MOQ 取整')}{option('prefer_outsource','优先委外')}
        <div className="spacer" />
        <button className="primary" disabled={!due || (!manual && !ids.length) || (!!manual && qty<=0)} onClick={run}>{busy ? '处理中…' : '运行 MRP'}</button>
      </div>
    </fieldset>
    <div className="md-note">{options.gross_only ? '按源单总量展开'+(options.use_safe_stock?'并计入安全库存':'')+'，不抵减现有与在途库存。' :
      '净需求 = 毛需求' + (options.use_safe_stock?' + 安全库存':'') + ' + 预计出 − 可用量 − 预计入，负值按 0 计。'}
      {options.use_moq && ' 计划量按最小起订量向上取整。'} 需求日期扣除提前期即建议投放日。</div>
    {result && <>
      <div className="toolbar"><strong>运算结果　#{result.run_id}</strong><span className="muted">已选 {selected.length} 项</span>
        <div className="spacer" />{plans.some(p => p.bill_type === 'sub_order' && selected.includes(p.material_id)) &&
          <FilterSelect list={master.suppliers} value={supplier} onChange={setSupplier} label="委外厂（默认供应商）"/>}
        <button className="green" onClick={release} disabled={busy || !selected.length}>{result.custom?'按自定义计划逐笔投放':'一键投放'}</button>
      </div>
      {result.custom && <details className="md-note">
        <summary>引擎保留了默认计算参数。下表已按所选开关、当前 BOM 与库存重新展开，投放将逐笔生成单据。点击对照原始结果</summary>
        <Grid titles={['商品编码','毛需求','安全库存','净需求','起订量','引擎计划量']} count={result.items.length}>
          {result.items.map(p => <tr key={p.material_id}><td>{p.material_number}</td><td>{num(p.gross_qty)}</td>
            <td>{num(p.safe_stock)}</td><td>{num(p.net_qty)}</td><td>{num(p.moq)}</td><td>{num(p.plan_qty)}</td></tr>)}
        </Grid>
      </details>}
      {failed && <div className="md-note danger">{failed}</div>}
      <Grid className="md-full" count={plans.length} titles={[<SelectAll ids={pending} value={selected} onChange={select}/>,'层级','商品编码','商品名称','投放单据','毛需求','可用量','预计入','预计出','安全库存','净需求','MOQ','计划量','单位','提前期','建议投放日','需求日']}>
        {plans.map(p => <tr key={p.material_id}><td>{released.includes(p.material_id)?<span className="md-yes">已投放</span>:
          <input type="checkbox" aria-label={p.material_number} checked={selected.includes(p.material_id)} disabled={!pending.includes(p.material_id) || busy} onChange={() => select(toggleRow(selected,p.material_id))}/>}</td>
          <td>{p.level}</td><td style={{paddingLeft:p.level*14+8}}>{p.level > 0 && '└ '}{p.material_number}</td>
          <td>{p.material_name}</td><td className="md-blue">{labels[p.bill_type]}</td>
          {[p.gross_qty,p.available_qty,p.expected_in_qty,p.expected_out_qty,p.safe_stock,p.net_qty,p.moq,p.plan_qty].map((n,i) =>
            <td className={'right ' + (i===5?'md-warn':i===7?'md-blue':'')} key={i}>{num(n)}</td>)}
          <td>{p.unit}</td><td>{p.lead_time_days} 天</td><td>{p.release_date}</td><td>{p.due_date}</td></tr>)}
      </Grid>
      <Generated docs={generated}/>
    </>}
  </>
}

function Ecn() {
  const { master, refresh, notify, open, bill } = useApp()
  const { data, loading, reload } = useData<{items:BillDetailDto[]}>('/bills?bill_type=eng_ecn')
  const docs = data?.items ?? []
  const [id, setId] = useState(0)
  const {data:current} = useData<BillDetailDto>(id?'/bills/'+id:null)
  const [target, choose] = useState(0)
  const [sync, change] = useState(false)
  const [busy, setBusy] = useState(false)
  const line = current?.lines[0]
  const versions = master.boms.filter(b => b.parent_material_id === line?.material_id)
  const old = versions.find(b => b.id === line?.bom_id) || versions.find(b => b.is_default)
  async function apply() {
    if (!current) return
    setBusy(true)
    try {
      const r = await api('/production/ecn/'+current.id+'/apply','POST',{ new_bom_id:target || undefined, sync_open_orders:sync })
      notify('变更已生效　' + r.bom.bom_number + '　同步未完工单 ' + r.synced_count + ' 张','success')
      setId(0)
      refresh()
    } catch (e) { notify(e) } finally { setBusy(false) }
  }
  return <>
    <div className="toolbar"><strong>工程变更执行</strong><div className="spacer"/>
      <button className="link" onClick={() => open('boms')}>BOM 版本对比</button>
      <button className="green" onClick={() => bill('eng_ecn')}>＋ 工程变更单</button><button onClick={reload}>刷新</button></div>
    <Grid titles={['单据日期','单据编号','审核状态','执行状态','关闭状态','生效时间','备注','操作']} count={docs.length} loading={loading}>
      {docs.map(d => {
        const applied = !!d.extra_json?.applied || d.exec_status === '已执行'
        return <tr key={d.id}><td>{d.bill_date}</td><td><button className="link" onClick={() => bill(d.bill_type,d.id)}>{d.bill_no}</button></td>
          <td className={d.audit_status === 'audited'?'md-yes':'md-warn'}>{d.audit_status === 'audited'?'已审核':'未审核'}</td>
          <td>{applied?'已执行':d.exec_status}</td><td>{d.close_state === 'H'?'已关闭':'未关闭'}</td><td>{String(d.extra_json?.applied_at || '—')}</td>
          <td>{d.remark}</td><td><button className="link" disabled={applied || d.close_state==='H' || d.audit_status !== 'audited'}
            onClick={() => { setId(d.id); choose(0); change(false) }}>执行变更</button></td></tr>
      })}
    </Grid>
    {current && <Modal title={'执行工程变更　' + current.bill_no} onClose={() => setId(0)}
      footer={<><button onClick={() => setId(0)}>取消</button><button className="primary" disabled={busy} onClick={apply}>确认生效</button></>}>
      <div className="md-note">{line?.material_number}　{line?.material_name}　{old?.bom_number}　{old?.version_label}</div>
      <div className="md-editor"><label>目标 BOM　
        <select value={target} onChange={e => choose(Number(e.target.value))}><option value={0}>按变更单内容升版</option>
          {versions.filter(b => b.id !== old?.id).map(b => <option key={b.id} value={b.id}>{b.bom_number}　{b.version_label}</option>)}</select></label>
        <p><label className="md-check"><input type="checkbox" checked={sync} onChange={e => change(e.target.checked)}/>同步更新未完工生产任务及委外加工单</label></p>
        <div className="muted">生效后目标版本将自动审核并设为默认。变更单未指定子件调整时，自动升版沿用原子件。</div></div>
    </Modal>}
  </>
}

export function MrpAndEcnWorkbench({ ecn }: {ecn:boolean}) {
  return ecn ? <Ecn/> : <Mrp/>
}

const strategies = { unissued:'按计划未发量', sets:'按产品套数齐套', pack:'按最小包装取整', available:'按可用库存上限截断', direct:'仅发直领件（剔除倒冲）' }
type PickRow = {
  order_id:number, order_no:string, work_material_id:number, material_id:number, material_number:string, material_name:string,
  warehouse_name:string, unit:string, issue_pattern:string, plan_qty:number, issued_qty:number, returned_qty:number, unissued_qty:number,
  available_qty:number, suggested_qty:number, issue_qty:number, shortage_qty:number, serial_text?:string, lot_no?:string
}
export function SubcontractKittingWorkbench() {
  const { state, master, notify, bill, revision, active, refresh } = useApp()
  const { data, loading } = useData<{items: BillSummaryRow[]}>('/bills?bill_type=sub_order&audit_status=audited&close_state=C')
  const [ids, choose] = useState<number[]>([])
  const [strategy, change] = useState('unissued')
  const [sets, setSets] = useState(1)
  const [pack, setPack] = useState(1)
  const [warehouse, chooseWh] = useState(0)
  const [date, setDate] = useState(state.current_period + '-28')
  const [rows, setRows] = useState<PickRow[]>([])
  const [generated, setGenerated] = useState<BillSummaryRow[]>([])
  const [busy, setBusy] = useState(false)
  const [calculating, setCalc] = useState(false)
  const docs = data?.items ?? []
  const orderIds = docs.filter(d => ids.includes(d.id)).map(d => d.id)
  const options = { strategy, order_ids:orderIds, warehouse_id:warehouse || undefined,
    sets:strategy === 'sets'?sets:undefined, pack_size:strategy === 'pack'?pack:undefined }
  const body = JSON.stringify(options)
  const valid = !!orderIds.length && (strategy !== 'sets' || sets > 0) && (strategy !== 'pack' || pack > 0)
  useEffect(() => {
    setRows([])
    setCalc(false)
    if (!active || !valid) return
    const controller = new AbortController()
    setCalc(true)
    const timer = setTimeout(() => {
      api<{items:PickRow[]}>('/subcontract/kitting-calc','POST',JSON.parse(body),controller.signal)
        .then(r => { if (!controller.signal.aborted) setRows(r.items) })
        .catch(e => { if (!controller.signal.aborted) notify(e) })
        .finally(() => { if (!controller.signal.aborted) setCalc(false) })
    },130)
    return () => { clearTimeout(timer); controller.abort() }
  },[body, valid, revision, active, notify])
  const applicable = rows.filter(r => r.issue_qty > 0)
  async function issue() {
    if (!applicable.length || busy) return
    setBusy(true)
    try {
      const result = await api<{bills:BillSummaryRow[]}>('/subcontract/kitting-issue','POST',{
        ...options, bill_date:date,
        items:applicable.map(r => ({work_material_id:r.work_material_id, issue_qty:r.issue_qty,
          serial_nos:r.serial_text?.split(/[，,;；\s]+/).filter(Boolean), lot_no:r.lot_no}))
      })
      setGenerated(result.bills)
      notify('已按委外厂合并生成发料单，请审核','success')
      choose([])
      refresh()
    } catch (e) { notify(e) } finally { setBusy(false) }
  }
  function update(i:number, v:Partial<PickRow>) {
    setRows(prev => prev.map((r,j) => i === j ? {...r,...v} : r))
  }
  function sum(key:keyof PickRow) { return num(rows.reduce((total,r) => total + Number(r[key]),0)) }
  return <>
    <div className="toolbar"><strong>选择委外加工单</strong><span className="muted">已审核且未关闭　已选 {orderIds.length} 张</span>
      <div className="spacer"/><button className="link" onClick={() => bill('sub_order')}>＋ 委外加工单</button>
      <button onClick={refresh}>刷新</button></div>
    <SourceTable docs={docs} disabled={busy} loading={loading} value={orderIds} choose={v => { choose(v); setGenerated([]) }} empty="暂无可发料的委外加工单"/>
    <fieldset disabled={busy}>
      <div className="toolbar md-strategy"><strong>发料策略</strong>{Object.entries(strategies).map(([k,v]) =>
        <button key={k} aria-pressed={strategy===k} onClick={() => change(k)}>{v}</button>)}</div>
      <div className="toolbar md-config">
        {strategy==='sets' && <label>产品套数 <QtyInput label="产品套数" value={sets} onChange={setSets}/></label>}
        {strategy==='pack' && <label>最小包装量 <QtyInput label="最小包装量" value={pack} onChange={setPack}/></label>}
        <label>发料仓库 <FilterSelect list={master.warehouses} label="按工单用料仓库" value={warehouse} onChange={chooseWh}/></label>
        <label>发料日期 <input type="date" value={date} onChange={e => setDate(e.target.value)}/></label>
        <div className="spacer" />
        <button className="green" disabled={!valid || !date || !applicable.length || calculating || rows.some(r => r.issue_qty < 0 || r.issue_qty>r.suggested_qty)}
          onClick={issue}>合并生成委外发料单</button>
      </div>
    </fieldset>
    <Grid className="md-kit md-full" titles={['工单编号','子件编码','子件名称','发料仓库','单位','方式','计划量','已发量','已退量','未发量','可用库存','建议发料','缺料量','本次发料','批次','序列号']}
      count={rows.length} loading={calculating} empty={!orderIds.length?'请勾选上方委外加工单':valid?'当前策略没有可发料子件':'请输入大于 0 的策略数量'}
      foot={<tr><td colSpan={6}>合计</td>{(['plan_qty','issued_qty','returned_qty','unissued_qty','available_qty','suggested_qty','shortage_qty','issue_qty'] as const).map(k =>
        <td className="right" key={k}>{k === 'available_qty'?'':sum(k)}</td>)}<td colSpan={2}/></tr>}>
      {rows.map((r,i) => {
        const m = master.materials.find(m => m.id===r.material_id)
        return <tr key={r.work_material_id}><td>{r.order_no}</td><td>{r.material_number}</td><td>{r.material_name}</td>
          <td>{r.warehouse_name}</td><td>{r.unit}</td><td>{r.issue_pattern === 'direct'?'直领':'倒冲'}</td>
          {[r.plan_qty,r.issued_qty,r.returned_qty,r.unissued_qty,r.available_qty,r.suggested_qty,r.shortage_qty].map((q,j) =>
            <td key={j} className={'right ' + (j===5?'md-blue':j===6 && q>0?'danger':'')}>{num(q)}</td>)}
          <td><QtyInput label={'本次发料 '+r.material_number} value={r.issue_qty} onChange={n => update(i,{issue_qty:n})} max={r.suggested_qty}/></td>
          <td>{m?.is_batch && <input value={r.lot_no || ''} placeholder="输入批次" onChange={e => update(i,{lot_no:e.target.value})}/>}</td>
          <td>{m?.is_serial && <input value={r.serial_text || ''} placeholder="逗号分隔" onChange={e => update(i,{serial_text:e.target.value})}/>}</td>
        </tr>
      })}
    </Grid>
    <Generated docs={generated}/>
  </>
}

interface Quality {
  bill_type:string, label:string, batch_count:number, pass_rate:number|null, pass_count:number, qty:number,
  qualify_qty:number, reject_qty:number, concession_qty:number, rework_qty:number, material_scrap_qty:number, process_scrap_qty:number
}

export function QualityAnalyticsView() {
  const { state, bill, open } = useApp()
  const [all, setAll] = useState(false)
  const [kind, select] = useState('qms_iqc')
  const period = all ? '' : state.current_period
  const {data, loading, reload} = useData<{items:Quality[],batch_count:number}>('/quality/analytics?period='+period)
  const detail = useData<{items:BillSummaryRow[]}>('/bills?bill_type='+kind+'&audit_status=audited&period='+period)
  const rows = data?.items ?? []
  const docs = detail.data?.items ?? []
  const sum = (key: keyof Omit<Quality, 'bill_type'|'label'|'pass_rate'>) => rows.reduce((total,row) => total+row[key],0)
  const total = sum('batch_count')
  const pass = sum('pass_count')
  const kpis = [
    ['批次合格率',total?percent(pass/total):'—',num(pass)+' / '+num(total)+' 批'],
    ['判退数量',num(sum('reject_qty')),'送检 '+num(sum('qty'))],
    ['让步接收',num(sum('concession_qty')),'返工 '+num(sum('rework_qty'))],
    ['料废数量',num(sum('material_scrap_qty')),'工废 '+num(sum('process_scrap_qty'))]
  ]
  return <>
    <div className="toolbar"><strong>质检分析表</strong><span className="muted">已审核单据</span>
      <select aria-label="统计范围" value={all?'all':'period'} onChange={e => setAll(e.target.value==='all')}>
        <option value="period">{state.current_period}</option><option value="all">全部期间</option></select>
      <div className="spacer"/><button onClick={() => { reload(); detail.reload() }}>刷新</button></div>
    <div className="md-kpis">{kpis.map(([title,value,note]) => <div key={title}>{title}<strong>{data?value:'—'}</strong><small>{data?note:'—'}</small></div>)}</div>
    <Grid count={rows.length} loading={loading} titles={['质检类型','送检批次','合格批次','批次合格率','送检数量','合格数量','判退数量','让步接收','返工','料废','工废']}>
      {rows.map(row => <tr key={row.bill_type} className={kind===row.bill_type?'md-selected':''} onClick={() => select(row.bill_type)}>
        <td><button className="link">{row.label}</button></td><td>{row.batch_count}</td><td>{row.pass_count}</td>
        <td className="md-yes">{percent(row.pass_rate)}</td>
        {[row.qty,row.qualify_qty,row.reject_qty,row.concession_qty,row.rework_qty,row.material_scrap_qty,row.process_scrap_qty].map((n,i) =>
          <td key={i} className={'right ' + (i>1 && n?'md-warn':'')}>{num(n)}</td>)}
      </tr>)}
    </Grid>
    <div className="toolbar"><strong>{labels[kind]}明细</strong><span className="muted">点击上表质检类型切换明细</span>
      <div className="spacer"/><button className="link" onClick={() => open(kind)}>查看全部单据</button></div>
    <Grid count={docs.length} className="md-full" loading={detail.loading} titles={['单据日期','单据编号','往来单位','仓库','送检数量','源单编号','备注']}>
      {docs.map(d => <tr key={d.id}><td>{d.bill_date}</td><td><button className="link" onClick={() => bill(kind,d.id)}>{d.bill_no}</button></td>
        <td>{d.partner_name}</td><td>{d.warehouse_name}</td><td className="right">{num(d.total_qty)}</td><td>{d.src_bill_no}</td><td>{d.remark}</td></tr>)}
    </Grid>
  </>
}
