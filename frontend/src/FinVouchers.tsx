import { useState } from 'react'
import { api, items, Modal, money, useApp, useData } from './core'
import type { BillSummaryRow, VoucherDto, VoucherLineDto } from './types/api'
import { Amount, BillLink, Grid, periodLabel, useOperation } from './FinShared'

const statusNames = { temp:'暂存', saved:'未审核', audited:'已审核' }
type Template = {
  template_code:string
  name:string
  bill_type:string
  match_condition:string
  lines_spec_json:{debit_account:string,credit_account:string,amount_field:string}[]
}
type GenerateResult = {
  vouchers:VoucherDto[], success_count:number, temp_count:number, exempt_count:number
}
const amounts:Record<string,string> = { amount_excl:'未税金额', amount_incl:'价税合计', tax:'税额', cost:'成本金额', consumed:'消耗材料成本', estimate:'暂估金额', delta:'补差' }
const reversals = ['ap_red_invoice','ar_red_invoice','pur_return','sal_return','prd_return_mat','sub_return_mat','sub_return','sub_fee_return','ap_refund','ar_refund']

function TemplatePreview({template}:{template:Template}) {
  const {master,state} = useApp()
  const reversal = reversals.includes(template.bill_type)
  const red = reversal && state.mode==='strict_guard'
  const swap = reversal && !red
  const account = (code:string)=>code+' '+(master.accounts.find(a=>a.code===code)?.name || '')
  return <>
    <div className="fin-head"><strong>{template.name}</strong>
      <span className="fin-dim">{template.template_code}　{template.match_condition}</span>
      {reversal && <span className={red?'fin-alert':'fin-accent'}>{red?'原方向红字负数':'反方向蓝字正数'}</span>}
    </div>
    <Grid columns={['借方科目','贷方科目','金额来源']}>
      {template.lines_spec_json.map((line,i)=><tr key={i}>
        <td>{account(swap?line.credit_account:line.debit_account)}</td>
        <td>{account(swap?line.debit_account:line.credit_account)}</td>
        <td className={red?'fin-alert':''}>{red?'− ':''}{amounts[line.amount_field] || line.amount_field}</td>
      </tr>)}
    </Grid>
    <div className="fin-dim">模板预览仅展示基本分录。关联暂估、异价补差及销售成本分录以制证结果为准。</div>
  </>
}

