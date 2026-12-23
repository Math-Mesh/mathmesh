"""Deliberately weakened synthetic Docker settings must fail before release evidence prints."""

from dataclasses import replace
import json
import re

import pytest

from scripts import container_policy as policy

CONTAINER = "b" * 64
LOCK = (policy.ROOT / "requirements.txt").read_text()
PACKAGES = re.findall(r"^([\w.-]+)==([\w.-]+)", LOCK, re.M)


@pytest.fixture
def info():
    return {
        "Image": "sha256:" + "a" * 64,
        "State.Running": True,
        "State.StartedAt": "start",
        "HostConfig.Privileged": False,
        "HostConfig.ReadonlyRootfs": True,
        "HostConfig.CapAdd": None,
        "HostConfig.CapDrop": ["ALL"],
        "HostConfig.SecurityOpt": ["no-new-privileges:true"],
        "HostConfig.PidMode": "",
        "HostConfig.IpcMode": "private",
        "HostConfig.Memory": 536870912,
        "HostConfig.NanoCpus": 750000000,
        "HostConfig.PidsLimit": 128,
        "HostConfig.NetworkMode": "project_default",
        "NetworkSettings.Ports": {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]},
        "HostConfig.Tmpfs": {"/tmp": "noexec,nosuid,size=32m"},
        "Mounts": [
            {"Destination": "/app/data", "Type": "volume", "Name": "private-volume", "RW": True}
        ],
    }


@pytest.fixture
def proc():
    return {
        "Uid": ["10001"] * 4,
        "NoNewPrivs": ["1"],
        "Seccomp": ["2"],
        **{k: ["0" * 16] for k in ("CapEff", "CapPrm", "CapBnd")},
        "packages": PACKAGES.copy(),
        "installer_present": False,
    }


def test_bounded_inspect_and_public_evidence(monkeypatch, info, proc):
    def docker(*args):
        if args[0] == "compose":
            return CONTAINER
        if args[0] == "inspect":
            assert args[-1] == CONTAINER and ".Config.Env" not in args[-2]
            assert set(info) == set(policy.FIELDS)
            return "\n".join(json.dumps(info[k]) for k in policy.FIELDS)
        assert args[0] == "exec" and args[1] == CONTAINER
        return json.dumps(proc)

    monkeypatch.setattr(policy, "docker", docker)
    before = policy.inspect_running()
    info["State.StartedAt"] = "after"
    info["Mounts"].append({"Destination": "/tmp", "Type": "tmpfs"})
    result = policy.report(before, policy.inspect_running())
    assert result["restart_verified"] and result["locked_packages"] == len(PACKAGES)
    assert result["image_id"] == info["Image"]
    assert CONTAINER not in json.dumps(result) and "private-volume" not in json.dumps(result)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("Privileged", True),
        ("ReadonlyRootfs", False),
        ("CapAdd", ["NET_ADMIN"]),
        ("CapDrop", None),
        ("SecurityOpt", []),
        ("PidMode", "host"),
        ("IpcMode", "host"),
        ("NetworkMode", "host"),
        ("Memory", 0),
        ("NanoCpus", 0),
        ("PidsLimit", 0),
        ("Tmpfs", {"/tmp": "size=32m,nosuid"}),
    ],
)
def test_compose_drift(field, bad, info, proc):
    info["HostConfig." + field] = bad
    with pytest.raises(policy.PolicyError):
        policy.validate(CONTAINER, info, proc, LOCK)


@pytest.mark.parametrize("field", ["NoNewPrivs", "Seccomp", "Uid", "CapBnd", "CapEff", "CapPrm"])
def test_actual_process_drift(field, info, proc):
    proc[field] = ["0"]
    with pytest.raises(policy.PolicyError):
        policy.validate(CONTAINER, info, proc, LOCK)


def test_no_additional_mounts_or_public_ports(info, proc):
    info["Mounts"].append({"Type": "bind", "Destination": "/extra"})
    with pytest.raises(policy.PolicyError):
        policy.validate(CONTAINER, info, proc, LOCK)
    info["Mounts"].pop()
    info["NetworkSettings.Ports"]["8080/tcp"][0]["HostIp"] = "0.0.0.0"
    with pytest.raises(policy.PolicyError):
        policy.validate(CONTAINER, info, proc, LOCK)


@pytest.mark.parametrize(
    "installed",
    [
        PACKAGES[1:],
        PACKAGES + [("pip", "25.0.1")],
        PACKAGES + [("extra", "1")],
        PACKAGES + [("Pydantic_Core", "1")],
        PACKAGES[:-1],
        [(PACKAGES[0][0], "0")] + PACKAGES[1:],
    ],
)
def test_inventory_drift(installed):
    with pytest.raises(policy.PolicyError):
        policy.check_packages(LOCK, installed)


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"started": "new", "volume": "another"},
        {"started": "new", "image": "another"},
        {"started": "new", "container": "another"},
    ],
)
def test_no_restart_or_changed_identity(change, info, proc):
    before = policy.validate(CONTAINER, info, proc, LOCK)
    with pytest.raises(policy.PolicyError):
        policy.report(before, replace(before, **change))


def test_multiple_coordinators_refused_before_exec(monkeypatch):
    monkeypatch.setattr(policy, "docker", lambda *args: CONTAINER + "\n" + CONTAINER)
    with pytest.raises(policy.PolicyError):
        policy.inspect_running()


@pytest.mark.parametrize("state", [True, None])
def test_installer_probe_required(state, info, proc):
    proc["installer_present"] = state
    with pytest.raises(policy.PolicyError, match="installer"):
        policy.validate(CONTAINER, info, proc, LOCK)
