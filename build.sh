#!/bin/bash
# Builds the installable zip: dist/plugin.audio.ownaudio-<version>.zip.
# In Kodi: Settings > Add-ons > Install from zip file.
set -euo pipefail
cd "$(dirname "$0")"
ID=plugin.audio.ownaudio
VERSION=$(sed -n 's/.*<addon id="'$ID'"[^>]*version="\([^"]*\)".*/\1/p' $ID/addon.xml)
mkdir -p dist
find $ID -name __pycache__ -prune -exec rm -rf {} +
rm -f "dist/$ID-$VERSION.zip"
zip -qr "dist/$ID-$VERSION.zip" $ID -x '*.pyc' '*/.DS_Store'
echo "dist/$ID-$VERSION.zip"
