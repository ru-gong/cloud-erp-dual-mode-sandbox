import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { WarehouseItem } from './types/api'

export const warehouseTypes: Record<WarehouseItem['wh_type'], string> = {
  normal: '普通仓', quarantine: '待检仓', scrap: '报废仓', non_cost_oem: '客供仓（不计成本）'
}
export const num = (v?: number | null, min = 0, max = 6) =>
  v == null || !Number.isFinite(Number(v)) ? '—' :
    Number(v).toLocaleString('zh-CN', { minimumFractionDigits: min, maximumFractionDigits: max })
export const price = (v?: number | null) => num(v, 2, 6)
export const percent = (v?: number | null) => v == null ? '—' : num(v * 100, 0, 4) + '%'
export function WhTag({ type }: { type: string }) {
  return <span className={'md-tag md-' + type}>{warehouseTypes[type as WarehouseItem['wh_type']] ?? type}</span>
}

export function Grid({ titles, children, foot, count, loading, empty, className = '' }: {
  titles: ReactNode[], children: ReactNode, foot?: ReactNode, count: number, loading?: boolean, empty?: ReactNode, className?: string
}) {
  return <div className={'md-grid ' + className}><table>
    <thead><tr>{titles.map((t, i) => <th key={i}>{t}</th>)}</tr></thead>
    <tbody>{!count ? <tr><td className="md-empty" colSpan={titles.length}>{loading ? '读取中…' : empty ?? '暂无符合条件的数据'}</td></tr> : children}</tbody>
    {foot && count > 0 ? <tfoot>{foot}</tfoot> : null}
  </table></div>
}

export function FilterSelect({ value, list, label, onChange, required = false }: {
  value?: number | null, list: { id: number, number: string, name: string }[], label: string,
  onChange: (v: number) => void, required?: boolean
}) {
  return <select aria-label={label} required={required} value={value || ''} onChange={e => onChange(Number(e.target.value))}>
    <option value="">{label}</option>
    {list.map(m => <option key={m.id} value={m.id}>{m.number}　{m.name}</option>)}
  </select>
}

export function QtyInput({ value, onChange, label, min = 0, max, factor = 1, required = true, integer = false }: {
  value?: number | null, onChange: (value: number) => void, label: string, min?: number, max?: number, factor?: number, required?: boolean, integer?: boolean
}) {
  // Keep the raw string while editing, e.g. "0.0", so linked calculations do not move the caret.
  const ref = useRef<HTMLInputElement>(null)
  const toText = (n?: number | null) => n == null ? '' : String(+Number(n * factor).toFixed(10))
  const [text, setText] = useState(toText(value))
  useEffect(() => {
    if (document.activeElement !== ref.current || Number(text) / factor !== value) setText(toText(value))
  }, [value, factor])
  return <input type="number" ref={ref} aria-label={label} min={min} max={max} required={required} step={integer ? 1 : 'any'}
    value={text} onChange={e => { setText(e.target.value); onChange(Number(e.target.value) / factor) }}
    onBlur={() => { if (text !== '') setText(toText(value)) }} />
}

export function SelectAll({ ids, value, onChange }: { ids: number[], value: number[], onChange: (v: number[]) => void }) {
  const ref = useRef<HTMLInputElement>(null)
  const count = ids.filter(id => value.includes(id)).length
  useEffect(() => { if (ref.current) ref.current.indeterminate = count > 0 && count < ids.length }, [count, ids.length])
  return <input type="checkbox" aria-label="全选" ref={ref} disabled={!ids.length} checked={!!ids.length && count === ids.length}
    onChange={e => onChange(e.target.checked ? ids : [])} />
}

export function toggleRow(ids: number[], id: number) {
  return ids.includes(id) ? ids.filter(v => v !== id) : [...ids, id]
}
