#!/bin/sh
# Renders readme-header-benchmarks.html to docs/assets/readme-header-benchmarks.png at 2x (3200 x 1800).
set -e
cd "$(dirname "$0")"
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
"$CHROME" --headless=new --disable-gpu --hide-scrollbars --allow-file-access-from-files \
  --force-device-scale-factor=2 --window-size=1600,900 \
  --screenshot="$PWD/../readme-header-benchmarks.png" "file://$PWD/readme-header-benchmarks.html"
