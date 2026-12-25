import { useApp } from './core'
import { MasterDataView, Parameters } from './MasterData'
import { BomManager } from './MasterBoms'
import { InventoryAndSerialView, MrpAndEcnWorkbench, SubcontractKittingWorkbench, QualityAnalyticsView } from './MasterOperations'
import './styles/master.css'

export function Master({ page }: { page: string }) {
  const { state } = useApp()
  function render() {
    switch (page) {
      case 'boms': return <BomManager />
      case 'params': return <Parameters />
      case 'inventory':
      case 'serials': return <InventoryAndSerialView serial={page === 'serials'} />
      case 'mrp':
      case 'ecn': return <MrpAndEcnWorkbench key={state.current_period + state.mode} ecn={page === 'ecn'} />
      case 'kitting': return <SubcontractKittingWorkbench key={state.current_period + state.mode} />
      case 'quality': return <QualityAnalyticsView />
      case 'materials':
      case 'warehouses':
      case 'suppliers':
      case 'customers':
      case 'prices': return <MasterDataView page={page} />
    }
  }
  return <div className="md-work" key={page}>{render()}</div>
}
