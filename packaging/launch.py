"""Entry point of the packaged QL Highlights.exe (PyInstaller). Running from source still uses app.py.

Code updates (see updates.py) live in %LOCALAPPDATA%\\QL Highlights\\app\\<version>\\. They are used only when they
are newer than the code inside the exe and made for the same runtime (RUNTIME: bump it whenever the exe's Python,
its packages or anything else outside the app's own .py files and page changes; then only the full zip can update).
"""
import multiprocessing
import os
import sys
import time
import traceback

RUNTIME = 1


def _data_dir():
    d = os.environ.get("QLH_DATA") or os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "QL Highlights")
    os.makedirs(d, exist_ok=True)
    return d


def _vt(v):
    import re
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def _updated_code(bundled_version):
    """Folder of an installed code update newer than the exe's own code, or None."""
    root = os.path.join(_data_dir(), "app")
    try:
        import json, re
        with open(os.path.join(root, "current.txt"), encoding="utf-8") as fh:
            v = fh.read().strip()
        if not re.fullmatch(r"\d+\.\d+\.\d+", v): return None
        dest = os.path.realpath(os.path.join(root, v))
        if not dest.startswith(os.path.realpath(root) + os.sep): return None
        with open(os.path.join(dest, "manifest.json"), encoding="utf-8") as fh:
            man = json.load(fh)
    except (OSError, ValueError):
        return None
    if man.get("runtime") != RUNTIME or _vt(man.get("version", "0")) <= _vt(bundled_version): return None
    return dest


def _wait_for(pid):
    """After 'Install and restart' the old process is still closing: wait for it (up to 20 s)."""
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x00100000, False, pid)          # SYNCHRONIZE
    if h: k.WaitForSingleObject(h, 20000); k.CloseHandle(h)
    time.sleep(0.3)


if __name__ == "__main__":
    import bundled_version
    code = _updated_code(bundled_version.VERSION)   # before freeze_support: worker processes must load the same code
    if code:
        sys.path.insert(0, code); os.environ["QLH_CODE"] = code
    multiprocessing.freeze_support()           # demo readers run in worker processes; they re-start this exe
    if sys.stdout is None:                     # windowed exe: keep a log instead of a console
        log = open(os.path.join(_data_dir(), "app.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    if len(sys.argv) > 2 and sys.argv[1] == "--after":
        try: _wait_for(int(sys.argv[2]))
        except ValueError: pass
    os.environ["QLH_RUNTIME"] = str(RUNTIME)
    try:
        import app
        app.main()
    except Exception:
        traceback.print_exc()
        if code:                                # a bad update: go back to the code inside the exe next time
            try: os.remove(os.path.join(_data_dir(), "app", "current.txt"))
            except OSError: pass
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "QL Highlights could not start:\n\n" + traceback.format_exc()[-900:] +
                                         ("\n\nThe last update was set aside; start QL Highlights again." if code else "") +
                                         f"\n\nDetails are in {os.path.join(_data_dir(), 'app.log')}", "QL Highlights", 0x10)
