import { useState, useEffect, useRef, type FormEvent } from 'react'
import { Modal, api, useApp } from './core'
import { FilterSelect, Grid, QtyInput, WhTag, warehouseTypes, price, percent } from './MasterWidgets'
import type { MasterBootstrap, SysParamItem } from './types/api'

type Page = 'materials' | 'warehouses' | 'suppliers' | 'customers' | 'prices'
type Input = string | number | boolean | null
type Row = Record<string, Input>
type Kind = 'number' | 'days' | 'money' | 'rate' | 'text' | 'check' | 'unit' | 'warehouses' | 'suppliers' | 'customers' | 'materials' | Record<string, string>
type Field = [key: string, name: string, kind?: Kind, init?: Input, required?: boolean]

const names = { materials: '商品', warehouses: '仓库', suppliers: '供应商', customers: '客户', prices: '供应商价格方案' }
const identity: Field[] = [['number', '编码', 'text', '', true], ['name', '名称', 'text', '', true]]
const tax: Field = ['tax_rate', '税率 (%)', 'rate', 0.13]
const credit: Field = ['credit_limit', '信用额度', 'money']
const days: Field = ['lead_time_days', '提前期 (天)', 'days']
const fields: Record<Page, Field[]> = {
  materials: [...identity, ['model', '规格型号'], ['category', '商品类别'], ['base_unit', '基本单位', 'unit', '件', true],
    ['aux_unit', '辅助单位', 'unit'], ['conversion_rate', '换算率', 'number', 1], ['default_wh_id', '默认仓库', 'warehouses'],
    ['default_supplier_id', '默认供应商', 'suppliers'], ['cost_method', '计价方式', { moving_average:'移动平均法' }, 'moving_average'], tax,
    ['purchase_price', '采购单价', 'money'], ['max_purchase_price', '最高采购价', 'money'], ['ref_cost', '参考成本', 'money'],
    ['outsource_price', '委外加工费', 'money'], ['sale_price', '销售单价', 'money'], ['moq', '最小起订量', 'number', 1],
    days, ['min_stock', '最低库存', 'number'], ['safe_stock', '安全库存', 'number'], ['max_stock', '最高库存', 'number'],
    ['kf_days', '保质期 (天)', 'days'], ['backflush_wh_id', '倒冲仓库', 'warehouses'],
    ['is_purchase', '允许采购', 'check', true], ['is_sale', '允许销售', 'check', true], ['is_produce', '允许自制', 'check'],
    ['is_outsource', '允许委外', 'check'], ['is_key_piece', '关键件', 'check'], ['is_backflushed', '倒冲领料', 'check'],
    ['round_issue_up', '投料自动取整', 'check'], ['is_ecn_controlled', '工程变更受控', 'check'],
    ['is_serial', '序列号管理', 'check'], ['is_batch', '批次管理', 'check'], ['is_kf_period', '保质期管理', 'check'], ['iqc_exempt', '来料免检', 'check']],
  warehouses: [...identity, ['wh_type', '仓库类型', warehouseTypes, 'normal', true], ['status', '状态', { active:'启用', inactive:'停用' }, 'active'],
    ['is_allow_neg', '允许负库存', 'check'], ['is_costed', '核算成本', 'check', true]],
  suppliers: [...identity, ['settle_supplier_id', '结算供应商', 'suppliers'], tax, ['invoice_type', '发票类型', 'text', '专票'],
    credit, ['auto_offset_prepay', '自动抵扣预付', 'check']],
  customers: [...identity, ['settle_customer_id', '结算客户', 'customers'], tax, credit, ['auto_offset_advance', '自动抵扣预收', 'check']],
  prices: [['supplier_id', '供应商', 'suppliers', null, true], ['material_id', '商品', 'materials', null, true],
    ['min_qty', '阶梯起订量', 'number', 1], ['price_excl', '未税单价', 'money'], tax, ['tax_price', '含税单价', 'money'],
    days, ['remark', '备注'], ['is_special_deal', '特采价', 'check']]
}

function lookup(kind: Kind | undefined, master: MasterBootstrap) {
  if (kind === 'suppliers' || kind === 'customers' || kind === 'warehouses' || kind === 'materials') return master[kind]
}

function newRow(page: Page): Row {
  return Object.fromEntries(fields[page].map(([key, , kind, init]) => [key, init !== undefined ? init :
    kind === 'check' ? false : kind === 'unit' || kind == null || kind === 'text' ? '' : key.endsWith('_id') ? null : 0]))
}

