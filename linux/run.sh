#!/usr/bin/env bash
# Launch pukeygoddess-pet on Linux Wayland (KDE Plasma 6 / KWin recommended).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -f "$HERE/pukeygoddess_pet/_layershell.so" ]; then
  "$HERE/build.sh"
fi
cd "$HERE"
exec python3 -m pukeygoddess_pet "$@"
