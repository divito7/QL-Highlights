"""Starts the Linux download of QL Highlights (what packaging/launch.py does for the Windows exe).

The download holds this launcher, ql-highlights.sh and the app in app/ (its .py files, the page, libqlhdemo.so and
udt/libUDT.so). Code updates (see updates.py) go to ~/.local/share/QL Highlights/app/<version>/ and are used only when
they are newer than the code in app/ and made for the same runtime (RUNTIME: bump it whenever anything outside the
app's own .py files, page and demo reader changes, such as libUDT.so or the Python versions supported; then only the
full download can update).

  ./ql-highlights.sh                 start (opens the app window)
  ./ql-highlights.sh --install-menu  add QL Highlights to the desktop's application menu
"""
import json, os, re, sys, time, traceback

RUNTIME = 1
HERE = os.path.dirname(os.path.realpath(__file__))
APP = os.path.join(HERE, "app")


def _data_dir():
    d = os.environ.get("QLH_DATA") or os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "QL Highlights")
    os.makedirs(d, exist_ok=True)
    return d


def _vt(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def _updated_code(bundled_version):
    """Folder of an installed code update newer than app/, or None."""
    root = os.path.join(_data_dir(), "app")
    try:
        with open(os.path.join(root, "current.txt"), encoding="utf-8") as fh:
            v = fh.read().strip()
        if not re.fullmatch(r"\d+\.\d+\.\d+", v): return None
        dest = os.path.realpath(os.path.join(root, v))
        if not dest.startswith(os.path.realpath(root) + os.sep): return None
        with open(os.path.join(dest, "manifest.json"), encoding="utf-8") as fh:
            man = json.load(fh)
    except (OSError, ValueError):
        return None
    if man.get("runtime") != RUNTIME or man.get("platform") != "linux" or _vt(man.get("version", "0")) <= _vt(bundled_version): return None
    return dest


def _wait_for(pid):
    """After 'Install and restart' the old process is still closing: wait for it (up to 20 s)."""
    end = time.time() + 20
    while time.time() < end:
        try: os.kill(pid, 0)
        except OSError: break
        time.sleep(0.2)
    time.sleep(0.3)


def _install_menu():
    """A .desktop entry in ~/.local/share/applications, pointing at this download."""
    apps = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "applications")
    os.makedirs(apps, exist_ok=True)
    sh, icon = os.path.join(HERE, "ql-highlights.sh"), os.path.join(HERE, "icon.png")
    def arg(p):     # a quoted Exec argument: \ " ` $ backslash-escaped, % doubled, then the value's own \ escaping
        for c in '\\"`$': p = p.replace(c, "\\" + c)
        return ('"' + p + '"').replace("%", "%%").replace("\\", "\\\\")
    val = lambda p: p.replace("\\", "\\\\").replace("\n", " ")
    entry = ("[Desktop Entry]\nType=Application\nName=QL Highlights\nComment=Find your best Quake Live moments\n"
             f"Exec={arg(sh)}\nIcon={val(icon)}\nTerminal=false\nCategories=Game;Video;\n")
    p = os.path.join(apps, "ql-highlights.desktop")
    with open(p, "w", encoding="utf-8") as fh: fh.write(entry)
    print(f"Added QL Highlights to the application menu ({p}).")


def _tell(msg):
    """An error the user sees even without a terminal."""
    print(msg, file=sys.__stderr__ or sys.stderr)
    import shutil, subprocess
    for cmd in (["zenity", "--error", "--title=QL Highlights", "--no-wrap", "--text", msg], ["kdialog", "--title", "QL Highlights", "--error", msg],
                ["notify-send", "QL Highlights", msg]):
        if shutil.which(cmd[0]):
            try: subprocess.run(cmd, timeout=600); return
            except (OSError, subprocess.SubprocessError): pass


def _bundled_version():
    with open(os.path.join(APP, "app.py"), encoding="utf-8") as fh:
        m = re.search(r'^VERSION = "([\d.]+)"', fh.read(), re.M)
    return m.group(1) if m else "0"


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        _tell(f"QL Highlights needs Python 3.10 or newer; this is {sys.version.split()[0]}."); sys.exit(1)
    if "--install-menu" in sys.argv:
        _install_menu(); sys.exit(0)
    code = _updated_code(_bundled_version())
    sys.path.insert(0, APP)
    if code:
        sys.path.insert(0, code); os.environ["QLH_CODE"] = code
    else: os.environ.pop("QLH_CODE", None)          # e.g. inherited from a restart after the update was set aside
    os.environ["QLH_RES"] = APP
    os.environ["QLH_RUNTIME"] = str(RUNTIME)
    os.environ["QLH_LAUNCHER"] = os.path.realpath(__file__)
    if not (sys.stdout and sys.stdout.isatty()):   # started from a menu: keep a log instead of a terminal
        log = open(os.path.join(_data_dir(), "app.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    if len(sys.argv) > 2 and sys.argv[1] == "--after":
        try: _wait_for(int(sys.argv[2]))
        except ValueError: pass
    try:
        import app
        app.main()
    except Exception:
        traceback.print_exc()
        if code:                                    # a bad update: go back to the code in app/ next time
            try: os.remove(os.path.join(_data_dir(), "app", "current.txt"))
            except OSError: pass
        _tell("QL Highlights could not start:\n\n" + traceback.format_exc()[-900:] +
              ("\n\nThe last update was set aside; start QL Highlights again." if code else "") +
              f"\n\nDetails are in {os.path.join(_data_dir(), 'app.log')}")
