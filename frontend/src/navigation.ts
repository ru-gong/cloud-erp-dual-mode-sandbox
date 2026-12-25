import type { Tab } from './core'
import type { ModeDiffItem } from './types/api'

interface Group {title:string,icon:string,pages:Record<string,string>}
export const groups:Group[]=[
  {title:'业务全景流程图',icon:'trace',pages:{home:'业务流程图'}},
  {title:'基础资料',icon:'folder',pages:{materials:'商品管理',warehouses:'仓库管理',suppliers:'供应商管理',customers:'客户管理',prices:'供应商价格方案',boms:'BOM 多版本与对比',params:'系统参数设置'}},
  {title:'采购管理',icon:'cart',pages:{pur_req:'采购申请单',pur_order:'采购订单',pur_receive_notice:'收料通知单',pur_inbound:'采购入库单',pur_return:'采购退货单'}},
  {title:'销售管理',icon:'chart',pages:{sal_forecast:'销售预测单',sal_order:'销售订单',sal_outbound:'销售出库单',sal_return:'销售退货单',sal_exchange:'销售换货单'}},
  {title:'库存管理',icon:'cube',pages:{inventory:'库存查询表',serials:'序列号跟踪与错仓纠错',inv_transfer:'调拨移仓单',inv_other_in:'其他入库单',inv_other_out:'其他出库单',inv_count_gain:'盘盈单',inv_count_loss:'盘亏单',inv_cost_adjust:'入库成本调整单'}},
  {title:'生产与变更',icon:'factory',pages:{mrp:'MRP 运算工作台',eng_ecn:'工程变更单 ECN',ecn:'工程变更执行',prd_mo:'生产任务单',prd_issue:'生产领料单',prd_return_mat:'生产退料单',prd_inbound:'产品入库单'}},
  {title:'委外与受托',icon:'truck',pages:{sub_order:'委外加工单',kitting:'委外发料工作台',sub_issue:'委外发料单',sub_return_mat:'委外退料单',sub_scrap:'材料报废单',sub_receive_notice:'委外收料通知单',sub_inbound:'委外产品入库单',sub_return_notice:'委外退料通知单',sub_return:'委外产品退货单',sub_fee:'委外加工费用单',sub_fee_return:'委外加工费(退货)',oem_order:'受托加工单',oem_mat_in:'客供料入库单',oem_mat_out:'客供料退回单'}},
  {title:'质检管理',icon:'quality',pages:{qms_iqc:'采购质检单',qms_sub_qc:'委外质检单',qms_fqc:'生产质检单',quality:'质检分析表'}},
  {title:'应收应付·出纳',icon:'money',pages:{ap_invoice:'采购发票（蓝字）',ap_red_invoice:'采购红字发票',ar_invoice:'销售发票（蓝字）',ar_red_invoice:'销售红字发票',ap_pay_apply:'付款申请单',ap_payment:'付款单',ap_refund:'采购退款单',ar_receipt:'收款单',ar_refund:'销售退款单',verify:'核销工作台',ap_verify:'应付核销单',ar_verify:'应收核销单',basis:'应付三口径汇总表',aging:'往来账龄表',journal:'现金 / 银行日记账'}},
  {title:'成本·总账·期末结账',icon:'book',pages:{recalc:'出库与委外成本核算',ledger:'成本计算表',zero:'无成本单据补价',anomalies:'期末结存异常调整',generate:'智能生成凭证中心',vouchers:'凭证查询与暂存补正',balance:'科目余额表',detail:'1408 委托加工明细账',income:'利润表',reconcile:'财务业务四域对账',bizclose:'业务结账检查',finclose:'财务结账预检'}}
]
export const labels=Object.assign({}, ...groups.map(group=>group.pages)) as Record<string,string>
export const isBill=(page:string)=>page.includes('_')
export const isFinance=(page:string)=>page in groups[9].pages || page in groups[8].pages
export const home:Tab={key:'home',kind:'home',page:'home',title:labels.home}

