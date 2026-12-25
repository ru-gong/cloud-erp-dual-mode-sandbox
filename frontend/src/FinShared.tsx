import { useRef, useState, type ReactNode } from 'react'
import { api, money, useApp } from './core'
import type { BillDetailDto } from './types/api'

export function Amount({ value, sign = false }: { value?: number | string | null, sign?: boolean }) {
  if (value == null || value === '') return <>—</>
  return <span className={Number(value) < 0 ? 'fin-alert' : ''}>
    {sign && Number(value) > 0 ? '+' : ''}{money(value)}
  </span>
}

export function BillLink({ id, no, type }: {id?: number | null, no?: string | null, type?: string}) {
  const {bill, notify} = useApp()
  if (!id) return <>{no || '—'}</>
  const view = async () => {
    try {
      const actual = type || (await api<BillDetailDto>('/bills/' + id)).bill_type
      bill(actual, id)
    } catch (err) { notify(err) }
  }
  return <button className="link" onClick={view}>{no || '查看单据'}</button>
}

export function Grid({ columns, empty, loading, error, children, footer, className = '' }: {
  columns:string[], empty?:string | false, loading?:boolean, error?:string, children?:ReactNode, footer?:ReactNode, className?:string
}) {
  const fallback = loading ? '正在读取…' : error || empty
  return <div className={'fin-grid ' + className}>
    <table><thead><tr>{columns.map((column, i) => <th key={i} className={column.startsWith('>') ? 'fin-num' : ''}>
      {column.replace(/^>/,'')}</th>)}</tr></thead>
      <tbody>{fallback ? <tr><td colSpan={columns.length} className="fin-empty">{fallback}</td></tr> : children}</tbody>
      {!fallback && footer && <tfoot>{footer}</tfoot>}
    </table>
  </div>
}

export function useOperation() {
  const {notify, refresh} = useApp()
  const [busy, setBusy] = useState(false)
  const inProgress = useRef(false)
  async function run(execute: () => Promise<void>, success?: string) {
    if (inProgress.current) return
    setBusy(true)
    inProgress.current = true
    try {
      await execute()
      if (success) {
        notify(success, 'success')
        refresh()
      }
    } catch (err) { notify(err) }
    finally { setBusy(false); inProgress.current = false }
  }
  return { busy, run }
}

export function periodLabel(period: string) { return period.replace('-', '年') + '期' }

export function ReportTitle({ title }: { title:string }) {
  const {state} = useApp()
  return <div className="fin-gl"><h2>{title}</h2><div>
    <span>{state.account_name}</span><span>{periodLabel(state.current_period)}</span><span>单位　元</span>
  </div></div>
}

export type Basis = { gl_2202: number, invoiced_ap: number, full_estimated_ap: number, unbilled_estimate_gap: number }

export function BasisBridge({ values }: { values: Partial<Basis> }) {
  const {gl_2202: gl, invoiced_ap: inv, full_estimated_ap: full, unbilled_estimate_gap: gap} = values
  return <>
    <div className="fin-kpis">
      <div>总账应付 · 2202<b><Amount value={gl}/></b></div>
      <div>已开票应付<b><Amount value={inv}/></b></div>
      <div>含未开票暂估全口径<b><Amount value={full}/></b></div>
      <div>未开票暂估<b><Amount value={gap}/></b></div>
    </div>
    {gl != null && full != null && inv != null && <div className="fin-note">
      总账与已开票应付相差 <b>{money(gl-inv)}</b> 元，扣除未开票暂估影响后，总账与全口径差额为 <b className={Math.abs(gl-full)>=0.005 ? 'fin-alert' : 'fin-good'}>{money(gl-full)}</b> 元。
    </div>}
  </>
}
