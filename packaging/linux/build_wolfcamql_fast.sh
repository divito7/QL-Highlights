#!/bin/bash
# Builds WolfcamQL-Fast for Linux x86-64 with SDL2, FreeType and OpenAL Soft built from their release sources and
# bundled beside it (their display and sound backends are loaded at run time, so they need only libc and libstdc++).
#   packaging/linux/build_wolfcamql_fast.sh <wolfcamql-fast source folder> <output folder>
# Run on Ubuntu 22.04 (glibc 2.35) with the packages listed in BUILD_DEPS below; the workflow and the release's
# wolfcamql-fast-linux-x86_64-b2.zip use this script. Each library source is checked against a pinned SHA-256.
#   BUILD_DEPS: build-essential cmake pkg-config patchelf curl ca-certificates libsdl2-dev libfreetype-dev
#     libx11-dev libxext-dev libxrandr-dev libxcursor-dev libxi-dev libxinerama-dev libxss-dev libxxf86vm-dev
#     libxfixes-dev libwayland-dev libxkbcommon-dev wayland-protocols libdecor-0-dev libegl-dev libgl-dev
#     libgles-dev libdrm-dev libgbm-dev libpulse-dev libasound2-dev libpipewire-0.3-dev libsndio-dev
set -euo pipefail
SRC=$(realpath "$1"); OUT=$(realpath -m "$2")/wolfcamql-fast
SDL=2.30.10; FT=2-13-3; AL=1.24.3
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
fetch() {      # url, file, sha256
  curl -fsSL -o "$W/$2" "$1"
  echo "$3  $W/$2" | sha256sum -c --quiet - || { echo "$2: checksum mismatch, not building" >&2; exit 1; }
  tar -C "$W" -xzf "$W/$2"
}
fetch "https://github.com/libsdl-org/SDL/releases/download/release-$SDL/SDL2-$SDL.tar.gz" sdl.tgz f59adf36a0fcf4c94198e7d3d776c1b3824211ab7aeebeb31fe19836661196aa
fetch "https://github.com/freetype/freetype/archive/refs/tags/VER-$FT.tar.gz" ft.tgz bc5c898e4756d373e0d991bab053036c5eb2aa7c0d5c67e8662ddc6da40c4103
fetch "https://github.com/kcat/openal-soft/archive/refs/tags/$AL.tar.gz" al.tgz 7e1fecdeb45e7f78722b776c5cf30bd33934b961d7fd2a11e0494e064cc631ce
cmake -S "$W/SDL2-$SDL" -B "$W/sdl-b" -DCMAKE_BUILD_TYPE=Release -DSDL_STATIC=OFF -DSDL_TEST=OFF -DSDL_X11_SHARED=ON \
  -DSDL_WAYLAND_SHARED=ON -DSDL_PULSEAUDIO_SHARED=ON -DSDL_ALSA_SHARED=ON -DSDL_PIPEWIRE_SHARED=ON -DSDL_SNDIO_SHARED=ON \
  -DSDL_JACK=OFF -DSDL_KMSDRM_SHARED=ON -DSDL_LIBDECOR_SHARED=ON -DSDL_IBUS=OFF -DSDL_RPATH=OFF > "$W/sdl.log"
cmake --build "$W/sdl-b" -j"$(nproc)" >> "$W/sdl.log"
cmake -S "$W/freetype-VER-$FT" -B "$W/ft-b" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON -DFT_DISABLE_ZLIB=TRUE \
  -DFT_DISABLE_BZIP2=TRUE -DFT_DISABLE_PNG=TRUE -DFT_DISABLE_HARFBUZZ=TRUE -DFT_DISABLE_BROTLI=TRUE > "$W/ft.log"
cmake --build "$W/ft-b" -j"$(nproc)" >> "$W/ft.log"
cmake -S "$W/openal-soft-$AL" -B "$W/al-b" -DCMAKE_BUILD_TYPE=Release -DALSOFT_UTILS=OFF -DALSOFT_EXAMPLES=OFF \
  -DALSOFT_TESTS=OFF -DALSOFT_INSTALL_CONFIG=OFF -DALSOFT_INSTALL_HRTF_DATA=OFF -DALSOFT_INSTALL_AMBDEC_PRESETS=OFF \
  -DALSOFT_BACKEND_JACK=OFF > "$W/al.log"
cmake --build "$W/al-b" -j"$(nproc)" >> "$W/al.log"
grep -A1 "Building OpenAL with support for the following backends" "$W/al.log"

