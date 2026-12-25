import type { MasterBootstrap, InventorySummaryRow, BomItem, EngineMode } from './types/api'

export type Plan = {
  seq:number, material_id:number, level:number, material_number:string, material_name:string, bill_type:string, unit:string,
  gross_qty:number, on_hand_qty:number, available_qty:number, expected_in_qty:number, expected_out_qty:number, safe_stock:number,
  moq:number, net_qty:number, plan_qty:number, lead_time_days:number, due_date:string, release_date:string, bom_id?:number|null
}
type Demand = {material_id:number, qty:number, due_date:string, bom_id?:number|null}
export type Settings = {gross_only:boolean, use_safe_stock:boolean, use_moq:boolean, prefer_outsource:boolean}
const rounded = (q:number, digits = 6) => Number(q.toFixed(digits))

// Some local engines always net against stock and round by MOQ. Re-evaluate
// non-default switches from live BOMs and balances in that case. Walk each SKU
// once, after all parent orders contributing to its gross demand are known.
export function expandPlan(demands: Demand[], settings: Settings, master: MasterBootstrap,
  stock: (InventorySummaryRow & {freeze_reason?:string})[], mode: EngineMode): Plan[] {
  const materials = new Map(master.materials.map(m => [m.id,m]))
  const costed = new Set(master.warehouses.filter(w => w.is_costed).map(w => w.id))
  const boms = new Map<number, BomItem>()
  const components = new Map<number,{qty:number, due:string, level:number}>()
  const specified = new Map(demands.filter(d => d.bom_id).map(d => [d.material_id,d.bom_id]))
  const path = new Set<number>()
  const order = new Set<number>()
  const plan:Plan[] = []
  function walk(id:number) {
    if (path.has(id)) throw Error('BOM 中存在循环引用。')
    if (order.has(id)) return
    path.add(id)
    const m = materials.get(id)
    if (!m) throw Error('商品档案已变更，请刷新后重新运算。')
    if (m.is_produce || m.is_outsource || specified.has(id)) {
      const versions = master.boms.filter(b => b.parent_material_id===id && b.audit_status==='audited')
      const bom = specified.has(id) ? versions.find(b => b.id===specified.get(id)) :
        versions.sort((a,b) => Number(b.is_default) - Number(a.is_default) || b.sys_version-a.sys_version || b.id-a.id)[0]
      if (bom) {
        boms.set(id,bom)
        for (const line of bom.lines) if (line.issue_pattern !== 'no_issue') walk(line.child_material_id)
      }
    }
    order.add(id)
    path.delete(id)
  }
  function contribute(id:number, amount:number, due:string, depth:number) {
    const old = components.get(id)
    components.set(id,{qty:(old?.qty || 0)+amount, due:old && old.due<due?old.due:due, level:Math.max(old?.level || 0,depth)})
  }
  for (const d of demands) {
    walk(d.material_id)
    contribute(d.material_id,d.qty,d.due_date,0)
  }
  for (const id of Array.from(order).reverse()) {
    const c = components.get(id)
    if (!c?.qty) continue
    const mat = materials.get(id)!
    const bom = boms.get(id)
    const pools = stock.filter(r => r.material_id===id && !r.freeze_reason && costed.has(r.warehouse_id))
    const total = (k:'on_hand_qty'|'augmented_qty'|'expected_in_qty'|'expected_out_qty') => rounded(pools.reduce((n,r) => n+r[k],0))
    const available = total('augmented_qty'), inbound = total('expected_in_qty'), outbound = total('expected_out_qty')
    const safety = settings.use_safe_stock ? mat.safe_stock : 0
    const gross = rounded(c.qty)
    const net = rounded(Math.max(0, gross+safety+(settings.gross_only ? 0 : outbound-available-inbound)))
    const moq = mat.moq || 1
    const amount = settings.use_moq ? rounded(Math.ceil(rounded(net/moq,10))*moq) : net
    const date = new Date(c.due+'T00:00:00Z')
    date.setUTCDate(date.getUTCDate()-mat.lead_time_days)
    const release = date.toISOString().slice(0,10)
    const action = mat.is_outsource && (!mat.is_produce || settings.prefer_outsource) ? 'sub_order' :
      mat.is_produce ? 'prd_mo' : mat.default_supplier_id ? 'pur_order' : 'pur_req'
    plan.push({
      seq:plan.length+1, material_id:id, level:c.level, material_number:mat.number, material_name:mat.name,
      unit:mat.base_unit, bill_type:action, gross_qty:gross, on_hand_qty:total('on_hand_qty'), available_qty:available,
      expected_in_qty:inbound, expected_out_qty:outbound, safe_stock:safety, moq, net_qty:net, plan_qty:amount,
      lead_time_days:mat.lead_time_days, due_date:c.due, release_date:release, bom_id:bom?.id
    })
    if (!bom || !amount) continue
    const yieldRate = bom.yield_rate > 1 ? bom.yield_rate/100 : bom.yield_rate
    for (const l of bom.lines) {
      if (l.issue_pattern==='no_issue') continue
      if (mode==='classic_native' && l.scrap_rate>=1) throw Error('M-03　'+l.child_number+' 的损耗率须小于 100%。')
      const standard = l.unit_qty*amount/yieldRate
      const raw = mode==='strict_guard' ? standard*(1+l.scrap_rate)+l.fixed_loss : standard/(1-l.scrap_rate)
      const required = materials.get(l.child_material_id)?.round_issue_up ? Math.ceil(rounded(raw,10)) : rounded(raw,4)
      contribute(l.child_material_id,required,release,c.level+1)
    }
  }
  return plan
}
