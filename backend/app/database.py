"""A single-writer local account. Snapshot swaps run outside request transactions."""
import json
import os
import re
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from uuid import uuid4

from sqlalchemy import create_engine, event
from sqlalchemy.pool import NullPool

from .common import connection, fail, now
from .models import SCHEMA

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data'
DB = DATA / 'erp_sandbox.db'
SNAPSHOTS = DATA / 'snapshots'
LOCK = Lock()


def make_engine(path):
    eng = create_engine('sqlite:///' + str(path), poolclass=NullPool,
                        connect_args={'check_same_thread': False})

    @event.listens_for(eng, 'connect')
    def setup(db, _):
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA busy_timeout=5000')
    return eng


engine = make_engine(DB)


@contextmanager
def transaction(eng=None, create=False):
    raw = (eng or engine).raw_connection()
    db = raw.driver_connection
    token = connection.set(db)
    try:
        if create:
            db.executescript(SCHEMA)
        db.execute('BEGIN')
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        connection.reset(token)
        raw.close()


def ensure_data():
    if DATA.is_symlink() or SNAPSHOTS.is_symlink() or DB.is_symlink():
        raise RuntimeError('账套路径不得为符号链接')
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    if not DB.exists():
        reset('six_round_empirical', 'classic_native')


def reset(preset, mode):
    from .seed_empirical import seed
    if preset not in ('six_round_empirical', 'clean_starter') or mode not in ('classic_native', 'strict_guard'):
        fail('不支持的账套或模式', status=400)
    engine.dispose()
    stage = DATA / f'.reset-{uuid4().hex}.db'
    temp = make_engine(stage)
    try:
        with transaction(temp, create=True) as db:
            seed(preset, mode)
            if db.execute('PRAGMA foreign_key_check').fetchone():
                raise RuntimeError('种子外键校验失败')
        temp.dispose()
        os.replace(stage, DB)
    finally:
        temp.dispose()
        stage.unlink(missing_ok=True)


def snapshots():
    result = []
    for path in SNAPSHOTS.glob('*.json'):
        if not path.is_symlink() and path.with_suffix('.db').is_file():
            result.append(json.loads(path.read_text(encoding='utf-8')))
    return sorted(result, key=lambda i: i['created_at'], reverse=True)


def save_snapshot(name, note):
    engine.dispose()
    slug = uuid4().hex
    dest = SNAPSHOTS / (slug + '.db')
    shutil.copyfile(DB, dest)
    item = dict(name=name, note=note, slug=slug, created_at=now(), size_bytes=dest.stat().st_size)
    dest.with_suffix('.json').write_text(json.dumps(item, ensure_ascii=False), encoding='utf-8')
    return item


def restore(slug):
    source = SNAPSHOTS / f'{slug}.db'
    if not re.fullmatch('[a-f0-9]{32}', slug) or source.is_symlink() or not source.is_file():
        fail('快照不存在', 'NO_SNAPSHOT', status=404)
    engine.dispose()
    stage = DATA / f'.restore-{uuid4().hex}.db'
    try:
        shutil.copyfile(source, stage)
        from contextlib import closing
        with closing(sqlite3.connect(stage)) as db:
            if (db.execute('PRAGMA quick_check').fetchone()[0] != 'ok'
                    or db.execute('PRAGMA foreign_key_check').fetchone()
                    or not db.execute('SELECT mode FROM sys_sandbox_meta').fetchone()):
                fail('快照校验失败', 'BAD_SNAPSHOT', status=400)
        os.replace(stage, DB)
    except sqlite3.DatabaseError:
        fail('无效的 SQLite 快照', 'BAD_SNAPSHOT', status=400)
    finally:
        stage.unlink(missing_ok=True)
