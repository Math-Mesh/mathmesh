"""Dry-run by default; operator expires old private message bodies in bounded batches."""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from retention import expire_messages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(expire_messages(args.db, int(time.time()), args.days, args.apply)))


if __name__ == "__main__":
    main()
