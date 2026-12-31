#!/bin/bash
# Builds the two native libraries the Linux download needs, into packaging/linux/libs/ (with SOURCE.json):
#   libUDT.so      UberDemoTools from its source at the pinned commit below
#   libqlhdemo.so  our Rust demo reader (qlhdemo/)
# Run it from the repository on Linux, or let the "Linux libraries" GitHub Actions workflow run it.
# Needs: build-essential git python3 cargo.
#
# Compile on Ubuntu 22.04 (glibc 2.35) so the libraries also run on older Linux versions. UDT's bundled premake5 needs
# glibc 2.38, so there generate UDT's makefiles first on a newer Linux, into a kept checkout, then compile:
#   UDT_SRC=/some/dir UDT_GENERATE_ONLY=1 bash packaging/linux/build_libs.sh     (e.g. Ubuntu 24.04)
#   UDT_SRC=/some/dir bash packaging/linux/build_libs.sh                         (Ubuntu 22.04)
set -euo pipefail
UDT_REPO=https://github.com/mightycow/uberdemotools.git
UDT_COMMIT=253a8d2538ad14fab79df03cc70ad91b90bce1ab        # UDT 1.3.1, develop branch, 2026-12-23
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; OUT="$ROOT/packaging/linux/libs"; WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"

UDT="${UDT_SRC:-$WORK/udt}"
[ -d "$UDT/.git" ] || git clone -q "$UDT_REPO" "$UDT"
git -C "$UDT" checkout -q "$UDT_COMMIT"
[ "$(git -C "$UDT" rev-parse HEAD)" = "$UDT_COMMIT" ] || { echo "UDT checkout isn't at $UDT_COMMIT" >&2; exit 1; }
if [ ! -f "$UDT/UDT_DLL/.build/lin_lin_gmake_gcc/Makefile" ]; then
    (cd "$UDT/UDT_DLL/premake" && chmod +x premake5 && ./premake5 gmake --preset=lin_lin_gmake_gcc > /dev/null) || {
        echo "UDT's premake5 can't run here (it needs glibc 2.38+): generate the makefiles on a newer Linux, see the top of this script." >&2; exit 1; }
fi
[ -n "${UDT_GENERATE_ONLY:-}" ] && { echo "UDT makefiles generated in $UDT"; exit 0; }
make -C "$UDT/UDT_DLL/.build/lin_lin_gmake_gcc" -j"$(nproc)" UDT config=release_x64 > /dev/null
cp "$(find "$UDT/UDT_DLL/.bin" -name libUDT.so | head -1)" "$OUT/libUDT.so"

# a copy of the reader's source, built without the Windows lock file (it has no dependencies)
cp -r "$ROOT/qlhdemo" "$WORK/qlhdemo" && rm -rf "$WORK/qlhdemo/target" "$WORK/qlhdemo/Cargo.lock"
(cd "$WORK/qlhdemo" && cargo build --release -q)
cp "$WORK/qlhdemo/target/release/libqlhdemo.so" "$OUT/libqlhdemo.so"

strip --strip-unneeded "$OUT/libUDT.so" "$OUT/libqlhdemo.so"
HASH="$(python3 "$ROOT/packaging/build_linux.py" --reader-hash)"
printf '{"udt_commit": "%s", "qlhdemo_src": "%s", "built": "%s", "glibc": "%s"}\n' "$UDT_COMMIT" "$HASH" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(ldd --version | head -1 | grep -oE '[0-9]+\.[0-9]+$')" > "$OUT/SOURCE.json"
(cd "$OUT" && sha256sum libUDT.so libqlhdemo.so && cat SOURCE.json)
