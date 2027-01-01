"""The private operator scopes, credential rotation and reversible decision boundaries."""

from concurrent.futures import ThreadPoolExecutor
import json
import secrets

import pytest

import app
from operator_access import SCOPES, load_operators
from tests.test_casework import flagged
from tests.test_moderation import ADMIN


def token():
    return "mmop_" + secrets.token_urlsafe(32)


def bearer(key):
    return {"Authorization": "Bearer " + key}


def record(scope, key, alias=None):
    return {"scope": scope, "alias": alias or scope + "-desk", "sha256": app.digest(key)}


def configure(monkeypatch, entries):
    monkeypatch.setattr(app, "OPERATORS", load_operators(json.dumps(entries), "", app.INVITE))


@pytest.fixture
def roster(monkeypatch):
    keys = {scope: token() for scope in SCOPES}
    configure(monkeypatch, [record(scope, key) for scope, key in keys.items()])
    return keys


def test_no_ambiguous_or_insecure_configurations():
    key = token()
    entry = record("moderation", key)
    raw = json.dumps([entry])
    assert not load_operators("", "", "")
    for bad in [
        "null",
        "{}",
        "[]",
        " [",
        raw.replace('"scope":', '"scope":"privacy","scope":'),
        json.dumps([entry | {"alias": "My name"}]),
        json.dumps([entry | {"scope": "everything"}]),
        json.dumps([entry | {"scope": True}]),
        json.dumps([entry | {"token": key}]),
        json.dumps([entry | {"sha256": key}]),
        json.dumps([entry, record("privacy", key)]),
        json.dumps([entry, record("moderation", token())]),
        json.dumps([record("privacy", token(), f"desk-{i}") for i in range(33)]),
        " " * 8193,
    ]:
        with pytest.raises(RuntimeError) as err:
            load_operators(bad, "", "invite")
        assert key not in str(err.value)
    for args in [(raw, key, ""), (raw, "", key), ("", key, key)]:
        with pytest.raises(RuntimeError):
            load_operators(*args)


GETS = {
    "reports": "moderation",
    "appeals": "appeals",
    "audit": "audit",
    "pool-proposals": "pools",
    "privacy-requests": "privacy",
}
WRITES = {
    "reports/1/decision": (
        "moderation",
        {"status": "open", "expected_revision": 0, "reason": "decision"},
    ),
    "moderation": (
        "moderation",
        {
            "kind": "note",
            "target": "1",
            "reason": "decision",
            "hidden": True,
            "expected_revision": 0,
        },
    ),
    "appeals/1/decision": ("appeals", {"outcome": "uphold", "reason": "review"}),
    "pool-proposals/review": (
        "pools",
        {"proposal_id": 1, "expected_revision": 0, "action": "approve", "reason": "decision"},
    ),
    "privacy-requests/1/response": (
        "privacy",
        {"status": "reviewed", "body": "reply", "expected_response_id": 0},
    ),
}


@pytest.mark.parametrize("scope", SCOPES)
def test_access_matrix_and_no_fallback(client, roster, scope):
    key = roster[scope]
    headers = bearer(key)
    access = client.get("/api/admin/access", headers=headers)
    assert access.json() == {"mode": "named", "scopes": [scope]}
    assert "no-store" in access.headers["cache-control"]
    for route, required in GETS.items():
        response = client.get("/api/admin/" + route, headers=headers)
        assert response.status_code == (200 if required == scope else 403)
        assert key not in response.text and app.digest(key) not in response.text
    for route, (required, payload) in WRITES.items():
        response = client.post("/api/admin/" + route, json=payload, headers=headers)
        assert response.status_code == (404 if required == scope else 403)
    for invalid in [ADMIN, bearer(token()), bearer(app.INVITE), bearer(app.digest(key)), {}]:
        assert client.get("/api/admin/access", headers=invalid).status_code == 401
    assert client.get("/api/owners/me", headers=headers).status_code == 401
    with app.db(read_only=True) as c:
        events = c.execute("SELECT actor,action FROM admin_audit").fetchall()
        assert len(events) == 2 and events[0]["action"] == "read_access"
        assert all(e["actor"] == f"staff:{scope}-desk:{app.digest(key)[:16]}" for e in events)


def test_no_unscoped_admin_route(client):
    paths = client.get("/openapi.json").json()["paths"]
    expected = set(GETS) | {
        "access",
        "reports/{report}/decision",
        "moderation",
        "appeals/{appeal_id}/decision",
        "pool-proposals/review",
        "privacy-requests/{rid}/response",
    }
    assert {
        path.removeprefix("/api/admin/") for path in paths if path.startswith("/api/admin/")
    } == expected


def test_stale_visibility_fails_closed_both_when_missing_and_racing(client, roster):
    headers = bearer(roster["moderation"])
    _, _, a, _, target = flagged(client)
    new = client.post("/api/notes", headers=a, json={"kind": "idea", "body": "unreported"}).json()[
        "id"
    ]
    path = "/api/admin/moderation"
    data = target | {"hidden": True}
    assert client.post(path, json=data, headers=headers).status_code == 409
    assert (
        client.post(
            path, json=data | {"expected_revision": 0, "target": str(new)}, headers=headers
        ).status_code
        == 404
    )

    def hide(_):
        return client.post(path, json=data | {"expected_revision": 0}, headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(hide, [1, 2])) == [200, 409]
    report = client.get("/api/admin/reports", headers=headers).json()["reports"][0]
    assert report["visibility_revision"] == 1 and report["hidden"]
    assert client.post(
        path, json=data | {"expected_revision": 1, "hidden": False}, headers=headers
    ).is_success
    assert hide(None) == 409
    events = client.get("/api/admin/audit", headers=bearer(roster["audit"])).json()["events"]
    assert [e["action"] for e in events] == ["hide", "read_reports", "restore"]
    assert all("reason" not in e and "target" not in e for e in events)


