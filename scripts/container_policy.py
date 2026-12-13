"""Verify the running private Compose coordinator. Emit only bounded, public build evidence."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
FIELDS = (
    "Image",
    "State.Running",
    "State.StartedAt",
    "HostConfig.Privileged",
    "HostConfig.ReadonlyRootfs",
    "HostConfig.CapAdd",
    "HostConfig.CapDrop",
    "HostConfig.SecurityOpt",
    "HostConfig.Memory",
    "HostConfig.NanoCpus",
    "HostConfig.PidsLimit",
    "HostConfig.NetworkMode",
    "NetworkSettings.Ports",
    "Mounts",
    "HostConfig.Tmpfs",
    "HostConfig.PidMode",
    "HostConfig.IpcMode",
)
# PID 1 is the server, not the short-lived probe. Never read its command line or environment.
PROBE = """
import importlib.metadata as metadata
import importlib.util
import shutil
import sysconfig
import json
from pathlib import Path
fields = {}
for line in Path('/proc/1/status').read_text().splitlines():
    key, _, value = line.partition(':')
    if key in ('Uid', 'CapEff', 'CapPrm', 'CapBnd', 'NoNewPrivs', 'Seccomp'):
        fields[key] = value.split()
seeds = Path(sysconfig.get_path("stdlib")) / "ensurepip" / "_bundled"
fields["installer_present"] = (
    importlib.util.find_spec("pip") is not None
    or any(shutil.which(name) for name in ("pip","pip3","pip3.12"))
    or any(seeds.glob("pip-*.whl"))
    or any(Path("/usr/share/python-wheels").glob("pip-*.whl"))
)
fields['packages'] = [(d.metadata['Name'],d.version) for d in metadata.distributions()]
print(json.dumps(fields))
"""


class PolicyError(RuntimeError):
    pass


def require(ok, check):
    if not ok:
        raise PolicyError("Coordinator runtime check failed: " + check)


def package_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def check_packages(lock, installed):
    expected = {}
    for line in lock.splitlines():
        if not line or line.startswith(("#", " ", "\t")):
            continue
        match = re.fullmatch(r"([\w.-]+)==([\w.+-]+)\s*\\?", line)
        require(match, "pinned requirements")
        key = package_name(match[1])
        require(key not in expected, "unique requirements")
        expected[key] = match[2]
    require(expected and "fastapi" in expected and "uvicorn" in expected, "runtime lock")
    packages = {}
    for name, version in installed:
        key = package_name(name)
        require(key not in packages, "duplicate distribution")
        packages[key] = version
    require(packages == expected, "installed package set and versions")
    return len(expected)


@dataclass(frozen=True)
class Snapshot:
    container: str
    started: str
    volume: str
    image: str
    packages: int

    def compare_restart(self, other):
        require(self.started != other.started, "restart observed")
        require(
            (self.container, self.volume, self.image, self.packages)
            == (other.container, other.volume, other.image, other.packages),
            "stable restart identity",
        )


def validate(container, info, proc, lock):
    require(re.fullmatch("[0-9a-f]{64}", container), "one container")
    require(re.fullmatch("sha256:[0-9a-f]{64}", info["Image"]), "image ID")
    require(info["State.Running"] is True and info["State.StartedAt"], "running state")
    require(
        info["HostConfig.Privileged"] is False and info["HostConfig.ReadonlyRootfs"] is True,
        "read-only unprivileged container",
    )
    require(
        not info["HostConfig.CapAdd"] and info["HostConfig.CapDrop"] == ["ALL"],
        "dropped capabilities",
    )
    require(
        info["HostConfig.SecurityOpt"] in (["no-new-privileges:true"], ["no-new-privileges"]),
        "security options",
    )
    require(
        info["HostConfig.PidMode"] == "" and info["HostConfig.IpcMode"] in ("", "private"),
        "private namespaces",
    )
    require(
        info["HostConfig.Memory"] == 512 * 1024 * 1024
        and info["HostConfig.NanoCpus"] == 750000000
        and info["HostConfig.PidsLimit"] == 128,
        "resource limits",
    )
    require(
        info["HostConfig.NetworkMode"] != "host"
        and info["NetworkSettings.Ports"]
        == {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]},
        "loopback publication",
    )
    tmp = info["HostConfig.Tmpfs"]
    require(
        isinstance(tmp, dict)
        and set(tmp) == {"/tmp"}
        and set(tmp["/tmp"].split(",")) == {"size=32m", "noexec", "nosuid"},
        "temporary storage",
    )
    volumes = []
    for mount in info["Mounts"]:
        if mount["Type"] == "tmpfs" and mount["Destination"] == "/tmp":
            continue
        require(
            mount["Type"] == "volume"
            and mount["Destination"] == "/app/data"
            and mount["RW"] is True,
            "data mount",
        )
        volumes.append(mount["Name"])
    require(len(volumes) == 1 and volumes[0], "one named data volume")
    require(proc.get("Uid") == ["10001"] * 4, "server UID")
    require(proc.get("NoNewPrivs") == ["1"] and proc.get("Seccomp") == ["2"], "kernel restrictions")
    require(
        all(proc.get(key) == ["0000000000000000"] for key in ("CapEff", "CapPrm", "CapBnd")),
        "kernel capabilities",
    )
    require(proc.get("installer_present") is False, "no runtime pip installer")
    count = check_packages(lock, proc["packages"])
    return Snapshot(container, info["State.StartedAt"], volumes[0], info["Image"], count)


def docker(*args):
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True, timeout=30, cwd=ROOT
    ).stdout.strip()


def inspect_running():
    container = docker("compose", "ps", "--quiet", "web")
    require(re.fullmatch("[0-9a-f]{64}", container), "one active web service")
    template = "\n".join("{{json ." + field + "}}" for field in FIELDS)
    lines = docker("inspect", "--type", "container", "--format", template, container).splitlines()
    info = dict(zip(FIELDS, map(json.loads, lines), strict=True))
    proc = json.loads(docker("exec", container, "python", "-I", "-B", "-c", PROBE))
    return validate(container, info, proc, (ROOT / "requirements.txt").read_text())


def report(before, after):
    before.compare_restart(after)
    base = (ROOT / "Dockerfile").read_text().splitlines()[0].removesuffix(" AS patched")
    require(re.fullmatch(r"FROM ubuntu:24\.04@sha256:[0-9a-f]{64}", base), "base image pin")
    return {
        "base": base.removeprefix("FROM "),
        "image_id": after.image,
        "lock_sha256": hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest(),
        "locked_packages": after.packages,
        "runtime_pip_present": False,
        "restart_verified": True,
    }
