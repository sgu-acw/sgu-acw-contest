#!/usr/bin/env bash
set -euo pipefail

client_dir=$(cd "$(dirname "$0")/.." && pwd)
output_dir=${1:?Usage: bash client/scripts/package.sh OUTPUT_DIRECTORY}
mkdir -p "$output_dir"
output_dir=$(cd "$output_dir" && pwd)
stage_dir=$(mktemp -d)
trap 'rm -rf "$stage_dir"' EXIT

cd "$client_dir"
pnpm --dir .. protocol:build
pnpm build

app_dir="$stage_dir/app"
protocol_dir="$app_dir/node_modules/@sgu-acw/contest-protocol"
mkdir -p "$protocol_dir"
cp -R dist dist-electron "$app_dir/"
cp -R ../packages/protocol/dist ../packages/protocol/package.json "$protocol_dir/"
version=$(node -p "require('./package.json').version")
electron_version=$(node -p "require('electron/package.json').version")

write_manifest() {
  node - "$1" "$version" "$2" <<'JS'
const fs = require('node:fs');
const [filename, version, main] = process.argv.slice(2);
fs.writeFileSync(filename, JSON.stringify({
  name: 'sgu-acw-contest-client',
  productName: 'SGU-ACW Contest',
  private: true,
  version,
  main,
  type: 'module',
  dependencies: { '@sgu-acw/contest-protocol': version },
}));
JS
}

package_electron() {
  npx --yes @electron/packager@20.3.0 "$app_dir" SGU-ACW-Contest \
    --app-bundle-id=xyz.zh314.contest.client --asar --no-prune "$@"
}

write_manifest "$app_dir/package.json" dist-electron/main.js
package_electron --electron-version="$electron_version" --platform=darwin,win32,linux \
  --arch=x64,arm64 --out="$output_dir/portable" --overwrite

pnpm exec esbuild electron/main.ts --bundle --platform=node --target=node16 \
  --format=cjs --external:electron --define:import.meta.url=undefined \
  --inject:./scripts/legacy-fetch.mjs --outfile="$app_dir/dist-electron/main.cjs"
write_manifest "$app_dir/package.json" dist-electron/main.cjs
package_electron --electron-version=22.3.27 --platform=win32 \
  --arch=x64,ia32 --out="$output_dir/win7" --overwrite
