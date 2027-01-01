"""Inspect a separately downloaded upstream snapshot without executing its code."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from upstream_review import inspect_checkout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    print(inspect_checkout(args.checkout))
    print("No formal statement or proof has been qualified; entries remain quarantined.")


if __name__ == "__main__":
    main()
