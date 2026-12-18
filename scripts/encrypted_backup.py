"""Operator-only encrypted SQLite exports and isolated, no-overwrite recovery."""

import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import tempfile
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hpke
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# v1 uses a fresh AES key per snapshot. HPKE Base mode does not authenticate the
# sender, so the separately trusted archive digest is mandatory at restore.
SUITE = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.AES_256_GCM)
MAGIC = b"MathMeshSQLite\x00\x01"
HEADER = struct.Struct(f">{len(MAGIC)}sQ32s")
WRAPPED = 32 + 32 + 16  # encapsulated X25519 key, AES key and authentication tag
CHUNK = 1024 * 1024
MAX_SIZE = 16 * 1024**3
SNAPSHOT_SECONDS = 300


def _digest(value):
    if not re.fullmatch("[a-f0-9]{64}", value):
        raise ValueError("Expected a lowercase SHA-256 value.")
    return bytes.fromhex(value)


class PublicationUncertain(OSError):
    """The destination was linked, but durability or cleanup could not be confirmed."""


@contextmanager
def _stage(destination, suffix):
    """Only publish complete files, onto a trusted private POSIX filesystem."""
    if os.name != "posix" or destination.suffix != suffix:
        raise ValueError(f"Expected a fresh {suffix} file on POSIX.")
    info = destination.parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("Use an operator-owned private directory (0700).")
    if os.path.lexists(destination):
        raise FileExistsError("Output already exists.")
    linked = False
    try:
        with tempfile.TemporaryDirectory(
            prefix=".mathmesh-private-", dir=destination.parent
        ) as raw:
            result = Path(raw) / "output"
            with result.open("xb") as stream:
                os.fchmod(stream.fileno(), 0o600)
            yield result
            with result.open("rb") as stream:
                os.fsync(stream.fileno())
            # Old journals could be replayed on first open of the recovered database.
            if suffix == ".db" and any(
                os.path.lexists(str(destination) + tail) for tail in ("-wal", "-shm", "-journal")
            ):
                raise FileExistsError("Use a clean destination without SQLite sidecars.")
            os.link(result, destination)
            linked = True
        # Sync the name and staging cleanup after the hard link. Never unlink
        # the destination on error, as it could be the only copy of a key.
        directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError as error:
        if linked:
            raise PublicationUncertain(
                "Output linked, persistence or cleanup uncertain."
            ) from error
        raise


@contextmanager
def _input(path, private=False):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Expected a regular file.")
        if private and (
            info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
            or info.st_nlink != 1
            or info.st_size != 32
        ):
            raise ValueError("Use an operator-owned private 32-byte recovery key.")
        yield stream


def _private_key(path):
    with _input(path, private=True) as stream:
        return X25519PrivateKey.from_private_bytes(_read(stream, 32))


def recipient(path):
    """Read only the protected private key and return its public recipient."""
    return "x25519:" + _private_key(path).public_key().public_bytes_raw().hex()


def keygen(destination):
    private = X25519PrivateKey.generate()
    with _stage(destination, ".key") as result:
        result.write_bytes(private.private_bytes_raw())
    return recipient(destination)


@contextmanager
def _database(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Expected a regular SQLite database.")
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        yield db


def schema(path):
    """Identify all application DDL, including index/trigger bodies, without importing app."""
    with _database(path) as db:
        db.execute("BEGIN")
        versions = [
            db.execute("PRAGMA application_id").fetchone()[0],
            db.execute("PRAGMA user_version").fetchone()[0],
        ]
        digest = hashlib.sha256(json.dumps(versions).encode())
        required = {"owners", "agents", "tasks", "submissions", "ledger", "verification_events"}
        for row in db.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema "
            "WHERE substr(name,1,7) <> 'sqlite_' ORDER BY type,name"
        ):
            if row[0] == "table":
                required.discard(row[1])
            digest.update(b"\n" + json.dumps(row, separators=(",", ":")).encode())
        if required:
            raise ValueError("Missing coordinator tables.")
        return digest.hexdigest()


def _check(path, expected):
    if schema(path) != expected:
        raise ValueError("Snapshot schema differs from expected schema.")
    with _database(path) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Snapshot integrity check failed.")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("Snapshot has foreign key violations.")


def _snapshot(source, path):
    deadline = time.monotonic() + SNAPSHOT_SECONDS
    with path.open("xb") as stream:
        os.fchmod(stream.fileno(), 0o600)
    with _database(source) as db, closing(sqlite3.connect(path)) as target:
        page_size = db.execute("PRAGMA page_size").fetchone()[0]

        def check_limits(status, remaining, pages):
            if pages * page_size > MAX_SIZE or time.monotonic() >= deadline:
                raise ValueError("Snapshot exceeded the size or time limit.")

        check_limits(None, None, db.execute("PRAGMA page_count").fetchone()[0])
        db.backup(target, pages=128, progress=check_limits)
        # The snapshot must stand alone even for a live WAL-mode source.
        if target.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
            raise ValueError("Could not detach snapshot journal.")


