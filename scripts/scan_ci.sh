#!/usr/bin/env bash
# Run on the disposable Linux amd64 CI host. No image upload or registry push.
set -euo pipefail
folder="$(mktemp -d "${RUNNER_TEMP:?}/mathmesh-scan.XXXXXXXX")"
umask 077
trap 'rm -rf -- "$folder"' EXIT
archive="grype_0.122.1_linux_amd64.tar.gz"
curl -fsSL --retry 3 "https://github.com/anchore/grype/releases/download/v0.122.1/$archive" -o "$folder/$archive"
echo "f1ba7e2917ee1395618de20a98da0aa7c0fb1788927797651047c50502a37538  $folder/$archive" | sha256sum --check
tar -xzf "$folder/$archive" -C "$folder" grype
python3 scripts/scan_image.py --scanner "$folder/grype" --private-report "$folder/scan.json" "$1"

# Only fixed public bulk feeds. No requests derived from the scan inventory.
fetch_bulk() {
  curl --proto '=https' -fsSL --max-filesize 200000000 --max-time 100 --retry 2 "$1" -o "$2"
}
echo 'Collecting public advisory snapshots'
fetch_bulk https://security-metadata.canonical.com/osv/osv-all.tar.xz "$folder/osv.tar.xz"
fetch_bulk https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json "$folder/kev.json"
cp /usr/share/keyrings/ubuntu-archive-keyring.gpg "$folder/archive.gpg"
for suite in noble noble-updates noble-security; do
  base="https://archive.ubuntu.com/ubuntu/dists/$suite"
  fetch_bulk "$base/InRelease" "$folder/$suite-Release"
  prefix="$base/main/binary-amd64"
  # Use the content address to avoid mirror rotation. Verify signer and bytes in Python.
  hash="$(awk 'length($1)==64 && $3=="main/binary-amd64/Packages.xz" {print $1}' "$folder/$suite-Release")"
  [[ "$hash" =~ ^[a-f0-9]{64}$ ]]
  fetch_bulk "$prefix/by-hash/SHA256/$hash" "$folder/$suite.xz" || \
    fetch_bulk "$prefix/Packages.xz" "$folder/$suite.xz"
done
python3 -m scripts.triage_ci "$folder" "$1" "${GITHUB_JOB:?}"
