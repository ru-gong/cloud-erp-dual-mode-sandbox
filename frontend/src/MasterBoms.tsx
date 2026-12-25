import { useState, type FormEvent } from 'react'
import { Modal, useApp, useData, api } from './core'
import type { BomItem, BomLineItem } from './types/api'
import { FilterSelect, Grid, QtyInput, num, percent } from './MasterWidgets'

const issueMethods = { direct:'直接领料', backflush:'倒冲领料', no_issue:'不发料' }
const diffNames = { added:'新增', removed:'删除', changed:'变更', unchanged:'相同' }
type Difference = {
  child_number: string, child_name: string, status: keyof typeof diffNames
  left?: BomLineItem, right?: BomLineItem, changed_fields: (keyof BomLineItem)[]
}
const blankLine = (): BomLineItem => ({
  seq:1, child_material_id:0, unit_qty:1, numerator:1, denominator:1, scrap_rate:0,
  fixed_loss:0, position_no:'', issue_pattern:'direct', is_key_piece:false
})

function consumption(strict: boolean, base: number, loss: number, fixed: number, up = false) {
  if (loss < 0 || (!strict && loss >= 1)) return '损耗率越界'
  const quantity = strict ? base * (1 + loss) + fixed : base / (1 - loss)
  return num(up ? Math.ceil(+quantity.toFixed(10)) : quantity, 0, 10)
}

function ScrapCalculator() {
  const { state } = useApp()
  const [base, setBase] = useState(20)
  const [loss, setLoss] = useState(.17)
  const [fixed, setFixed] = useState(0)
  return <section className="md-calc">
    <div className="toolbar"><strong>M-03　损耗试算</strong>
      <label>标准用量 <QtyInput value={base} onChange={setBase} label="标准用量"/></label>
      <label>损耗率 <QtyInput value={loss} onChange={setLoss} label="损耗率" factor={100} /> %</label>
      <button onClick={() => setLoss(.17)}>17%</button><button onClick={() => setLoss(1)}>100%</button>
      <label>固定损耗 <QtyInput value={fixed} onChange={setFixed} label="固定损耗"/></label><span className="muted">按公式试算，未取整</span>
    </div>
    <div className="md-equations">
      <div className={state.mode === 'classic_native' ? 'is-native' : ''}>经典原版　{num(base)} ÷ (1 − {percent(loss)}) =
        <strong className={loss >= 1 ? 'danger' : ''}>{consumption(false,base,loss,fixed)}</strong></div>
      <div className={state.mode === 'strict_guard' ? 'is-strict' : ''}>严谨防呆　{num(base)} × (1 + {percent(loss)}) + {num(fixed)} =
        <strong>{consumption(true,base,loss,fixed)}</strong></div>
    </div>
  </section>
}

