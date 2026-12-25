import { Activity, Component, useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError, AppContext, Icon, api, items, type Tab, type Workspace } from './core'
import type { BillTypeMeta, EngineMode, MasterBootstrap, SystemState } from './types/api'
import { groups, home, isBill, isFinance, labels } from './navigation'
import { DifferenceStrip, Differences, References, Snapshots } from './SystemPanels'
import { Home } from './Home'
import { Bills } from './Bills'
import { Master } from './Master'
import { Finance } from './Finance'

type Tool = 'diff'|'snap'|'reference'
type Book = {state:SystemState,master:MasterBootstrap,meta:BillTypeMeta[]}
const initial:Book={
  state:{account_name:'连接本机账套…',mode:'classic_native',current_period:'',periods:[],params:[],mode_diffs:[],counts:{materials:0,warehouses:0,suppliers:0,customers:0,bills:0,vouchers:0}},
  meta:[],master:{uoms:[],warehouses:[],materials:[],customers:[],suppliers:[],supplier_prices:[],accounts:[],boms:[]}
}
interface Notice {
  id:number
  title?:string
  text:string
  kind:'error'|'info'|'success'
  jump?:()=>void
}
function Notifications({notes,dismiss}:{notes:Notice[],dismiss:(id:number)=>void}){
  const ref=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    const top=ref.current
    if(!top||!top.showPopover)return
    if(top.matches(':popover-open'))top.hidePopover()
    if(notes.length)top.showPopover()
  },[notes])
  return <div ref={ref} popover="manual" className="kd-notices" aria-live="polite">
    {notes.map(n=><div key={n.id} role={n.kind==='error'?'alert':'status'} className={'kd-notice '+n.kind}>
      <Icon name={n.kind==='error'?'warning':n.kind==='success'?'check':'info'} size={19}/>
      <div>{n.title&&<b>{n.title}</b>}{n.text}</div>
      {n.jump&&<button className="link" onClick={()=>{n.jump?.();dismiss(n.id)}}>定位页签</button>}
      <button className="kd-icon" aria-label="关闭提示" onClick={()=>dismiss(n.id)}><Icon name="close" size={14}/></button>
    </div>)}
  </div>
}

function Sidebar({current,open,compact,collapse}:{current:string,open:Workspace['open'],compact:boolean,collapse:(v:boolean)=>void}){
  const [expanded,setExpanded]=useState<number[]>([])
  const [query,search]=useState('')
  const groupIndex=groups.findIndex(x=>current in x.pages)
  useEffect(()=>{
    if(groupIndex>0)setExpanded(old=>old.includes(groupIndex)?old:[...old,groupIndex])
  },[groupIndex,current])
  useEffect(()=>{
    const item=document.querySelector('.kd-links .selected')
    if(item)item.scrollIntoView({block:'nearest'})
  },[expanded,current])
  function toggle(i:number){
    if(i===0){open('home');return}
    if(compact){collapse(false);setExpanded([i]);return}
    setExpanded(old=>old.includes(i)?old.filter(g=>g!==i):[...old,i])
  }
  const keyword=query.trim().toLowerCase()
  return <aside className={'kd-side'+(compact?' compact':'')}>
    <button className="kd-brand" title="云枢 ERP 离线实操沙箱" onClick={()=>open('home')}>
      <svg width="34" height="34" viewBox="0 0 36 36" aria-hidden><defs><linearGradient id="kd-mark" x1="0" y1="0" x2="1" y2="1"><stop stopColor="#48d6ff"/><stop offset="1" stopColor="#3768ff"/></linearGradient></defs><path fill="url(#kd-mark)" d="M13 2h18L18 17l11 16H15L4 17Z"/><path fill="#99e4ff" d="M5 11 13 2l7 9-8 9z"/><path fill="white" d="m26 12 2.5 5.5L34 20l-5.5 2.5L26 28l-2.5-5.5L18 20l5.5-2.5Z"/></svg>
      <span>云枢<span>·</span>ERP<small>双模业财实操沙箱</small></span>
    </button>
    {!compact&&<label className="kd-find"><Icon name="search" size={15}/><input type="search" placeholder="搜索功能 / 单据" value={query} onChange={e=>search(e.target.value)}/></label>}
    <nav aria-label="业务模块">{groups.map(({title,icon,pages},i)=>{
      const links=Object.entries(pages).filter(([k,v])=>[k,v,title].join(' ').toLowerCase().includes(keyword))
      if(!links.length)return null
      const shown=!compact && i>0 && (!!keyword||expanded.includes(i))
      return <div key={title}>
        <button className={'kd-group'+(groupIndex===i?' selected':'')} title={title} aria-expanded={i?shown:undefined} onClick={()=>toggle(i)}>
          <Icon name={icon} size={18}/><span>{title}</span>{i>0&&<Icon name="down" size={13}/>}
        </button>
        {shown&&<div className="kd-links">{links.map(([key,value])=>
          <button key={key} className={current===key?'selected':''} title={value} onClick={()=>open(key)}>{value}</button>)}</div>}
      </div>
    })}</nav>
    <button className="kd-collapse" onClick={()=>{search('');collapse(!compact)}} title={compact?'展开导航':'收起导航'}><Icon name="menu"/><span>收起导航</span></button>
  </aside>
}

