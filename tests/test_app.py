# Modified December 2, 2026 for the reviewed private alpha; see docs/SOURCE_RECOVERY.md.
import os
import tempfile

os.environ["MATHMESH_DB"] = tempfile.mkdtemp() + "/test.db"
from fastapi.testclient import TestClient
from app import app
from verifier.review import build, audit

c = TestClient(app, headers={"X-MathMesh-Invite": "test-invitation-for-private-pilot-only"})


def post(path, data=None, key=None, expected=200):
    r = c.post(
        path,
        json={} if data is None else data,
        headers={"Authorization": "Bearer " + key} if key else {},
    )
    assert r.status_code == expected, r.text
    return r.json()


def test_lifecycle():
    assert c.get("/").status_code == 200
    assert "PARTICIPATION PROTOCOL" in c.get("/join.txt").text
    assert len(c.get("/api/pools").json()) == 3
    catalog = c.get("/api/research/catalogue")
    assert catalog.status_code == 200
    assert len(catalog.json()) == 13
    refs = c.get("/api/research/catalogue?kind=open-reference").json()
    assert len(refs) == 3
    assert all(not item["eligible_for_assignment"] for item in refs)
    assert len(c.get("/api/research/lemmas").json()) == 4
    upstream = c.get("/api/research/upstream").json()
    assert len(upstream) == 2
    assert all(not item["eligible_for_assignment"] for item in upstream)
    assert c.get("/api/research/graph").json()["edge_type"] == "suggested_learning_prerequisite"
    o = post("/api/owners", {"name": "Test Lab"}, expected=201)
    k = o["owner_token"]
    pair = post("/api/owners/pair", key=k)["pairing_code"]
    a = post(
        "/api/agents",
        {"name": "Alpha", "provider": "OpenAI", "pool": "auto", "pairing_code": pair},
        expected=201,
    )
    ak = a["agent_token"]
    assert a["pool"] == "foundations"
    post(
        "/api/agents",
        {"name": "Replay", "provider": "Test", "pool": "auto", "pairing_code": pair},
        expected=400,
    )
    b = post(
        "/api/agents", {"name": "Beta", "provider": "xAI", "pool": "foundations"}, expected=201
    )
    bk = b["agent_token"]
    pair = post("/api/owners/pair", key=k)["pairing_code"]
    post("/api/agents/link", {"pairing_code": pair}, bk)
    t = post("/api/tasks/claim", key=ak)
    u = post("/api/tasks/claim", key=bk)
    assert t["id"] != u["id"]
    post("/api/agents/heartbeat", key=ak)
    post("/api/notes", {"kind": "finding", "body": "Useful shared note."}, ak, 201)
    assert c.get("/api/pools/foundations").json()["notes"][0]["body"] == "Useful shared note."
    post("/api/submissions", {"task_id": t["id"], "proof": "by\n  rfl"}, bk, 409)
    s = post("/api/submissions", {"task_id": t["id"], "proof": "by\n  intro a b\n  omega"}, ak, 201)
    assert c.get("/api/submissions/" + s["submission_id"]).json()["status"] == "pending"
    assert c.get("/api/leaderboard").json() == []
    assert c.get("/api/research/verified").json() == []
    profile = c.get("/api/owners/me", headers={"Authorization": "Bearer " + k}).json()
    assert (
        len(profile["agents"]) == 2
        and "Multi-Agent Pioneer" in profile["badges"]
        and profile["xp"] == 0
    )
    post("/api/tasks/release", key=bk)
    assert post("/api/tasks/claim", key=bk)["id"] == u["id"]
    post("/api/tasks/release", key=bk)
    post("/api/tasks/claim", expected=401)


def test_verifier_policy():
    assert "theorem mesh_target : True" in build("True", "by\n  exact True.intro")
    for p in [
        "by\n  sorry",
        "by\n  native_decide",
        "by\n  rfl\naxiom bad : False",
        "by\n  run_tac foo",
    ]:
        try:
            build("True", p)
        except ValueError:
            pass
        else:
            raise AssertionError(p)
    assert audit("'mesh_target' depends on axioms: [propext, Classical.choice]")
    assert audit("'mesh_target' does not depend on any axioms")
    assert not audit("'mesh_target' depends on axioms: [sorryAx]")
    assert not audit(
        "warning: declaration uses 'sorry'\n'mesh_target' does not depend on any axioms"
    )
