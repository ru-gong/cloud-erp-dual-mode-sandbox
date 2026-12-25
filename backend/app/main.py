"""Local FastAPI entry point, single-process SQLite transactions and offline gallery."""
import asyncio
import json
import os
import re
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from . import bills, cost, database as db, finance, operations, stock
from .common import BusinessError, execute, fail, get, mode, one, rows, scalar, update

DIST = db.ROOT / 'frontend/dist'
DEFAULT_GALLERY = db.ROOT / 'docs/screenshots'


def gallery_dir() -> Path:
    custom = os.environ.get('ERP_SANDBOX_GALLERY_DIR', '').strip()
    return Path(custom) if custom else DEFAULT_GALLERY
FEATURED = {1,2,7,15,17,18,21,36,248,318,320,342,358,409,458,530,543,549,550,551,570,
            593,595,598,600,602,614,929,1004,1016,1020,1180,1321,1492,1498,1533,1544,1608,
            1666,1788,1817,1842,1875,1885}
TAGS = {'采购':'采购|供应商|比价|收料','销售':'销售|换货|客户','质检':'质检|检退|待检|料废|合格',
        '委外':'委外|加工|工费|发料|齐套','生产':'生产|领料|倒冲|BOM|工程变更|MRP','成本':'成本|核算|结存',
        '库存':'库存|仓|调拨|移仓|序列号','往来':'应收|应付|预付|核销|付款|收款|发票|出纳',
        '财务':'总账|凭证|对账|结账|报表|科目|损益|资产'}
MODULES = dict(purchase='采购',sales='销售',quality='质检',subcontract='委外',production='生产',
               cost='成本',inventory='库存',arap='往来',gl='财务',closing='财务',system='系统')
DIFFS = [
    ('库存','库存生效时点','保存即更新，可设为审核时更新','草稿只预占，审核才入账','01、36、570'),
    ('库存','质量隔离','待检、报废仓可参与出库','过滤智能选仓并拦截冻结库存','1321、1492–1498'),
    ('生产','损耗率','标准用量 ÷ (1 − 损耗率)','标准用量 × (1 + 损耗率) + 固定损耗','07、549–551'),
    ('委外','部分完工关单','重算将余料压入完工品','先选择四种余料去向之一','598–614'),
    ('委外','返修补交与倒冲','全收后不可补收，倒冲可单独反审','返修补收免工费，倒冲跟随母单','1004、1016–1020、1533、1544、1608'),
    ('采购','低价优先','历史上下文可使高价在前','有效未税价升序，排除特采','409–458'),
    ('成本','尾差与跨期补差','保留清仓尾差，手工两行调整','五分内归零，按材料去向分摊差额','530–543、1180'),
    ('往来','零实付核销','生成失败暂存凭证','零资金流自动免资金凭证','342、358、1788、1817、1885'),
    ('总账','冲回方向','反方向蓝字，借贷发生额各多 43.05','同向红字还原发生额','1666'),
    ('结账','应付暂估与封账','业务与财务分别检查','三口径桥接，按预检指纹封账','248、318–320、929、1842、1875')
]


@asynccontextmanager
async def lifespan(app):
    with db.LOCK:
        db.ensure_data()
    yield
    db.engine.dispose()


app = FastAPI(title='云枢 ERP · 双模业财离线实操沙箱', lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware('http')
async def account_transaction(request, call_next):
    path = request.url.path
    if not path.startswith('/api/') or path.startswith('/api/reference-screenshots'):
        return await call_next(request)
    # Never let a reset race a still-open SQLite handle, even across TestClient threads.
    while not db.LOCK.acquire(blocking=False):
        await asyncio.sleep(.005)
    try:
        if not db.DB.exists():
            await run_in_threadpool(db.ensure_data)
        special = path.rstrip('/') in ('/api/system/reset','/api/system/snapshots') or (
            path.startswith('/api/system/snapshots/') and path.rstrip('/').endswith('/restore'))
        if special:
            return await call_next(request)
        with db.transaction() as conn:
            response = await call_next(request)
            if response.status_code >= 400:
                conn.rollback()
            return response
    finally:
        db.LOCK.release()


app.add_middleware(CORSMiddleware, allow_origins=['http://127.0.0.1:5188','http://localhost:5188',
                   'http://127.0.0.1:8890','http://localhost:8890'], allow_methods=['*'], allow_headers=['*'])


@app.exception_handler(BusinessError)
async def error(request: Request, exc):
    if exc.body['mode'] is None and db.DB.exists():
        with db.transaction():
            exc.body['mode'] = mode()
    return JSONResponse(exc.body, status_code=exc.status)


@app.exception_handler(sqlite3.IntegrityError)
@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc):
    msg = '编码重复或引用的记录无效' if isinstance(exc, sqlite3.IntegrityError) else '请求参数不完整或格式错误'
    return await error(request, BusinessError(msg, 'INVALID_INPUT', None, [], 400, None))


