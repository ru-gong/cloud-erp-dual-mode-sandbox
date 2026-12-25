import { useEffect, useState, type KeyboardEvent, type ReactNode } from 'react'
import { useApp, api, useData, money, num, items, Icon, Modal, type Tab, ApiError } from './core'
import type { BillSummaryRow, BillLineDto, BillDetailDto, BillTraceResponse, TraceNodeDto, SupplierRecommendCard, MaterialItem, MasterBootstrap, SerialUnitRow, InventorySummaryRow, WorkOrderMaterialDto } from './types/api'
import './styles/bills.css'

type Line = BillLineDto & { extra_json?: {concession_qty?:number,scrap_type?:string,material_scrap_qty?:number,process_scrap_qty?:number,free_rework?:boolean} }
type Draft = Partial<BillDetailDto> & { lines: Line[] }
type Action = 'audit' | 'unaudit' | 'close' | 'reopen' | 'delete'
type BillRef = Pick<BillSummaryRow, 'id' | 'bill_no'>
const cashTypes = new Set(['ap_payment','ap_refund','ar_receipt','ar_refund'])
const amountTypes = new Set([...cashTypes,'ap_pay_apply','ap_invoice','ap_red_invoice','ar_invoice','ar_red_invoice','sub_fee','sub_fee_return'])
const negativeTypes = new Set(['pur_return','sal_return','sub_return','sub_fee_return','ap_red_invoice','ar_red_invoice','ap_refund','ar_refund'])
const commands: Record<Action, string> = {audit:'审核',unaudit:'反审核',delete:'删除',reopen:'启用',close:'关闭'}
const dispositions = [
  ['return_to_main','退回主仓','余料退回，恢复主仓可用库存'],
  ['keep_in_oem_pool','留客供仓抵用后续工单','保留在外物料，供后续工单抵用'],
  ['deduct_supplier','转供应商超损扣款','由供应商承担超损金额'],
  ['rd_scrap_expense','计入研发试制损耗费用','将剩余物料归入试制损耗'],
]
const preview = async (id:number,target_type:string):Promise<Draft> => {
  const res = await api('/bills/'+id+'/push-preview','POST',{target_type,auto_save:false})
  const draft = res.draft ?? res.bill ?? res
  if (!Array.isArray(draft.lines)) throw new Error('未取得可引入的源单行，请检查源单状态。')
  return {...draft,id:undefined,bill_type:target_type}
}

export function Bills({tab}:{tab:Tab}) {
  return tab.kind==='trace' ? <TraceView tab={tab}/> : tab.kind==='list' ? <BillListCanvas tab={tab}/> : <div className="bc-bill-page"><BillFormCanvas tab={tab}/></div>
}

// A batch pauses on the exact bill intercepted by M-04. Earlier successful steps are never replayed.
function useBillActions(done:(action:Action, changed:BillRef[])=>void) {
  const {notify,refresh,close} = useApp()
  const [busy,setBusy] = useState(false)
  const [gate,setGate] = useState<{pending:BillRef[],message:string}>()
  const [disposition,pick] = useState('')
  async function execute(action:Action, rows:BillRef[], residual?:string) {
    if (!rows.length || busy) return
    if (action==='delete' && !confirm('确认删除所选单据？\n'+rows.map(r=>r.bill_no).join('、'))) return
    setBusy(true)
    const changed:BillRef[]=[]
    try {
      for (const row of rows) {
        if (action==='delete') await api('/bills/'+row.id,'DELETE')
        else await api('/bills/'+row.id+'/'+action,'POST',action==='close'?{residual_disposition:residual??null}:{})
        residual=undefined
        changed.push(row)
      }
      setGate(undefined)
      notify(commands[action]+'成功'+(rows.length>1?'，共 '+rows.length+' 张':''),'success')
    } catch (err) {
      if (action==='close' && err instanceof ApiError && err.status===409 && err.guard_id==='M-04') {
        pick('')
        setGate({pending:rows.slice(changed.length),message:err.message})
      } else notify(err)
      if (changed.length) notify('已'+commands[action]+' '+changed.length+' 张，其余操作已暂停','info')
    } finally {
      setBusy(false)
      if (changed.length) {
        done(action,changed)
        if(action==='delete') for(const row of changed) {
          close('trace:'+row.id)
          close('bill:'+row.id)
        }
        refresh()
      }
    }
  }
  const modal = gate && <Modal className="bc-dialog" title="严谨防呆拦截 · M-04" width={530} onClose={()=>!busy && setGate(undefined)}
    footer={<><button disabled={busy} onClick={()=>setGate(undefined)}>取消关单</button><button className="primary" disabled={busy||!disposition} onClick={()=>execute('close',gate.pending,disposition)}>确认处置并关单</button></>}>
    <div className="bc-gate"><strong>委外工单 {gate.pending[0].bill_no} 存在未耗尽已发余料，请选择余料处置方式</strong>
      <p>{gate.message}</p>
      {dispositions.map(([key,label,note])=><label key={key} className={key===disposition?'picked':''}><input type="radio" name="disposition" value={key} checked={key===disposition} onChange={()=>pick(key)}/><span>{label}<small>{note}</small></span></label>)}
    </div>
  </Modal>
  return {busy,execute,modal}
}

const statusNames:Record<string,string>={
  audited:'已审核',unaudited:'未审核',C:'未关闭',H:'已关闭',none:'未执行',unexecuted:'未执行',partial:'部分执行',executed:'已执行',completed:'已完成',finished:'已完成',
  not_started:'未执行',not_executed:'未执行',partially_executed:'部分执行',fully_executed:'全部执行',
  not_inbound:'未入库',partial_inbound:'部分入库',inbound:'已入库',fully_inbound:'全部入库',unpaid:'未付款',partially_paid:'部分付款',partial_paid:'部分付款',paid:'已付款',unreceived:'未收款',received:'已收款',
}
function Status({value}:{value?:string}) {
  const label=value && (statusNames[value]??value)
  return <span className={'bc-status '+(!label||label==='—'?'muted':label.includes('部分')?'part':/未|待/.test(label)?'pending':label==='已关闭'?'shut':'ok')}>{label||'—'}</span>
}

