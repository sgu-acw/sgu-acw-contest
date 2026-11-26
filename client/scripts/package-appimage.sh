#!/usr/bin/env bash
set -euo pipefail

portable_dir=${1:?Pass the unpacked Linux client directory}
arch=${2:?Pass x86_64 or aarch64}
runtime=${3:?Pass the AppImage runtime file for this architecture}
icon=${4:?Pass a PNG icon}
output=${5:?Pass the output AppImage path}
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT

app_dir="$staging/SGU-ACW-Contest.AppDir"
mkdir -p "$app_dir"
cp -a "$portable_dir/." "$app_dir/"
chmod -R a+rX "$app_dir"
if [ -f "$portable_dir/chrome-sandbox" ]; then
  chmod 0755 "$app_dir/chrome-sandbox"
fi
cp "$icon" "$app_dir/sgu-acw-contest.png"
cat > "$app_dir/sgu-acw-contest.desktop" <<'DESKTOP'
[Desktop Entry]
Name=SGU-ACW Contest
Exec=SGU-ACW-Contest
Icon=sgu-acw-contest
Type=Application
Categories=Education;
Terminal=false
DESKTOP
cat > "$app_dir/AppRun" <<'APP_RUN'
#!/bin/sh
set -eu
app_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
exec "$app_dir/SGU-ACW-Contest" "$@"
APP_RUN
chmod +x "$app_dir/AppRun"

ARCH="$arch" "${APPIMAGE_TOOL:-appimagetool}" --runtime-file "$runtime" "$app_dir" "$output"
