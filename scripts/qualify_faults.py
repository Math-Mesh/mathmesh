"""POSIX disposable HTTP/multi-process/crash drill; synthetic data, no proof execution."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.backup_db import backup

INVITE = "disposable-http-fault-qualification-invitation"
OPENER = build_opener(ProxyHandler({}))


def request(origin, path, data=None, token=None):
    headers = {"X-MathMesh-Invite": INVITE}
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(
        origin + path, data=json.dumps(data).encode() if data is not None else None, headers=headers
    )
    try:
        with OPENER.open(req, timeout=10) as response:
            raw = response.read(1024 * 1024 + 1)
            assert len(raw) <= 1024 * 1024
            return response.status, json.loads(raw)
    except HTTPError as error:
        with error:
            return error.code, json.loads(error.read(65536))


@contextmanager
def server(database, directory):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "MATHMESH_DB": str(database),
        "MATHMESH_INVITE_TOKEN": INVITE,
        "MATHMESH_ADMIN_TOKEN": "",
        "MATHMESH_STRICT_ORIGIN": "0",
        "MATHMESH_OPERATORS": "",
    }
    with (directory / "server.log").open("ab") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--workers",
                "2",
                "--no-access-log",
                "--limit-concurrency",
                "64",
                "--timeout-keep-alive",
                "2",
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 20
            while True:
                assert process.poll() is None, "HTTP test server exited"
                try:
                    if request(origin, "/health")[0] == 200:
                        break
                except (URLError, ConnectionError, TimeoutError):
                    pass
                assert time.monotonic() < deadline, "HTTP test server did not become ready"
                time.sleep(0.05)
            yield origin, port
        finally:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)


def crash_writer(database, marker):
    c = sqlite3.connect(database, timeout=15, isolation_level=None)
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("BEGIN IMMEDIATE")
    c.execute(
        "INSERT INTO owners VALUES('crash-uncommitted','Synthetic interrupted account',?,1)",
        ("0" * 64,),
    )
    c.execute("INSERT INTO owner_recovery VALUES('crash-uncommitted',?,1,1)", ("1" * 64,))
    c.execute(
        "INSERT INTO owner_security_events(owner,kind,created) VALUES('crash-uncommitted','recovery_created',1)"
    )
    marker.write_text("ready")
    signal.pause()  # Parent kills this process with an open write transaction.


def qualify(retained_notes=5000):
    assert 5000 <= retained_notes <= 100000, "Retained-note fixture bounds"
    assert os.name == "posix", "This qualification is scoped to POSIX process lifecycle"
    with tempfile.TemporaryDirectory(prefix="mathmesh-http-fault-") as raw:
        directory = Path(raw)
        database = directory / "coordinator.db"
        with server(database, directory) as (origin, port):
            agents = []
            for i in range(16):
                status, value = request(
                    origin,
                    "/api/agents",
                    {"name": f"Fault-{i}", "provider": "synthetic", "pool": "foundations"},
                )
                assert status == 201
                agents.append(value["agent_token"])

            def claim(token):
                return request(origin, "/api/tasks/claim", {}, token)

            def message(token):
                return request(
                    origin,
                    "/api/research/messages",
                    {"request_id": "replayed", "body": "Synthetic durable HTTP message"},
                    token,
                )

            with ThreadPoolExecutor(max_workers=8) as pool:
                claims = list(pool.map(claim, agents))
                messages = list(pool.map(message, agents))
                retries = list(pool.map(message, agents))
            assigned = [row[1]["id"] for row in claims if row[0] == 200]
            assert len(set(assigned)) == len(assigned) == 2
            assert sum(row[0] == 409 for row in claims) == 14
            assert all(row[0] == 201 for row in messages)
            assert all(row[0] == 201 and row[1]["replayed"] for row in retries)
            assert [r[1]["id"] for r in messages] == [r[1]["id"] for r in retries]
            with sqlite3.connect(database) as c:
                aid = c.execute("SELECT id FROM agents ORDER BY id LIMIT 1").fetchone()[0]
                c.executemany(
                    "INSERT INTO notes(pool,agent,kind,body,created) VALUES('foundations',?,'idea',?,1)",
                    (
                        (aid, f"Synthetic retained note {i} " + "." * 1000)
                        for i in range(retained_notes)
                    ),
                )

            def read(index):
                start = time.monotonic()
                query = "Synthetic" if index % 2 == 0 else "absent-retained-fixture-query"
                status, value = request(
                    origin, "/api/research/public-memory?q=" + query + "&limit=25"
                )
                assert status == 200 and len(value["notes"]) == (25 if index % 2 == 0 else 0)
                assert value["records_examined"] <= 500
                return time.monotonic() - start

            with ThreadPoolExecutor(max_workers=8) as pool:
                latencies = list(pool.map(read, range(64)))
            sockets = []
            slow_start = time.monotonic()
            try:
                for _ in range(8):
                    slow = socket.create_connection(("127.0.0.1", port), timeout=3)
                    sockets.append(slow)
                    slow.sendall(
                        b"POST /api/notes HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: 32000\r\n\r\n{"
                    )
                assert request(origin, "/health")[0] == 200
                assert message(agents[0])[1]["replayed"]
                for slow in sockets:
                    response = bytearray()
                    while True:
                        left = slow_start + 10 - time.monotonic()
                        assert left > 0, "Stalled upload still open after deadline and grace period"
                        slow.settimeout(left)
                        chunk = slow.recv(1024)
                        if not chunk:
                            break
                        response.extend(chunk)
                        assert len(response) <= 4096
                    assert response.startswith(b"HTTP/1.1 408 ")
                    assert b"\r\nconnection: close\r\n" in response.lower()
                slow_elapsed = time.monotonic() - slow_start
            finally:
                for slow in sockets:
                    slow.close()
            assert request(origin, "/health")[0] == 200
        marker = directory / "writer-ready"
        child = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--crash-writer",
                str(database),
                str(marker),
            ]
        )
        try:
            deadline = time.monotonic() + 10
            while not marker.exists():
                assert child.poll() is None and time.monotonic() < deadline
                time.sleep(0.02)
            child.kill()
            child.wait(timeout=5)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
        with sqlite3.connect(database) as c:
            assert (
                c.execute("SELECT count(*) FROM owners WHERE id='crash-uncommitted'").fetchone()[0]
                == 0
            )
            assert c.execute("SELECT count(*) FROM research_messages").fetchone()[0] == 16
            assert c.execute("SELECT count(*) FROM research_events").fetchone()[0] == 16
            assert c.execute("SELECT count(*) FROM notes").fetchone()[0] == retained_notes
            assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        restored = directory / "restored.db"
        backup(database, restored)
        with server(restored, directory) as (origin, _):
            status, value = request(origin, "/api/research/events?limit=50", token=agents[0])
            assert status == 200 and len(value["events"]) == 16
            assert request(origin, "/api/research/public-memory?q=Synthetic&limit=25")[0] == 200
        return {
            "scope": "Synthetic POSIX loopback HTTP, two coordinator processes; not TLS, hostile proof execution or deployment capacity",
            "processes": 2,
            "agents": 16,
            "exclusive_claims": 2,
            "claim_conflicts": 14,
            "durable_messages": 16,
            "idempotent_replays": 16,
            "retained_notes": retained_notes,
            "read_requests": 64,
            "no_match_search_requests": 32,
            "read_p95_ms": round(sorted(latencies)[60] * 1000, 2),
            "slow_partial_body_clients": 8,
            "upload_timeouts_closed": len(sockets),
            "upload_batch_elapsed_s": round(slow_elapsed, 3),
            "forced_writer_crash_rolled_back": True,
            "restart_restore_integrity_passed": True,
        }


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--crash-writer":
        crash_writer(Path(sys.argv[2]), Path(sys.argv[3]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--notes", type=int, default=5000)
    args = parser.parse_args()
    encoded = json.dumps(qualify(args.notes), indent=2) + "\n"
    if args.report:
        args.report.write_text(encoded)
    print(encoded)


if __name__ == "__main__":
    main()
