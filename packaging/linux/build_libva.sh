#!/bin/bash
# Builds libva (VA-API, how FFmpeg reaches AMD and Intel GPUs) for the FFmpeg the app downloads on Linux. BtbN's
# static FFmpeg needs a newer libva than Ubuntu 22.04/24.04 and Debian 12 ship, so its GPU encoding failed there; the
# app runs it with this one (tools/ffmpeg/lib). The GPU driver stays the system's own: libva works with older drivers.
#   packaging/linux/build_libva.sh <output folder>
# Run on Ubuntu 22.04 (glibc 2.35).  BUILD_DEPS: build-essential meson ninja-build pkg-config libdrm-dev curl ca-certificates bzip2
set -euo pipefail
OUT=$(realpath -m "$1"); VA=2.24.1
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
curl -fsSL -o "$W/va.tar.bz2" "https://github.com/intel/libva/releases/download/$VA/libva-$VA.tar.bz2"
echo "eec6050b52876f229bd35e9df17cd31a06785e18e6f7990c445b584628483d67  $W/va.tar.bz2" | sha256sum -c --quiet - \
  || { echo "libva: checksum mismatch, not building" >&2; exit 1; }
tar -C "$W" -xjf "$W/va.tar.bz2"
# drivers are looked for where each distribution keeps them (Debian/Ubuntu, Fedora/openSUSE, Arch, /usr/local)
meson setup "$W/b" "$W/libva-$VA" --buildtype=release -Dwith_x11=no -Dwith_glx=no -Dwith_wayland=no -Ddisable_drm=false \
  -Ddriverdir=/usr/lib/x86_64-linux-gnu/dri:/usr/lib64/dri:/usr/lib/dri:/usr/local/lib/x86_64-linux-gnu/dri:/usr/local/lib/dri \
  > "$W/va.log"
ninja -C "$W/b" >> "$W/va.log"
rm -rf "$OUT"; mkdir -p "$OUT"
cp -L "$W/b/va/libva.so.2" "$W/b/va/libva-drm.so.2" "$OUT/"
strip --strip-unneeded "$OUT"/*.so.2
cp "$W/libva-$VA/COPYING" "$OUT/COPYING-libva.txt"
echo "libva $VA (https://github.com/intel/libva, MIT), built for QL Highlights by packaging/linux/build_libva.sh" > "$OUT/SOURCE-libva.txt"
ls -la "$OUT"