function BillListCanvas({tab}:{tab:Tab}) {
  const {state,bill,trace,open,meta} = useApp()
  const type=tab.page
  const spec=meta.find(m=>m.bill_type===type)
  const [filter,setFilter]=useState(tab.filter||'')
  useEffect(()=>setFilter(tab.filter||''),[tab.filter])
  const [status,setStatus]=useState('')
  const [allPeriods,setAllPeriods]=useState(true)
  const [ids,select]=useState<number[]>([])
  const query=new URLSearchParams({bill_type:type})
  if (!allPeriods) query.set('period',state.current_period)
  if (status) query.set(status==='H'?'close_state':'audit_status',status)
  if (filter.trim()) query.set('keyword',filter.trim())
  const {data,reload,loading,error}=useData('/bills?'+query)
  const rows=items<BillSummaryRow>(data)
  const selected=rows.filter(r=>ids.includes(r.id))
  const all=rows.length>0&&selected.length===rows.length
  const {execute,busy,modal}=useBillActions((_,changed)=>select(s=>s.filter(id=>!changed.some(v=>v.id===id))))
  const single=selected[0]
  const toggle=(id:number)=>select(s=>s.includes(id)?s.filter(v=>v!==id):[...s,id])
  const sum=(field:keyof BillSummaryRow)=>rows.reduce((sum,row)=>sum+Number(row[field]||0),0)
  const sales=spec?.partner_type==='customer'
  const disabled=loading||busy||!selected.length
  useEffect(()=>select([]),[query.toString()])
  return <div className="bc-list">
    <div className="bc-filter">
      <label className="bc-keyword"><input type="search" aria-label="搜索单据" value={filter} placeholder="搜索单据编号 / 往来单位 / 商品编码 / 商品名" onChange={e=>setFilter(e.target.value)}/><Icon name="search" size={15}/></label>
      <select value={status} onChange={e=>setStatus(e.target.value)} aria-label="常用条件过滤"><option value="">常用条件过滤 · 全部</option><option value="unaudited">未审核</option><option value="audited">已审核</option><option value="H">已关闭</option></select>
      <select value={allPeriods?'':state.current_period} onChange={e=>setAllPeriods(!e.target.value)} aria-label="单据日期"><option value="">单据日期 · 全部期间</option><option value={state.current_period}>当前期间 · {state.current_period}</option></select>
      <span className="spacer"/><button className="green" onClick={()=>type.endsWith('_verify')?open('verify',type==='ar_verify'?'AR':'AP'):bill(type)}>＋ 新增</button><button onClick={reload} disabled={loading}>刷新</button>
    </div>
    <div className="bc-list-actions"><span>已选中 <b>{selected.length}</b> 条</span>
      {(Object.keys(commands) as Action[]).map(action=><button key={action} disabled={disabled} onClick={()=>execute(action,selected)}><Icon name={{audit:'audit',unaudit:'undo',delete:'trash',reopen:'play',close:'close'}[action]} size={15}/>{commands[action]}</button>)}
      <button disabled={disabled||selected.length!==1} onClick={()=>trace(type,single.id,single.bill_no)}><Icon name="trace" size={15}/>全流程跟踪</button>
      <span className="spacer"/><span>{spec?.label} · 共 {rows.length} 条</span>
    </div>
    <div className="bc-list-scroll">
      <table className="grid bc-list-table"><thead><tr><th><input type="checkbox" checked={all} aria-label="全选" onChange={()=>select(all?[]:rows.map(r=>r.id))}/></th>
        <th>单据日期</th><th>单据编号</th><th>{sales?'客户':spec?.partner_type==='supplier'?'供应商':'往来单位'}</th><th>仓库</th>
        <th>审核状态</th><th>执行状态</th><th>出入库状态</th><th>关闭状态</th><th>{sales?'收款状态':'收付款状态'}</th>
        <th>关联凭证</th><th className="right">数量</th><th className="right">未税金额</th><th className="right">税额</th><th className="right">价税合计</th><th className="right">已结算金额</th><th className="right">未结算金额</th><th>源单编号</th><th>备注</th></tr></thead>
        <tbody>{rows.map(r=><tr key={r.id} className={ids.includes(r.id)?'selected':''} onClick={()=>toggle(r.id)} onDoubleClick={()=>bill(type,r.id)}>
          <td><input type="checkbox" aria-label={'选择 '+r.bill_no} checked={ids.includes(r.id)} onClick={e=>e.stopPropagation()} onChange={()=>toggle(r.id)}/></td><td>{r.bill_date}</td>
          <td><button className="link" onClick={e=>{e.stopPropagation();bill(type,r.id)}}>{r.bill_no}</button></td><td>{r.partner_name}</td><td>{r.warehouse_name}</td>
          {[r.audit_status,r.exec_status,r.inbound_status,r.close_state,r.pay_status].map((s,i)=><td key={i}><Status value={s}/></td>)}
          <td>{r.voucher_no&&<button className="link" onClick={e=>{e.stopPropagation();open('vouchers',r.voucher_no!)}}>{r.voucher_no}</button>}</td>
          <td className="right">{num(r.total_qty)}</td>{[r.total_amount_excl,r.total_tax,r.total_amount_incl,r.settled_amount,r.unsettled_amount].map((a,i)=><td className="right" key={i}>{money(a)}</td>)}
          <td>{r.src_bill_no}</td><td>{r.remark}</td></tr>)}</tbody>
      </table>
      {!rows.length&&<div className="empty">{loading?'正在读取单据…':error||'当前条件下暂无单据'}</div>}
    </div>
    <div className="bc-totals"><b>合计</b><span>{data?.summary?.total_count??rows.length} 张</span><span>已审核 {data?.summary?.audited_count??rows.filter(r=>r.audit_status==='audited').length}</span><span>已关闭 {data?.summary?.closed_count??rows.filter(r=>r.close_state==='H').length}</span><span className="spacer"/><span>数量 {num(sum('total_qty'))}</span><span>未税 {money(sum('total_amount_excl'))}</span><span>税额 {money(sum('total_tax'))}</span><b>价税合计 {money(data?.summary?.total_amount_incl??sum('total_amount_incl'))}</b></div>
    {modal}
  </div>
}

const rounded=(n:number,places=2)=>Number((n+Math.sign(n)*Number.EPSILON).toFixed(places))
const normalizeRate=(v:number)=>v>1?v/100:v
function calculate(line:Line,change:Partial<Line>):Line {
  const l={...line,...change}
  const factor=1+(l.tax_rate||0)
  if ('tax_price' in change && factor>0) l.price_excl=rounded(l.tax_price/factor,6)
  else l.tax_price=rounded(l.price_excl*factor,6)
  l.amount_excl=rounded(l.price_excl*l.qty*(1-(l.discount_rate||0)))
  l.tax_amount=rounded(l.amount_excl*l.tax_rate)
  l.all_amount=rounded(l.amount_excl+l.tax_amount)
  return l
}
function newLine(seq:number):Line {
  return {seq,material_id:0,unit:'',qty:1,price_excl:0,tax_rate:0,tax_price:0,amount_excl:0,tax_amount:0,all_amount:0}
}
function materialLine(row:Line,m:MaterialItem,type:string,master:MasterBootstrap,warehouseId?:number|null):Line {
  const boms=master.boms.filter(b=>b.parent_material_id===m.id&&b.audit_status==='audited')
  const bom=(type==='sub_order'||type==='prd_mo'||type==='eng_ecn')?(boms.find(b=>b.is_default)??boms[0]):null
  const price=type.startsWith('sal_')||type.startsWith('ar_')?m.sale_price:type.startsWith('sub_')?m.outsource_price:type.startsWith('inv_')?m.ref_cost:m.purchase_price
  return calculate(row,{material_id:m.id,material_name:m.name,material_number:m.number,material_model:m.model,unit:m.base_unit,
    price_excl:price||0,tax_rate:normalizeRate(m.tax_rate||0),warehouse_id:warehouseId??m.default_wh_id??row.warehouse_id,lot_no:null,serial_nos:[],
    qty:type==='inv_cost_adjust'?0:negativeTypes.has(type)?-Math.abs(row.qty):row.qty,
    bom_id:bom?.id??null,bom_version:bom?.version_label??null,...(type.startsWith('qms_')?{qualify_qty:row.qty}:{}),
  })
}
function DecimalCell({value,set,label,disabled}:{value?:number,set:(v:number)=>void,label:string,disabled:boolean}) {
  const [draft,change]=useState<string>()
  if (disabled) return <span>{num(value)}</span>
  return <input type="text" className="bc-number" aria-label={label} inputMode="decimal" value={draft??value??''}
    onFocus={e=>e.currentTarget.select()} onBlur={()=>change(undefined)}
    onChange={e=>{const text=e.target.value.trim();if(/^-?\d*(\.\d*)?$/.test(text)){change(text);set(Number(text)||0)}}}/>
}
function onEnter(e:KeyboardEvent<HTMLTableSectionElement>) {
  if (e.key!=='Enter'||e.nativeEvent.isComposing||e.target instanceof HTMLButtonElement) return
  const fields=Array.from(e.currentTarget.querySelectorAll<HTMLElement>('input:not(:disabled),select:not(:disabled),button[data-cell]:not(:disabled)'))
  const index=fields.indexOf(e.target as HTMLElement)
  if(index>=0){e.preventDefault();fields[index+(e.shiftKey?-1:1)]?.focus()}
}
function Fold({title,children,tools}:{title:string,children:ReactNode,tools?:ReactNode}) {
  const [visible,toggle]=useState(true)
  return <section className="bc-part"><div className="bc-part-head"><button aria-expanded={visible} onClick={()=>toggle(!visible)}><span>{visible?'▼':'▶'}</span>{title}</button>{tools}</div>{visible&&children}</section>
}

