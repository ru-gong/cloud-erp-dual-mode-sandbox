"""Check names and primitive JSON types against the read-only shared TypeScript file."""
from pathlib import Path
import re
from backend.app.main import app

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT/'frontend/src/types/api.ts').read_text(encoding='utf-8')
INTERFACES = {name: (parent, body) for name, parent, body in re.findall(
    r'export interface (\w+)(?: extends (\w+))? \{\n(.*?)\n}',SOURCE,re.S)}
PRIMITIVES = {'boolean':(bool,), 'number':(float,int), 'string':(str,), 'null':(type(None),)}


def shape(name, obj):
    assert isinstance(obj,dict), (name,obj)
    parent, block = INTERFACES[name]
    if parent:
        shape(parent,obj)
    for key, optional, kind in re.findall(r'^  (\w+)(\??): ([^;\n]+)',block,re.M):
        if optional and key not in obj:
            continue
        assert key in obj, (name,key)
        v = obj[key]
        if kind.endswith('[]'):
            assert isinstance(v,list), (name,key,v)
            if kind[:-2] in INTERFACES:
                for item in v:
                    shape(kind[:-2],item)
        elif kind in INTERFACES:
            shape(kind,v)
        elif kind.startswith('{') or kind.startswith('Record'):
            assert isinstance(v, (dict,list)) or optional and v is None
        else:
            if kind=='EngineMode':
                kind="'classic_native' | 'strict_guard'"
            options = kind.split(' | ')
            assert any(type(v) in PRIMITIVES.get(k,()) or k==repr(v) for k in options), (name,key,kind,v)


def test_dto_field_contract(client):
    def data(path):
        response = client.get('/api/'+path)
        assert response.is_success, response.text
        return response.json()

    shape('SystemState',data('system/state'))
    shape('MasterBootstrap',data('master/bootstrap'))
    for path, name in [
        ('bills/meta','BillTypeMeta'),('bills','BillSummaryRow'),
        ('purchase/recommend-suppliers?material_id=2','SupplierRecommendCard'),
        ('inventory/summary','InventorySummaryRow'),('inventory/serials','SerialUnitRow'),
        ('cost/ledger','CostLedgerRow'),('gl/vouchers','VoucherDto'),
        ('reference-screenshots','ScreenshotRefItem')
    ]:
        items = data(path)['items']
        assert items
        for item in items:
            shape(name,item)
    for b in data('bills')['items']:
        path = f"bills/{b['id']}"
        shape('BillDetailDto',data(path))
        shape('BillTraceResponse',data(path+'/trace'))
    for action, name in [('reconcile-four-domains','ReconcileDomainCard'),('fin-precheck','FinPrecheckCard')]:
        for card in client.post('/api/closing/'+action,json={}).json()['cards']:
            shape(name,card)
    snap = client.post('/api/system/snapshots',json={'name':'DTO'})
    shape('SnapshotItem',snap.json())


def test_spec_route_coverage():
    spec = (ROOT/'docs/ERP_SANDBOX_ARCHITECTURE_SPEC.md').read_text(encoding='utf-8')
    def canonical(route):
        return re.sub(r'\{\w+\}','{}',route.partition('?')[0])
    required = {(method.lower(),canonical(path)) for method,path in
                re.findall(r'`(GET|PUT|POST|DELETE) (/api/[^`]+)`',spec)}
    actual = {(method,canonical(path)) for path, ops in app.openapi()['paths'].items() for method in ops}
    assert len(required)==77
    assert required <= actual