def _chunks(size):
    if not 0 < size <= MAX_SIZE:
        raise ValueError("Invalid snapshot size.")
    for offset in range(0, size, CHUNK):
        yield (offset // CHUNK).to_bytes(12, "big"), min(CHUNK, size - offset)


def _read(stream, length):
    data = stream.read(length)
    if len(data) != length:
        raise ValueError("Truncated input.")
    return data


def _verify_write(path, digest):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").digest() != digest.digest():
            raise ValueError("Read-back verification failed.")


def create(source, destination, recipient, expected_schema):
    if not re.fullmatch("x25519:[0-9a-f]{64}", recipient):
        raise ValueError("Expected the recovery recipient public key.")
    public = X25519PublicKey.from_public_bytes(bytes.fromhex(recipient[7:]))
    identity = _digest(expected_schema)
    with _stage(destination, ".mmbak") as result:
        snapshot = result.parent / "snapshot.db"
        _snapshot(source, snapshot)
        _check(snapshot, expected_schema)
        size = snapshot.stat().st_size
        prefix = HEADER.pack(MAGIC, size, identity)
        key = AESGCM.generate_key(bit_length=256)
        header = prefix + SUITE.encrypt(key, public, info=prefix)
        cipher = AESGCM(key)
        digest = hashlib.sha256(header)
        with snapshot.open("rb") as plain, result.open("wb") as encrypted:
            encrypted.write(header)
            for nonce, length in _chunks(size):
                frame = cipher.encrypt(nonce, _read(plain, length), header)
                digest.update(frame)
                encrypted.write(frame)
        _verify_write(result, digest)
    return digest.hexdigest()


def restore(source, destination, key, expected_schema, expected_archive):
    """Verify the trusted receipt and authenticated frames before parsing SQLite."""
    identity = _digest(expected_schema)
    _digest(expected_archive)
    private = _private_key(key)
    with _stage(destination, ".db") as result, _input(source) as encrypted:
        prefix = _read(encrypted, HEADER.size)
        magic, size, claimed = HEADER.unpack(prefix)
        if magic != MAGIC or claimed != identity:
            raise ValueError("Unexpected backup format or schema.")
        wrapped = _read(encrypted, WRAPPED)
        header = prefix + wrapped
        digest = hashlib.sha256(header)
        recovered = hashlib.sha256()
        try:
            cipher = AESGCM(SUITE.decrypt(wrapped, private, info=prefix))
            with result.open("wb") as plain:
                for nonce, length in _chunks(size):
                    frame = _read(encrypted, length + 16)
                    digest.update(frame)
                    block = cipher.decrypt(nonce, frame, header)
                    recovered.update(block)
                    plain.write(block)
        except InvalidTag:
            raise ValueError("Archive authentication failed.") from None
        if encrypted.read(1) or digest.hexdigest() != expected_archive:
            raise ValueError("Archive does not match the trusted receipt.")
        _verify_write(result, recovered)
        _check(result, expected_schema)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("keygen").add_argument("private_key", type=Path)
    commands.add_parser("recipient").add_argument("private_key", type=Path)
    commands.add_parser("schema").add_argument("database", type=Path)
    export = commands.add_parser("create")
    recover = commands.add_parser("restore")
    for command in (export, recover):
        command.add_argument("source", type=Path)
        command.add_argument("destination", type=Path)
        command.add_argument("--schema", required=True, help="Trusted release schema SHA-256")
    export.add_argument("--recipient", required=True, help="Public x25519:... recipient")
    recover.add_argument("--key", type=Path, required=True, help="Offline private key file")
    recover.add_argument("--sha256", required=True, help="Separately held archive SHA-256")
    args = parser.parse_args()
    try:
        if args.action == "keygen":
            print(keygen(args.private_key))
        elif args.action == "recipient":
            print(recipient(args.private_key))
        elif args.action == "schema":
            print(schema(args.database))
        elif args.action == "create":
            print(create(args.source, args.destination, args.recipient, args.schema))
        else:
            restore(args.source, args.destination, args.key, args.schema, args.sha256)
            print("Isolated restore verified. Review before activation.")
    except PublicationUncertain:
        parser.exit(
            3,
            "Output linked, but directory persistence or cleanup is uncertain. "
            "Preserve the output and investigate before use.\n",
        )
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(
            1, "Backup operation failed. Check paths, permissions, trusted inputs and data.\n"
        )


if __name__ == "__main__":
    main()