// These brief descriptions come from the sandbox specification and stay available before connection.
const guide = [
  ['库存扣减生效时点','默认保存即增减库存，可在参数中改为审核时更新。','草稿仅预占，审核后才变更实物库存与计价池。','图 01、36、570'],
  ['待检仓与报废仓隔离','允许推荐有货的待检仓，出库可保存、审核。','智能选仓排除冻结库存，待检和报废仓出库受限。','图 1321、1492–1498'],
  ['BOM 损耗率','标准用量 ÷ (1 − 损耗率)，100% 时越界。','标准用量 × (1 + 损耗率) + 固定损耗，支持投料取整。','图 07、549–551'],
  ['委外部分入库关单','余料成本并入已完工产品，样本成本由 74.72 升至 137.22。','存在余料时必须先指定余料处置方式。','图 598–614'],
  ['委外质检判退与补交','判退后原单可能无法补收，倒冲子单可独立反审。','释放免费补交额度，倒冲流水与母单绑定。','图 1004、1016–1020、1533、1544、1608'],
  ['供应商低价优先排序','历史特采与缓存可能使 22.60 排在 13.00 之前。','按有效未税单价升序，明确标识无样本供应商。','图 409–458'],
  ['清仓尾差与跨期补差','零数量可残留 −0.01 元，需制作两行调整单。','数量归零且尾差在 ±0.05 元内自动归零。','图 530–543、1180'],
  ['零实付正负核销','±6 元核销可能生成 0.00 元暂存凭证，锁定源单。','同科目净现金流为零时免资金凭证，保留源单锁。','图 342、358、1788、1817、1885'],
  ['冲回方向与发生额','反方向蓝字正数，样本期末一致但借贷发生各差 43.05。','原方向红字负数，核对期初、借、贷与期末。','图 1666'],
  ['未开票暂估与期末封账','自动检查可能忽略未开票暂估，业务与财务分别结账。','应付三口径并列解释暂估差异，以数据指纹复核结账。','图 248、318–320、929、1842、1875'],
]
export const guideItems:ModeDiffItem[]=guide.map(([title,classic_native,strict_guard,evidence],i)=>({
  id:'M-'+String(i+1).padStart(2,'0'),title,classic_native,strict_guard,evidence,module:title
}))
export const jumpLabels=['TEST-PO1223A','TEST-QW24','BOM 版本对比','TEST-WZ24','委外质检单','芯片比价','成本计算表','±6 对冲核销','四域对账','财务结账预检']

const rules:Record<string, number[]>={
  home:[1,2,3,4,5,6,7,8,9,10],params:[1,2], prices:[6],suppliers:[6,10],materials:[3,6],warehouses:[2,1],customers:[8,10],
  boms:[3],mrp:[3,1],ecn:[3],eng_ecn:[3],prd_mo:[3,1],kitting:[4,3,5],sub_order:[4,3,5],sub_inbound:[4,5,1],
  sub_fee:[8,4],sub_fee_return:[8,9],sal_return:[9,2],sal_exchange:[2,8,9],sal_outbound:[2,1],inv_cost_adjust:[7,1],
  inventory:[1,2,7],serials:[2,1],recalc:[4,7],ledger:[7,4],anomalies:[7],zero:[7],generate:[8,9],vouchers:[8,9,10],
  balance:[9,10],detail:[4,7],income:[9,10],reconcile:[9,10],basis:[10],aging:[10],journal:[8,10],finclose:[10,9],bizclose:[10,7]
}
export function pageRules(page:string){
  if(rules[page])return rules[page]
  if(page.startsWith('pur_')) return [6,1,2]
  if(page.startsWith('sal_')||page.startsWith('inv_')) return [1,2]
  if(page.startsWith('prd_')) return [1,3,5]
  if(page.startsWith('sub_') || page.startsWith('oem_')) return [5,4,2]
  if(page.startsWith('qms_')||page==='quality') return [5,2]
  return [8,9,10]
}