function Header({state,busy,change,panel,tool,compact}:{state:SystemState,busy:boolean,change:(key:'mode'|'period',value:string)=>void,panel:(tool:Tool)=>void,tool?:Tool,compact:boolean}){
  const period=state.periods.find(p=>p.period===state.current_period)
  return <header className={'kd-header'+(compact?' tight':'')}>
    <div className="kd-account"><b title={state.account_name}>{state.account_name}</b>
      <label><Icon name="calendar" size={13}/><select disabled={busy} aria-label="当前会计期间" value={state.current_period} onChange={e=>change('period',e.target.value)}>
        {state.periods.map(p=><option key={p.period} value={p.period}>{p.period.slice(0,4)}年第{+p.period.slice(5)}期 ({p.period}){p.fin_closed?' · 已结账':p.biz_closed?' · 业务已结账':''}</option>)}
      </select>{(period?.fin_closed||period?.biz_closed)&&<em>{period.fin_closed?'已结账':'业务已结'}</em>}</label>
    </div>
    <div className="kd-switch" role="group" aria-label="引擎模式">
      {(['classic_native','strict_guard'] as EngineMode[]).map((mode,i)=><button key={mode} title={mode} aria-pressed={mode===state.mode} disabled={busy} onClick={()=>change('mode',mode)}>
        {i?<><Icon name="shield" size={15}/>严谨防呆<span>对比模式</span></>:<><i/>100% 经典<span>ERP</span>原样</>}
      </button>)}
    </div>
    <div className="kd-header-tools">{([['diff','compare','双模差异速览','10项'],['snap','clock','时光机快照 / 重置账套',''],['reference','camera','实操界面参考图集','']] as const).map(([id,icon,title,count],i)=>
      <button key={id} disabled={id==='snap'&&busy} title={title} aria-label={title} aria-pressed={id===tool} onClick={()=>panel(id)}><Icon name={icon} size={17}/>
        <span>{title}</span><span>{['双模差异','时光机','参考图集'][i]}</span>{count&&<small>({count})</small>}
      </button>)}</div>
  </header>
}

function TabBar({tabs,current,focus,close,others}:{tabs:Tab[],current:string,focus:(key:string)=>void,close:(key:string)=>void,others:(key:string)=>void}){
  const track=useRef<HTMLDivElement>(null)
  const menu=useRef<HTMLDivElement>(null)
  const [target,setTarget]=useState<string>()
  useEffect(()=>{track.current?.querySelector('.active')?.scrollIntoView({inline:'nearest',block:'nearest'})},[current,tabs])
  useEffect(()=>{
    if(!target)return
    function outside(e:PointerEvent){if(!menu.current?.contains(e.target as Node)) setTarget(undefined)}
    function esc(e:KeyboardEvent){if(e.key==='Escape')setTarget(undefined)}
    document.addEventListener('pointerdown',outside)
    document.addEventListener('keydown',esc)
    return ()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',esc)}
  },[target])
  return <div className="kd-tabs">
    <div ref={track} role="tablist" className="kd-tab-track" onWheel={e=>{if(track.current)track.current.scrollLeft+=e.deltaY}}>
      {tabs.map(t=><div className={'kd-tab'+(current===t.key?' active':'')} key={t.key}
        onContextMenu={e=>{e.preventDefault();setTarget(t.key)}}>
        <button role="tab" aria-selected={current===t.key} title={t.title} onClick={()=>focus(t.key)}>
          {t.kind==='home'&&<Icon name="trace"/>}<span>{t.title}</span>
        </button>
        {t.kind!=='home'&&<button aria-label={'关闭'+t.title} onClick={()=>close(t.key)}><Icon name="close" size={13}/></button>}
      </div>)}
    </div>
    <div ref={menu} className="kd-tab-menu">
      <button className="kd-icon" aria-label="页签操作" title="页签操作" onClick={()=>setTarget(target?undefined:current)}><Icon name="down"/></button>
      {target&&<div><button onClick={()=>{others(target);setTarget(undefined)}}>关闭其他页签</button>
        <button onClick={()=>{others('home');setTarget(undefined)}}>关闭全部页签</button>
        {tabs.map(t=><button key={t.key} onClick={()=>{focus(t.key);setTarget(undefined)}}>{t.title}</button>)}</div>}
    </div>
  </div>
}