# WolfcamQL-Fast itself, against the system headers; at run time it finds the bundled libraries through RUNPATH
make -C "$SRC" release USE_FREETYPE=1 -j"$(nproc)" > "$W/make.log" 2>&1 || { tail -40 "$W/make.log"; exit 1; }
B="$SRC/build/release-linux-x86_64"
rm -rf "$OUT"; mkdir -p "$OUT"
cp -r "$SRC/package-files/." "$OUT/"
rm -f "$OUT"/wolfcam-ql/demos/*.dm_* "$OUT"/*.exe "$OUT"/*.dll "$OUT"/wolfcam-ql/*.dll
for f in COPYING.txt CREDITS-wolfcam.txt CREDITS-openarena.txt README-ioquake3.txt README-wolfcam.txt version.txt README.md; do
  cp "$SRC/$f" "$OUT/"
done
cp "$(ls "$B"/ioquake3* | head -n1)" "$OUT/wolfcamql.bin"
cp "$B"/renderer_opengl*.so "$OUT/"
cp "$B"/baseq3/cgame*.so "$B"/baseq3/qagame*.so "$B"/baseq3/ui*.so "$OUT/wolfcam-ql/"
mkdir -p "$OUT/wolfcam-ql/ui"; cp "$SRC/ui/wcmenudef.h" "$OUT/wolfcam-ql/ui/"
cp -L "$W/sdl-b/libSDL2-2.0.so.0" "$W/ft-b/libfreetype.so.6" "$W/al-b/libopenal.so.1" "$OUT/"
cp "$W/SDL2-$SDL/LICENSE.txt" "$OUT/COPYING-SDL2.txt"
cp "$W/freetype-VER-$FT/LICENSE.TXT" "$OUT/COPYING-freetype.txt"; cp "$W/freetype-VER-$FT/docs/FTL.TXT" "$OUT/COPYING-freetype-FTL.txt"
cp "$W/openal-soft-$AL/COPYING" "$OUT/COPYING-openal-soft.txt"
strip --strip-unneeded "$OUT/wolfcamql.bin" "$OUT"/*.so* "$OUT"/wolfcam-ql/*.so
for f in "$OUT/wolfcamql.bin" "$OUT"/renderer_opengl*.so "$OUT/libSDL2-2.0.so.0"; do patchelf --set-rpath '$ORIGIN' "$f"; done
COMMIT=$(git -C "$SRC" rev-parse HEAD 2>/dev/null || echo "see wolfcamql-fast-src.tar.gz")
cat > "$OUT/SOURCE.txt" <<T
WolfcamQL-Fast for Linux (x86-64), built for QL Highlights.

Source: https://github.com/TenckHitomi/wolfcamql-fast at commit $COMMIT
(GPL-2.0; a fork of https://github.com/brugal/wolfcamql). The exact source is published beside this build:
https://github.com/divito7/QL-Highlights/releases (wolfcamql-fast-src.tar.gz, on the matching wolfcamql-fast-* release)

Built on Ubuntu 22.04 (glibc 2.35) by packaging/linux/build_wolfcamql_fast.sh. Bundled, built from their official
release sources:
- SDL2 $SDL (zlib license, COPYING-SDL2.txt)
  https://github.com/libsdl-org/SDL/releases/download/release-$SDL/SDL2-$SDL.tar.gz
  SHA-256 f59adf36a0fcf4c94198e7d3d776c1b3824211ab7aeebeb31fe19836661196aa
- FreeType ${FT//-/.} (FreeType License, COPYING-freetype*.txt)
  https://github.com/freetype/freetype/archive/refs/tags/VER-$FT.tar.gz
  SHA-256 bc5c898e4756d373e0d991bab053036c5eb2aa7c0d5c67e8662ddc6da40c4103
- OpenAL Soft $AL (LGPL-2.0, COPYING-openal-soft.txt)
  https://github.com/kcat/openal-soft/archive/refs/tags/$AL.tar.gz
  SHA-256 7e1fecdeb45e7f78722b776c5cf30bd33934b961d7fd2a11e0494e064cc631ce
They load the system's display (X11, Wayland) and sound (PipeWire, PulseAudio, ALSA) libraries when run, and need
nothing else beyond the C and C++ runtimes. To use your own build of any of them, replace its file here.
T
echo "glibc needed up to: $(objdump -T "$OUT/wolfcamql.bin" "$OUT"/*.so* "$OUT"/wolfcam-ql/*.so | grep -o 'GLIBC_[0-9.]*' | sort -uV | tail -1)"
echo "Files: $(find "$OUT" -type f | wc -l), size: $(du -sh "$OUT" | cut -f1)"
