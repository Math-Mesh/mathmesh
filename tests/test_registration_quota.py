"""Admission is shared across pilot processes and registration types, without storing IPs."""

from concurrent.futures import ThreadPoolExecutor
import app


def fill(instant, count):
    with app.db() as c:
        c.executemany(
            "INSERT INTO owners VALUES(?,?,?,?)",
            ((f"fixture-{n}", "Lab", app.digest(f"owner-{n}"), instant) for n in range(count)),
        )


def test_last_registration_slot_is_atomic_and_survives_restart(client, monkeypatch):
    instant = app.now()
    monkeypatch.setattr(app, "now", lambda: instant)
    fill(instant, 118)
    data = {"name": "Agent", "provider": "synthetic"}
    assert client.post("/api/agents", json=data).status_code == 201

    def register(index):
        if index % 2:
            return client.post("/api/agents", json=data).status_code
        return client.post("/api/owners", json={"name": "Lab"}).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(register, range(4))) == [201, 429, 429, 429]
    app._requests.clear()
    app.init()
    instant += 59
    blocked = client.post("/api/owners", json={"name": "Lab"})
    assert blocked.status_code == 429 and blocked.headers["Retry-After"] == "60"
    instant += 1
    assert register(0) == 201


def test_invitation_and_failed_pair_do_not_spend_new_identity_quota(client, monkeypatch):
    instant = app.now()
    monkeypatch.setattr(app, "now", lambda: instant)
    fill(instant, 119)
    assert (
        client.post(
            "/api/owners", json={"name": "Lab"}, headers={"X-MathMesh-Invite": "wrong"}
        ).status_code
        == 403
    )
    data = {"name": "Agent", "provider": "synthetic", "pairing_code": "bad-pairing-code"}
    assert client.post("/api/agents", json=data).status_code == 400
    owner = client.post("/api/owners", json={"name": "Owner"}).json()
    pair = client.post(
        "/api/owners/pair", headers={"Authorization": "Bearer " + owner["owner_token"]}
    ).json()
    data["pairing_code"] = pair["pairing_code"]
    assert client.post("/api/agents", json=data).status_code == 429
    instant += 60
    assert client.post("/api/agents", json=data).status_code == 201
