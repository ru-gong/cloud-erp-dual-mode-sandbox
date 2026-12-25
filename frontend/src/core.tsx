import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Icon } from './Icons'
import type { SystemState, MasterBootstrap, BillDetailDto, BillTypeMeta, EngineMode } from './types/api'
export { Icon }

export interface Tab {
  key: string
  page: string
  title: string
  kind: 'home'|'list'|'bill'|'trace'|'view'
  id?: number
  draft?: Partial<BillDetailDto>
  filter?: string
}
export interface Workspace {
  state: SystemState
  master: MasterBootstrap
  meta: BillTypeMeta[]
  revision: number
  active: boolean
  tab: Tab
  refresh(): void
  notify(message: unknown, kind?: 'success'|'info'|'error'): void
  open(page: string, filter?: string): void
  bill(type: string, id?: number, draft?: Partial<BillDetailDto>): void
  trace(type: string, id: number, no: string): void
  close(key: string): void
  saved(key: string, detail: BillDetailDto): void
}
export const AppContext = createContext<Workspace | null>(null)
export function useApp() {
  const value = useContext(AppContext)
  if(!value) throw Error('请在工作台内打开此页面')
  return value
}

export class ApiError extends Error {
  guard_id?: string
  mode?: EngineMode
  options: any[]
  code?: string
  status: number
  constructor(status:number, body:any) {
    const detail=body?.detail ?? body?.ShowNotificationMsg ?? body?.message
    const obj=detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : body
    super(Array.isArray(detail) ? detail.map(x=>[x.loc?.join('.'), x.msg].filter(Boolean).join(' ')).join('，')
      : typeof detail==='string' ? detail : obj?.detail || obj?.ShowNotificationMsg || obj?.message || '请求失败（HTTP '+status+'）')
    this.status=status
    this.name='ApiError'
    this.guard_id=obj?.guard_id
    this.mode=obj?.mode
    this.code=obj?.code
    this.options=obj?.options ?? []
  }
}

export async function api<T=any>(path:string, method='GET', body?:unknown, signal?:AbortSignal):Promise<T>{
  const url=path.startsWith('/api/')?path:'/api/'+path.replace(/^\//,'')
  let res: Response
  try {
    res=await fetch(url,{method,signal,cache:'no-store', ...body===undefined?{}:{
      headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
    }})
  } catch(err) {
    if(signal?.aborted) throw err
    throw new ApiError(0,{detail:'无法连接本机账套服务，请检查 8890 端口后重试。'})
  }
  const raw=await res.text()
  let value
  try { value=raw ? JSON.parse(raw) : undefined }
  catch { throw new ApiError(res.status,{detail:'账套接口未返回 JSON，请检查本机服务（'+url.split('?')[0]+'）。'}) }
  if(!res.ok || value?.ShowNotificationMsg) throw new ApiError(res.status,value)
  return value as T
}

export function items<T=any>(data:any, ...keys:string[]):T[]{
  if(Array.isArray(data)) return data
  for(const key of [...keys,'items','rows','data','results']) if(Array.isArray(data?.[key])) return data[key]
  return []
}
const currency=new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})
const quantity=new Intl.NumberFormat('zh-CN',{maximumFractionDigits:6})
export const money=(v:any)=>currency.format(Number(v)||0)
export const num=(v:any)=>quantity.format(Number(v)||0)

export function useData<T=any>(path:string|null) {
  const {revision,notify,active}=useApp()
  const [seq,setSeq]=useState(0)
  const reload=useCallback(()=>setSeq(x=>x+1),[])
  const [result,setResult]=useState<{path:string|null,data?:T,error?:string,loading:boolean}>({path,loading:!!path})
  useEffect(()=>{
    if(!path || !active) return
    const abort=new AbortController()
    setResult(r=>({path,data:r.path===path?r.data:undefined,loading:true}))
    api<T>(path,'GET',undefined,abort.signal).then(data=>{
      if(!abort.signal.aborted) setResult({path,data,loading:false})
    }).catch(err=>{
      if(!abort.signal.aborted) {
        setResult({path,error:err.message,loading:false})
        notify(err)
      }
    })
    return ()=>abort.abort()
  },[path,revision,seq,active,notify])
  return {data:path && result.path===path?result.data:undefined, loading:!!path && (result.path!==path || result.loading),error:result.path===path?result.error:undefined,reload}
}

interface OverlayProps {
  title: ReactNode
  children: ReactNode
  onClose(): void
  footer?: ReactNode
  width?: number
  className?: string
}
function Overlay({title,children,onClose,footer,width,className='',drawer}:OverlayProps & {drawer?:boolean}){
  const ref=useRef<HTMLDialogElement>(null)
  const label=useId()
  useEffect(()=>{
    const d=ref.current!
    d.showModal()
    return ()=>d.close()
  },[])
  return <dialog ref={ref} className={'kd-dialog '+(drawer?'kd-drawer ':'')+className} style={{width:width ?? (drawer?465:600)}} aria-labelledby={label}
    onCancel={e=>{e.preventDefault();onClose()}} onClick={e=>{
      if(e.target===ref.current && ref.current) {
        const b=ref.current.getBoundingClientRect()
        if(e.clientX<b.left || e.clientX>b.right || e.clientY<b.top || e.clientY>b.bottom) onClose()
      }
    }}>
    <header className="kd-dialog-title"><div id={label}>{title}</div><button aria-label="关闭弹窗" className="kd-icon" onClick={onClose}><Icon name="close" size={18}/></button></header>
    <div className="kd-dialog-body">{children}</div>
    {footer!=null && <footer className="kd-dialog-footer">{footer}</footer>}
  </dialog>
}
export function Modal(props:OverlayProps){return <Overlay {...props}/>}
export function Drawer(props:OverlayProps){return <Overlay {...props} drawer/>}