function BillFormCanvas({tab}:{tab:Tab}) {
  const {master,meta,state,notify,open,bill,trace,saved,refresh}=useApp()
  const type=tab.page
  const spec=meta.find(m=>m.bill_type===type)
  const isWork=type==='sub_order'||type==='prd_mo'
  const hasBom=isWork||type==='eng_ecn'
  const transfer=type==='inv_transfer'
  const quality=type.startsWith('qms_')
  const purchase=type.startsWith('pur_')
  const adjust=type==='inv_cost_adjust'
  const verify=type.endsWith('_verify')
  const cash=cashTypes.has(type)
  const partnerType=spec?.partner_type
  const partners=partnerType==='customer'?master.customers:master.suppliers
  const [editing,edit]=useState<Draft|undefined>(()=>tab.id?undefined:{
    bill_type:type,bill_date:state.current_period+'-01',currency:'CNY',exchange_rate:1,invoice_type:'专票',partner_type:partnerType,...tab.draft,
    lines:tab.draft?.lines?.length?tab.draft.lines:cash?[]:[newLine(1)],
  })
  const {data,error,reload,loading}=useData<BillDetailDto>(tab.id?'/bills/'+tab.id:null)
  const {data:stock}=useData('/inventory/summary')
  const balances=items<InventorySummaryRow>(stock)
  const [active,setActive]=useState(0)
  const [panel,show]=useState<'paste'|'split'|'recommend'|'smart'|'source'|'serial'|'push'|undefined>(
    !tab.id&&type==='pur_order'&&tab.draft?.lines?.[0]?.material_number==='TEST-X24'?'recommend':undefined
  )
  const [auto,setAuto]=useState(true)
  const [saving,setSaving]=useState(false)
  const {busy,execute,modal}=useBillActions(action=>{
    if (action!=='delete') {edit(undefined);setActive(0);show(undefined)}
  })
  const current=editing??data
  if (!current) return <div className="empty">{error?<>{error} <button onClick={reload}>重新读取</button></>:'正在读取单据…'}</div>
  const doc:Draft=current
  const rows:Line[]=doc.lines
  const index=Math.max(0,Math.min(active,rows.length-1))
  const line=rows[index]
  const audited=doc.audit_status==='audited'
  const closed=doc.close_state==='H'
  const locked=audited||closed||verify
  const pending=busy||saving||loading
  const disabled=locked||pending
  const dirty=!!tab.id&&!!editing
  const canAction=!!tab.id&&!pending&&!dirty
  const action=(command:Action)=>execute(command,[{id:tab.id!,bill_no:doc.bill_no!}])
  const set=(patch:Partial<BillDetailDto>)=>edit({...doc,...patch})
  const replace=(i:number,l:Line,patch?:Partial<BillDetailDto>)=>set({...patch,lines:rows.map((row,n)=>n===i?l:row)})
  const update=(i:number,patch:Partial<Line>)=>{
    if(negativeTypes.has(type)&&patch.qty!=null)patch.qty=-Math.abs(patch.qty)
    const r=calculate(rows[i],patch)
    if(adjust) Object.assign(r,{qty:0,amount_excl:r.cost_amount,tax_amount:0,all_amount:r.cost_amount})
    replace(i,r)
  }
  const activeMaterial=master.materials.find(m=>m.id===line?.material_id)
  const total=(key:keyof Line)=>rows.reduce((n,r)=>n+Number(r[key]||0),0)
  const linked=doc.src_bill_no||line?.src_bill_no
  const sourceId=doc.src_bill_id||line?.src_bill_id
  const sourceType=doc.src_bill_type||line?.src_bill_type
  const partner=master.suppliers.find(s=>s.id===doc.partner_id)
  const extraField=(label:string,key:string,wide=false)=><label className={wide?'bc-remark':''}>
    <span>{label}</span><input disabled={disabled} value={String(doc.extra_json?.[key]??'')} onChange={e=>set({extra_json:{...doc.extra_json,[key]:e.target.value}})}/>
  </label>
  const sign=(n:number)=>negativeTypes.has(type)?-Math.abs(n):n
  const disposition=dispositions.find(([id])=>id===doc.extra_json?.residual_disposition)
  const isOrder=['pur_order','sal_order','prd_mo','sub_order'].includes(type)
  const amountOnly=amountTypes.has(type)&&!rows.length
  const adjustTotal=rounded((doc.total_amount_excl||0)+(doc.total_tax||0)-(doc.discount_amount||0))
  const whOptions=master.warehouses.map(w=><option key={w.id} value={w.id}>{w.name}</option>)
  const chooseMaterial=(i:number,m:MaterialItem)=>{
    replace(i,materialLine(rows[i],m,type,master,doc.warehouse_id))
    setActive(i)
    if(purchase&&auto)show('recommend')
  }
  const addLine=()=>{
    set({lines:[...rows,{...newLine(rows.length+1),warehouse_id:doc.warehouse_id,in_warehouse_id:doc.in_warehouse_id}]})
    setActive(rows.length)
  }
  const removeLine=(i:number)=>{
    set({lines:rows.length===1?[newLine(1)]:rows.filter((_,n)=>n!==i)})
    setActive(Math.max(i-1,0))
  }
  const changeWarehouse=(target:'warehouse_id'|'in_warehouse_id',id:number|null)=>{
    set({[target]:id,lines:rows.map(r=>({...r,[target]:id}))})
  }
  const save=async(again=false)=>{
    if (pending) return
    if(!doc.bill_date) return notify('请选择单据日期','info')
    if((!amountTypes.has(type)&&!rows.length)||rows.some(l=>!l.material_id)) return notify('请选择商品，或移除未填行','info')
    if(!rows.length&&!doc.total_amount_excl&&!doc.total_tax) return notify('请输入单据金额','info')
    if(quality&&rows.some(r=>(r.extra_json?.concession_qty||0)<0||(r.extra_json?.concession_qty||0)>r.qty))return notify('让步数量不能为负或超过送检数量','info')
    setSaving(true)
    try {
      const payload={...doc,bill_type:type,partner_type:partnerType,period:doc.bill_date.slice(0,7),lines:rows.map((r,i)=>({...r,seq:i+1}))}
      // A changed product/BOM must rebuild the component lines on the server.
      if(isWork && data && (rows.length!==data.lines.length||rows.some((r,i)=>r.bom_id!==data.lines[i].bom_id||r.material_id!==data.lines[i].material_id))) delete payload.work_materials
      const result=await api(tab.id?'/bills/'+tab.id:'/bills',tab.id?'PUT':'POST',payload)
      const detail:BillDetailDto=result.bill??result
      if(!detail.id) throw new Error('保存后未取得单据编号，请刷新列表核对。')
      notify('已保存 '+detail.bill_no,'success')
      edit(undefined)
      saved(tab.key,detail)
      refresh()
      if(again) bill(type)
    } catch(err) {notify(err)}
    finally {setSaving(false)}
  }
  const push=async(target:string)=>{
    if(!tab.id||pending)return
    setSaving(true)
    try { const draft=await preview(tab.id,target); show(undefined);bill(target,undefined,draft) }
    catch(err){notify(err)}finally{setSaving(false)}
  }
  const serials=rows.some(r=>master.materials.some(m=>m.id===r.material_id&&m.is_serial))
  const amountCols=['未税金额','税额','价税合计']
  const parts=[['qualify_qty','合格数量'],['reject_qty','判退数量'],['rework_qty','返工数量'],['scrap_qty','报废数量']] as const
  const columns=[
    ['',46],['*商品编码',148],['商品名称',170],[transfer?'调出仓库':'仓库',136],...(transfer?[['调入仓库',136]]:[]),['即时库存',88],['*单位',68],['*数量',90],
    ...(quality?[...parts.map(([,title])=>[title,90]),['废品类型',104],['让步数量',90]]:[]),...(hasBom?[['BOM 版本',142]]:[]),...(serials?[['序列号',146]]:[]),
    ...(adjust?[['调整金额',120]]:[]),['未税单价',104],['含税单价',104],['税率 (%)',84],...amountCols.map(h=>[h,106]),
    ['批次',116],...(!serials?[['序列号',146]]:[]),['规格型号',144],['已出入库',90],['未出入库',90],['源单编号',144],['备注',154],['操作',64]
  ] as [string,number][]
  return <div className="bc-form">
    <div className="bc-commands">
      <span className="bc-form-title">{spec?.label} {dirty?'· 未保存':''}</span>
      <button className="primary" disabled={disabled} onClick={()=>save()}>保存</button>
      {!locked&&<button disabled={pending} onClick={()=>save(true)}>保存并新增</button>}
      <button className="green" onClick={()=>verify?open('verify',type==='ar_verify'?'AR':'AP'):bill(type)}>＋ 新增</button>
      {audited?<button disabled={!canAction||closed} onClick={()=>action('unaudit')}>反审核</button>:<button disabled={!canAction||closed} title={dirty?'请先保存修改':''} onClick={()=>action('audit')}>审核</button>}
      {closed?<button disabled={!canAction} onClick={()=>action('reopen')}>启用</button>:<button disabled={!canAction} onClick={()=>action('close')}>关闭</button>}
      <button disabled={disabled||!spec?.source_types?.length} onClick={()=>show('source')}>选源单</button>
      <div className="bc-push"><button disabled={!canAction||closed||!doc.available_pushes?.length} onClick={()=>show(panel==='push'?undefined:'push')}>下推　▾</button>
        {panel==='push'&&<><div className="bc-backdrop" onClick={()=>show(undefined)}/><div className="bc-push-list">{doc.available_pushes?.map(t=><button key={t.target_type} onClick={()=>push(t.target_type)}>{t.label}</button>)}</div></>}
      </div>
      <button disabled={!tab.id} onClick={()=>trace(type,tab.id!,doc.bill_no!)}>全流程跟踪</button>
      <button onClick={()=>open(type)}>历史单据</button>
      <button className="danger" disabled={!canAction||audited||closed} onClick={()=>action('delete')}>删除</button>
      {dirty&&<button onClick={()=>{if(confirm('确定撤销本次尚未保存的编辑？')){edit(undefined);show(undefined);setActive(0)}}}>撤销编辑</button>}
    </div>
    <Fold title="基本信息" tools={<><span className="spacer"/>{linked&&<button className="link" disabled={!sourceId||!sourceType} onClick={()=>bill(sourceType!,sourceId!)}>源单　{linked}</button>}
      {doc.id&&<div className="bc-state-line"><Status value={doc.exec_status}/><Status value={doc.inbound_status}/><Status value={doc.pay_status}/></div>}
      {doc.voucher_no&&<button className="link" onClick={()=>open('vouchers',doc.voucher_no!)}>凭证　{doc.voucher_no}</button>}
      {audited&&<span className="bc-stamp">已审核</span>}{closed&&<span className="bc-stamp shut">已关闭</span>}
      <Icon name={locked?'lock':'edit'} size={16}/></>}>
      <div className="bc-head-fields">
        <label><span><i>*</i>单据编号</span><input disabled={disabled} placeholder="保存时自动编号" value={doc.bill_no??''} onChange={e=>set({bill_no:e.target.value})}/></label>
        <label><span><i>*</i>单据日期</span><input type="date" disabled={disabled} value={doc.bill_date??''} onChange={e=>set({bill_date:e.target.value})}/></label>
        {partnerType&&partnerType!=='none'&&<label><span><i>*</i>{partnerType==='supplier'?'供应商':'客户'}</span><select value={doc.partner_id??''} disabled={disabled} onChange={e=>set({partner_id:Number(e.target.value)||null,settle_partner_id:null})}><option value="">请选择</option>{partners.map(p=><option key={p.id} value={p.id}>{p.name} · {p.number}</option>)}</select></label>}
        {type==='pur_order'?<>
          {extraField('业务员','salesperson')}{extraField('部门','department')}
          <label><span>应付款余额</span><input disabled value={partner?money(partner.ap_balance):'–'}/></label>
          {extraField('收货地址','shipping_address',true)}
        </>:cash?<label><span>资金科目</span><select disabled={disabled} value={String(doc.extra_json?.account_code??'1002')} onChange={e=>set({extra_json:{...doc.extra_json,account_code:e.target.value}})}><option value="1001">1001　库存现金</option><option value="1002">1002　银行存款</option></select></label>:
          <label><span>{transfer?'调出':'默认'}仓库</span><select value={doc.warehouse_id??''} disabled={disabled} onChange={e=>changeWarehouse('warehouse_id',Number(e.target.value)||null)}><option value="">按商品指定</option>{whOptions}</select></label>}
        {transfer&&<label><span>调入仓库</span><select value={doc.in_warehouse_id??''} disabled={disabled} onChange={e=>changeWarehouse('in_warehouse_id',Number(e.target.value)||null)}><option value="">请选择</option>{whOptions}</select></label>}
        <label><span>发票类型</span><select disabled={disabled} value={doc.invoice_type??''} onChange={e=>set({invoice_type:e.target.value})}>{Array.from(new Set([doc.invoice_type,'专票','普票','不开发票'])).map(t=><option key={t??''} value={t??''}>{t||'请选择'}</option>)}</select></label>
        {type!=='pur_order'&&<label><span>结算币别</span><input disabled={disabled} value={doc.currency??''} onChange={e=>set({currency:e.target.value})}/></label>}
        {type==='pur_order'&&<label><span>预计交货日</span><input type="date" disabled={disabled} value={String(doc.extra_json?.due_date??'')} onChange={e=>set({extra_json:{...doc.extra_json,due_date:e.target.value}})}/></label>}
        <label className={type==='pur_order'?'':'bc-remark'}><span>备注</span><input disabled={disabled} value={doc.remark??''} onChange={e=>set({remark:e.target.value})}/></label>
      </div>
    </Fold>
    {doc.extra_json?.free_rework===true&&<div className="bc-note">M-05　判退返修免费补交 · 加工费 0.00，承接原在制材料</div>}
    {disposition&&<div className="bc-note">M-04　余料处置方式　{disposition[1]}</div>}
    {verify?<VerifyDetails doc={doc}/>:<Fold title={amountOnly?'结算信息':'商品信息'} tools={<div className="bc-tools">
      {amountTypes.has(type)&&!locked&&<button disabled={pending||!!linked} onClick={()=>{
        if(amountOnly) addLine()
        else if(!rows.some(r=>r.material_id)||confirm('切换为金额录入将清空商品行，继续吗？'))set({lines:[],total_amount_excl:total('amount_excl'),total_tax:total('tax_amount')})
      }}><Icon name="money"/>{amountOnly?'按商品录入':'按金额录入'}</button>}
      {!amountOnly&&<>
      <button disabled={disabled} onClick={()=>show('paste')}><Icon name="copy"/>快速粘贴 (TSV)</button>
      <button disabled={disabled||!line?.material_id||line.qty<=0} onClick={()=>show('split')}><Icon name="split"/>拆分行</button>
      <button disabled={!line?.material_id} onClick={()=>show('smart')}><Icon name="warehouse"/>智能选仓</button>
      {purchase&&<button disabled={!line?.material_id} onClick={()=>show('recommend')}><Icon name="price"/>供应商推荐与比价</button>}
      {!locked&&<button disabled={pending} onClick={addLine}><Icon name="plus"/>增行</button>}
      {type==='sub_order'&&<button onClick={()=>open('recalc')}><Icon name="chart"/>委外成本核算</button>}
      {type==='eng_ecn'&&audited&&<button onClick={()=>open('ecn')}><Icon name="play"/>执行工程变更</button>}
      {isOrder&&doc.id&&<span className="muted">已{type==='sal_order'?'出':'入'}库 {num(total('in_out_qty'))}　未{type==='sal_order'?'出':'入'}库 {num(total('un_in_out_qty'))}</span>}
      </>}
    </div>}>
      {amountOnly?<><div className="bc-head-fields">
        <label><span><i>*</i>{cash?'收付金额':'未税金额'}</span><DecimalCell label="单据金额" value={doc.total_amount_excl} disabled={disabled} set={v=>set({total_amount_excl:sign(v)})}/></label>
        {!cash&&<label><span>税额</span><DecimalCell label="税额" value={doc.total_tax} disabled={disabled} set={v=>set({total_tax:sign(v)})}/></label>}
      </div><div className="bc-totals"><b>合计</b><span className="spacer"/><b>单据金额　{money(adjustTotal)}</b></div></>:<>
      <div className="bc-sheet">
        <table style={{minWidth:columns.reduce((n,c)=>n+c[1],0)}}><colgroup>{columns.map(([title,w])=><col key={title} style={{width:w}}/>)}</colgroup>
          <thead><tr>{columns.map(([title])=><th key={title}>{title.startsWith('*')?<><i>*</i>{title.slice(1)}</>:title}{title==='*商品编码'&&<Icon name="scan" size={14}/>}</th>)}</tr></thead>
          <tbody onKeyDown={onEnter}>{rows.map((r:Line,i)=>{
            const m=master.materials.find(m=>m.id===r.material_id)
            const bal=balances.find(b=>b.material_id===r.material_id&&b.warehouse_id===r.warehouse_id)
            const serial=<td><button className="bc-sn" data-cell disabled={!m?.is_serial} title={r.serial_nos?.join('、')} onClick={()=>{setActive(i);show('serial')}}>{r.serial_nos?.join('、')||(m?.is_serial?'录入 / 选择…':'')}</button></td>
            const numberCell=(key:keyof Line,title:string,scale=1)=><td className="right" key={key}>{m&&<DecimalCell value={rounded(Number(r[key]??0)*scale,8)} disabled={disabled||(adjust&&key!=='cost_amount')||(!!r.extra_json?.free_rework&&key!=='qty')} label={title} set={v=>update(i,{[key]:v/scale})}/>}</td>
            const warehouse=(key:'warehouse_id'|'in_warehouse_id')=><td><select aria-label={key==='warehouse_id'?'仓库':'调入仓库'} disabled={disabled} value={r[key]??''} onChange={e=>update(i,{[key]:Number(e.target.value)||null})}><option value=""></option>{whOptions}</select></td>
            return <tr key={i} className={i===index?'current':''} onClick={()=>setActive(i)} onFocus={()=>setActive(i)}>
              <td>{i+1}</td><td><select title={m?.name} aria-label="商品编码" value={r.material_id||''} disabled={disabled||!!r.src_line_id} onChange={e=>{const found=master.materials.find(m=>m.id===Number(e.target.value));if(found)chooseMaterial(i,found)}}>
                <option value="" disabled></option>{master.materials.map(x=><option key={x.id} value={x.id}>{x.number}{x.id===r.material_id?'':' · '+x.name}</option>)}</select></td>
              <td title={m?.name}>{m?.name??r.material_name}</td>{warehouse('warehouse_id')}{transfer&&warehouse('in_warehouse_id')}
              <td className="right">{m&&r.warehouse_id&&stock?num(bal?.on_hand_qty??0):''}</td>
              <td>{m&&<select disabled={disabled} value={r.unit} aria-label="单位" onChange={e=>update(i,{unit:e.target.value})}>{Array.from(new Set([r.unit,m.base_unit,m.aux_unit])).map(u=>u&&<option key={u}>{u}</option>)}</select>}</td>
              {numberCell('qty','数量')}{quality&&parts.map(([key,title])=>numberCell(key,title))}
              {quality&&<>
                <td><select aria-label="废品类型" disabled={disabled} value={r.extra_json?.scrap_type||'material'} onChange={e=>update(i,{extra_json:{...r.extra_json,scrap_type:e.target.value,material_scrap_qty:undefined,process_scrap_qty:undefined}})}><option value="material">料废</option><option value="process">工废</option></select></td>
                <td className="right"><DecimalCell label="让步数量" value={r.extra_json?.concession_qty??0} disabled={disabled} set={v=>update(i,{extra_json:{...r.extra_json,concession_qty:v}})}/></td>
              </>}
              {hasBom&&<td><select disabled={disabled} aria-label="BOM 版本" value={r.bom_id??''} onChange={e=>{const bom=master.boms.find(b=>b.id===+e.target.value); update(i,{bom_id:bom?.id??null,bom_version:bom?.version_label??null})}}>
                <option value="">{m?'默认版本':''}</option>{master.boms.filter(b=>b.parent_material_id===r.material_id).map(b=><option key={b.id} value={b.id}>{b.version_label} · {b.bom_number}</option>)}</select></td>}
              {serials&&serial}{adjust&&numberCell('cost_amount','调整金额')}
              {numberCell('price_excl','未税单价')}{numberCell('tax_price','含税单价')}{numberCell('tax_rate','税率 (%)',100)}
              {[r.amount_excl,r.tax_amount,r.all_amount].map((a,j)=><td key={j} className="right">{m&&money(a)}</td>)}
              <td><input disabled={disabled} aria-label="批次" value={r.lot_no??''} onChange={e=>update(i,{lot_no:e.target.value})}/></td>{!serials&&serial}
              <td>{m?.model}</td><td className="right">{r.in_out_qty!=null&&num(r.in_out_qty)}</td><td className="right">{r.un_in_out_qty!=null&&num(r.un_in_out_qty)}</td>
              <td>{r.src_bill_no}</td><td><input disabled={disabled} aria-label="行备注" value={r.remark??''} onChange={e=>update(i,{remark:e.target.value})}/></td>
              <td><button className="link danger" disabled={disabled} onClick={e=>{e.stopPropagation();removeLine(i)}}>删行</button></td>
            </tr>
          })}{Array.from({length:Math.max(0,(isWork?4:9)-rows.length)},(_,i)=><tr className="bc-blank" key={'b'+i} title={disabled?'':'双击增行'} onDoubleClick={()=>!disabled&&addLine()}><td></td><td colSpan={columns.length-1}></td></tr>)}</tbody>
        </table>
      </div>
      <div className="bc-totals"><b>合计</b><span>{rows.filter(r=>r.material_id).length} 行</span><span>总数量　{num(rows.reduce((n,r)=>n+(r.material_id?r.qty:0),0))}</span><span className="spacer"/><span>未税金额　{money(total('amount_excl'))}</span><span>税额　{money(total('tax_amount'))}</span><b>价税合计　{money(total('all_amount'))}</b></div>
      </>}
    </Fold>}
    {isWork&&<WorkMaterials rows={rows} stored={editing?undefined:doc.work_materials}/>}
    {panel==='source'&&<SourcePicker type={type} partner={doc.partner_id} onClose={()=>show(undefined)} onUse={draft=>{
      if(rows.some(r=>r.material_id)&&!confirm('选中的源单将替换当前商品行，继续吗？'))return
      set({...draft,id:doc.id,bill_no:doc.bill_no,bill_date:doc.bill_date,remark:doc.remark||draft.remark,extra_json:{...doc.extra_json,...draft.extra_json}});setActive(0);show(undefined)
    }}/>}
    {panel==='recommend'&&activeMaterial&&<Recommend material={activeMaterial} quantity={line.qty} auto={auto} toggle={setAuto} locked={disabled} onClose={()=>show(undefined)} onUse={s=>{
      replace(index,calculate(line,{price_excl:s.effective_price_excl,tax_rate:normalizeRate(s.tax_rate)}),{partner_id:s.supplier_id,settle_partner_id:null});show(undefined)
    }}/>}
    {panel==='smart'&&<SmartWarehouse line={line} locked={disabled} onClose={()=>show(undefined)} onUse={warehouse_id=>{update(index,{warehouse_id});show(undefined)}}/>}
    {panel==='serial'&&<SerialPicker line={line} locked={disabled} onClose={()=>show(undefined)} onUse={serial_nos=>{update(index,{serial_nos});show(undefined)}}/>}
    {panel==='paste'&&<PasteRows type={type} onClose={()=>show(undefined)} onUse={parsed=>{const old=rows.filter(r=>r.material_id);set({lines:[...old,...parsed]});setActive(old.length);show(undefined)}}/>}
    {panel==='split'&&<SplitRow line={line} onClose={()=>show(undefined)} onUse={pair=>{set({lines:[...rows.slice(0,index),...pair,...rows.slice(index+1)]});show(undefined)}}/>}
    {modal}
  </div>
}