function RecordEditor({ page, record, close }: {page: Page, record: Row, close: () => void}) {
  const { master, refresh, notify } = useApp()
  const [row, set] = useState<Row>(record)
  const [saving, busy] = useState(false)
  const route = page === 'prices' ? 'supplier-prices' : page
  const change = (key: string, value: Input) => {
    const next = { ...row, [key]: value }
    if (page === 'prices') {
      if (key === 'supplier_id') next.tax_rate = master.suppliers.find(s => s.id === value)?.tax_rate ?? row.tax_rate
      if (key === 'tax_price') next.price_excl = +(Number(value) / (1 + Number(next.tax_rate))).toFixed(6)
      if (key === 'tax_rate' || key === 'price_excl' || key === 'supplier_id') next.tax_price = +(Number(next.price_excl) * (1 + Number(next.tax_rate))).toFixed(6)
    }
    if (key === 'wh_type') next.is_costed = value !== 'non_cost_oem'
    set(next)
  }
  async function save(e: FormEvent) {
    e.preventDefault()
    if (saving) return
    const put = page !== 'prices' && row.id
    const body = Object.fromEntries(fields[page].map(([k]) => [k, typeof row[k] === 'string' ? row[k].trim() : row[k]]))
    if (fields[page].some(([k,,,,required]) => required && !body[k])) return notify('请填写所有必填字段', 'error')
    busy(true)
    try {
      await api('/master/' + route + (put ? '/' + row.id : ''), put ? 'PUT' : 'POST', row.id ? { ...body, id: row.id } : body)
      notify(names[page] + '已保存', 'success')
      close()
      refresh()
    } catch (e) { notify(e) } finally { busy(false) }
  }
  function editor([key, label, kind, , required]: Field) {
    const options = lookup(kind, master)
    const val = row[key]
    const update = (v: Input) => change(key, v)
    if (kind === 'check') return <label key={key} className="md-check"><input type="checkbox" checked={!!val} disabled={key==='is_costed' && row.wh_type==='non_cost_oem'} onChange={e => update(e.target.checked)} />{label}</label>
    const text = String(val ?? '')
    return <label key={key}><span>{required && <b>*</b>}{label}</span>
      {options ? <FilterSelect list={options} value={Number(val)} label={'请选择' + label} onChange={id => update(id || null)} required={required} />
        : typeof kind === 'object' ? <select value={text} onChange={e => update(e.target.value)}>
          {!kind[text] && <option value={text}>{text}</option>}{Object.entries(kind).map(([k,v]) => <option key={k} value={k}>{v}</option>)}</select>
        : !kind || kind === 'text' || kind === 'unit' ? <input required={required} list={kind === 'unit' ? 'md-uoms' : undefined} value={text} onChange={e => update(e.target.value)} />
        : <QtyInput value={Number(val)} label={label} onChange={update} factor={kind === 'rate' ? 100 : 1} integer={kind === 'days'} max={kind === 'rate' ? 100 : undefined} />}
    </label>
  }
  const formId = 'master-edit-' + page
  return <Modal title={(row.id ? '修改' : '新增') + names[page]} onClose={close} width={page === 'materials' ? 920 : 740}
    footer={<><button onClick={close}>取消</button><button className="primary" type="submit" form={formId} disabled={saving}>保存</button></>}>
    <form id={formId} className="md-editor" onSubmit={save}>
      <div className={'md-fields ' + (page === 'materials' ? 'md-wide' : '')}>{fields[page].filter(f => f[2] !== 'check').map(editor)}</div>
      <div className="md-checks">{fields[page].filter(f => f[2] === 'check').map(editor)}</div>
      {page === 'materials' && <datalist id="md-uoms">{master.uoms.map(u => <option key={u.id} value={u.name} />)}</datalist>}
    </form>
  </Modal>
}

