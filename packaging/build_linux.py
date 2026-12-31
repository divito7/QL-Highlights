"""Builds the Linux download and the Linux code update (on the Windows release PC; nothing here needs Linux).

    python packaging\\build_linux.py              -> packaging\\dist\\QL_Highlights_<v>_linux.tar.gz
                                                     packaging\\dist\\app-<v>-linux-r<runtime>.zip   (signed by release.py)
    python packaging/build_linux.py --reader-hash  prints the reader-source hash (used when building the libraries)

The two native libraries are built on Linux (packaging/linux/build_libs.sh, or the "Linux libraries" GitHub Actions
workflow) and put in packaging\\linux\\libs\\ with the SOURCE.json that build writes:
  libUDT.so       UberDemoTools from its source at a pinned commit
  libqlhdemo.so   our Rust demo reader; SOURCE.json records a hash of qlhdemo/ it was built from, so a release can't
                  ship a reader older than its source
The app's code is the same cleaned copy the Windows build checks for personal details (build.sources()).
"""
import hashlib, io, json, os, re, sys, tarfile, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO = os.path.dirname(HERE)
LINUX = os.path.join(HERE, "linux"); LIBS = os.path.join(LINUX, "libs")
TOP = "QL-Highlights"                     # the folder the download unpacks to


def reader_hash():
    """Hash of the Rust reader's source (line endings normalised, so Windows and Linux checkouts agree)."""
    h = hashlib.sha256(); root = os.path.join(STUDIO, "qlhdemo")
    files = ["Cargo.toml"] + sorted(os.path.join("src", f) for f in os.listdir(os.path.join(root, "src")) if f.endswith(".rs"))
    for f in files:
        h.update(f.replace("\\", "/").encode() + b"\0" + open(os.path.join(root, f), "rb").read().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def runtime():
    return int(re.search(r"^RUNTIME = (\d+)", open(os.path.join(LINUX, "ql-highlights.py"), encoding="utf-8").read(), re.M).group(1))


def libs(forbidden):
    """The two libraries, checked: present, built from the current reader source, no personal details."""
    src = os.path.join(LIBS, "SOURCE.json")
    need = [os.path.join(LIBS, "libUDT.so"), os.path.join(LIBS, "libqlhdemo.so"), src]
    missing = [os.path.basename(p) for p in need if not os.path.isfile(p)]
    if missing: sys.exit(f"Linux libraries missing in {LIBS}: {', '.join(missing)}. Build them with packaging/linux/build_libs.sh.")
    info = json.load(open(src, encoding="utf-8"))
    if info.get("qlhdemo_src") != reader_hash():
        sys.exit("libqlhdemo.so was built from an older demo reader source: rebuild the Linux libraries (packaging/linux/build_libs.sh).")
    for p in need[:2]:
        if open(p, "rb").read(4) != b"\x7fELF": sys.exit(f"{os.path.basename(p)} isn't a Linux library.")
        text = open(p, "rb").read().decode("latin-1")
        bad = [f.pattern for f in forbidden if f.search(text)]
        if bad: sys.exit(f"{os.path.basename(p)} has personal details in it ({bad}); not building.")
    return info


NOTICES = """QL Highlights {v} for Linux uses the following software.

UberDemoTools (UDT) 1.3.1, by myT - included (app/udt/libUDT.so)
  Reads Quake Live demos. GNU General Public License 2.0. Built unchanged from its source at commit {udt}.
  Source code: https://github.com/mightycow/uberdemotools

QL Highlights demo reader (libqlhdemo.so) - included
  QL Highlights' own fast demo reader, written in Rust. GPL-3.0, source in the qlhdemo folder of the repository.
  Built with the Rust standard library: MIT or Apache-2.0 License. https://www.rust-lang.org/

Not included: Python (your Linux version's own), Pillow (used for screenshot previews when installed), and the
browser that shows the app. Quake Live (id Software / Bethesda) is not included either; Quake Live is a trademark
of its owners, and QL Highlights is a fan-made tool not affiliated with them.
"""


def _add(tar, name, data, mode=0o644):
    ti = tarfile.TarInfo(f"{TOP}/{name}"); ti.size = len(data); ti.mode = mode; ti.mtime = int(time.time())
    tar.addfile(ti, io.BytesIO(data))


def build():
    sys.path.insert(0, HERE)
    import build as wb                                     # the Windows build's sources, lists and checks
    version = wb.sources()                                 # cleaned code in packaging/build/src, checked for personal details
    info = libs(wb.FORBIDDEN)
    for f in ("ql-highlights.py", "ql-highlights.sh", "README-linux.txt"):
        t = open(os.path.join(LINUX, f), encoding="utf-8").read()
        bad = [p.pattern for p in wb.FORBIDDEN if p.search(t)]
        if bad: sys.exit(f"{f} has personal details in it ({bad}).")
    os.makedirs(wb.DIST, exist_ok=True)
    mods = wb.STUDIO_MODULES + wb.HELPER_MODULES + ["ui.html"]
    rd = lambda p: open(p, "rb").read()
    unix = lambda b: b.replace(b"\r\n", b"\n")             # scripts with Windows line endings won't run on Linux

    full = os.path.join(wb.DIST, f"QL_Highlights_{version}_linux.tar.gz")
    with tarfile.open(full, "w:gz") as tar:
        _add(tar, "ql-highlights.sh", unix(rd(os.path.join(LINUX, "ql-highlights.sh"))), 0o755)
        _add(tar, "ql-highlights.py", unix(rd(os.path.join(LINUX, "ql-highlights.py"))))
        _add(tar, "README.txt", unix(rd(os.path.join(LINUX, "README-linux.txt"))))
        _add(tar, "icon.png", rd(os.path.join(LINUX, "icon.png")))
        _add(tar, "LICENSE", unix(rd(os.path.join(STUDIO, "LICENSE"))))
        _add(tar, "THIRD-PARTY-NOTICES.txt", NOTICES.format(v=version, udt=info.get("udt_commit", "?")).encode())
        for n in mods: _add(tar, f"app/{n}", unix(rd(os.path.join(wb.SRC, n))))
        _add(tar, "app/libqlhdemo.so", rd(os.path.join(LIBS, "libqlhdemo.so")), 0o755)
        _add(tar, "app/udt/libUDT.so", rd(os.path.join(LIBS, "libUDT.so")), 0o755)

    code = os.path.join(wb.DIST, f"app-{version}-linux-r{runtime()}.zip")
    with zipfile.ZipFile(code, "w", zipfile.ZIP_DEFLATED) as z:
        for n in mods: z.writestr(n, unix(rd(os.path.join(wb.SRC, n))))
        z.write(os.path.join(LIBS, "libqlhdemo.so"), "libqlhdemo.so")
        z.writestr("manifest.json", json.dumps({"version": version, "runtime": runtime(), "platform": "linux"}))
    print(f"Linux download: {full} ({os.path.getsize(full) / 1e6:.1f} MB)\nLinux code update: {code} ({os.path.getsize(code) / 1e3:.0f} KB)")
    return full, code


if __name__ == "__main__":
    if "--reader-hash" in sys.argv: print(reader_hash())
    else: build()