function BomEditor({ start, close, saved }: { start: BomItem, close: () => void, saved: (b: BomItem) => void }) {
  const { state, master, notify, refresh, open } = useApp()
  const [draft, set] = useState(start)
  const [busy, saving] = useState(false)
  const controlled = draft.audit_status === 'audited' && master.materials.find(m => m.id === start.parent_material_id)?.is_ecn_controlled
  function patch(i: number, change: Partial<BomLineItem>) {
    set({ ...draft, lines:draft.lines.map((line,j) => {
      if (i !== j) return line
      const item = { ...line, ...change }
      if (change.numerator != null || change.denominator != null) item.unit_qty = item.denominator ? item.numerator / item.denominator : 0
      if (change.unit_qty != null) item.numerator = item.unit_qty * item.denominator
      return item
    }) })
  }
  function chooseParent(id: number) {
    const version = Math.max(0, ...master.boms.filter(b => b.parent_material_id === id).map(b => b.sys_version)) + 1
    set({ ...draft, parent_material_id:id, sys_version:version, version_label:'V' + version + '.0' })
  }
  async function save(e: FormEvent) {
    e.preventDefault()
    if (!draft.lines.length || busy) return
    saving(true)
    const lines = draft.lines.map((l,i) => ({ ...l, seq:i+1 }))
    try {
      const row = await api<BomItem>('/master/boms' + (draft.id ? '/' + draft.id : ''), draft.id ? 'PUT' : 'POST', { ...draft, lines })
      notify('BOM 已保存，审核后生效', 'success')
      refresh()
      saved(row)
    } catch (e) { notify(e) } finally { saving(false) }
  }
  return <Modal title={draft.id ? 'BOM　' + draft.bom_number : '新增 BOM 版本'} width={1140} onClose={close}
    footer={<><button onClick={close}>{controlled ? '关闭' : '取消'}</button>
      {controlled ? <button className="primary" onClick={() => { close(); open('ecn') }}>工程变更</button> :
        <button className="primary" type="submit" form="md-bom-form" disabled={busy || !draft.lines.length}>保存</button>}</>}>
    {controlled && <div className="md-note">此母件受工程变更控制，请通过工程变更单升级已审核版本。</div>}
    <form id="md-bom-form" className="md-editor" onSubmit={save}>
      <fieldset disabled={controlled}><div className="md-fields md-wide">
        <label><span><b>*</b>母件</span><FilterSelect list={master.materials} onChange={chooseParent} value={draft.parent_material_id} label="请选择母件" required/></label>
        <label><span><b>*</b>BOM 编码</span><input required value={draft.bom_number} onChange={e => set({...draft, bom_number:e.target.value})} /></label>
        <label><span><b>*</b>版本号</span><input required value={draft.version_label} onChange={e => set({...draft, version_label:e.target.value})} /></label>
        <label><span>系统版本</span><QtyInput value={draft.sys_version} onChange={sys_version => set({...draft, sys_version})} min={1} integer label="系统版本"/></label>
        <label><span>良率 (%)</span><QtyInput value={draft.yield_rate} onChange={yield_rate => set({...draft, yield_rate})} factor={100} min={0.001} max={100} label="良率"/></label>
        <label><span>备注</span><input value={draft.remark || ''} onChange={e => set({...draft,remark:e.target.value})}/></label>
        <label className="md-check"><input type="checkbox" checked={draft.is_default} onChange={e => set({...draft,is_default:e.target.checked})}/>审核后设为默认版本</label>
      </div>
      <div className="toolbar"><strong>子件明细</strong><button type="button" className="link" onClick={() => set({...draft,lines:[...draft.lines, blankLine()]})}>＋ 增行</button>
        <span className="muted">标准用量 = 分子 ÷ 分母，计划用量按当前模式与子件取整设置预览</span></div>
      <Grid className="md-lines" count={draft.lines.length} titles={['序号','子件编码 / 名称','分子','分母','标准用量','损耗率 (%)','固定损耗','计划用量','位号','发料方式','发料仓库','关键件','操作']}>
        {draft.lines.map((l,i) => {
          const material = master.materials.find(m => m.id === l.child_material_id)
          const qty = (key: keyof Pick<BomLineItem,'unit_qty'|'numerator'|'denominator'|'scrap_rate'|'fixed_loss'>, label:string, min = 0) =>
            <QtyInput value={l[key]} onChange={v => patch(i,{[key]:v})} label={label} factor={key === 'scrap_rate' ? 100 : 1} min={min}/>
          return <tr key={i}><td>{i+1}</td><td><FilterSelect label="选择子件" required list={master.materials.filter(m => m.id !== draft.parent_material_id)} value={l.child_material_id} onChange={id => {
            const m = master.materials.find(r => r.id === id)
            patch(i,{ child_material_id:id, is_key_piece:!!m?.is_key_piece, issue_pattern:m?.is_backflushed ? 'backflush' : 'direct',
              issue_wh_id:(m?.is_backflushed && m.backflush_wh_id) || m?.default_wh_id || null })
          }}/></td><td>{qty('numerator','分子',0.00000001)}</td><td>{qty('denominator','分母',0.00000001)}</td>
          <td>{qty('unit_qty','标准用量',0.00000001)}</td><td>{qty('scrap_rate','损耗率')}</td><td>{qty('fixed_loss','固定损耗')}</td>
          <td className="right">{consumption(state.mode === 'strict_guard',l.unit_qty,l.scrap_rate,l.fixed_loss,material?.round_issue_up)}</td>
          <td><input aria-label="位号" value={l.position_no || ''} onChange={e => patch(i,{position_no:e.target.value})}/></td>
          <td><select aria-label="发料方式" value={l.issue_pattern} onChange={e => patch(i,{issue_pattern:e.target.value as BomLineItem['issue_pattern']})}>
            {Object.entries(issueMethods).map(([key,v]) => <option key={key} value={key}>{v}</option>)}</select></td>
          <td><FilterSelect label="默认仓库" list={master.warehouses} value={l.issue_wh_id} onChange={v => patch(i,{issue_wh_id:v || null})}/></td>
          <td><input aria-label="关键件" type="checkbox" checked={l.is_key_piece} onChange={e => patch(i,{is_key_piece:e.target.checked})}/></td>
          <td><button type="button" className="link danger" onClick={() => set({...draft,lines:draft.lines.filter((_,j) => i!==j)})}>删除</button></td></tr>
        })}
      </Grid>
      </fieldset>
    </form>
  </Modal>
}

