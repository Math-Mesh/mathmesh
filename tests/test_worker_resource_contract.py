"""Trusted subprocess simulations of worker controller limits, not Docker isolation tests."""

import subprocess
import sys

import pytest

from verifier import review

IMAGE = "sha256:" + "a" * 64


def simulate(monkeypatch, source, output_limit=None):
    original = subprocess.Popen
    calls = []
    cleanup = []

    def launch(command, **kwargs):
        calls.append(command)
        return original([sys.executable, "-c", source], **kwargs)

    monkeypatch.setattr(review.subprocess, "Popen", launch)
    monkeypatch.setattr(review.subprocess, "run", lambda command, **kwargs: cleanup.append(command))
    if output_limit is not None:
        monkeypatch.setattr(review, "MAX_OUTPUT", output_limit)
    return calls, cleanup


def test_controller_constructs_restricted_command_without_socket(monkeypatch):
    calls, _ = simulate(monkeypatch, "print(\"'mesh_target' does not depend on any axioms\")")
    ok, _ = review.check("trusted synthetic source", IMAGE)
    assert ok
    command = calls[0]
    for flag, value in [
        ("--network", "none"),
        ("--cap-drop", "ALL"),
        ("--security-opt", "no-new-privileges"),
        ("--pids-limit", "128"),
        ("--memory", "4g"),
        ("--cpus", "2"),
        ("--user", "10001:10001"),
    ]:
        assert command[command.index(flag) + 1] == value
    assert "--read-only" in command and "--privileged" not in command
    assert not any("docker.sock" in value for value in command)
    assert command[command.index("--mount") + 1].endswith("dst=/tmp/Candidate.lean,readonly")


def test_controller_output_flood_aborts_and_requests_cleanup(monkeypatch):
    _, cleanup = simulate(monkeypatch, "import os; os.write(1,b'x'*65536)", output_limit=32)
    with pytest.raises(RuntimeError, match="output limit"):
        review.check("trusted synthetic source", IMAGE)
    assert cleanup and cleanup[0][:3] == ["docker", "rm", "-f"]


def test_controller_infrastructure_exit_is_not_mathematical_rejection(monkeypatch):
    simulate(monkeypatch, "raise SystemExit(137)")
    with pytest.raises(RuntimeError, match="infrastructure failure"):
        review.check("trusted synthetic source", IMAGE)