function Generate() {
  const {state,tab,open,meta} = useApp()
  const period = state.current_period
  const [search,setSearch] = useState(tab.filter || '')
  const [filter,setFilter] = useState('')
  const [preview,setPreview] = useState('')
  const [selected,setSelected] = useState<number[]>([])
  const [merge,setMerge] = useState(false)
  const [result,setResult] = useState<GenerateResult>()
  const {busy,run} = useOperation()
  const pending = useData('/gl/pending-bills?period='+period)
  const templates = useData('/gl/templates')
  const specs = items<Template>(templates.data)
  const visible = items<BillSummaryRow>(pending.data).filter(r=>(!filter||r.bill_type===filter)
    && [r.bill_no,r.bill_type_label,r.partner_name].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  const checked = visible.filter(r=>selected.includes(r.id))
  const sample = specs.find(t=>t.bill_type===(preview || visible[0]?.bill_type)) || specs[0]
  const zero = checked.some(r=>r.bill_type.endsWith('_verify') && Number(r.total_amount_incl)===0)
  function generate() {
    run(async()=>{
      const outcome = await api<GenerateResult>('/gl/generate-vouchers','POST',{period,bill_ids:checked.map(r=>r.id),merge})
      setResult(outcome)
      setSelected([])
    },'已完成制证处理')
  }
  return <>
    <div className="fin-tools">
      <input className="fin-query" placeholder="搜索单据编号 / 类型 / 往来单位" value={search} onChange={e=>{setSearch(e.target.value);setPreview('')}}/>
      <select aria-label="单据类型" value={filter} onChange={e=>{setFilter(e.target.value);setPreview(e.target.value)}}>
        <option value="">全部单据类型</option>
        {specs.map(t=><option value={t.bill_type} key={t.template_code}>{meta.find(m=>m.bill_type===t.bill_type)?.label || t.name}</option>)}
      </select>
      <span className="fin-dim">{periodLabel(period)}</span><span className="fin-spacer"/>
      <label><input type="checkbox" checked={merge} onChange={e=>setMerge(e.target.checked)}/>按单据类型合并</label>
      <button className="primary" disabled={!checked.length||pending.loading||busy} onClick={generate}>生成凭证（{checked.length}）</button>
      <button onClick={pending.reload}>刷新</button>
    </div>
    {result && <div className={'fin-note '+(result.temp_count?'fin-warn-note':'')}>
      正式凭证 {result.success_count} 张　暂存凭证 {result.temp_count} 张　免资金凭证 {result.exempt_count} 张
      {result.vouchers.map(v=><span key={v.id}>　<button className="link" onClick={()=>open('vouchers',v.display_no)}>{v.display_no}</button>
        （{money(v.total_debit)} 元）{v.error_reason}</span>)}
    </div>}
    {zero && <div className="fin-note fin-warn-note">M-08　零实付核销单在原版模式下会生成 0.00 元暂存凭证，严谨模式下免资金凭证。</div>}
    <section className="fin-section">
      <div className="fin-head"><strong>待制证业务单据</strong><span className="fin-dim">已审核 · 未制证　共 {visible.length} 张</span>
        <span className="fin-spacer"/><button className="link" onClick={()=>open('vouchers')}>凭证查询</button></div>
      <Grid columns={['选择','单据日期','单据类型','单据编号','往来单位','>未税金额','>税额','>价税合计','凭证模板']}
        className="fin-pending" loading={pending.loading} error={pending.error} empty={!visible.length && '当前筛选下没有待制证业务单据'}>
        <tr className="fin-pick-all"><td><input type="checkbox" checked={!!visible.length&&checked.length===visible.length} aria-label="全选当前结果"
          onChange={e=>setSelected(e.target.checked?visible.map(r=>r.id):[])}/></td><td colSpan={8}>全选当前结果</td></tr>
        {visible.map(r=><tr key={r.id} className={selected.includes(r.id)?'fin-selected':''}>
          <td><input type="checkbox" checked={selected.includes(r.id)} aria-label={'选择'+r.bill_no} onChange={e=>{
            setSelected(e.target.checked?[...selected,r.id]:selected.filter(id=>id!==r.id));setPreview(r.bill_type)
          }}/></td>
          <td>{r.bill_date}</td><td>{r.bill_type_label}</td><td><BillLink id={r.id} type={r.bill_type} no={r.bill_no}/></td><td>{r.partner_name||'—'}</td>
          {[r.total_amount_excl,r.total_tax,r.total_amount_incl].map((v,i)=><td key={i} className="fin-num"><Amount value={v}/></td>)}
          <td><button className="link" onClick={()=>setPreview(r.bill_type)}>预览模板</button></td>
        </tr>)}
      </Grid>
    </section>
    <section className="fin-section">
      <div className="fin-head"><strong>业务凭证模板预览</strong>
        <select aria-label="业务凭证模板" value={sample?.bill_type || ''} onChange={e=>setPreview(e.target.value)}>
          {specs.map(t=><option key={t.template_code} value={t.bill_type}>{t.name}</option>)}
        </select>
      </div>
      {sample ? <TemplatePreview template={sample}/> : <div className="fin-state">{templates.error || (templates.loading?'正在读取模板…':'没有已配置的凭证模板')}</div>}
    </section>
  </>
}

type EditableLine = Omit<VoucherLineDto,'debit'|'credit'> & {debit:number|string, credit:number|string}
function blankLine():EditableLine {
  return {seq:0,summary:'',account_code:'',account_name:'',debit:'',credit:'',is_red_negative:false}
}
function VoucherDialog({voucher,onClose}:{voucher:VoucherDto,onClose:()=>void}) {
  const {master} = useApp()
  const [day,setDay] = useState(voucher.voucher_date)
  const [lines,setLines] = useState<EditableLine[]>(()=>voucher.lines.length?voucher.lines:[blankLine(),blankLine()])
  const [edited,setEdited] = useState(false)
  const {busy,run} = useOperation()
  const readOnly = voucher.status==='audited'
  const sums = (['debit','credit'] as const).map(side=>lines.reduce((n,l)=>n+Math.round(Number(l[side])*100),0)/100)
  function patch(index:number,next:Partial<EditableLine>) {
    setEdited(true);setLines(lines.map((line,i)=>i===index?{...line,...next}:line))
  }
  function save() {
    run(async()=>{
      await api('/gl/vouchers/'+voucher.id,'PUT',{voucher_date:day,lines:lines.map((l,i)=>({...l,seq:i+1,debit:Number(l.debit),credit:Number(l.credit)}))})
      onClose()
    },'凭证已保存')
  }
  function dismiss() {
    if (!busy && (!edited||window.confirm('凭证分录有未保存的修改，确定关闭？'))) onClose()
  }
  return <Modal width={1010} title={'记账凭证　'+voucher.display_no} onClose={dismiss}
    footer={<>
      <button onClick={dismiss} disabled={busy}>关闭</button>
      {!readOnly && <button className="primary" onClick={save} disabled={busy}>保存凭证</button>}
    </>}>
    <div className="fin-voucher-summary">
      <span className="fin-tag">{statusNames[voucher.status]}</span>
      <label>凭证日期　<input type="date" value={day} disabled={readOnly} onChange={e=>{setDay(e.target.value);setEdited(true)}}/></label>
      <span>{voucher.source_summary}</span>
      {!readOnly && <button onClick={()=>{setEdited(true);setLines([...lines,blankLine()])}}>＋ 增加分录</button>}
    </div>
    {voucher.error_reason && <p className="fin-alert">{voucher.error_reason}</p>}
    <Grid columns={['行','摘要','会计科目','辅助核算','>借方金额','>贷方金额',...(readOnly?[]:['操作'])]}
      footer={<tr><td colSpan={4}>合计　<span className="fin-alert">{sums[0]!==sums[1] && '借贷差额 '+money(sums[0]-sums[1])}</span></td>
        {sums.map((v,i)=><td key={i} className="fin-num"><Amount value={v}/></td>)}{!readOnly && <td/>}</tr>}>
      {lines.map((line,i)=><tr key={i}><td>{i+1}</td>
        <td className="fin-edit"><input aria-label={'摘要'+(i+1)} disabled={readOnly} value={line.summary} onChange={e=>patch(i,{summary:e.target.value})}/></td>
        <td className="fin-edit"><select aria-label={'会计科目'+(i+1)} disabled={readOnly} value={line.account_code} onChange={e=>patch(i,{account_code:e.target.value})}>
          <option value="">请选择科目</option>
          {master.accounts.map(a=><option key={a.code} value={a.code}>{a.code}　{a.name}</option>)}
        </select></td><td>{[line.partner_name,line.material_number].filter(Boolean).join(' / ')||'—'}</td>
        {(['debit','credit'] as const).map(side=><td key={side} className="fin-edit fin-num">
          <input type="number" aria-label={(side==='debit'?'借方':'贷方')+(i+1)} disabled={readOnly} step=".01"
            className={Number(line[side])<0?'fin-alert':''} value={line[side] || ''} onChange={e=>patch(i,{[side]:e.target.value})}/>
        </td>)}
        {!readOnly && <td><button className="link danger" onClick={()=>{setLines(lines.filter((_,j)=>j!==i));setEdited(true)}}>删除</button></td>}
      </tr>)}
    </Grid>
    <p className="fin-dim">红字凭证用负数表示。每行仅填借方或贷方金额。</p>
  </Modal>
}

function Vouchers() {
  const {state,tab} = useApp()
  const [status,setStatus] = useState(tab.filter && tab.filter in statusNames?tab.filter:'')
  const [search,setSearch] = useState(status?'':tab.filter || '')
  const [editing,edit] = useState<VoucherDto>()
  const [deleting,setDeleting] = useState<VoucherDto>()
  const {data,loading,error,reload} = useData('/gl/vouchers?period='+state.current_period+(status?'&status='+status:''))
  const {busy,run} = useOperation()
  const all = items<VoucherDto>(data)
  const match = all.find(v=>v.display_no===search.trim())
  const rows = match ? [match] : all.filter(v=>[v.display_no,v.source_summary,...v.source_bills.map(s=>s.bill_no),...v.lines.map(l=>l.account_code)]
    .join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  function mutate(v:VoucherDto, audit:boolean) {
    run(async()=>{
      await api('/gl/vouchers/'+v.id+(audit?'/audit':''),audit?'POST':'DELETE')
      setDeleting(undefined)
    },v.display_no+(audit?' 审核成功':' 已删除'))
  }
  return <>
    <div className="fin-tools">
      <input className="fin-query" placeholder="搜索凭证号 / 单据编号 / 科目" value={search} onChange={e=>setSearch(e.target.value)}/>
      <select aria-label="凭证状态" value={status} onChange={e=>setStatus(e.target.value)}>
        <option value="">全部凭证</option>
        {Object.entries(statusNames).map(([k,v])=><option value={k} key={k}>{v}</option>)}
      </select>
      <span className="fin-dim">{periodLabel(state.current_period)}　共 {rows.length} 张</span><span className="fin-spacer"/>
      <button onClick={reload}>刷新</button>
    </div>
    <Grid columns={['凭证日期','凭证字号','状态','摘要 / 暂存原因','>借方合计','>贷方合计','来源单据','操作']}
      loading={loading} error={error} empty={!rows.length && '本期没有符合条件的凭证'}>
      {rows.map(v=><tr key={v.id}>
        <td>{v.voucher_date}</td><td><button className="link" onClick={()=>edit(v)}>{v.display_no}</button></td>
        <td className={v.status==='temp'?'fin-alert':v.status==='audited'?'fin-good':'fin-warn'}>{statusNames[v.status]}</td>
        <td className="fin-wrap">{v.source_summary}{v.error_reason && <div className="fin-alert">{v.error_reason}</div>}</td>
        <td className="fin-num"><Amount value={v.total_debit}/></td><td className="fin-num"><Amount value={v.total_credit}/></td>
        <td>{v.source_bills.map(src=><div key={src.bill_id}><BillLink id={src.bill_id} no={src.bill_no}/></div>)}</td>
        <td><button className="link" onClick={()=>edit(v)}>{v.status==='audited'?'查看':v.status==='temp'?'补正':'修改'}</button>
          {v.status!=='audited' && <>
            <button className="link" disabled={busy} onClick={()=>mutate(v,true)}>审核</button>
            <button className="link danger" disabled={busy} onClick={()=>setDeleting(v)}>删除</button>
          </>}</td>
      </tr>)}
    </Grid>
    {editing && <VoucherDialog voucher={editing} onClose={()=>edit(undefined)}/>}
    {deleting && <Modal title="删除凭证" width={440} onClose={()=>setDeleting(undefined)} footer={<>
      <button disabled={busy} onClick={()=>setDeleting(undefined)}>取消</button>
      <button className="primary" disabled={busy} onClick={()=>mutate(deleting,false)}>确定删除</button>
    </>}>确认删除 {deleting.display_no} 并解除其与源单的关联？</Modal>}
  </>
}

export function VoucherCenter({page}:{page:string}) {
  return page==='generate'?<Generate/>:<Vouchers/>
}
