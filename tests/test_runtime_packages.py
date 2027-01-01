"""Synthetic package and loader records. No host Docker or participant data."""

import json
from types import SimpleNamespace

import pytest

from scripts import runtime_packages as runtime
from scripts import triage_ci as ci

IMAGE = "sha256:" + "0" * 64
CONTAINER = "b" * 64
KEY = "CVE-2000-1234"
ROW = {"package": "private-bin", "version": "1.0", "id": KEY}
MANIFEST = """libc6\t2.1\tinstalled
private-bin\t1.0\tinstalled
absent\t2.1\tconfig-files
---FILES---
/var/lib/dpkg/info/libc6:amd64.list:/usr/lib/demo/libc.so.6
/var/lib/dpkg/info/private-bin.list:/usr/lib/demo/fixture.so
/var/lib/dpkg/info/absent.list:/usr/lib/demo/fixture.so
"""
MAPS = """0-1 r-xp 1 00:01 3 /lib/demo/libc.so.6
0-1 r-xp 1 00:01 4 /usr/lib/demo/fixture.so
0-1 r--p 1 00:01 5 /etc/ignore
0-1 r-xp 1 00:01 6 /app/unowned.so
"""


@pytest.mark.parametrize("job", ["container", "worker"])
def test_sample_matches_exact_image_and_keeps_private_details_local(monkeypatch, job):
    def fake(*args):
        if args[0] == "run":
            assert args[-3] == IMAGE and "--network=none" in args and "--read-only" in args
            if args[-1] == runtime.MANIFEST:
                return SimpleNamespace(stdout=MANIFEST)
            assert args[-1] == runtime.LEAN and job == "worker"
            return SimpleNamespace(
                stdout="Nat : Type",
                stderr="3: calling init: /lib/demo/libc.so.6\n3: calling init: /app/other.so",
            )
        assert job == "container"
        if args[0] == "compose":
            return SimpleNamespace(stdout=CONTAINER)
        assert CONTAINER in args
        if args[0] == "inspect":
            return SimpleNamespace(stdout=IMAGE)
        assert args[-1] == "/proc/1/maps"
        return SimpleNamespace(stdout=MAPS)

    monkeypatch.setattr(runtime, "docker", fake)
    sample = runtime.observe(IMAGE, job)
    counts = ci.summarize([ROW, ROW], {}, {}, set(), runtime=(sample, {"private-bin": {"1.0"}}))
    assert counts["runtime"]["paths_without_unique_owner"] == 1
    seen = counts["runtime"]["pending_ids_with_observed_package"]
    assert seen == ({"unknown": 1} if job == "container" else {})
    assert counts["package_matches"]["manual"] == 2
    for marker in (KEY, "private-bin", "libc6", "/app", "fixture.so", CONTAINER):
        assert marker not in json.dumps(counts)


def test_cross_image_evidence_is_refused(monkeypatch):
    def fake(*args):
        assert args[0] in {"compose", "inspect"}
        return SimpleNamespace(stdout=CONTAINER if args[0] == "compose" else "other-image")

    monkeypatch.setattr(runtime, "docker", fake)
    with pytest.raises(ValueError):
        runtime.running_paths(IMAGE)


def test_unknown_owner_and_version_do_not_give_credit(monkeypatch):
    manifest = MANIFEST + "/var/lib/dpkg/info/private-bin.list:/lib/demo/libc.so.6\n"
    monkeypatch.setattr(runtime, "isolated", lambda *a: SimpleNamespace(stdout=manifest))
    monkeypatch.setattr(runtime, "running_paths", lambda image: {"/lib/demo/libc.so.6"})
    with pytest.raises(ValueError):
        runtime.observe(IMAGE, "container")
    sample = ({"private-bin": "2.0"}, set(), {})
    with pytest.raises(ValueError):
        runtime.prioritize([ROW], sample, {}, {KEY: "high"})


def test_newer_version_is_separate_from_observation():
    sample = ({"private-bin": "1.0"}, set(), {})
    ranks = {KEY: "high"}
    data = runtime.prioritize([ROW, ROW], sample, {"private-bin": {"1:0.9"}}, ranks)
    assert data["pending_ids_with_newer_binary"] == {"high": 1}
    assert data["pending_ids_with_observed_package"] == {}
    assert runtime.prioritize([ROW], sample, {}, ranks)["pending_ids_without_index_entry"] == 1
    assert runtime.newer("1.0-1ubuntu1.10", "1.0-1ubuntu1.9")
    assert not runtime.newer("1.0~rc1", "1.0")
    with pytest.raises(ValueError):
        runtime.newer("--bad", "1.0")
