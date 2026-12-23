#!/usr/bin/env bash
# Run on the disposable Linux amd64 CI host. No image upload or registry push.
set -euo pipefail
folder="$(mktemp -d "${RUNNER_TEMP:?}/mathmesh-scan.XXXXXXXX")"
archive="grype_0.122.1_linux_amd64.tar.gz"
curl -fsSL --retry 3 "https://github.com/anchore/grype/releases/download/v0.122.1/$archive" -o "$folder/$archive"
echo "f1ba7e2917ee1395618de20a98da0aa7c0fb1788927797651047c50502a37538  $folder/$archive" | sha256sum --check
tar -xzf "$folder/$archive" -C "$folder" grype
python3 scripts/scan_image.py --scanner "$folder/grype" "$1"