function VerifyDetails({doc}:{doc:Draft}) {
  const {bill}=useApp()
  const {data}=useData<BillTraceResponse>('/bills/'+doc.id+'/trace')
  const allocations=(doc.extra_json?.allocations??[]) as {bill_id:number,verify_amount:number}[]
  return <Fold title="核销分配明细" tools={<span className="muted">{doc.extra_json?.is_zero_cash_offset?'零实付对冲':'资金核销'}　{doc.extra_json?.voucher_exempt?'免资金凭证':''}</span>}>
    <table className="grid"><thead><tr><th>来源单据</th><th>单据类型</th><th>往来单位</th><th>分配核销金额</th></tr></thead>
      <tbody>{allocations.map((a,i)=>{
        const source=data?.upstream.find(n=>n.bill_id===a.bill_id)
        return <tr key={i}><td>{source?<button className="link" onClick={()=>bill(source.bill_type,source.bill_id)}>{source.bill_no}</button>:'#'+a.bill_id}</td>
          <td>{source?.bill_type_label}</td><td>{source?.partner_name}</td><td className={a.verify_amount<0?'danger':''}>{money(a.verify_amount)}</td></tr>
      })}</tbody>
    </table>
    <div className="bc-totals"><b>核销净额　{money(allocations.reduce((n,a)=>n+a.verify_amount,0))}</b><span className="spacer"/>实付 / 实收　{money(doc.total_amount_incl)}</div>
  </Fold>
}

