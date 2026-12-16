#!/usr/bin/env bash
# Build the small LayerShellQt ctypes shim used by the Linux Wayland port.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$HERE/pukeygoddess_pet/layershell_shim.cpp"
OUT="$HERE/pukeygoddess_pet/_layershell.so"

if ! pkg-config --exists Qt6Gui; then
  echo "需要 Qt6 开发包 (qt6-base) 才能构建 layer-shell shim" >&2
  exit 1
fi
if pkg-config --exists Qt6Gui; then
  :
fi

g++ -std=c++17 -O2 -shared -fPIC "$SRC" \
  $(pkg-config --cflags --libs Qt6Gui Qt6Core) \
  -I/usr/include/LayerShellQt -lLayerShellQtInterface \
  -o "$OUT"
echo "built $OUT"
