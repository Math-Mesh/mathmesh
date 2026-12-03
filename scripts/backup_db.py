"""Create a consistent SQLite snapshot without overwriting an existing backup."""

import argparse
import os
from pathlib import Path
import sqlite3
import tempfile


def backup(source: Path, destination: Path):
    source = source.resolve(strict=True)
    destination = destination.absolute()
    if source == destination:
        raise ValueError("Backup destination must differ from source.")
    descriptor, temporary = tempfile.mkstemp(prefix=".mathmesh-backup-", dir=destination.parent)
    os.close(descriptor)
    try:
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as original:
            with sqlite3.connect(temporary) as snapshot:
                original.backup(snapshot)
                if snapshot.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("Backup integrity check failed.")
        os.chmod(temporary, 0o600)
        os.link(temporary, destination)
    finally:
        os.unlink(temporary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    arguments = parser.parse_args()
    backup(arguments.source, arguments.destination)
    print("Backup created and integrity checked. Encrypt before offsite storage.")