function Compare({ left, right }: {left?: BomItem, right?: BomItem}) {
  const { master } = useApp()
  const { data, loading } = useData<{items:Difference[]}>(left && right && left.id !== right.id ?
    '/master/boms/compare?left_id=' + left.id + '&right_id=' + right.id : null)
  const [changed, show] = useState(false)
  const rows = data?.items.filter(row => !changed || row.status !== 'unchanged') ?? []
  if (!left || !right || left.id === right.id) return <div className="md-note">选择同一母件下的两个不同版本即可对比。</div>
  function side(d: Difference, item?: BomLineItem) {
    if (!item) return <div className="md-none">该版本无此子件</div>
    const name = master.warehouses.find(w => w.id === item.issue_wh_id)?.name
    const cell = (key:keyof BomLineItem, value:string) => <span className={d.changed_fields.includes(key) ? 'md-modified' : ''}>{value}</span>
    return <div className="md-comparison">
      {cell('unit_qty',num(item.unit_qty))}{cell('scrap_rate',percent(item.scrap_rate))}{cell('fixed_loss',num(item.fixed_loss))}
      {cell('position_no',item.position_no || '—')}{cell('issue_pattern',issueMethods[item.issue_pattern])}
      {cell('issue_wh_id',name || '默认仓库')}{cell('is_key_piece',item.is_key_piece ? '是' : '否')}
    </div>
  }
  const head = (b: BomItem) => <><div className="md-compare-head">{b.bom_number}　{b.version_label}　良率 {percent(b.yield_rate)}</div>
    <div className="md-comparison">{['用量','损耗率','固定损耗','位号','发料方式','仓库','关键件'].map(s => <span key={s}>{s}</span>)}</div></>
  return <>
    <div className="toolbar"><strong>版本差异</strong><label className="md-check"><input type="checkbox" checked={changed} onChange={e => show(e.target.checked)}/>仅显示差异</label></div>
    <Grid className="md-compare" titles={['差异','子件',head(left),head(right)]} count={rows.length} loading={loading} empty="没有符合条件的子件">
      {rows.map((d,i) => <tr key={i}><td><span className={'md-tag md-'+d.status}>{diffNames[d.status]}</span></td>
        <td>{d.child_number}<small>{d.child_name}</small></td><td>{side(d,d.left)}</td><td>{side(d,d.right)}</td></tr>)}
    </Grid>
  </>
}