function WorkMaterials({rows,stored}:{rows:Line[],stored?:WorkOrderMaterialDto[]}) {
  const {master,state}=useApp()
  const strict=state.mode==='strict_guard'
  const data=stored??rows.flatMap(r=>{
    const bom=master.boms.find(b=>r.bom_id?b.id===r.bom_id:b.parent_material_id===r.material_id&&b.is_default)
    return bom?.lines.filter(l=>l.issue_pattern!=='no_issue').map(c=>{
      const m=master.materials.find(m=>m.id===c.child_material_id)
      const std=c.unit_qty*r.qty
      const raw=strict?std*(1+c.scrap_rate)+c.fixed_loss:c.scrap_rate>=1?NaN:std/(1-c.scrap_rate)
      const plan=m?.round_issue_up?Math.ceil(raw):rounded(raw,4)
      const wh=master.warehouses.find(w=>w.id===(c.issue_wh_id??m?.backflush_wh_id??m?.default_wh_id??r.warehouse_id))
      return {...c,material_number:m?.number,material_name:m?.name,std_qty:std,loss_qty:plan-std,plan_qty:plan,issued_qty:0,returned_qty:0,consumed_qty:0,unissued_qty:plan,warehouse_name:wh?.name}
    })??[]
  })
  return <Fold title="子件用料明细" tools={<span className="muted">{stored?'工单用料':'按 BOM 预览 · '+(strict?'标准用量 × (1 + 损耗率) + 固定损耗':'标准用量 ÷ (1 − 损耗率)')}</span>}>
    <div className="bc-work"><table className="grid"><thead><tr>{['子件编码','子件名称','单位用量','损耗率','标准用量','损耗数量','计划投料量','已领 / 已发','已退量','已耗量','未发量','发料方式','发料仓库','位号'].map(label=><th key={label}>{label}</th>)}</tr></thead>
      <tbody>{data.map((r,i)=><tr key={i}><td>{r.material_number}</td><td>{r.material_name}</td><td>{num(r.unit_qty)}</td><td>{num(r.scrap_rate*100)}%</td>
        {[r.std_qty,r.loss_qty,r.plan_qty,r.issued_qty,r.returned_qty,r.consumed_qty,r.unissued_qty].map((n,j)=><td key={j} className="right">{Number.isFinite(n)?num(n):<span className="danger">损耗越界</span>}</td>)}
        <td>{r.issue_pattern==='backflush'?'倒冲领料':'直接领料'}</td><td>{r.warehouse_name}</td><td>{r.position_no}</td></tr>)}</tbody>
    </table>{!data.length&&<div className="empty">当前商品尚未带出可发料的 BOM 子件</div>}</div>
  </Fold>
}

