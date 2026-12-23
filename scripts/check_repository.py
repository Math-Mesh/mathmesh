"""Check license integrity, local documentation links and unsafe repository files."""

from pathlib import Path
import re
import subprocess
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]


def main():
    license_sha = subprocess.check_output(
        ["git", "hash-object", "LICENSE"], cwd=ROOT, text=True
    ).strip()
    if license_sha != "261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64":
        raise SystemExit("Original Apache 2.0 license changed unexpectedly.")
    errors = []
    for document in ROOT.rglob("*.md"):
        if any(part.startswith(".") for part in document.relative_to(ROOT).parts[:-1]):
            continue
        for target in re.findall(r"\]\(([^\s)]+)\)", document.read_text()):
            if target.startswith(("#", "http:", "https:", "mailto:")):
                continue
            path = unquote(target.split("#")[0])
            if path and not (document.parent / path).exists():
                errors.append(f"{document.relative_to(ROOT)}: missing local link {path}")
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    for name in tracked:
        path = Path(name)
        if name and (
            path.name == ".env"
            or path.suffix.lower() in {".db", ".sqlite", ".pem", ".key", ".zip", ".mmbak"}
            or any(part.startswith(".mathmesh-private-") for part in path.parts)
        ):
            errors.append(f"Private runtime file or archive tracked: {name}")
    if errors:
        raise SystemExit("\n".join(errors))
    print("Original license, local documentation links and tracked-file hygiene passed.")


if __name__ == "__main__":
    main()
