"""Join private Grype findings to bulk Ubuntu OSV and CISA KEV snapshots offline."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import traceback

from scripts import review_advisories as audit
from scripts.scan_image import check_age
from scripts.advisory_priority import band
from scripts import runtime_packages

ECOSYSTEM = "Ubuntu:24.04:LTS"
CVE = re.compile(r"CVE-[0-9]{4}-[0-9]{4,}")
USN = re.compile(r"USN-[0-9]+-[0-9]+")
PRIORITIES = ("critical", "high", "medium", "low", "negligible")
STATES = ("open", "binary_fix_matches", "compare_fix", "manual")
require = audit.require


def current(stamp, now, days):
    require(-timedelta(minutes=10) <= now - stamp <= timedelta(days=days))


MAX_EXPANDED = 64 * 1024**3
MAX_SELECTED = 64 * 1024**2


def expanded_size(path):
    """Inspect the XZ index before streaming the bulk feed on the Linux CI host."""
    info = subprocess.run(
        ["xz", "--robot", "--list", "--", str(path)], check=True, capture_output=True, timeout=10
    ).stdout.splitlines()
    totals = [line.split(b"\t") for line in info if line.startswith(b"totals\t")]
    require(len(totals) == 1 and int(totals[0][3]) == path.stat().st_size)
    expanded = int(totals[0][4])
    print(f"OSV archive expanded bytes: {expanded}", flush=True)
    require(0 < expanded <= MAX_EXPANDED)
    return expanded


def read_osv(path, wanted, *, notices=False):
    """Read selected regular files in memory. Never unpack an archive into the runner."""
    expanded = expanded_size(path)
    selected = 0
    docs = {}
    candidates = 0
    with tarfile.open(path, "r:xz") as archive:
        for member in archive:
            require(0 <= member.size and member.offset_data + member.size <= expanded)
            require(len(archive.members) <= 500_000)
            name = Path(member.name).name.upper()
            match = (USN if notices else CVE).search(name)
            # Bulk exports can add a prefix or suffix to the filename. Bind the
            # record to the exact identity in its payload as well as the name.
            if not match:
                continue
            candidates += 1
            key = match.group()
            if key not in wanted:
                continue
            require(member.isfile() and 0 < member.size <= 16 * 1024**2 and key not in docs)
            selected += member.size
            require(selected <= MAX_SELECTED)
            with archive.extractfile(member) as stream:
                doc = json.load(stream)
            require(doc["id"] == (key if notices else "UBUNTU-" + key))
            docs[key] = doc
    print(f"OSV archive candidates: {candidates}, matching records: {len(docs)}", flush=True)
    require(not wanted or docs)
    return docs


def classify(row, source, doc):
    """OSV omissions can mean several things. Never infer unaffected or clear a row."""
    if not doc or doc.get("withdrawn") or not source:
        return "manual"
    affected = [
        a
        for a in (doc.get("affected") or [])
        if a["package"]["name"] == source and a["package"]["ecosystem"] == ECOSYSTEM
    ]
    if len(affected) != 1:
        return "manual"
    item = affected[0]
    ranges = item.get("ranges") or []
    if len(ranges) != 1 or ranges[0].get("type") != "ECOSYSTEM":
        return "manual"
    events = ranges[0]["events"]
    if events == [{"introduced": "0"}]:
        return "open"
    if (
        len(events) != 2
        or events[0] != {"introduced": "0"}
        or set(events[1]) != {"fixed"}
        or not events[1]["fixed"]
    ):
        return "manual"
    binaries = (item.get("ecosystem_specific") or {}).get("binaries") or []
    versions = {b["binary_version"] for b in binaries if b["binary_name"] == row["package"]}
    if versions == {row["version"]}:
        return "binary_fix_matches"
    return "compare_fix"


def linked_notices(doc):
    return {key for key in (doc.get("related") or []) if USN.fullmatch(key)}


def corroborated(row, source, doc, notices):
    """Demand a two-way CVE/USN link, same release, source, fix and exact binary."""
    if classify(row, source, doc) != "binary_fix_matches":
        return False

    def fix(record):
        return next(
            a["ranges"][0]["events"][1]["fixed"]
            for a in record["affected"]
            if a["package"]["name"] == source and a["package"]["ecosystem"] == ECOSYSTEM
        )

    for key in linked_notices(doc):
        notice = notices.get(key)
        if (
            notice
            and doc["id"] in (notice.get("upstream") or [])
            and classify(row, source, notice) == "binary_fix_matches"
            and fix(doc) == fix(notice)
        ):
            return True
    return False


def summarize(rows, sources, docs, kev, notices=None, *, runtime=None):
    ids = {row["id"] for row in rows}
    counts = Counter()
    confirmed = 0
    pending = []
    open_ids = set()
    for row in rows:
        source = sources.get(row["package"])
        doc = docs.get(row["id"])
        status = classify(row, source, doc)
        counts[status] += 1
        if status == "binary_fix_matches" and corroborated(row, source, doc, notices or {}):
            confirmed += 1
        else:
            pending.append(row)
            open_ids.add(row["id"])
    bands = {key: band(docs.get(key, {})) for key in ids}
    priority = Counter()
    for key in ids:
        ratings = [
            s["score"] for s in (docs.get(key, {}).get("severity") or []) if s["type"] == "Ubuntu"
        ]
        label = ratings[0] if len(ratings) == 1 and ratings[0] in PRIORITIES else "unknown"
        priority[label] += 1
    require(sum(counts[k] for k in STATES) == len(rows))
    result = {
        "matches": len(rows),
        "distinct_ids": len(ids),
        "kev_ids": len(ids & kev),
        "missing_osv_ids": len(ids - docs.keys()),
        "ubuntu_priority_ids": dict(priority),
        "cvss_v3_ids": dict(Counter(bands.values())),
        "pending_cvss_v3_ids": dict(Counter(bands[k] for k in open_ids)),
        "notice_corroborated_matches": confirmed,
        "package_matches": {k: counts[k] for k in STATES},
    }
    if runtime is not None:
        result["runtime"] = runtime_packages.prioritize(pending, *runtime, bands)
    return result


def mapping(folder, names, now):
    candidates = defaultdict(set)
    indexes = {}
    published = defaultdict(set)
    for pocket in audit.POCKETS:
        text, metadata = audit.signed_index(folder, pocket)
        if pocket != "noble":
            current(parsedate_to_datetime(metadata["date"]), now, 7)
        indexes[pocket] = metadata["release_sha256"]
        for name, source, version in audit.packages(text, names):
            published[name].add(version)
            candidates[name].add(source)
    sources = {k: next(iter(v)) for k, v in candidates.items() if len(v) == 1}
    return sources, indexes, {k: published[k] for k in sources}


def triage(report, image, folder, now, sample=None):
    meta = report["evidence"]
    require(meta["image"] == image)
    check_age(meta["database_built"])
    rows = list(audit.scan_rows(report))
    ids = {row["id"] for _, row in rows}
    print("Validating CISA catalog", flush=True)
    raw = (folder / "kev.json").read_bytes()
    catalog = json.loads(raw)
    kev = audit.kev_ids(catalog)
    require(all(CVE.fullmatch(k) for k in kev))
    stamp = datetime.fromisoformat(catalog["dateReleased"].replace("Z", "+00:00"))
    current(stamp, now, 30)
    print("Checking signed Ubuntu package indexes", flush=True)
    sources, indexes, published = mapping(folder, {r["package"] for _, r in rows}, now)
    print("Comparing Canonical OSV records", flush=True)
    path = folder / "osv.tar.xz"
    with path.open("rb") as stream:
        osv_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    docs = read_osv(path, ids)
    wanted = set()
    for _, row in rows:
        doc = docs.get(row["id"])
        if classify(row, sources.get(row["package"]), doc) == "binary_fix_matches":
            wanted.update(linked_notices(doc))
    notices = read_osv(path, wanted, notices=True) if wanted else {}
    runtime = (sample, published) if sample is not None else None
    views = {}
    for scope in audit.SCOPES:
        view = [r for s, r in rows if s == scope]
        observation = runtime if scope == "squashed" else None
        views[scope] = summarize(view, sources, docs, kev, notices, runtime=observation)
        views[scope]["inventory_sha256"] = meta["scopes"][scope]["inventory_sha256"]
    return {
        "image": image,
        "release_approved": False,
        "scopes": views,
        "kev_date": stamp.isoformat(),
        "kev_sha256": audit.digest(raw),
        "osv_sha256": osv_hash,
        "signed_releases": indexes,
    }


def main(*, limit_inputs=False):
    try:
        folder = Path(sys.argv[1])
        require(len(sys.argv) in (3, 4))
        sample = None
        if len(sys.argv) == 4:
            print("Checking runtime package observations", flush=True)
            sample = runtime_packages.observe(sys.argv[2], sys.argv[3])
        if limit_inputs:
            import resource

            # Bound the offline reader separately from the Docker CLI.
            resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
            resource.setrlimit(resource.RLIMIT_CPU, (180, 185))
        report = json.loads((folder / "scan.json").read_bytes())
        result = triage(report, sys.argv[2], folder, datetime.now(timezone.utc), sample)
    except Exception as error:
        # Raw input errors may include package details. Keep CI output aggregate-only.
        lines = [
            line
            for frame, line in traceback.walk_tb(error.__traceback__)
            if frame.f_code.co_filename in (__file__, runtime_packages.__file__)
        ]
        kind = type(error).__name__
        raise SystemExit(
            f"Advisory comparison incomplete ({kind}, source lines {lines}). Release remains blocked."
        ) from None
    print("Advisory evidence " + json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main(limit_inputs=True)