export function BomManager() {
  const { master:{ boms, materials }, refresh, notify, open } = useApp()
  const parents = materials.filter(m => boms.some(b => b.parent_material_id === m.id))
  const [focus, setFocus] = useState<number>()
  const parent = focus ?? parents.find(m => m.number === 'TEST-Z24')?.id ?? parents[0]?.id
  const versions = boms.filter(b => b.parent_material_id === parent).sort((a,b) => a.sys_version-b.sys_version)
  const [leftId, chooseLeft] = useState<number>()
  const [rightId, chooseRight] = useState<number>()
  const left = versions.find(b => b.id === leftId) ?? versions[0]
  const right = versions.find(b => b.id === rightId) ?? versions.at(-1)
  const [edit, setEdit] = useState<BomItem>()
  const [busy, setBusy] = useState(false)
  const next = (versions.at(-1)?.sys_version || 0) + 1
  function create(from?: BomItem) {
    setEdit({ id:0, parent_material_id:parent ?? 0, bom_number:'', version_label:'V' + next + '.0', sys_version:next,
      is_default:!versions.length, audit_status:'unaudited', yield_rate:from?.yield_rate ?? 1,
      lines:from ? from.lines.map(l => ({ ...l, id:undefined })) : [blankLine()] })
  }
  async function audit(b: BomItem) {
    setBusy(true)
    try {
      await api('/master/boms/' + b.id + '/audit','POST')
      refresh()
      notify(b.bom_number + ' 已审核','success')
    } catch (e) { notify(e) } finally { setBusy(false) }
  }
  return <>
    <div className="toolbar"><span>母件</span><FilterSelect label="选择母件" list={parents} value={parent} onChange={id => {
      setFocus(id || undefined); chooseLeft(undefined); chooseRight(undefined)
    }} /><div className="spacer" />
      <button className="link" onClick={() => open('ecn')}>工程变更 ECN</button><button className="green" onClick={() => create()}>＋ 新增 BOM</button>
      <button onClick={refresh}>刷新</button>
    </div>
    <Grid titles={['左版','右版','BOM 编码','版本号','系统版本','良率','子件数','审核状态','默认版本','备注','操作']} count={versions.length} empty="暂无 BOM，可新增母件版本">
      {versions.map(b => <tr key={b.id}>
        <td><input aria-label={'左版 ' + b.version_label} type="radio" checked={left?.id === b.id} onChange={() => { if (b.id === right?.id) chooseRight(left.id); chooseLeft(b.id) }}/></td>
        <td><input aria-label={'右版 ' + b.version_label} type="radio" checked={right?.id === b.id} onChange={() => { if (b.id === left?.id) chooseLeft(right!.id); chooseRight(b.id) }}/></td>
        <td><button className="link" onClick={() => setEdit(b)}>{b.bom_number}</button></td><td>{b.version_label}</td>
        <td>{b.sys_version}</td><td>{percent(b.yield_rate)}</td><td>{b.lines.length}</td>
        <td className={b.audit_status === 'audited' ? 'md-yes' : 'md-warn'}>{b.audit_status === 'audited' ? '已审核' : '未审核'}</td>
        <td>{b.is_default ? '是' : '否'}</td><td>{b.remark}</td>
        <td><button className="link" onClick={() => create(b)}>复制升版</button>
          {b.audit_status !== 'audited' && <button className="link" disabled={busy} onClick={() => audit(b)}>审核</button>}</td>
      </tr>)}
    </Grid>
    <Compare left={left} right={right} />
    <ScrapCalculator />
    {edit && <BomEditor start={edit} close={() => setEdit(undefined)} saved={b => {
      setEdit(undefined); setFocus(b.parent_material_id); chooseRight(b.id); chooseLeft(versions.find(v => v.id !== b.id)?.id)
    }}/>}
  </>
}