interface Picker<T> { onClose:()=>void, onUse:(result:T)=>void }
function SourcePicker({type,partner,onClose,onUse}:Picker<Draft>&{type:string,partner?:number|null}) {
  const {notify}=useApp()
  const [selected,choose]=useState<number[]>([])
  const [busy,pending]=useState(false)
  const [message,setMessage]=useState('')
  const {data,loading,error}=useData('/bills/sources?target_type='+type+(partner?'&partner_id='+partner:''))
  const sources=items<BillDetailDto>(data,'sources')
  const toggle=(id:number)=>{choose(ids=>ids.includes(id)?ids.filter(v=>v!==id):[...ids,id]);setMessage('')}
  const apply=async()=>{
    if(!selected.length||busy)return
    pending(true)
    try {
      const drafts=await Promise.all(selected.map(id=>preview(id,type)))
      const [first]=drafts
      if(drafts.some(r=>r.partner_id!==first.partner_id)) {
        setMessage('所选源单的往来单位不同，请按相同往来单位选择。')
        return
      }
      if(drafts.length===1)onUse(first)
      else onUse({...first,src_bill_id:null,src_bill_no:null,src_bill_type:null,lines:drafts.flatMap(d=>d.lines)})
    } catch(e){
      setMessage(e instanceof Error?e.message:String(e))
      notify(e)
    } finally {pending(false)}
  }
  return <Modal className="bc-dialog" title="选源单" width={940} onClose={onClose} footer={<><span className="muted">已选 {selected.length} 张 · 按剩余可引量带入，可在商品行调整数量</span><span className="spacer"/><button onClick={onClose}>取消</button><button className="primary" disabled={!selected.length||busy} onClick={apply}>确定带入</button></>}>
    {message&&<div className="bc-note danger">{message}</div>}
    <table className="grid bc-pick-table"><thead><tr><th></th><th>单据类型</th><th>源单编号</th><th>单据日期</th><th>往来单位</th><th>可引商品及数量</th><th>单据数量</th><th>价税合计</th></tr></thead>
      <tbody>{sources.map(row=><tr key={row.id} onClick={()=>toggle(row.id)} className={selected.includes(row.id)?'selected':''}><td><input aria-label={row.bill_no} type="checkbox" checked={selected.includes(row.id)} onClick={e=>e.stopPropagation()} onChange={()=>toggle(row.id)}/></td>
        <td>{row.bill_type_label}</td><td>{row.bill_no}</td><td>{row.bill_date}</td><td>{row.partner_name}</td><td>{row.lines?.map((line,i)=><div key={i}>{line.material_number} × {num(line.qty)} {line.unit}</div>)}</td><td className="right">{num(row.total_qty)}</td><td className="right">{money(row.total_amount_incl)}</td></tr>)}
      </tbody></table>
    {!sources.length&&<div className="empty">{loading?'正在读取源单…':error||'没有可引用的已审核、未关闭源单'}</div>}
  </Modal>
}

