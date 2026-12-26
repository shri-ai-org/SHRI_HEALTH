#!/usr/bin/env bash
# Builds the image viewer (D132) into $2/viewer for <base path>/clinician/viewer/.
# Runs in the web image's viewer stage (infra/deploy/nginx/Dockerfile); usage: build.sh <base path> <out>.
set -euo pipefail
base=${1:-}
out=${2:?out folder}
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=ohif.env
. "$here/ohif.env"

if [ "$(uname -m)" != x86_64 ]; then
  echo 'the pinned pnpm binary is linux-x64 only (ohif.env)'
  exit 1
fi
mkdir -p /tmp/ohif /tmp/pnpm "$out"
node "$here/fetch.mjs" "$PNPM_EXE_URL" "$PNPM_EXE_PIN" /tmp/pnpm.tgz
tar -xzf /tmp/pnpm.tgz -C /tmp/pnpm --strip-components=1
rm /tmp/pnpm.tgz
export PATH="/tmp/pnpm:$PATH"   # OHIF's own scripts call pnpm too
[ "$(pnpm --version)" = "$PNPM_VERSION" ]
node "$here/fetch.mjs" "$OHIF_SOURCE_URL" "$OHIF_SOURCE_PIN" /tmp/ohif.tar.gz
tar -xzf /tmp/ohif.tar.gz -C /tmp/ohif --strip-components=1
rm /tmp/ohif.tar.gz
cp "$here/app-config.js" /tmp/ohif/platform/app/public/config/shri.js
# Only the extensions and modes the viewer uses: the main viewer and what it needs (DICOM SEG for the
# AI outline included); no microscopy, 4D, nuclear medicine or test modes.
cp "$here/pluginConfig.json" /tmp/ohif/platform/app/pluginConfig.json
cd /tmp/ohif

# OHIF's own lockfile, unchanged (--frozen-lockfile), and no install scripts (as frontend/.npmrc, D63).
pnpm install --frozen-lockfile --ignore-scripts
# Shipped: the viewer app and every package it depends on (not OHIF's docs site or tooling).
pnpm licenses list --prod --json --filter '@ohif/app...' > "$out/licences-shipped.json"
pnpm licenses list --recursive --json > "$out/licences-all.json"
node "$here/licences.mjs" "$out/licences-shipped.json" "$out/licences-all.json"

APP_CONFIG=config/shri.js PUBLIC_URL="${base}/clinician/viewer/" QUICK_BUILD=true pnpm run build
# No source maps. No onnxruntime (136 MB) either: no AI runs in the browser. Only two things name its
# folder: the service worker's precache list (OHIF never registers that worker:
# public/init-service-worker.js only unregisters it, so sw.js goes) and @cornerstonejs/ai's lazily
# loaded chunk, used only by the labelmap AI tools that app-config.js leaves off the toolbox.
# The build stops if any other bundle names ort/.
find platform/app/dist -name '*.map' -delete
rm -f platform/app/dist/sw.js
for f in $(grep -rlsE "['\"/]ort/" platform/app/dist --include='*.js' | grep -v '/ort/' || true); do
  if ! grep -q 'class ONNXSegmentationController' "$f"; then
    echo "$f loads ort/: stopping"
    exit 1
  fi
done
rm -rf platform/app/dist/ort
node "$here/inline-scripts.mjs" platform/app/dist "${base}/clinician/viewer/"
cp -r platform/app/dist "$out/viewer"
printf 'OHIF %s (%s)\n' "$OHIF_VERSION" "$OHIF_COMMIT" > "$out/viewer/VERSION.txt"
echo "viewer built: $(du -sh "$out/viewer" | cut -f1)"
# Nothing of the build stays in the image layer but the output.
store=$(pnpm store path 2>/dev/null || true)
cd / && rm -rf /tmp/ohif /tmp/pnpm ${store:+"$store"}
