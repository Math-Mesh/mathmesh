import os
import tempfile

import pytest

os.environ["MATHMESH_DB"] = tempfile.mkdtemp(prefix="mathmesh-tests-") + "/initial.db"
os.environ["MATHMESH_OPERATORS"] = ""
os.environ["MATHMESH_STRICT_ORIGIN"] = "0"
os.environ["MATHMESH_ADMIN_TOKEN"] = ""
os.environ["MATHMESH_INVITE_TOKEN"] = "test-invitation-for-private-pilot-only"
import app as coordinator
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setattr(coordinator, "DB", str(tmp_path / "test.db"))
    monkeypatch.setattr(coordinator, "INVITE", "test-invitation-for-private-pilot-only")
    coordinator._requests.clear()
    coordinator.init()


@pytest.fixture
def client():
    with TestClient(
        coordinator.app, headers={"X-MathMesh-Invite": coordinator.INVITE}
    ) as test_client:
        yield test_client