function Recommend({material,quantity,auto,toggle,locked,onClose,onUse}:Picker<SupplierRecommendCard>&{material:MaterialItem,quantity:number,auto:boolean,toggle:(v:boolean)=>void,locked:boolean}) {
  const {state}=useApp()
  const [sort,order]=useState('low_price')
  const [compare,setCompare]=useState(false)
  const {data,loading,error}=useData('/purchase/recommend-suppliers?material_id='+material.id+'&sort_by='+sort+'&req_qty='+Math.abs(quantity))
  const cards=items<SupplierRecommendCard>(data,'cards','suppliers')
  const useButton=(s:SupplierRecommendCard)=><button disabled={locked} className="link" onClick={()=>onUse(s)}>{locked?'单据只读':'填入供应商与单价'}</button>
  return <aside className={'bc-rec'+(compare?' wide':'')} aria-label="供应商推荐与比价" onKeyDown={e=>{if(e.key==='Escape')onClose()}}>
    <div className="bc-rec-title"><b>供应商推荐</b><span className="spacer"/><label>自动弹出 <input type="checkbox" checked={auto} onChange={()=>toggle(!auto)}/></label><button aria-label="关闭供应商推荐" onClick={onClose}><Icon name="close"/></button></div>
    <div className="bc-rec-item"><b>{material.number}</b><small>{material.name}　{material.model}</small></div>
    <div className="bc-tabs"><button className={!compare?'active':''} onClick={()=>setCompare(false)}>供应商推荐</button><button className={compare?'active':''} onClick={()=>setCompare(true)}>比价</button></div>
    <div className="bc-rec-filter"><select aria-label="推荐排序" value={sort} onChange={e=>order(e.target.value)}><option value="low_price">低价优先</option><option value="delivery">交期优先</option><option value="quality">质量优先</option></select>
      <span className="muted">M-06　{state.mode==='strict_guard'?'严谨防呆':'经典原版'}</span></div>
    <div className="bc-rec-results">{compare?<table className="grid"><thead><tr><th>供应商</th><th>最近含税价</th><th>有效未税价</th><th>交期</th><th>操作</th></tr></thead><tbody>
      {cards.map(s=><tr key={s.supplier_id}><td>{s.supplier_name}</td><td className={s.is_anomaly_highlight?'danger':''}>{money(s.latest_tax_price)}</td><td>{money(s.effective_price_excl)}</td><td>{s.lead_time_days} 天</td><td>{useButton(s)}</td></tr>)}</tbody></table>:
      cards.map((s,i)=><article key={s.supplier_id}>
        <b><em>{i+1}</em>{s.supplier_name}</b><small>{s.supplier_number}</small>
        <dl><dt>最近含税价</dt><dd className={s.is_anomaly_highlight?'danger':''}>¥ {money(s.latest_tax_price)}</dd><dt>有效未税价</dt><dd>¥ {money(s.effective_price_excl)}</dd>
          <dt>准时交付率</dt><dd>{s.on_time_rate_display}</dd><dt>批次合格率</dt><dd>{s.quality_rate_display}</dd><dt>供货周期</dt><dd>{s.lead_time_days} 天</dd></dl>
        <p>{s.rank_reason}{s.is_anomaly_highlight&&<span className="danger"> · 含税价高于后续供应商</span>}</p>{useButton(s)}
      </article>)}
      {!cards.length&&<div className="empty">{loading?'正在获取供应商…':error||'该商品暂无历史成交或价格方案'}</div>}</div>
  </aside>
}

function SmartWarehouse({line,locked,onClose,onUse}:Picker<number>&{line:Line,locked:boolean}) {
  const {state}=useApp()
  const {data,loading,error}=useData('/inventory/smart-warehouse?material_id='+line.material_id+'&req_qty='+(Math.abs(line.qty)||1))
  type Suggestion=InventorySummaryRow&{freeze_reason?:string,suggested_qty?:number}
  const rows=items<Suggestion>(data,'suggestions')
  const excluded=items<Suggestion>(data?.excluded)
  return <Modal className="bc-dialog" title="智能选仓 · M-02" width={780} onClose={onClose}>
    <div className="bc-note">{line.material_number}　需求数量 {num(line.qty)}　{state.mode==='strict_guard'?'待检、报废与冻结库存禁止直接出库':'原版按可出数量推荐，包含有货待检仓'}</div>
    <table className="grid"><thead><tr><th>仓库</th><th>仓库类型</th><th>即时</th><th>可用</th><th>可出</th><th>建议数量</th><th>选择 / 排除原因</th></tr></thead>
      <tbody>{[...rows,...excluded].map((w,i)=><tr key={w.warehouse_id}><td>{w.warehouse_name}</td><td>{({normal:'普通仓',quarantine:'待检仓',scrap:'报废仓',non_cost_oem:'客供仓'} as Record<string,string>)[w.wh_type]||w.wh_type}</td>
        <td>{num(w.on_hand_qty)}</td><td>{num(w.valid_qty)}</td><td>{num(w.augmented_qty)}</td><td>{num(w.suggested_qty)}</td>
        <td>{i>=rows.length?<span className="danger">{w.freeze_reason||'不可出库'}</span>:<button className="link" disabled={locked} onClick={()=>onUse(w.warehouse_id)}>{w.warehouse_id===data?.recommended_warehouse_id?'选用推荐仓':'选用'}</button>}</td></tr>)}</tbody>
    </table>{!rows.length&&<div className="empty">{loading?'计算中…':error||'当前无可出库存'}</div>}
  </Modal>
}

