#!/usr/bin/env bash
# Upload the installers in dist/ to the school's server and make them the current downloads.
#   scripts/publish.sh            (from desktop/, after the builds)
# Files go to /srv/intercontinental/downloads/desktop/<version>/ and the website reads
# /srv/intercontinental/downloads/desktop.json for its download buttons.
set -euo pipefail
cd "$(dirname "$0")/.."
SERVER=${SERVER:-root@72.61.93.201}
ROOT=/srv/intercontinental/downloads
VERSION=$(node -p "require('./package.json').version")

ssh "$SERVER" "mkdir -p $ROOT/desktop/$VERSION && cat $ROOT/desktop.json 2>/dev/null || true" > dist/current.json
[ -s dist/current.json ] || rm -f dist/current.json
node scripts/manifest.js dist dist/current.json
shopt -s nullglob
files=(dist/*-Setup-*.exe dist/*.dmg dist/*.AppImage dist/*.deb)
[ ${#files[@]} -gt 0 ] || { echo "Nothing to publish in dist/"; exit 1; }
scp "${files[@]}" "$SERVER:$ROOT/desktop/$VERSION/"
scp dist/desktop.json "$SERVER:$ROOT/desktop.json.new"
ssh "$SERVER" "chmod -R a+rX $ROOT && mv $ROOT/desktop.json.new $ROOT/desktop.json && ls -la $ROOT/desktop/$VERSION"
echo "Published version $VERSION."
