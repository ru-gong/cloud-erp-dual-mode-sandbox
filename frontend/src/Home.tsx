import { useState, type CSSProperties, type ReactNode } from 'react'
import { Icon, useApp } from './core'
import { useExperiments } from './SystemPanels'
import { labels } from './navigation'
import './styles/home.css'

const experiments=[
  [1,'反审核锁与关单','TEST-PO1223A'],[4,'委外关单成本','74.72 → 137.22'],
  [2,'待检料废出库','TEST-QW24'],[8,'零实付核销','±6.00 对冲'],[9,'四域对账','43.05 发生额差异'],[10,'期末结账','八项财务预检']
] as const

function Experiments(){
  const jump=useExperiments()
  const [show,setShow]=useState(true)
  return <div className={'hp-guide'+(show?'':' folded')}>
    <button onClick={()=>setShow(!show)} aria-expanded={show}><Icon name="target" size={18}/>六轮实测实验 <Icon name="down" size={13}/></button>
    {show&&experiments.map(([n,name,key],idx)=><button key={n} onClick={()=>jump(n)}><i>{idx+1}</i><span>{name}<small>{key}</small></span></button>)}
  </div>
}

function Node({name,icon,to,flag,style,shade,help}:{name:string,icon:string,to:string,flag?:string,style?:CSSProperties,shade?:string,help?:string}){
  const {open}=useApp()
  return <button className={'hp-node '+(shade||'')} style={style} title={help||'打开'+labels[to]} onClick={()=>open(to)}>
    <span className="hp-tile"><Icon name={icon} size={23}/></span>
    <span>{name}{flag&&<small className={flag==='未购买'?'unowned':''}>{flag}</small>}</span>
  </button>
}
function Domain({children,title,icon,tone}:{children:ReactNode,title:string,icon:string,tone:string}){
  return <section className={'hp-domain '+tone}>
    <div className="hp-title">
      <svg viewBox="0 0 234 40" preserveAspectRatio="none" aria-hidden>
        <defs><linearGradient id={tone}><stop stopColor="var(--light)"/><stop offset="1" stopColor="var(--tone)"/></linearGradient></defs>
        <path fill={'url(#'+tone+')'} d="M0 0H234V8Q227 8 226 16L223 33Q222 40 214 40H20Q12 40 11 33L8 16Q7 8 0 8Z"/>
      </svg>
      <h3><Icon name={icon} size={21}/>{title}</h3>
    </div>
    <div className="hp-nodes">{children}</div>
  </section>
}
function Overview(){
  return <div className="hp-overview">
    <div className="hp-top">
      <Domain tone="wholesale" icon="cart" title="批发经营">
        <svg className="hp-sell" viewBox="0 0 406 224" preserveAspectRatio="none" aria-hidden>
          <g fill="none" stroke="#e49e39" strokeWidth="1" strokeDasharray="3 3">
            <path d="M158 32H244M76 64V180Q76 192 88 192H244M76 100Q76 112 88 112H244"/>
          </g>
          <g fill="#f9a21a">{[32,112,192].map(y=><path key={y} d={'M246 '+y+'l-9 -4v8Z'}/>)}</g>
          <g fill="white" stroke="#eca546"><circle cx="158" cy="32" r="4"/><circle cx="76" cy="64" r="4"/></g>
          <g fill="#de8612" fontSize="12"><text x="181" y="48">精细化</text><text x="82" y="89">赋能</text></g>
        </svg>
        <Node name="客户经营" icon="user" to="customers"/>
        <Node name="订货商城" icon="bag" to="sal_order" flag="未购买" help="商城未购买，打开关联销售订单"/>
        <Node name="移动访销" icon="mobile" to="sal_forecast"/>
        <Node name="移动车销" icon="truck" to="sal_outbound"/>
      </Domain>
      <Domain tone="retail" icon="store" title="数字零售">
        <Node name="门店管理" icon="store" to="warehouses" flag="未购买" help="门店模块未购买，打开关联仓库管理"/>
        <Node name="会员管理" icon="gem" to="customers" flag="未购买" help="会员模块未购买，打开客户管理"/>
        <Node name="门店商城" icon="bag" to="sal_order" flag="未购买" help="门店模块未购买，打开销售订单"/>
        <Node name="营销管理" icon="target" to="sal_forecast" flag="未购买" help="营销模块未购买，打开销售预测单"/>
      </Domain>
      <Domain tone="production" icon="factory" title="数智生产">
        <Node name="生产管理" icon="gear" to="prd_mo"/>
        <Node name="受托加工" icon="factory" to="oem_order"/>
        <Node name="委外管理" icon="file" to="sub_order"/>
      </Domain>
    </div>
    <div className="hp-down"><i/><i/><i/></div>
    <Domain tone="business" icon="cart" title="智能进销存">
      <Node name="采购管理" icon="cart" to="pur_order"/>
      <Node name="销售管理" icon="chart" to="sal_order"/>
      <Node name="库存管理" icon="cube" to="inventory"/>
      <Node name="应收应付" icon="money" to="verify"/>
      <Node name="质检管理" icon="quality" to="quality"/>
    </Domain>
    <div className="hp-down"><i/></div>
    <Domain tone="finance" icon="book" title="智能财税">
      <Node name="成本核算" icon="price" to="recalc"/>
      <Node name="智能凭证" icon="file" to="generate"/>
      <Node name="总账报表" icon="book" to="balance"/>
      <Node name="财务对账" icon="compare" to="reconcile"/>
      <Node name="期末结账" icon="calendar" to="finclose"/>
    </Domain>
  </div>
}