export function MasterDataView({ page }: {page: Page}) {
  const { master, tab, refresh, open } = useApp()
  const [keyword, search] = useState(tab.filter || '')
  const prior = useRef(tab.filter)
  useEffect(() => {
    if (prior.current !== tab.filter) search(tab.filter || '')
    prior.current = tab.filter
  },[tab.filter])
  const [edit, setEdit] = useState<Row>()
  const data = master[page === 'prices' ? 'supplier_prices' : page] as unknown as Row[]
  const cols = [...fields[page]]
  if (page === 'suppliers') cols.push(['ap_balance', '应付余额', 'money'])
  if (page === 'customers') cols.push(['ar_balance', '应收余额', 'money'])
  function display([key,,kind]: Field, row: Row) {
    const value = row[key]
    if (value == null || value === '') return '—'
    const opt = lookup(kind, master)?.find(r => r.id === value)
    if (opt) return opt.number + ' ' + opt.name
    if (kind === 'check') return value ? '是' : '否'
    if (kind === 'money') return price(+value)
    if (kind === 'rate') return percent(+value)
    if (typeof kind === 'object') return kind[String(value)] || String(value)
    return String(value)
  }
  const rows = data.filter(row => !keyword.trim() || cols.some(col => display(col, row).toLowerCase().includes(keyword.trim().toLowerCase())))
  return <>
    <div className="toolbar">
      <input type="search" placeholder={'搜索' + names[page] + '编码、名称或属性'} value={keyword} onChange={e => search(e.target.value)} />
      <span className="muted">共 {rows.length} 条</span>
      <div className="spacer" />
      {page === 'materials' && <button className="link" onClick={() => open('boms')}>BOM 版本管理</button>}
      {page === 'suppliers' && <button className="link" onClick={() => open('prices')}>供应商价格方案</button>}
      <button className="green" onClick={() => setEdit(newRow(page))}>＋ 新增</button>
      <button onClick={refresh}>刷新</button>
    </div>
    <Grid className="md-full md-master-list" titles={['序号', ...cols.map(f => f[1].replace(' (%)',''))]} count={rows.length}>
      {rows.map((r, i) => <tr key={Number(r.id)} onDoubleClick={() => setEdit(r)}>
        <td>{i+1}</td>{cols.map((c,j) => <td key={c[0]} className={c[2] === 'money' || c[2] === 'number' ? 'right' : ''}>
          {j === 0 ? <button className="link" title="编辑" onClick={() => setEdit(r)}>{display(c,r)}</button>
          : c[0] === 'wh_type' ? <WhTag type={String(r.wh_type)} />
          : c[2] === 'check' ? <span className={r[c[0]] ? 'md-yes' : 'muted'}>{display(c,r)}</span> : display(c,r)}
        </td>)}</tr>)}
    </Grid>
    {edit && <RecordEditor page={page} record={edit} close={() => setEdit(undefined)} />}
  </>
}

export function Parameters() {
  const { state, refresh, notify } = useApp()
  const [updates, set] = useState<Record<string, SysParamItem['value']>>({})
  const [busy, saving] = useState(false)
  const [confirm, ask] = useState(false)
  const changes = state.params.filter(p => p.param_key in updates && updates[p.param_key] !== p.value)
  const irreversible = changes.filter(p => p.irreversible_once_enabled && updates[p.param_key])
  async function submit() {
    if (busy) return
    saving(true)
    try {
      await api('/system/params', 'PUT', { updates: Object.fromEntries(changes.map(p => [p.param_key, updates[p.param_key]])) })
      set({}); ask(false); refresh(); notify('系统参数已保存', 'success')
    } catch(e) { notify(e) } finally { saving(false) }
  }
  return <>
    <div className="toolbar"><strong>系统参数设置</strong><span className="muted">已修改 {changes.length} 项</span><div className="spacer"/>
      <button disabled={!changes.length || busy} onClick={() => set({})}>放弃修改</button>
      <button className="primary" disabled={!changes.length || busy} onClick={() => irreversible.length ? ask(true) : submit()}>保存设置</button>
    </div>
    <div className="md-params">{Array.from(new Set(state.params.map(p => p.group))).map(group => <section key={group}><h3>{group}</h3>
      {state.params.filter(p => p.group === group).map(p => {
        const value = updates[p.param_key] ?? p.value
        const locked = p.irreversible_once_enabled && !!p.value
        const update = (v: SysParamItem['value']) => set({ ...updates, [p.param_key]: v })
        return <div key={p.param_key}><div><strong>{p.name}</strong><small>{p.param_key}</small></div>
          {typeof p.value === 'boolean' ? <button role="switch" aria-label={p.name} aria-checked={!!value} className="md-switch" disabled={locked} onClick={() => update(!value)} />
            : <input type={typeof p.value === 'number' ? 'number' : 'text'} aria-label={p.name} disabled={locked} value={String(value)} onChange={e => update(typeof p.value === 'number' ? Number(e.target.value) : e.target.value)} />}
          <div>{p.description}{p.irreversible_once_enabled && <small className="md-warn">{locked ? '已锁定，无法关闭' : '启用后不可关闭'}</small>}</div>
        </div>
      })}</section>)}</div>
    {confirm && <Modal title="确认启用不可逆参数" onClose={() => ask(false)} footer={<><button onClick={() => ask(false)}>取消</button>
      <button className="primary" disabled={busy} onClick={submit}>确认启用</button></>}>
      <div className="pad">{irreversible.map(p => p.name).join('、')} 启用后将锁定。建议先保存账套快照。</div>
    </Modal>}
  </>
}
