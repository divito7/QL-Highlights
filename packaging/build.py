"""Builds the shareable QL Highlights folder and zip.

    python packaging\\build.py

1. a private virtual environment (packaging\\.venv) with PyInstaller and Pillow,
2. clean copies of the app's code (packaging\\build\\src) with this PC's paths and SteamIDs taken out,
   and a check that no personal detail is left in any string the program carries,
3. PyInstaller: packaging\\dist\\QL Highlights\\QL Highlights.exe (+ _internal), UDT.dll and the page inside,
4. README.txt + THIRD-PARTY-NOTICES.txt next to the exe, then QL_Highlights_<version>.zip.
"""
import ast, os, re, shutil, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO = os.path.dirname(HERE)        # the repository root
BUILD = os.path.join(HERE, "build"); SRC = os.path.join(BUILD, "src"); DIST = os.path.join(HERE, "dist")
VENV = os.path.join(HERE, ".venv"); PY = os.path.join(VENV, "Scripts", "python.exe")
APP = "QL Highlights"

STUDIO_MODULES = ["app.py", "engine.py", "render.py", "demoindex.py", "weaponstats.py", "mapsight.py", "setup_tools.py", "updates.py", "ed25519.py"]
HELPER_MODULES = ["udt_patterns.py", "udt_rawcmds.py", "kills_vs.py", "impressives.py", "railstreak.py",
                  "cut_clips.py", "qldemo.py", "huff_table.py", "plat.py"]
# strings that must never ship: local paths, SteamIDs, and the words in a private list on the build PC
# (%USERPROFILE%\.ql-highlights\private-words.txt, one regular expression per line: your Windows user name,
# in-game names, friends' names...). It is not in the repository, for the same reason.
PRIVATE_WORDS = os.path.join(os.path.expanduser("~"), ".ql-highlights", "private-words.txt")
FORBIDDEN = [re.compile(p, re.I) for p in (r"7656119\d{10}", r"[A-Z]:\\Users\\")]
if os.path.isfile(PRIVATE_WORDS):
    FORBIDDEN += [re.compile(l.strip(), re.I) for l in open(PRIVATE_WORDS, encoding="utf-8") if l.strip() and not l.startswith("#")]


RUST_DLL = os.path.join(STUDIO, "qlhdemo", "target", "release", "qlhdemo.dll")


def rust_reader():
    """Builds the Rust demo reader (qlhdemo.dll) and checks it for personal details like the rest."""
    cargo = shutil.which("cargo") or os.path.join(os.path.expanduser("~"), ".cargo", "bin", "cargo.exe")
    if not os.path.isfile(cargo): sys.exit("Rust (cargo) is needed to build qlhdemo.dll: install rustup.")
    run(cargo, "build", "--release", "--quiet", cwd=os.path.join(STUDIO, "qlhdemo"))
    text = open(RUST_DLL, "rb").read().decode("latin-1")
    bad = [f.pattern for f in FORBIDDEN if f.search(text)]
    if bad: sys.exit(f"qlhdemo.dll has personal details in it ({bad}); not building.")
    return RUST_DLL


def run(*a, **k):
    print(">", " ".join(map(str, a)), flush=True)
    subprocess.run(a, check=True, **k)


def venv():
    if not os.path.isfile(PY): run(sys.executable, "-m", "venv", VENV)
    run(PY, "-m", "pip", "install", "--disable-pip-version-check", "-q", "pyinstaller==6.*", "pillow")


def clean(text, name):
    """This PC's constants -> neutral values (they're only used when the old scripts run on their own)."""
    text = re.sub(r'^(DLL|DEMOS|OUT)\s*=\s*r?"[^"]*"', r'\1 = ""', text, flags=re.M)
    text = re.sub(r'^ME\s*=\s*"\d+"', 'ME = ""', text, flags=re.M)
    text = re.sub(r'^VICTIMS\s*=\s*\{[^}]*\}', 'VICTIMS = {}', text, flags=re.M)
    text = re.sub(r'os\.environ\.get\("STEAMID",\s*"\d+"\)', 'os.environ.get("STEAMID", "")', text)
    return text


