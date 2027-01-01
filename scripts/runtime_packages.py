"""Count private package observations from the two controlled CI fixtures."""

from collections import Counter, defaultdict
from functools import lru_cache
import os
import re
import subprocess
from uuid import uuid4

from scripts.review_advisories import require
from scripts.scan_image import ID

# No command line, environment, source content or participant input is collected.
MANIFEST = r"""
dpkg-query -W -f='${Package}\t${Version}\t${db:Status-Status}\n'
echo ---FILES---
grep -H '^/' /var/lib/dpkg/info/*.list
"""
LEAN = """
export LEAN_PATH="$(cat /home/lean/lean-path)"
printf 'import Mathlib\n#check Nat\n' > /tmp/Observed.lean
export LD_DEBUG=libs
exec /home/lean/.elan/toolchains/leanprover--lean4---v4.19.0/bin/lean /tmp/Observed.lean
"""
LIMITS = (
    "--network=none",
    "--read-only",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=128",
    "--memory=4g",
    "--cpus=2",
    "--user=10001:10001",
    "--tmpfs=/tmp:rw,noexec,nosuid,size=64m",
    "--entrypoint=/bin/sh",
)


def docker(*args):
    try:
        return subprocess.run(
            ["docker", *args], capture_output=True, text=True, timeout=120, check=True
        )
    except subprocess.CalledProcessError as error:
        print(f"Docker {args[0]} returned {error.returncode}", flush=True)
        raise


def isolated(image, script):
    name = "mathmesh-observe-" + uuid4().hex
    try:
        return docker("run", "--rm", "--name", name, *LIMITS, image, "-ec", script)
    except subprocess.TimeoutExpired:
        docker("rm", "-f", name)
        raise


def normalize(path):
    # Normalize the distro's merged-/usr aliases without resolving paths on the host.
    return re.sub(r"^/usr/(?=(?:lib|lib64|bin|sbin)/)", "/", os.path.normpath(path))


def manifest(output):
    packages, files = output.split("---FILES---\n", 1)
    versions = {}
    owners = defaultdict(set)
    for line in packages.splitlines():
        package, version, status = line.split("\t")
        if status == "installed":
            require(package not in versions and version)
            versions[package] = version
    for line in files.splitlines():
        filename, path = line.split(".list:", 1)
        package = os.path.basename(filename).split(":")[0]
        if package in versions and path.startswith("/"):
            owners[normalize(path)].add((package, versions[package]))
    require(versions and owners)
    return versions, owners


def running_paths(image):
    container = docker("compose", "ps", "--quiet", "web").stdout.strip()
    require(re.fullmatch("[a-f0-9]{64}", container))
    identity = docker("inspect", "--format", "{{.Image}}", container).stdout.strip()
    require(identity == image)
    maps = docker("exec", container, "cat", "/proc/1/maps").stdout
    paths = set()
    for line in maps.splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) == 6 and "x" in fields[1] and fields[5].startswith("/"):
            paths.add(normalize(fields[5]))
    return paths


def lean_paths(image):
    trial = isolated(image, LEAN)
    require("Nat : Type" in trial.stdout)
    return {normalize(p) for p in re.findall(r"calling init:\s+(/\S+)", trial.stderr)}


def observe(image, job):
    require(ID.fullmatch(image) and job in ("container", "worker"))
    versions, owners = manifest(isolated(image, MANIFEST).stdout)
    paths = running_paths(image) if job == "container" else lean_paths(image)
    observed = set()
    mapped = 0
    for path in paths:
        matches = owners.get(path, set())
        if len(matches) == 1:
            observed.update(matches)
            mapped += 1
    require(observed and ("libc6", versions["libc6"]) in observed)
    return (
        versions,
        observed,
        {
            "sample": "coordinator_after_restart" if job == "container" else "lean_mathlib_import",
            "observed_paths": len(paths),
            "paths_without_unique_owner": len(paths) - mapped,
            "observed_deb_packages": len(observed),
        },
    )


@lru_cache(maxsize=2048)
def newer(candidate, installed):
    for value in (candidate, installed):
        require(re.fullmatch(r"[0-9][0-9A-Za-z.+:~_-]{0,255}", value))
    result = subprocess.run(
        ["dpkg", "--compare-versions", candidate, "gt", installed],
        capture_output=True,
        timeout=5,
    )
    require(result.returncode in (0, 1) and not result.stderr)
    return result.returncode == 0


def prioritize(rows, sample, published, bands):
    """Per-ID counts can overlap. No row is cleared by a negative observation."""
    installed, observed, metrics = sample
    require(all(installed.get(r["package"]) == r["version"] for r in rows))
    loaded = set()
    upgrades = set()
    missing = set()
    for row in rows:
        name, version, key = row["package"], row["version"], row["id"]
        if (name, version) in observed:
            loaded.add(key)
        candidates = published.get(name)
        if not candidates:
            missing.add(key)
        elif any(newer(v, version) for v in candidates):
            upgrades.add(key)
    return {
        **metrics,
        "pending_ids_with_observed_package": dict(Counter(bands[k] for k in loaded)),
        "pending_ids_with_newer_binary": dict(Counter(bands[k] for k in upgrades)),
        "pending_ids_without_index_entry": len(missing),
    }
