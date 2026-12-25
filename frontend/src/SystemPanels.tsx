import { useEffect, useState } from 'react'
import { api, Drawer, Icon, items, Modal, useApp, useData } from './core'
import type { BillSummaryRow, ScreenshotRefItem, SnapshotItem, SystemState } from './types/api'
import { guideItems, jumpLabels, pageRules } from './navigation'

export function useExperiments(){
  const {bill,notify,open,master}=useApp()
  return async (n:number)=>{
    try {
      if (n===1 || n===4){
        const no=n===1?'TEST-PO1223A':'TEST-WZ24'
        const row=items<BillSummaryRow>(await api('/bills?keyword='+no)).find(r=>r.bill_no===no)
        if(!row) return notify('当前账套没有 '+no+'，可在时光机中选择六轮实测经典样本账套。','info')
        bill(row.bill_type,row.id)
      }
      if(n===2) open('inventory','TEST-QW24')
      if(n===3) open('boms')
      if(n===5) open('qms_sub_qc')
      if(n===6) {
        const m=master.materials.find(m=>m.number==='TEST-X24')
        if(!m) return notify('当前账套没有 TEST-X24，请在采购订单中选择其他商品比价。','info')
        bill('pur_order',undefined,{lines:[{
          seq:1,material_id:m.id,material_number:m.number,material_name:m.name,unit:m.base_unit,
          warehouse_id:m.default_wh_id,qty:1,price_excl:m.purchase_price,tax_rate:m.tax_rate,
          tax_price:m.purchase_price*(1+m.tax_rate),amount_excl:m.purchase_price,tax_amount:m.purchase_price*m.tax_rate,
          all_amount:m.purchase_price*(1+m.tax_rate)
        }]})
      }
      if(n===7) open('ledger')
      if(n===8) open('verify','+6')
      if(n===9) open('reconcile')
      if(n===10) open('finclose')
    } catch(err){notify(err)}
  }
}

function useGuide(){
  const {state}=useApp()
  return guideItems.map(f=>state.mode_diffs.find(x=>x.id===f.id) || f)
}

export function DifferenceStrip({more}:{more:()=>void}){
  const {tab,state}=useApp()
  const [fold,setFold]=useState(false)
  const [idx,setIdx]=useState(0)
  const related=pageRules(tab.page)
  const number=related.includes(idx)?idx:related[0]
  const rule=useGuide()[number-1]
  const full=guideItems[number-1]
  return <div className={'kd-strip '+(fold?'fold':'')}>
    <button className="kd-icon" title={fold?'展开双模对照':'收起双模对照'} aria-expanded={!fold} onClick={()=>setFold(!fold)}><Icon name="down" size={14}/></button>
    <span className="kd-strip-topic"><Icon name="compare" size={15}/> {fold?'双模对照':null}
      <select aria-label="当前模块双模行为对照" value={number} onChange={e=>setIdx(+e.target.value)}>{related.map(n=><option key={n} value={n}>{guideItems[n-1].id}　{guideItems[n-1].title}</option>)}</select>
    </span>
    {!fold && <><span title={rule.classic_native} className={state.mode==='classic_native'?'current':''}><b>原样</b>{full.classic_native}</span><i/>
      <span title={rule.strict_guard} className={state.mode==='strict_guard'?'current':''}><b>防呆</b>{full.strict_guard}</span></>}
    <button className="link" onClick={more}>全部差异 <Icon name="arrow" size={13}/></button>
  </div>
}

export function Differences({onClose}:{onClose:()=>void}){
  const rules=useGuide()
  const jump=useExperiments()
  return <Drawer title="双模差异速览（10 项）" width={705} onClose={onClose}>
    <div className="kd-diffs">{rules.map((r,i)=><section key={r.id}>
      <h3><em>{r.id}</em>{r.title}<button className="link" onClick={()=>{onClose();void jump(i+1)}}>{jumpLabels[i]} <Icon name="arrow" size={14}/></button></h3>
      <div><b>经典原样</b>{r.classic_native}</div><div><b>严谨防呆</b>{r.strict_guard}</div>
      <small>{r.evidence}</small>
    </section>)}</div>
  </Drawer>
}