class ViewBoundary extends Component<{children:ReactNode},{failed:boolean}>{
  state={failed:false}
  static getDerivedStateFromError(){return {failed:true}}
  render(){return this.state.failed?<div className="empty">当前页面数据加载异常。 <button onClick={()=>this.setState({failed:false})}>重新打开</button></div>:this.props.children}
}
function Page({tab}:{tab:Tab}){
  if(tab.kind==='home')return <Home/>
  if(tab.kind!=='view')return <Bills tab={tab}/>
  return isFinance(tab.page)?<Finance page={tab.page}/>:<Master page={tab.page}/>
}

export default function App(){
  const [book,setBook]=useState(initial)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [revision,increment]=useState(0)
  const [tool,setTool]=useState<Tool>()
  const [compact,setCompact]=useState(false)
  const [notes,updateNotes]=useState<Notice[]>([])
  const [tabs,setTabs]=useState([home])
  const [current,focus]=useState('home')
  const seq=useRef(0)
  const pending=useRef(0)
  const {state}=book
  const ready=!!state.current_period
  const activeTab=tabs.find(t=>t.key===current)??home
  const dismiss=useCallback((id:number)=>updateNotes(xs=>xs.filter(x=>x.id!==id)),[])
  const addNotice=useCallback((notice:Omit<Notice,'id'>)=>{
    const id=++seq.current
    updateNotes(xs=>[...xs.filter(x=>x.text!==notice.text).slice(-2),{id,...notice}])
    window.setTimeout(()=>dismiss(id),notice.kind==='error'?9500:4800)
  },[dismiss])
  const notify=useCallback<Workspace['notify']>((msg,kind=msg instanceof Error?'error':'info')=>{
    const e=msg instanceof ApiError?msg:undefined
    const title=kind==='error'?((e?.mode||state.mode)==='strict_guard'?'严谨防呆门禁拦截':'经典原生模式提示')+(e?.guard_id?' · '+e.guard_id:''):undefined
    addNotice({kind,title,text:msg instanceof Error?msg.message:String(msg)})
  },[state.mode,addNotice])

  const load=useCallback(async (known?:SystemState)=>{
    const request=++pending.current
    try{
      const [state,master,meta]=await Promise.all([known??api<SystemState>('/system/state'),api<MasterBootstrap>('/master/bootstrap'),api('/bills/meta')])
      if(request!==pending.current)return
      setBook({state,master,meta:items(meta,'types','bill_types')})
      setError('')
      increment(r=>r+1)
    } catch(err){
      if(request===pending.current)setError(err instanceof Error?err.message:'本机账套连接失败')
    }
  },[])
  const refresh=useCallback(()=>{void load()},[load])
  useEffect(refresh,[refresh])
  useEffect(()=>{
    if(!error)return
    const timer=setTimeout(refresh,6000)
    return ()=>clearTimeout(timer)
  },[error,refresh,revision])
  async function change(key:'mode'|'period',value:string){
    if(busy||value===(key==='mode'?state.mode:state.current_period))return
    setBusy(true)
    try{
      const next=await api<SystemState>('/system/'+key,'POST',{[key]:value})
      setBook(old=>({...old,state:next}))
      await load(next)
      notify(key==='period'?'已切换至 '+value:next.mode==='strict_guard'?'已切换至严谨防呆对比模式':'已切换至经典 ERP 原生模式','success')
    } catch(err){notify(err)}
    finally{setBusy(false)}
  }
  const activate=(next:Tab)=>{
    const found=tabs.find(t=>t.key===next.key)
    if(found && (next.kind==='bill'||next.kind==='trace')){
      addNotice({text:'「'+found.title+'」已在工作台打开',kind:'info',jump:()=>focus(next.key)})
    }
    setTabs(old=>old.some(t=>t.key===next.key)
      ? next.filter===undefined?old:old.map(t=>t.key===next.key?next:t)
      : [...old,next])
    focus(next.key)
  }
  const open:Workspace['open']=(page,filter)=>{
    if(page==='home'){focus('home');return}
    if(!(page in labels))return notify('当前账套未提供此功能：'+page)
    activate({page,key:page,title:labels[page],kind:isBill(page)?'list':'view',filter})
  }
  const bill:Workspace['bill']=(page,id,draft)=>{
    const name=labels[page]||page
    activate({kind:'bill',page,id,draft,key:id?'bill:'+id:'new:'+(++seq.current),title:id?name+' · '+(draft?.bill_no||'#'+id):name+(draft?.src_bill_no?' · 下推':' · 新增')})
    if(id&&!draft?.bill_no && !tabs.some(t=>t.key==='bill:'+id)) {
      api('/bills/'+id).then(v=>setTabs(old=>old.map(t=>t.key==='bill:'+id?{...t,title:name+' · '+v.bill_no}:t))).catch(()=>{})
    }
  }
  const trace:Workspace['trace']=(page,id,no)=>activate({kind:'trace',key:'trace:'+id,page,id,title:'全流程跟踪 · '+no})
  const close=(key:string)=>{
    if(key==='home')return
    if(key===current)focus(tabs[tabs.findIndex(t=>t.key===key)-1]?.key??'home')
    setTabs(old=>old.filter(t=>t.key!==key))
  }
  const saved:Workspace['saved']=(key,detail)=>{
    const id=detail.id, newKey='bill:'+id
    setTabs(old=>old.map(t=>t.key===key?{...t,key:newKey,id,draft:undefined,title:labels[detail.bill_type]+' · '+detail.bill_no}:t))
    focus(v=>v===key?newKey:v)
  }
  const others=(key:string)=>{
    setTabs(old=>old.filter(t=>t.kind==='home'||t.key===key))
    focus(key)
  }
  const onReplace=(next:SystemState)=>{
    others('home');setTool(undefined);setBook(initial);void load(next)
  }
  const ctx:Workspace={...book,tab:activeTab,active:true,notify,revision,refresh,open,bill,trace,close,saved}
  return <AppContext.Provider value={ctx}>
    <div className={'kd-app '+state.mode}>
      <Sidebar current={activeTab.page} open={open} compact={compact} collapse={setCompact}/>
      <main className="kd-main">
        <Header state={state} busy={!ready||busy} change={change} tool={tool} panel={t=>setTool(v=>v===t?undefined:t)} compact={tool==='reference'}/>
        <TabBar tabs={tabs} current={activeTab.key} focus={focus} close={close} others={others}/>
        <div className="kd-content">
          <div className="kd-stage">
            <DifferenceStrip more={()=>setTool('diff')}/>
            {error&&<div className="kd-disconnected"><Icon name="warning"/>账套服务未连接　{error} <button className="link" onClick={refresh}>重新连接</button></div>}
            <div className="kd-viewport">
              {tabs.map(tab=><Activity key={tab.key} mode={activeTab.key===tab.key?'visible':'hidden'}>
                <AppContext.Provider value={{...ctx,tab,active:activeTab.key===tab.key}}>
                  <div className="kd-page"><ViewBoundary>{ready||tab.kind==='home'?<Page tab={tab}/>:<div className="empty">{error?'请在连接本机账套后查看'+tab.title:'正在读取账套…'}</div>}</ViewBoundary></div>
                </AppContext.Provider>
              </Activity>)}
            </div>
          </div>
          {tool==='reference'&&<References onClose={()=>setTool(undefined)}/>}
        </div>
      </main>
      {tool==='diff'&&<Differences onClose={()=>setTool(undefined)}/>}
      {tool==='snap'&&<Snapshots onClose={()=>setTool(undefined)} onReplace={onReplace}/>}
      <Notifications notes={notes} dismiss={dismiss}/>
    </div>
  </AppContext.Provider>
}
