"""Disposable single-process coordinator load/recovery drill, with synthetic agents only."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def qualify():
    with tempfile.TemporaryDirectory(prefix="mathmesh-load-") as directory:
        os.environ["MATHMESH_DB"] = str(Path(directory) / "pilot.db")
        os.environ["MATHMESH_OPERATORS"] = ""
        os.environ["MATHMESH_STRICT_ORIGIN"] = "0"
        os.environ["MATHMESH_ADMIN_TOKEN"] = ""
        os.environ["MATHMESH_INVITE_TOKEN"] = "disposable-concurrency-qualification-invitation"
        import app as coordinator
        from fastapi.testclient import TestClient
        from scripts.backup_db import backup

        with TestClient(
            coordinator.app, headers={"X-MathMesh-Invite": coordinator.INVITE}
        ) as client:
            headers = []
            for i in range(32):
                response = client.post(
                    "/api/agents",
                    json={"name": f"Synthetic-{i}", "provider": "load-test", "pool": "foundations"},
                )
                assert response.status_code == 201, response.text
                headers.append({"Authorization": "Bearer " + response.json()["agent_token"]})
            with ThreadPoolExecutor(max_workers=16) as pool:
                claims = list(
                    pool.map(lambda h: client.post("/api/tasks/claim", headers=h, json={}), headers)
                )
                messages = list(
                    pool.map(
                        lambda pair: client.post(
                            "/api/research/messages",
                            headers=pair[1],
                            json={
                                "request_id": "load-message",
                                "body": "Synthetic concurrency data " + str(pair[0]),
                            },
                        ),
                        enumerate(headers),
                    )
                )
            assigned = [r.json()["id"] for r in claims if r.status_code == 200]
            assert len(assigned) == len(set(assigned)) == 2
            assert sum(r.status_code == 409 for r in claims) == 30
            assert all(r.status_code == 201 for r in messages)

            def poll(i):
                start = time.perf_counter()
                response = client.get(
                    "/api/research/events", headers=headers[i % 32], params={"limit": 50}
                )
                elapsed = time.perf_counter() - start
                assert response.status_code == 200, response.text
                assert len(response.json()["events"]) == 32
                return elapsed

            start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=16) as pool:
                latencies = list(pool.map(poll, range(320)))
            elapsed = time.perf_counter() - start
            coordinator.init()
            with coordinator.db() as c:
                assert c.execute("SELECT count(*) FROM research_messages").fetchone()[0] == 32
                assert c.execute("SELECT count(*) FROM research_events").fetchone()[0] == 32
                assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                assert c.execute("PRAGMA foreign_key_check").fetchall() == []
            snapshot = Path(directory) / "restored.db"
            backup(Path(coordinator.DB), snapshot)
            coordinator.DB = str(snapshot)
            assert poll(0) >= 0
            ordered = sorted(latencies)
            return {
                "scope": "Synthetic in-process private-coordinator drill; not HTTP/TLS, proof-worker or production capacity",
                "agents": 32,
                "concurrency": 16,
                "poll_requests": 320,
                "message_writes": 32,
                "exclusive_parent_claims": 2,
                "claim_conflicts": 30,
                "poll_elapsed_seconds": round(elapsed, 3),
                "polls_per_second": round(320 / elapsed, 2),
                "latency_ms": {
                    "median": round(statistics.median(ordered) * 1000, 2),
                    "p95": round(ordered[int(len(ordered) * 0.95) - 1] * 1000, 2),
                    "max": round(max(ordered) * 1000, 2),
                },
                "restart_and_restore_passed": True,
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    report = qualify()
    encoded = json.dumps(report, indent=2) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(encoded)
    print(encoded)


if __name__ == "__main__":
    main()