const presets=[['six_round_empirical','六轮实测经典样本账套'],['clean_starter','空白起手账套']]
export function Snapshots({onClose,onReplace}:{onClose:()=>void,onReplace:(v:SystemState)=>void}){
  const {state,notify}=useApp()
  const {data,loading,reload,error}=useData('/system/snapshots')
  const rows=items<SnapshotItem>(data,'snapshots')
  const [name,setName]=useState('')
  const [note,setNote]=useState('')
  const [busy,setBusy]=useState(false)
  async function save(){
    setBusy(true)
    try {
      await api('/system/snapshots','POST',{name:name.trim(),note:note.trim()})
      notify('快照已保存','success')
      setName('');setNote('');reload()
    } catch(err){notify(err)}
    finally{setBusy(false)}
  }
  async function replace(label:string,slug:string,preset=false){
    if(!confirm('确定'+(preset?'重置为':'恢复快照')+'「'+label+'」？当前账套数据将被替换，所有工作页签及未保存的草稿将关闭。'))return
    setBusy(true)
    try {
      const restored=await api<SystemState>(preset?'/system/reset':'/system/snapshots/'+encodeURIComponent(slug)+'/restore','POST',preset?{preset:slug,mode:state.mode}:{})
      onReplace(restored)
      notify(preset?'账套已重置':'快照已恢复','success')
    }catch(err){notify(err)}
    finally{setBusy(false)}
  }
  return <Modal title="时光机快照 / 重置账套" width={710} onClose={()=>!busy&&onClose()}>
    <div className="kd-snap">
      <h3>保存当前账套 <small>{state.account_name}　{state.current_period}　{state.counts.bills} 张单据</small></h3>
      <form onSubmit={e=>{e.preventDefault();if(name.trim())void save()}}>
        <input aria-label="快照名称" placeholder="快照名称" required value={name} onChange={e=>setName(e.target.value)}/>
        <input aria-label="快照备注" placeholder="快照备注（选填）" value={note} onChange={e=>setNote(e.target.value)}/>
        <button className="primary" disabled={!name.trim()||busy}>保存快照</button>
      </form>
      <h3>本机 SQLite 快照 <button className="link" onClick={reload}><Icon name="refresh" size={13}/> 刷新</button></h3>
      <div className="kd-snap-list"><table className="grid"><thead><tr><th>名称 / 备注</th><th>保存时间</th><th>大小</th><th>操作</th></tr></thead>
        <tbody>{rows.map(r=><tr key={r.slug}><td>{r.name}<small>{r.note}</small></td><td>{r.created_at.replace('T',' ').slice(0,19)}</td><td>{(r.size_bytes/1024).toFixed(1)} KB</td><td><button className="link" disabled={busy} onClick={()=>replace(r.name,r.slug)}>恢复</button></td></tr>)}</tbody>
      </table>{!rows.length&&<div className="empty">{loading?'读取中…':error||'尚未保存快照'}</div>}</div>
      <h3>重置账套</h3>
      <p><Icon name="warning" size={15}/> 恢复或重置将覆盖当前账套和未保存的草稿。需要保留当前进度时，请先保存单据并创建快照。</p>
      {presets.map(([preset,label])=><button key={preset} disabled={busy} onClick={()=>replace(label,preset,true)}>{label}</button>)}
    </div>
  </Modal>
}

export function References({onClose}:{onClose:()=>void}){
  const [query,setQuery]=useState('')
  const [term,setTerm]=useState('')
  const [category,setCategory]=useState('')
  const [limit,setLimit]=useState(80)
  const [selected,choose]=useState<ScreenshotRefItem>()
  const [original,setOriginal]=useState(false)
  useEffect(()=>{
    const timer=setTimeout(()=>{setTerm(query.trim());setLimit(80)},180)
    return ()=>clearTimeout(timer)
  },[query])
  const {data,loading,error,reload}=useData('/reference-screenshots?'+new URLSearchParams({keyword:term,module:category,limit:String(limit)}))
  const rows=items<ScreenshotRefItem>(data,'screenshots')
  const [tags,setTags]=useState<string[]>([])
  useEffect(()=>{
    if(!data)return
    const keys=items(data,'modules','module_tags').map(x=>typeof x==='string'?x:x.module_tag??x.name??x.tag)
    setTags(old=>[...new Set([...old,...keys,...rows.map(x=>x.module_tag)].filter(Boolean))])
  },[data])
  useEffect(()=>{
    const listener=(e:KeyboardEvent)=>{if(e.key==='Escape'&&!selected&&!document.querySelector('dialog[open]'))onClose()}
    window.addEventListener('keydown',listener)
    return ()=>window.removeEventListener('keydown',listener)
  },[onClose,selected])
  const image=(v:ScreenshotRefItem)=>v.url||'/api/reference-screenshots/image/'+encodeURIComponent(v.filename)
  const idx=selected?rows.findIndex(x=>x.filename===selected.filename):-1
  return <aside className="kd-reference" aria-label="实操界面参考图集">
    <header className="kd-dialog-title">实操界面参考图集 <button className="kd-icon" onClick={onClose} aria-label="关闭截图对照"><Icon name="close"/></button></header>
    <div className="toolbar">
      <select aria-label="截图模块" value={category} onChange={e=>{setCategory(e.target.value);setLimit(80)}}><option value="">全部模块</option>{tags.map(t=><option key={t}>{t}</option>)}</select>
      <input type="search" value={query} onChange={e=>setQuery(e.target.value)} placeholder="搜索编号、单据、关键词"/>
      <button className="kd-icon" onClick={reload} aria-label="刷新截图"><Icon name="refresh"/></button>
    </div>
    <div className="kd-ref-list" key={term+category}>
      {rows.map(row=><button className="kd-ref" key={row.filename} onClick={()=>{setOriginal(false);choose(row)}}>
        <span><b>{row.seq_num}</b>{row.title} <Icon name="zoom"/></span>
        <img src={image(row)} alt={row.filename} loading="lazy" decoding="async"/>
      </button>)}
      {loading?<div className="empty">检索中…</div>:error||!rows.length?<div className="empty">{error||'没有匹配的截图'}</div>:
        (data?.total??rows.length+1)>rows.length && rows.length>=limit?<button onClick={()=>setLimit(n=>n+80)}>加载更多</button>:<small>共 {rows.length} 张</small>}
    </div>
    {selected&&<Modal title={selected.seq_num+'　'+selected.title} onClose={()=>choose(undefined)} width={1450}
      footer={<><button disabled={idx<1} onClick={()=>choose(rows[idx-1])}>上一张</button><button onClick={()=>setOriginal(!original)}>{original?'适合窗口':'原始大小'}</button><button disabled={idx>=rows.length-1} onClick={()=>choose(rows[idx+1])}>下一张</button></>}>
      <img className={original?'kd-full':'kd-fit'} src={image(selected)} alt={selected.filename} onClick={()=>setOriginal(!original)}/>
    </Modal>}
  </aside>
}
