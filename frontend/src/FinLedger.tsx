import { useState } from 'react'
import { items, useApp, useData } from './core'
import { Amount, Grid, ReportTitle } from './FinShared'
import { VoucherCenter } from './FinVouchers'

type Totals = { opening:number, debit:number, credit:number, closing:number }
type BalanceRow = Totals & { account_code:string,account_name:string,balance_dir:'credit'|'debit' }
type DetailRow = {voucher_date:string,voucher_no:string,summary:string,debit:number,credit:number,balance:number,is_red_negative:boolean}
type IncomeRow = {account_code:string,name:string,amount:number}
const keys = ['opening','debit','credit','closing'] as const
function Figures({row}:{row:Totals}) {
  return keys.map(key=><td key={key} className="fin-num"><Amount value={row[key]}/></td>)
}

function TrialBalance() {
  const {state,open} = useApp()
  const [filter, setFilter] = useState('')
  const [hideEmpty,setHideEmpty] = useState(false)
  const {data,loading,error,reload} = useData('/gl/trial-balance?period='+state.current_period)
  const rows = items<BalanceRow>(data).filter(r=>(!hideEmpty||keys.some(k=>r[k]!==0)) && (r.account_code+r.account_name).includes(filter.trim()))
  return <>
    <div className="fin-tools">
      <input className="fin-query" value={filter} onChange={e=>setFilter(e.target.value)} placeholder="输入科目编码 / 名称"/>
      <label><input type="checkbox" checked={hideEmpty} onChange={e=>setHideEmpty(e.target.checked)}/>隐藏无发生额且余额为零的科目</label>
      <span className="fin-spacer"/><button className="link" onClick={()=>open('reconcile')}>财务业务对账</button>
      <button onClick={reload}>刷新</button>
    </div>
    <section className="fin-section"><ReportTitle title="科目余额表"/>
      <Grid columns={['科目编码','科目名称','余额方向','>期初余额','>本期借方','>本期贷方','>期末余额']}
        loading={loading} error={error} empty={!rows.length && '未查询到匹配科目'}
        footer={data?.summary && <tr><td colSpan={3}>全部科目合计（借贷相抵）</td><Figures row={data.summary}/></tr>}>
        {rows.map(r=><tr key={r.account_code}>
          <td><button className="link" onClick={()=>open('detail',r.account_code)}>{r.account_code}</button></td>
          <td>{r.account_name}</td><td>{r.balance_dir==='credit'?'贷':'借'}</td><Figures row={r}/>
        </tr>)}
        {data?.inventory && !filter && <tr className="fin-selected"><td colSpan={3}>存货小计（1403、1405、1408）</td><Figures row={data.inventory}/></tr>}
      </Grid>
    </section>
  </>
}

function DetailLedger() {
  const {state,open,master,tab} = useApp()
  const [code,setCode] = useState(tab.filter||'1408')
  const {data,loading,error,reload} = useData(`/gl/detail-ledger?period=${state.current_period}&account_code=${encodeURIComponent(code)}`)
  const rows = items<DetailRow>(data)
  const account = master.accounts.find(a=>a.code===code)
  const credit = account?.balance_dir==='credit'
  const expected = data && data.opening + (credit?-1:1)*(data.debit-data.credit)
  return <>
    <div className="fin-tools">
      <label>科目<select value={code} onChange={e=>setCode(e.target.value)}>
        {master.accounts.map(a=><option key={a.code} value={a.code}>{a.code}　{a.name}</option>)}</select></label>
      <button className="link" onClick={()=>setCode('1408')}>1408 委托加工物资</button>
      <span className="fin-spacer"/><button onClick={reload}>刷新</button>
    </div>
    <section className="fin-section"><ReportTitle title={code+' '+(account?.name||'')+'明细账'}/>
      <Grid columns={['日期','凭证字号','摘要','>借方金额','>贷方金额','方向','>余额']} loading={loading} error={error}
        footer={data && <tr><td colSpan={3}>本期合计</td>
          <td className="fin-num"><Amount value={data.debit}/></td><td className="fin-num"><Amount value={data.credit}/></td>
          <td>{credit?'贷':'借'}</td><td className="fin-num"><Amount value={data.closing}/></td></tr>}>
        <tr><td colSpan={6}>期初余额</td><td className="fin-num"><Amount value={data?.opening}/></td></tr>
        {rows.map((r,i)=><tr key={i}>
          <td>{r.voucher_date}</td><td><button className="link" onClick={()=>open('vouchers',r.voucher_no)}>{r.voucher_no}</button></td>
          <td className="fin-wrap">{r.summary} {r.is_red_negative && <span className="fin-alert">红字</span>}</td>
          <td className="fin-num"><Amount value={r.debit}/></td><td className="fin-num"><Amount value={r.credit}/></td>
          <td>{credit?'贷':'借'}</td><td className="fin-num"><Amount value={r.balance}/></td>
        </tr>)}
        {!rows.length && <tr><td className="fin-empty" colSpan={7}>本科目本期无发生额</td></tr>}
      </Grid>
      {data && <div className="fin-note">余额验算　期初 <Amount value={data.opening}/> ＋ {credit?'贷':'借'}方发生 <Amount value={credit?data.credit:data.debit}/>
       　− {credit?'借':'贷'}方发生 <Amount value={credit?data.debit:data.credit}/> ＝ <Amount value={expected}/>　
        <strong className={Math.abs(expected-data.closing)<.005?'fin-good':'fin-alert'}>
          {Math.abs(expected-data.closing)<.005?'与期末余额一致':'与期末余额存在差异'}
        </strong></div>}
    </section>
  </>
}

function IncomeStatement() {
  const {state,open} = useApp()
  const {data,loading,error,reload} = useData('/gl/income-statement?period='+state.current_period)
  const rows = items<IncomeRow>(data)
  return <>
    <div className="fin-tools"><span className="fin-spacer"/><button onClick={reload}>刷新</button></div>
    <section className="fin-section"><ReportTitle title="利润表"/>
      <Grid columns={['项目','科目','行次','>本期金额']} loading={loading} error={error} empty={!rows.length && '本期无损益数据'}>
        {rows.map((r,i)=><tr key={i} className={!r.account_code?'fin-total':''}>
          <td>{i>0 && r.account_code?'减：':''}{r.name}</td>
          <td>{r.account_code && <button className="link" onClick={()=>open('detail',r.account_code)}>{r.account_code}</button>}</td>
          <td>{i+1}</td><td className="fin-num"><Amount value={r.amount}/></td>
        </tr>)}
      </Grid>
      {data && <div className="fin-note">净利润 ＝ 主营业务收入 − 主营业务成本 − 管理费用 − 财务费用　　净利率　{data.revenue?((data.net_profit/data.revenue)*100).toFixed(2)+'%':'—'}</div>}
    </section>
  </>
}

export function SmartVoucherAndLedgerView({page}:{page:string}) {
  switch(page) {
    case 'balance': return <TrialBalance/>
    case 'detail': return <DetailLedger/>
    case 'income': return <IncomeStatement/>
    default: return <VoucherCenter page={page}/>
  }
}