def test_named_appeals_separate_decision_author_across_rotation_and_roster_changes(
    client, roster, monkeypatch
):
    _, owner, reporter, rid, target = flagged(client)
    initial = roster["moderation"]
    assert client.post(
        "/api/admin/moderation",
        headers=bearer(initial),
        json=target | {"hidden": True, "expected_revision": 0},
    ).is_success
    assert client.post(
        f"/api/admin/reports/{rid}/decision",
        headers=bearer(initial),
        json={"status": "resolved", "expected_revision": 0, "reason": "Shared explanation"},
    ).is_success
    appeal = client.post(
        f"/api/owners/cases/{rid}/appeal", headers=owner, json={"reason": "Reconsider"}
    ).json()["id"]
    info = client.get("/api/admin/appeals", headers=bearer(roster["appeals"])).json()["appeals"][0]
    assert info["case_decision"]["reason"] == "Shared explanation"
    assert "actor" not in info and "actor_type" not in info and "Private reporter" not in str(info)

    def review(headers):
        return client.post(
            f"/api/admin/appeals/{appeal}/decision",
            headers=headers,
            json={"outcome": "restore", "reason": "Restored"},
        )

    rotated = token()
    configure(monkeypatch, [record("appeals", rotated, "moderation-desk")])
    assert review(bearer(rotated)).status_code == 403
    assert review(bearer(initial)).status_code == 401
    configure(monkeypatch, [record("appeals", initial, "different-name")])
    assert review(bearer(initial)).status_code == 403
    monkeypatch.setattr(app, "OPERATORS", ())
    monkeypatch.setattr(app, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    assert review(ADMIN).status_code == 409
    monkeypatch.setattr(app, "ADMIN_TOKEN", "")
    configure(monkeypatch, [record("appeals", roster["appeals"])])
    assert review(bearer(roster["appeals"])).json() == {
        "id": appeal,
        "outcome": "restore",
        "independent_panel_verified": False,
    }
    assert review(bearer(roster["appeals"])).status_code == 409
    participant = client.get(f"/api/research/cases/{rid}/history", headers=reporter).json()
    assert "Restored" not in str(participant) and "Case reopened" in str(participant)
    assert (
        client.get("/api/owners/cases", headers=owner).json()["cases"][0]["appeals"][0][
            "review_reason"
        ]
        == "Restored"
    )
    assert client.get("/api/pools/foundations").json()["notes"][0]["body"] == "Research text"


def test_audit_pagination_has_a_stable_upper_bound(client, roster):
    with app.db() as c:
        c.executemany(
            "INSERT INTO admin_audit(actor,action,kind,target,reason,created) VALUES('staff','test','note','12','internal',?)",
            [(i,) for i in range(100)],
        )
    h = bearer(roster["audit"])
    first = client.get("/api/admin/audit", headers=h).json()
    assert first["through"] == 100 and first["next_after"] == 50 and first["has_more"]
    second = client.get(
        "/api/admin/audit", headers=h, params={"after": 50, "through": first["through"]}
    ).json()
    assert not second["has_more"] and second["next_after"] == 100
    assert "internal" not in str(second)
    assert client.get("/api/admin/audit?after=100", headers=h).json()["through"] == 102


def test_delegated_report_author_can_appeal_without_private_report_reason(client, roster):
    from tests.test_budgets_retention import linked
    from tests.test_subgoals import proposal, register

    _, lead = register(client, "Lead")
    _, agent, owner = linked(client)
    _, outside = register(client, "Observer")
    task = client.post("/api/tasks/claim", headers=lead, json={}).json()["id"]
    goal = proposal(client, lead, task).json()["id"]
    path = "/api/research/subgoals/" + goal
    client.post(path + "/claim", headers=agent)
    assert client.post(path + "/report", headers=agent, json={"summary": "Research"}).is_success
    report = client.post(
        "/api/research/flags",
        headers=lead,
        json={"kind": "subgoal", "target": goal, "reason": "Private flag"},
    ).json()["id"]
    assert client.post(
        f"/api/admin/reports/{report}/decision",
        headers=bearer(roster["moderation"]),
        json={"status": "resolved", "expected_revision": 0, "reason": "Decision"},
    ).is_success
    for h, path in [(owner, "/api/owners/cases"), (agent, "/api/research/cases")]:
        cases = client.get(path, headers=h).json()["cases"]
        assert cases[0]["id"] == report and "Private flag" not in str(cases)
        assert (
            client.post(
                f"{path}/{report}/appeal", headers=h, json={"reason": "More information"}
            ).status_code
            == 201
        )
    assert not client.get("/api/research/cases", headers=outside).json()["cases"]
    assert client.get(f"/api/research/cases/{report}/history", headers=outside).status_code == 404
