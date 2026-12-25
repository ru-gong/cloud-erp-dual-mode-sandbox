"""Never reset or write to the user's running account."""
from pathlib import Path
from tempfile import TemporaryDirectory
import pytest
from fastapi.testclient import TestClient
from backend.app import database as db
from backend.app.main import app


@pytest.fixture
def client(monkeypatch):
    db.DATA.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='test-', dir=db.DATA) as tmp:
        folder = Path(tmp)
        monkeypatch.setattr(db,'DATA',folder)
        monkeypatch.setattr(db,'DB',folder/'erp_sandbox.db')
        monkeypatch.setattr(db,'SNAPSHOTS',folder/'snapshots')
        monkeypatch.setattr(db,'engine',db.make_engine(db.DB))
        with TestClient(app) as c:
            yield c
