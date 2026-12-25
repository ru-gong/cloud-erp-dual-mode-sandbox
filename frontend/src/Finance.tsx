import { useApp } from './core'
import { ArApVerifyAndReportsView } from './FinArap'
import { CostAccountingView } from './FinCost'
import { SmartVoucherAndLedgerView } from './FinLedger'
import { ReconcileAndClosingView } from './FinClosing'
import './styles/finance.css'

export function Finance({page}:{page:string}) {
  const {state,tab} = useApp()
  const View = ['verify','basis','aging','journal'].includes(page) ? ArApVerifyAndReportsView
    : ['recalc','ledger','zero','anomalies'].includes(page) ? CostAccountingView
    : ['reconcile','bizclose','finclose'].includes(page) ? ReconcileAndClosingView
    : SmartVoucherAndLedgerView
  // Keep a selected reconciliation scope on mode switch, clear stale accounting selections elsewhere.
  const context = [page,tab.filter,state.current_period,page==='reconcile'?'':state.mode].join('/')
  return <div className="fin-work"><View key={context} page={page}/></div>
}
