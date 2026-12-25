"""Request-local SQLite access. Mutating helpers never commit independently."""
import json
import re
from contextvars import ContextVar
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

connection = ContextVar('connection')
BOOLEANS = set("""biz_closed fin_closed pl_transferred irreversible_once_enabled auto_offset_prepay
 auto_offset_advance round_issue_up iqc_exempt active fixed_cost""".split())


class BusinessError(Exception):
    def __init__(self, detail, code, guard_id, options, status, engine_mode):
        super().__init__(detail)
        self.status = status
        self.body = dict(detail=detail, code=code, guard_id=guard_id, options=options or [], mode=engine_mode)


def fail(detail, code="INVALID", guard_id=None, options=None, status=409):
    raise BusinessError(detail, code, guard_id, options, status, mode() if connection.get(None) else None)


def money(x):
    return float(Decimal(str(x or 0)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def qty(x):
    return round(float(x or 0), 6)


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def execute(sql, params=()):
    return connection.get().execute(sql, params)


def decode(row):
    data = dict(row)
    for k, v in data.items():
        if v is not None and k.endswith('_json') and isinstance(v, str):
            data[k] = json.loads(v)
        elif k in BOOLEANS or k.startswith('is_'):
            data[k] = bool(v)
    return data


def rows(sql, params=()):
    return [decode(r) for r in execute(sql, params)]


def one(sql, params=()):
    r = execute(sql, params).fetchone()
    return decode(r) if r is not None else None


def scalar(sql, params=(), default=None):
    row = execute(sql, params).fetchone()
    return row[0] if row and row[0] is not None else default


def ident(value):
    if not re.fullmatch(r'[a-zA-Z_][a-zA-Z_0-9]*', value):
        fail('字段名称无效', status=400)
    return f'"{value}"'


def encoded(data):
    return [json.dumps(v, ensure_ascii=False, allow_nan=False) if k.endswith('_json') else v
            for k, v in data.items()]


def insert(table, data):
    keys = ','.join(map(ident, data))
    placeholders = ','.join('?' for _ in data)
    return execute(f'INSERT INTO {ident(table)} ({keys}) VALUES ({placeholders})', encoded(data)).lastrowid


def update(table, id, data):
    if data:
        pairs = ','.join(ident(k) + '=?' for k in data)
        execute(f'UPDATE {ident(table)} SET {pairs} WHERE id=?', [*encoded(data), id])


def get(table, id):
    r = one(f'SELECT * FROM {ident(table)} WHERE id=?', (id,))
    if not r:
        fail(f'记录不存在 [{id}]', 'NOT_FOUND', status=404)
    return r


def mode():
    return scalar('SELECT mode FROM sys_sandbox_meta')


def strict():
    return mode() == 'strict_guard'


def period():
    return scalar('SELECT current_period FROM sys_sandbox_meta')


def param(key, default=None):
    value = scalar('SELECT value_json FROM sys_parameters WHERE param_key=?', (key,))
    return json.loads(value) if value is not None else default


def check_open(period, financial=False):
    p = one('SELECT * FROM sys_periods WHERE period=?', (period,))
    if not p:
        fail(f'会计期间 [{period}] 未启用', 'UNKNOWN_PERIOD', status=400)
    if p['fin_closed'] or (p['biz_closed'] and not financial):
        fail(f'期间 [{period}] 已结账，请先反结账！', 'PERIOD_CLOSED', 'M-10')