def check_strings(path):
    """Every string constant (docstrings too) is what ends up inside the exe: none may hold a personal detail."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            s = node.value.decode("latin-1") if isinstance(node.value, bytes) else node.value
            for f in FORBIDDEN:
                if f.search(s): bad.append(f"{os.path.basename(path)}:{node.lineno}: {f.pattern} in {s[:80]!r}")
    return bad


def sources():
    shutil.rmtree(SRC, ignore_errors=True); os.makedirs(SRC)
    bad = []
    for folder, names in ((STUDIO, STUDIO_MODULES), (STUDIO, HELPER_MODULES)):
        for n in names:
            t = clean(open(os.path.join(folder, n), encoding="utf-8").read(), n)
            p = os.path.join(SRC, n); open(p, "w", encoding="utf-8").write(t)
            bad += check_strings(p)
    page = open(os.path.join(STUDIO, "ui.html"), encoding="utf-8").read()
    for f in FORBIDDEN:
        if f.search(page): bad.append(f"ui.html: {f.pattern}")
    open(os.path.join(SRC, "ui.html"), "w", encoding="utf-8").write(page)
    shutil.copy2(os.path.join(HERE, "launch.py"), SRC)
    m = re.search(r'^VERSION = "([^"]+)"', open(os.path.join(SRC, "app.py"), encoding="utf-8").read(), re.M)
    open(os.path.join(SRC, "bundled_version.py"), "w").write(f'VERSION = "{m.group(1)}"\n')
    if bad: sys.exit("Personal details left in the code that would ship:\n  " + "\n  ".join(bad))
    m = re.search(r'^VERSION = "([^"]+)"', open(os.path.join(SRC, "app.py"), encoding="utf-8").read(), re.M)
    return m.group(1)


def icon():
    ico = os.path.join(BUILD, "icon.ico")
    run(PY, os.path.join(HERE, "make_icon.py"), ico)
    return ico


def pyinstaller(version, ico):
    udt = os.path.join(STUDIO, "udt", "UDT.dll")
    if not os.path.isfile(udt): sys.exit(f"Missing {udt} (UDT 1.3.1 x64, from the UDT GUI zip).")
    reader = rust_reader()
    stage = os.path.join(BUILD, "stage")          # never build over a copy someone may be running
    shutil.rmtree(stage, ignore_errors=True)
    run(PY, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", APP, "--icon", ico,
        "--distpath", stage, "--workpath", os.path.join(BUILD, "pyi"), "--specpath", BUILD,
        "--paths", SRC, "--add-data", f"{os.path.join(SRC, 'ui.html')};.", "--add-data", f"{udt};udt", "--add-data", f"{reader};.", "--add-data", f"{os.path.join(STUDIO, 'icon.ico')};.",
        "--hidden-import", "weaponstats", "--hidden-import", "mapsight", "--hidden-import", "railstreak", "--hidden-import", "setup_tools", "--hidden-import", "updates", "--hidden-import", "bundled_version",
        "--exclude-module", "tkinter", "--exclude-module", "unittest", "--exclude-module", "pydoc",
        os.path.join(SRC, "launch.py"), cwd=SRC)      # cwd: only the cleaned copies can be found
    out = os.path.join(stage, APP)
    for f in ("README.txt", "THIRD-PARTY-NOTICES.txt"):
        t = open(os.path.join(HERE, f), encoding="utf-8").read().replace("{VERSION}", version)
        open(os.path.join(out, f), "w", encoding="utf-8").write(t)
    return out


def zip_it(out, version):
    os.makedirs(DIST, exist_ok=True)
    z = os.path.join(DIST, f"QL_Highlights_{version}.zip")
    if os.path.exists(z): os.remove(z)
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for root, _, files in os.walk(out):
            for f in files:
                p = os.path.join(root, f)
                zf.write(p, os.path.join(APP, os.path.relpath(p, out)))
    return z


def verify(out):
    """Opens the built program's code archive and checks every module's strings once more."""
    code = ("import sys, marshal, re; from PyInstaller.archive.readers import CArchiveReader\n"
            "pats = [re.compile(p, re.I) for p in sys.argv[2:]]\n"
            "c = CArchiveReader(sys.argv[1]); bad = []\n"
            "def strings(co):\n"
            "    for k in co.co_consts:\n"
            "        if isinstance(k, str): yield k\n"
            "        elif hasattr(k, 'co_consts'): yield from strings(k)\n"
            "pyz = c.open_embedded_archive('PYZ.pyz')\n"
            "for name in pyz.toc:\n"
            "    if name.split('.')[0] in ('app','engine','render','demoindex','weaponstats','mapsight','setup_tools','updates','ed25519','udt_patterns','udt_rawcmds','kills_vs','impressives','railstreak','cut_clips','qldemo','huff_table','plat'):\n"
            "        for s in strings(pyz.extract(name)):\n"
            "            bad += [f'{name}: {p.pattern}' for p in pats if p.search(s)]\n"
            "print('\\n'.join(bad) or 'clean')\n")
    exe = os.path.join(out, APP + ".exe")
    r = subprocess.run([PY, "-c", code, exe, *[f.pattern for f in FORBIDDEN]], capture_output=True, text=True)
    print("Personal-details check of the built program:", r.stdout.strip() or r.stderr[-500:])
    if r.stdout.strip() != "clean": sys.exit("Build has personal details in it; not zipping.")


if __name__ == "__main__":
    os.makedirs(BUILD, exist_ok=True)
    venv()
    version = sources()
    out = pyinstaller(version, icon())
    verify(out)
    z = zip_it(out, version)
    live = os.path.join(DIST, APP)
    try:
        if os.path.exists(live): os.rename(live, live + ".old")       # fails while that exe is running
        shutil.move(out, live); shutil.rmtree(live + ".old", ignore_errors=True); out = live
    except OSError:
        print(f"\n{live} is in use (QL Highlights is running from it), so it was left alone. The new build is in {out}.")
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(out) for f in fs)
    print(f"\nBuilt {APP} {version}\n  folder: {out} ({size / 1e6:.0f} MB)\n  zip:    {z} ({os.path.getsize(z) / 1e6:.0f} MB)")