@app.get('/api/system/state')
def state():
    info = get('sys_sandbox_meta',1)
    settings = rows("""SELECT * FROM sys_parameters WHERE "group"<>'internal'""")
    for p in settings:
        p['value'] = p.pop('value_json')
    return dict(account_name=info['account_name'], current_period=info['current_period'], mode=info['mode'],
                periods=rows('SELECT * FROM sys_periods ORDER BY period'),params=settings,
                mode_diffs=[dict(id=f'M-{i:02d}',module=m,title=t,classic_native=n,strict_guard=s,evidence=e)
                            for i,(m,t,n,s,e) in enumerate(DIFFS,1)],
                counts={k:scalar(f'SELECT count(*) FROM {v}') for k,v in dict(materials='bd_material',
                    warehouses='bd_warehouse',suppliers='bd_supplier',customers='bd_customer',
                    bills='erp_bill_header', vouchers='gl_voucher').items()})


@app.post('/api/system/mode')
def switch(body: dict):
    if body.get('mode') not in ('classic_native','strict_guard'):
        fail('无效引擎模式', status=400)
    update('sys_sandbox_meta',1,{'mode':body['mode']})
    stock.rephase_drafts()
    return state()


@app.post('/api/system/period')
def switch_period(body: dict):
    if not scalar('SELECT 1 FROM sys_periods WHERE period=?',(body.get('period'),)):
        fail('不存在该期间',status=400)
    update('sys_sandbox_meta',1,{'current_period':body['period']})
    return state()


@app.put('/api/system/params')
def settings(body: dict):
    if not isinstance(body.get('updates'),dict):
        fail('请提供 updates',status=400)
    for key,v in body['updates'].items():
        p = one("""SELECT * FROM sys_parameters WHERE param_key=? AND "group"<>'internal'""",(key,))
        if not p or type(v) is not type(p['value_json']):
            fail('参数名称或值类型无效',status=400)
        if p['irreversible_once_enabled'] and p['value_json'] and not v:
            fail(f"参数 [{p['name']}] 启用后不可关闭",'IRREVERSIBLE_PARAM')
        execute('UPDATE sys_parameters SET value_json=? WHERE param_key=?',(json.dumps(v),key))
    stock.rephase_drafts()
    return state()


@app.get('/api/system/snapshots')
def list_snapshots():
    return {'snapshots':db.snapshots()}


@app.post('/api/system/snapshots')
def save(body: dict):
    name = str(body.get('name') or '').strip()
    if not name:
        fail('请输入快照名称',status=400)
    return db.save_snapshot(name,str(body.get('note','')))


@app.post('/api/system/snapshots/{slug}/restore')
def restore(slug: str):
    db.restore(slug)
    with db.transaction():
        return state()


@app.post('/api/system/reset')
def reset(body: dict):
    db.reset(body.get('preset','six_round_empirical'),body.get('mode','classic_native'))
    with db.transaction():
        return state()


def gallery():
    folder = gallery_dir()
    items = []
    if folder.is_dir() and not folder.is_symlink():
        for p in folder.glob('*.jpg'):
            match = re.fullmatch(r'(\d+)[-_ ]?(.*)',p.stem)
            if not match or p.is_symlink() or not p.is_file():
                continue
            seq,title = int(match[1]),match[2]
            tag = next((k for k,v in TAGS.items() if re.search(v,title,re.I)),'系统')
            items.append(dict(filename=p.name,seq_num=seq,title=title,module_tag=tag,featured=seq in FEATURED,
                              url='/api/reference-screenshots/image/'+quote(p.name)))
    return sorted(items,key=lambda s:(not s['featured'],s['seq_num']))


@app.get('/api/reference-screenshots')
def screenshots(keyword: str='', module: str='', limit: int=80, offset: int=0):
    tag = MODULES.get(module,module)
    matches = [s for s in gallery() if keyword.strip().casefold() in s['filename'].casefold()
               and (not tag or tag in ('全部','all',s['module_tag']))]
    start = max(0,offset)
    return dict(items=matches[start:start+min(2000,max(0,limit))],total=len(matches))


@app.get('/api/reference-screenshots/image/{filename:path}')
def screenshot(filename: str):
    folder = gallery_dir()
    path = folder/filename
    if ('/' in filename or '\\' in filename or '\x00' in filename or Path(filename).name != filename
            or not any(i['filename']==filename for i in gallery()) or path.is_symlink()
            or path.resolve().parent != folder.resolve() or not path.is_file()):
        return JSONResponse({'detail':'截图不存在'},status_code=404)
    return FileResponse(path,media_type='image/jpeg',headers={'X-Content-Type-Options':'nosniff'})


for module in (bills,operations,cost,finance):
    app.include_router(module.router, prefix='/api')


@app.get('/{path:path}', include_in_schema=False)
def spa(path: str):
    if path == 'api' or path.startswith('api/'):
        return JSONResponse({'detail':'接口不存在'}, status_code=404)
    index = DIST/'index.html'
    if '..' in Path(path).parts or Path(path).is_absolute() or '\x00' in path:
        return JSONResponse({'detail':'路径无效'},status_code=404)
    if not DIST.is_symlink() and not index.is_symlink() and index.is_file():
        candidate = (DIST/path).resolve()
        if candidate.is_relative_to(DIST.resolve()) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)
    return JSONResponse({'service':'CloudERP Dual-Mode Sandbox', 'state':'/api/system/state',
                         'message':'前端产物尚未就绪，后端 API 已启动。'},status_code=404 if path else 200)
