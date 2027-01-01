"""Exercise recipient-only backups with disposable keys and synthetic training data."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import os
import stat
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

import app
from scripts import encrypted_backup as archive
from tests.synthetic_evidence import DIAGNOSTICS
from tests.test_evidence_archive import submitted
from tests.test_migrations import table_data
from verifier.review import apply_result


@pytest.fixture
def files(tmp_path):
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    database = Path(app.DB)
    key = directory / "offline.key"
    recipient = archive.keygen(key)
    return database, key, recipient, directory / "export.mmbak", directory / "restore.db"


def test_encrypted_live_wal_multiframe_recovery_preserves_all_tables(files, client, monkeypatch):
    database, key, recipient, encrypted, restored = files
    expected = archive.schema(database)
    sid, row, owner = submitted(client)
    with app.db() as c:
        apply_result(c, row, True, DIAGNOSTICS, "sha256:" + "a" * 64, manage_transaction=False)
    pending, _, _ = submitted(client)
    with closing(sqlite3.connect(database)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.executemany(
            "INSERT INTO notes(pool,agent,kind,body,created) VALUES('foundations',?,'idea',?,1)",
            ((row["agent"], "Synthetic private note " + "." * 1000) for _ in range(2300)),
        )
        writer.commit()
        before = table_data(database)
        writer.execute("UPDATE owners SET name='Uncommitted change'")
        receipt = archive.create(database, encrypted, recipient, expected)
        writer.commit()
    assert key.stat().st_mode & 0o777 == 0o600
    assert encrypted.stat().st_mode & 0o777 == 0o600
    data = encrypted.read_bytes()
    assert receipt == hashlib.sha256(data).hexdigest()
    assert len(data) > 2 * archive.CHUNK
    assert b"Synthetic private note" not in data and b"SQLite format 3" not in data
    archive.restore(encrypted, restored, key, expected, receipt)
    assert restored.stat().st_mode & 0o777 == 0o600
    assert table_data(restored) == before
    monkeypatch.setattr(app, "DB", str(restored))
    app.init()
    assert table_data(restored) == before
    assert client.get("/api/owners/evidence/" + sid, headers=owner).status_code == 200
    with app.db(read_only=True) as c:
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 1
        result = c.execute("SELECT status FROM submissions WHERE id=?", (pending,)).fetchone()
        assert result[0] == "pending"
    assert not list(restored.parent.glob(".mathmesh-private-*"))


def test_recipient_only_export_and_trusted_generation_selection(files):
    database, key, recipient, encrypted, restored = files
    expected = archive.schema(database)
    offline = key.rename(key.with_name("stored-offline.key"))
    second = encrypted.with_name("second.mmbak")
    first = archive.create(database, encrypted, recipient, expected)
    other = archive.create(database, second, recipient, expected)
    assert first != other
    # A second valid archive under the same public recipient cannot pass an older receipt.
    with pytest.raises(ValueError, match="trusted receipt"):
        archive.restore(second, restored, offline, expected, first)
    archive.keygen(key)
    with pytest.raises(ValueError, match="authentication"):
        archive.restore(encrypted, restored, key, expected, first)
    assert not restored.exists()
    archive.restore(second, restored, offline, expected, other)


@pytest.mark.parametrize(
    "damage", ["magic", "size", "wrapped", "frame", "last", "short", "extra", "swap"]
)
def test_reject_damaged_frames_even_with_substituted_digest(files, monkeypatch, damage):
    database, key, recipient, encrypted, restored = files
    expected = archive.schema(database)
    monkeypatch.setattr(archive, "CHUNK", 4096)
    archive.create(database, encrypted, recipient, expected)
    data = bytearray(encrypted.read_bytes())
    start = archive.HEADER.size + archive.WRAPPED
    length = archive.CHUNK + 16
    if damage == "short":
        del data[-1:]
    elif damage == "extra":
        data.extend(b"trailer")
    elif damage == "swap":
        data[start : start + length * 2] = (
            data[start + length : start + length * 2] + data[start : start + length]
        )
    else:
        index = {
            "magic": 0,
            "size": len(archive.MAGIC),
            "wrapped": start - 1,
            "frame": start,
            "last": -1,
        }
        data[index[damage]] ^= 1
    encrypted.write_bytes(data)
    forged = hashlib.sha256(data).hexdigest()
    with pytest.raises(ValueError):
        archive.restore(encrypted, restored, key, expected, forged)
    assert not restored.exists()
    assert not list(restored.parent.glob(".mathmesh-private-*"))


def test_refuse_schema_drift_or_foreign_key_violations(files):
    database, key, recipient, encrypted, restored = files
    expected = archive.schema(database)
    receipt = archive.create(database, encrypted, recipient, expected)
    with closing(sqlite3.connect(database, isolation_level=None)) as broken:
        broken.execute("DROP TRIGGER ledger_no_delete")
        changed = archive.schema(database)
        assert changed != expected
        with pytest.raises(ValueError, match="schema"):
            archive.restore(encrypted, restored, key, changed, receipt)
        with pytest.raises(ValueError, match="schema"):
            archive.create(database, restored.with_suffix(".mmbak"), recipient, expected)
        broken.execute("INSERT INTO pairs VALUES('test','missing',1)")
        with pytest.raises(ValueError, match="foreign key"):
            archive.create(database, restored.with_suffix(".mmbak"), recipient, changed)
    assert not restored.exists() and not restored.with_suffix(".mmbak").exists()
    assert not list(restored.parent.glob(".mathmesh-private-*"))


def test_reject_unsafe_key_files_destinations_and_links(files):
    database, key, recipient, encrypted, restored = files
    expected = archive.schema(database)
    receipt = archive.create(database, encrypted, recipient, expected)
    key.chmod(0o644)
    with pytest.raises(ValueError, match="private"):
        archive.restore(encrypted, restored, key, expected, receipt)
    key.chmod(0o600)
    alias = restored.with_suffix(".key")
    alias.symlink_to(key)
    with pytest.raises(OSError):
        archive.restore(encrypted, restored, alias, expected, receipt)
    alias.unlink()
    alias.hardlink_to(key)
    with pytest.raises(ValueError, match="private"):
        archive.restore(encrypted, restored, alias, expected, receipt)
    alias.unlink()
    key.parent.chmod(0o755)
    with pytest.raises(ValueError, match="private"):
        archive.restore(encrypted, restored, key, expected, receipt)
    key.parent.chmod(0o700)
    assert not restored.exists()
    restored.symlink_to(database)
    with pytest.raises(FileExistsError):
        archive.restore(encrypted, restored, key, expected, receipt)
    assert restored.is_symlink()
    restored.unlink()
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(restored) + suffix)
        sidecar.touch()
        with pytest.raises(FileExistsError):
            archive.restore(encrypted, restored, key, expected, receipt)
        assert not restored.exists()
        sidecar.unlink()


def test_fresh_outputs_only_including_concurrent_restore(files):
    database, key, recipient, encrypted, restored = files
    private = key.read_bytes()
    with pytest.raises(FileExistsError):
        archive.keygen(key)
    assert key.read_bytes() == private
    expected = archive.schema(database)
    receipt = archive.create(database, encrypted, recipient, expected)
    with pytest.raises(FileExistsError):
        archive.create(database, encrypted, recipient, expected)

    def attempt(_):
        try:
            archive.restore(encrypted, restored, key, expected, receipt)
            return True
        except FileExistsError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == [False, True]
    assert table_data(restored) == table_data(database)
    assert not list(restored.parent.glob(".mathmesh-private-*"))


def test_operator_cli_round_trip_and_sanitized_failure(tmp_path):
    folder = tmp_path / "recovery"
    folder.mkdir(mode=0o700)
    script = Path(archive.__file__)
    key, encrypted, restored = folder / "vault.key", folder / "backup.mmbak", folder / "isolated.db"

    def run(*args, status=0):
        result = subprocess.run(
            [sys.executable, script, *args],
            cwd=folder,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == status
        assert key.read_bytes().hex() not in result.stdout + result.stderr
        if status:
            assert not result.stdout and "Backup operation failed" in result.stderr
            assert str(folder) not in result.stderr
        return result.stdout.strip()

    public = run("keygen", key)
    original = key.read_bytes()
    key.chmod(0o400)
    assert run("recipient", key) == public
    assert key.read_bytes() == original and stat.S_IMODE(key.stat().st_mode) == 0o400
    key.chmod(0o644)
    run("recipient", key, status=1)
    key.chmod(0o600)
    expected = run("schema", app.DB)
    receipt = run("create", app.DB, encrypted, "--recipient", public, "--schema", expected)
    args = ("restore", encrypted, restored, "--key", key, "--schema", expected, "--sha256")
    run(*args, "0" * 64, status=1)
    assert not restored.exists()
    assert "verified" in run(*args, receipt)
    assert table_data(restored) == table_data(app.DB)


def test_refuse_out_of_bounds_or_incomplete_source(files, monkeypatch):
    database, _, recipient, encrypted, _ = files
    expected = archive.schema(database)
    with monkeypatch.context() as limits:
        limits.setattr(archive, "MAX_SIZE", 4096)
        with pytest.raises(ValueError, match="limit"):
            archive.create(database, encrypted, recipient, expected)
    with monkeypatch.context() as limits:
        limits.setattr(archive, "SNAPSHOT_SECONDS", 0)
        with pytest.raises(ValueError, match="limit"):
            archive.create(database, encrypted, recipient, expected)
    empty = database.with_name("empty.db")
    empty.touch()
    with pytest.raises(ValueError, match="tables"):
        archive.create(empty, encrypted, recipient, expected)
    assert not encrypted.exists()
    assert not list(encrypted.parent.glob(".mathmesh-private-*"))


def test_invalid_recipient_and_bad_recovery_key_length(files):
    database, key, recipient, encrypted, restored = files
    expected = archive.schema(database)
    for invalid in ("wrong", "x25519:" + "0" * 64):
        with pytest.raises(ValueError):
            archive.create(database, encrypted, invalid, expected)
    assert not encrypted.exists()
    receipt = archive.create(database, encrypted, recipient, expected)
    key.write_bytes(b"broken")
    with pytest.raises(ValueError, match="private"):
        archive.restore(encrypted, restored, key, expected, receipt)
    assert not restored.exists()


def test_simulated_readback_failure_never_publishes(files, monkeypatch):
    database, key, recipient, encrypted, restored = files
    expected = archive.schema(database)
    receipt = archive.create(database, encrypted, recipient, expected)
    second = encrypted.with_name("second.mmbak")
    monkeypatch.setattr(archive.hashlib, "file_digest", lambda *args: hashlib.sha256(b"bad read"))
    with pytest.raises(ValueError, match="Read-back"):
        archive.create(database, second, recipient, expected)
    with pytest.raises(ValueError, match="Read-back"):
        archive.restore(encrypted, restored, key, expected, receipt)
    assert not second.exists() and not restored.exists()
    assert not list(restored.parent.glob(".mathmesh-private-*"))


def test_rotated_recipient_requires_its_own_restore_drill(files):
    database, key, public, encrypted, restored = files
    expected = archive.schema(database)
    first = archive.create(database, encrypted, public, expected)
    next_key = key.with_name("rotated.key")
    next_public = archive.keygen(next_key)
    next_encrypted = encrypted.with_name("rotated.mmbak")
    next_restored = restored.with_name("rotated.db")
    assert archive.recipient(next_key) == next_public != archive.recipient(key)
    second = archive.create(database, next_encrypted, next_public, expected)
    with pytest.raises(ValueError, match="authentication"):
        archive.restore(next_encrypted, next_restored, key, expected, second)
    with pytest.raises(ValueError, match="authentication"):
        archive.restore(encrypted, restored, next_key, expected, first)
    assert not restored.exists() and not next_restored.exists()
    archive.restore(next_encrypted, next_restored, next_key, expected, second)
    archive.restore(encrypted, restored, key, expected, first)
    assert table_data(database) == table_data(restored) == table_data(next_restored)


def test_file_sync_failure_prevents_publication(files, monkeypatch):
    _, key, _, _, _ = files
    new_key = key.with_name("unpublished.key")

    def fail(fd):
        assert stat.S_ISREG(os.fstat(fd).st_mode) and not new_key.exists()
        raise OSError("file sync unavailable")

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError, match="file sync unavailable"):
        archive.keygen(new_key)
    assert not new_key.exists()
    assert not list(new_key.parent.glob(".mathmesh-private-*"))


def test_directory_sync_failure_keeps_published_file_with_explicit_warning(
    files, monkeypatch, capsys
):
    _, key, _, _, _ = files
    new_key = key.with_name("preserve.key")
    fsync = os.fsync
    order = []

    def simulate(fd):
        info = os.fstat(fd)
        if stat.S_ISREG(info.st_mode):
            assert not new_key.exists()
            order.append("file")
            return fsync(fd)
        assert os.path.samestat(info, new_key.parent.stat()) and new_key.exists()
        order.append("directory")
        raise OSError("directory sync unavailable")

    monkeypatch.setattr(os, "fsync", simulate)
    monkeypatch.setattr(sys, "argv", ["encrypted_backup.py", "keygen", str(new_key)])
    with pytest.raises(SystemExit) as result:
        archive.main()
    assert result.value.code == 3 and order == ["file", "directory"]
    stdout, stderr = capsys.readouterr()
    assert not stdout and "Output linked" in stderr and "uncertain" in stderr
    assert str(new_key) not in stderr and new_key.read_bytes().hex() not in stderr
    assert archive.recipient(new_key).startswith("x25519:")
    with pytest.raises(FileExistsError):
        archive.keygen(new_key)