function SerialPicker({line,locked,onClose,onUse}:Picker<string[]>&{line:Line,locked:boolean}) {
  const {notify}=useApp()
  const [input,change]=useState(line.serial_nos?.join('\n')||'')
  const {data}=useData('/inventory/serials?material_id='+line.material_id+(line.warehouse_id?'&warehouse_id='+line.warehouse_id:''))
  const serials=items<SerialUnitRow>(data)
  const values=input.split(/[\s,，、；;]+/).filter(Boolean)
  const save=()=>{
    if(values.length&&values.length!==Math.abs(line.qty))return notify('序列号数量与商品数量不一致','info')
    if(new Set(values.map(v=>v.toUpperCase())).size<values.length)return notify('存在重复序列号，大小写视为相同','info')
    onUse(values)
  }
  return <Modal className="bc-dialog" title={'序列号 · '+line.material_number} onClose={onClose} footer={<><span>已选 {values.length} / {num(line.qty)}</span><span className="spacer"/><button onClick={onClose}>关闭</button><button className="primary" disabled={locked} onClick={save}>确定</button></>}>
    <textarea className="bc-input-area" rows={4} placeholder="每行一个序列号，也可用逗号分隔" value={input} readOnly={locked} onChange={e=>change(e.target.value)}/>
    <div className="bc-serials">{serials.map(s=><label key={s.id}><input type="checkbox" disabled={locked} checked={values.includes(s.serial_no)} onChange={e=>change((e.target.checked?[...values,s.serial_no]:values.filter(v=>v!==s.serial_no)).join('\n'))}/>{s.serial_no}　<span className="muted">{s.warehouse_name} · {({in_stock:'在库',shipped:'已出库',in_transit:'在途',returned_quarantine:'退回待检'} as Record<string,string>)[s.status]||s.status}</span></label>)}</div>
  </Modal>
}

function SplitRow({line,onClose,onUse}:Picker<Line[]>&{line:Line}) {
  const [qty,setQty]=useState(line.serial_nos?.length?Math.floor(line.qty/2):line.qty/2)
  const rest=rounded(line.qty-qty,8)
  return <Modal className="bc-dialog" title="拆分商品行" onClose={onClose} width={395} footer={<><button onClick={onClose}>取消</button>
    <button className="primary" disabled={!(qty>0&&rest>0)||!!line.serial_nos?.length&&!Number.isInteger(qty)} onClick={()=>onUse([
      calculate(line,{qty,serial_nos:line.serial_nos?.slice(0,qty)}),
      calculate(line,{id:undefined,qty:rest,serial_nos:line.serial_nos?.slice(qty)})
    ])}>确定拆分</button></>}>
    <div className="bc-note">{line.material_number}　原数量 {num(line.qty)}</div>
    第一行数量　<input type="number" value={qty} onChange={e=>setQty(+e.target.value)}/>　第二行 {num(rest)}
  </Modal>
}

function PasteRows({type,onClose,onUse}:Picker<Line[]>&{type:string}) {
  const {master}=useApp()
  const [input,change]=useState('')
  const [error,setError]=useState('')
  const apply=()=>{
    const rows:Line[]=[]
    for(const line of input.split(/\r?\n/).filter(r=>r.trim())) {
      const [number,quantity,price,warehouse,rate,lot]=line.split('\t').map(v=>v.trim())
      if(number==='商品编码')continue
      const m=master.materials.find(x=>x.number.toLowerCase()===number.toLowerCase())
      const wh=master.warehouses.find(x=>x.number===warehouse||x.name===warehouse)
      const i=rows.length+1
      if(!m)return setError('第 '+i+' 行商品编码不存在 · '+number)
      if(warehouse&&!wh)return setError('第 '+i+' 行仓库不存在 · '+warehouse)
      if(!quantity||![quantity,price||0,rate?.replace('%','')||0].every(v=>Number.isFinite(Number(v))))return setError('第 '+i+' 行数量、单价或税率无效')
      const row=materialLine(newLine(i),m,type,master,wh?.id)
      const patch=calculate(row,{qty:negativeTypes.has(type)?-Math.abs(+quantity):+quantity,price_excl:price?+price:row.price_excl,tax_rate:rate?Number(rate.replace('%',''))/100:row.tax_rate,lot_no:lot||null})
      if(type==='inv_cost_adjust')Object.assign(patch,{qty:0,cost_amount:+price||0,amount_excl:+price||0,all_amount:+price||0,tax_amount:0})
      rows.push(patch)
    }
    if(rows.length)onUse(rows)
    else setError('请粘贴至少一行数据')
  }
  return <Modal className="bc-dialog" title="快速粘贴 (TSV)" onClose={onClose} footer={<><button onClick={onClose}>取消</button><button className="primary" onClick={apply}>追加商品行</button></>}>
    <div className="bc-note">从电子表格按以下列顺序复制，以制表符分隔。前两列必填，税率按百分数填写。</div>
    <div className="bc-paste-title">商品编码　　　数量　　　未税单价　　　仓库编码　　　税率 (%)　　　批次</div>
    <textarea className="bc-input-area" rows={10} autoFocus value={input} onChange={e=>change(e.target.value)} placeholder="粘贴到此处"/>{error&&<p className="danger">{error}</p>}
  </Modal>
}

function TraceView({tab}:{tab:Tab}) {
  const {bill}=useApp()
  const {data,error,reload}=useData<BillTraceResponse>('/bills/'+tab.id+'/trace')
  const [direction,setDirection]=useState<'upstream'|'downstream'>('downstream')
  if (!data) return <div className="empty">{error||'正在读取上下游关系…'}</div>
  const {current,upstream,downstream}=data
  const nodes=data[direction]
  const groups=[0,...Array.from(new Set(nodes.map(n=>n.hop))).sort((a,b)=>a-b)]
  const go=(node:TraceNodeDto)=>bill(node.bill_type,node.bill_id)
  return <div className="bc-trace">
    <div className="bc-trace-title">{current.bill_type_label}({current.bill_no})-全流程跟踪 <span className="spacer"/><button onClick={reload}>刷新</button></div>
    <div className="bc-tabs"><button onClick={()=>go(current)}>{current.bill_type_label}</button>
      <button className={direction==='upstream'?'active':''} onClick={()=>setDirection('upstream')}>上查 ({upstream.length})</button>
      <button className={direction==='downstream'?'active':''} onClick={()=>setDirection('downstream')}>下查 ({downstream.length})</button></div>
    <div className="bc-map">{groups.map(hop=><div className="bc-hop" key={hop}>
      {hop>0&&<span>{direction==='upstream'?'上查':'下查'} {hop} 级</span>}
      <div>{(hop===0?[current]:nodes.filter(n=>n.hop===hop)).map(n=><button className={hop===0?'current':''} key={n.bill_id} onClick={()=>go(n)}>
        <b><Icon name="file" size={17}/>{n.bill_type_label}</b><span>{n.bill_no}</span><small>{num(n.total_qty)} 件　¥ {money(n.total_amount_incl)}</small></button>)}</div>
    </div>)}</div>
    <div className="bc-work"><table className="grid"><thead><tr>{['层级','单据类型','单据编号','单据日期','往来单位','审核状态','关闭状态','单据数量','价税合计','关联数量','关联金额','关联凭证'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{nodes.map(n=><tr key={n.bill_id}><td>{n.hop}</td><td>{n.bill_type_label}</td><td><button className="link" onClick={()=>go(n)}>{n.bill_no}</button></td>
        <td>{n.bill_date}</td><td>{n.partner_name}</td><td><Status value={n.audit_status}/></td><td><Status value={n.close_state}/></td>
        <td className="right">{num(n.total_qty)}</td><td className="right">{money(n.total_amount_incl)}</td><td className="right">{num(n.linked_qty)}</td><td className="right">{money(n.linked_amount)}</td><td>{n.voucher_no}</td></tr>)}</tbody>
    </table>{!nodes.length&&<div className="empty">该方向暂无关联单据</div>}</div>
  </div>
}