type Lane = [string,string[],string[]]
const flows:Record<string,Record<string,Lane[]>>={
  智能进销存:{
    采购流程:[],
    销售流程:[
      ['预测、接单与发货',['sal_forecast','sal_order','sal_outbound','ar_invoice','ar_receipt'],['确认需求','发货','开票','收款']],
      ['售后退换与红字冲回',['sal_outbound','sal_exchange','sal_return','ar_red_invoice','ar_refund'],['发起换货','退回','红字冲回','退款']]
    ],
    库存流程:[
      ['库存调拨与跟踪',['inv_other_in','inventory','inv_transfer','serials','inv_other_out'],['入库','移仓','追溯','出库']],
      ['盘点差异与期末调整',['inv_count_gain','inv_count_loss','recalc','anomalies','inv_cost_adjust'],['盘点复核','重算','查尾差','调账']]
    ],
    应收应付流程:[
      ['应付结算',['ap_invoice','ap_pay_apply','ap_payment','verify','basis'],['确认应付','付款','核销','核对']],
      ['应收结算',['ar_invoice','ar_receipt','verify','aging','journal'],['收款','核销','查账龄','资金流水']]
    ],
    质检流程:[
      ['采购收料与来料检验',['pur_order','pur_receive_notice','qms_iqc','pur_inbound','quality'],['通知收料','送检','合格入库','统计']],
      ['委外收料与判退',['sub_receive_notice','qms_sub_qc','sub_return_notice','sub_return','sub_fee_return'],['送检','判退','退货','退费']]
    ]
  },
  数智生产:{
    生产流程:[
      ['物料计划与生产领料',['sal_order','mrp','prd_mo','prd_issue','prd_return_mat'],['展开','投放','领料','退料']],
      ['产成品入库与计价',['prd_mo','qms_fqc','prd_inbound','recalc','ledger'],['送检','合格入库','核算','验算']]
    ],
    委外流程:[
      ['委外齐套与加工',['sub_order','kitting','sub_issue','sub_receive_notice','qms_sub_qc'],['算料','合并发料','收料','质检']],
      ['完工结算与成本归集',['sub_inbound','sub_fee','ap_payment','verify','recalc'],['工费','付款','核销','重算']],
      ['退料、报废与退货',['sub_return_mat','sub_scrap','sub_return_notice','sub_return','sub_fee_return'],['料废','通知','退货','退费']]
    ],
    受托流程:[['来料加工与退回',['oem_order','oem_mat_in','prd_mo','sal_outbound','oem_mat_out'],['客供入库','安排生产','交货','退回余料']]],
    工程变更:[['版本控制',['materials','boms','eng_ecn','ecn','prd_mo'],['编制','提变更','生效','工单']]]
  },
  智能财税:{
    财务流程:[
      ['核算与制证',['zero','recalc','generate','vouchers','balance'],['补价','生成','审核','登账']],
      ['期末检查与结账',['detail','income','reconcile','bizclose','finclose'],['验算','对账','检查','结账']]
    ],
    成本流程:[
      ['委外成本计算',['sub_order','sub_inbound','sub_fee','recalc','ledger'],['完工','确认工费','重算','查成本']],
      ['结存尾差调整',['zero','anomalies','inv_cost_adjust','generate','detail'],['补价','拆行调整','制证','查明细']]
    ],
    出纳流程:[['出纳与总账核对',['ap_payment','ar_receipt','journal','vouchers','reconcile'],['收支','登记','查凭证','对账']]]
  }
}
const shortNames:Record<string,string>={mrp:'MRP 运算',kitting:'齐套发料',eng_ecn:'工程变更单',boms:'BOM 多版本',recalc:'成本核算',generate:'智能制证',detail:'1408 明细账',verify:'核销工作台',reconcile:'四域对账',journal:'出纳日记账',vouchers:'凭证查询',serials:'序列号跟踪',ap_invoice:'采购发票',ar_invoice:'销售发票',sub_fee_return:'委外退费单',anomalies:'结存异常',basis:'应付汇总表'}
function Lanes({section}:{section:string}){
  const pages=flows[section]
  const [key,set]=useState(Object.keys(pages)[0])
  return <>
    <div className="hp-subtabs">{Object.keys(pages).map(p=><button key={p} className={key===p?'on':''} onClick={()=>set(p)}>{p}</button>)}</div>
    {key==='采购流程'?<Purchase/>:<div className="hp-lanes">
      {pages[key].map(([title,pages,links])=><section key={title}>
        <h4>{title}</h4>
        <div>{pages.map((page,i)=><div key={page}>
          {i>0&&<span className="hp-line">{links[i-1]}</span>}
          <Node name={shortNames[page]||labels[page]} to={page} icon={['file','cart','truck','book','money'][i]} shade={['pink','blue','gold','pink','blue'][i]}/>
        </div>)}</div>
      </section>)}
    </div>}
  </>
}

