"""Legacy appeal restores copied a private reply into the shared case decision."""

import app
from tests.test_budgets_retention import linked
from tests.test_moderation import ADMIN
from tests.test_subgoals import proposal, register


def test_historical_restore_reply_is_private_even_for_new_case_participants(client, monkeypatch):
    monkeypatch.setattr(app, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, lead = register(client, "Lead")
    _, participant, owner = linked(client)
    task = client.post("/api/tasks/claim", headers=lead, json={}).json()["id"]
    goal = proposal(client, lead, task).json()["id"]
    path = "/api/research/subgoals/" + goal
    assert client.post(path + "/claim", headers=participant).is_success
    assert client.post(path + "/report", headers=participant, json={"summary": "Work"}).is_success
    target = {"kind": "subgoal", "target": goal, "reason": "Private report details"}
    rid = client.post("/api/research/flags", headers=lead, json=target).json()["id"]

    def decide(revision, status, reason):
        assert client.post(
            f"/api/admin/reports/{rid}/decision",
            headers=ADMIN,
            json={"expected_revision": revision, "status": status, "reason": reason},
        ).is_success

    decide(0, "resolved", "Initial decision")
    appeal_path = f"/api/research/cases/{rid}/appeal"
    appeal = client.post(appeal_path, headers=lead, json={"reason": "My appeal"}).json()["id"]
    # Recreate the original two linked records without disabling append-only triggers.
    private = "Confidential explanation intended for the appellant"
    decide(1, "open", private)
    with app.db() as c:
        c.execute(
            "INSERT INTO moderation_appeal_decisions VALUES(?,?,?,?,?)",
            (appeal, "legacy-reviewer", "restore", private, app.now()),
        )
    second = client.post(appeal_path, headers=participant, json={"reason": "Clarify"}).json()["id"]
    decide(2, "open", "Additional public context")
    app.init()

    neutral = "Visibility restored after appeal. Case reopened."
    for auth, route in ((owner, "/api/owners/cases"), (participant, "/api/research/cases")):
        cases = client.get(route, headers=auth).json()["cases"]
        assert private not in str(cases)
        assert [item["reason"] for item in cases[0]["decisions"]] == [
            "Additional public context",
            neutral,
            "Initial decision",
        ]
        page = client.get(f"{route}/{rid}/history?after=1&limit=1", headers=auth).json()
        assert page["decisions"][0]["reason"] == neutral and private not in str(page)
        assert page["has_more"] and page["next_after"] == 2

    appeals = client.get("/api/admin/appeals", headers=ADMIN, params={"after": appeal}).json()
    assert appeals["appeals"][0]["id"] == second
    assert appeals["appeals"][0]["case_decision"] == {"status": "open", "reason": neutral}
    assert private not in str(appeals)
    appellant = client.get("/api/research/cases", headers=lead).json()["cases"][0]
    assert appellant["appeals"][0]["review_reason"] == private
    with app.db(read_only=True) as c:
        assert (
            c.execute(
                "SELECT reason FROM moderation_decisions WHERE report=? AND revision=2", (rid,)
            ).fetchone()[0]
            == private
        )