// Coordinates share a single 1126-unit canvas so arrows meet node edges at every desktop width.
const purchaseNodes:[number,number,number,string,string,string,string?,string?][]=[
  [0,20,144,'pur_req','cart','pink','采购申请'],
  [0,133,144,'pur_order','cart','pink'],
  [0,249,144,'pur_receive_notice','file','blue'],
  [0,409,144,'qms_iqc','cart','blue','拣验货单','采购质检'],
  [240,133,144,'ap_invoice','file','blue','采购发票','入库'],
  [482,133,174,'ap_payment','money','gold'],
  [240,246,174,'pur_inbound','truck','pink'],
  [482,246,144,'pur_return','box','pink'],
  [694,246,174,'ap_red_invoice','file','gold','采购发票','退货'],
  [936,246,174,'ap_refund','cart','pink','付款退款单'],
  [240,409,174,'pur_inbound','truck','pink'],
  [482,409,144,'ap_invoice','file','blue','采购发票','入库'],
  [694,409,174,'ap_payment','money','gold'],
]
const edges:[string,number,number,string][]=[
  ['M72 82V132',78,110,'确认申请'],['M72 195V246',78,224,'通知收料'],['M72 311V408',78,360,'通知拣验'],
  ['M148 154H239',150,144,'收到发票'],['M388 162H481',406,180,'支付货款'],['M312 195V245',317,224,'单票勾稽'],
  ['M148 278H239',152,296,'收料入库'],['M418 275H481',424,296,'如需退货'],['M630 275H693',636,296,'确认应退'],
  ['M872 275H935',878,296,'收到退款'],['M148 169H208Q215 169 215 176V438H239',152,185,'直接入库'],
  ['M148 438H239',152,455,'拣验入库'],['M418 438H481',424,455,'确认应付'],['M630 438H693',636,455,'支付货款']
]
function Purchase(){
  const pct=(x:number)=>x/1126*100+'%'
  return <div className="hp-purchase">
    <section>先收发票，后收货</section><section>先收货，后收发票</section>
    <svg viewBox="0 0 1126 490" preserveAspectRatio="none" aria-hidden>
      <defs><marker id="tip" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto"><path fill="#4789e8" d="M0 0 9 4.5 0 9Z"/></marker></defs>
      {edges.map(([d,x,y,label])=>{
        const origin=d.slice(1).split(/[HV]/)[0].split(' ')
        return <g key={d}>
          <path d={d} fill="none" stroke="#5285bf" strokeDasharray="3 3" markerEnd="url(#tip)"/>
          <circle cx={origin[0]} cy={origin[1]} r="3.6" fill="white" stroke="#5089c6"/>
          <text x={x} y={y} fontSize="12" fill="#525d70">{label}</text>
        </g>
      })}
    </svg>
    {purchaseNodes.map(([x,y,w,page,icon,shade,name,flag],i)=><Node key={i} style={{left:pct(x),top:y,width:pct(w)}} to={page} name={name||labels[page]} icon={icon} flag={flag} shade={shade}/>)}
  </div>
}

export function Home(){
  const [section,set]=useState('业务全景图')
  const {open}=useApp()
  return <div className="hp-page">
    <nav className="hp-tabs">{['业务全景图',...Object.keys(flows)].map(s=><button key={s} className={section===s?'on':''} onClick={()=>set(s)}>{s}</button>)}
      <button className="link" onClick={()=>open('params')}>系统参数设置</button></nav>
    <Experiments/>
    {section==='业务全景图'?<Overview/>:<Lanes key={section} section={section}/>}
  </div>
}
