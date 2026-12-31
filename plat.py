"""What differs between Windows and Linux, in one place: where the app keeps its data, native library names, process
priority and flags, showing a file in the file manager, the recycle bin / trash, the screen's work area, and the
Chromium-family browser that hosts the app window. Everything else in the app is plain Python and works on both."""
import os, shutil, subprocess, sys, time, urllib.parse

WIN = os.name == "nt"
LINUX = sys.platform.startswith("linux")
NAME = "Windows" if WIN else "Linux" if LINUX else sys.platform

# subprocess flags: Windows-only, and POSIX refuses any non-zero creationflags
NO_WINDOW = 0x08000000 if WIN else 0            # no console window
BELOW_NORMAL = 0x00004000 if WIN else 0         # below-normal priority (on Linux, see below_normal())
IDLE = 0x00000040 if WIN else 0                 # idle priority: only CPU nothing else wants (Linux: lower_child_priority)


def lib(base):
    """A native library's file name here: UDT -> UDT.dll / libUDT.so."""
    return f"{base}.dll" if WIN else f"lib{base}.so"


def data_dir():
    """Where the app keeps its settings, index and scans: %LOCALAPPDATA%\\QL Highlights on Windows,
    $XDG_DATA_HOME/QL Highlights (~/.local/share/QL Highlights) on Linux."""
    if WIN: return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "QL Highlights")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "QL Highlights")


def lower_process_priority():
    """This whole process below normal, so scanning never makes the PC sluggish."""
    try:
        if WIN:
            import ctypes
            k = ctypes.windll.kernel32
            k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            k.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)          # -1 = this process
        elif hasattr(os, "nice"): os.nice(5)
    except Exception: pass


def lower_child_priority(pid, idle=False):
    """A child process below normal (idle: lowest) after it started (Linux; Windows passes BELOW_NORMAL or IDLE when
    starting it). Its own children, started later, inherit it."""
    if LINUX:
        try: os.setpriority(os.PRIO_PROCESS, pid, 19 if idle else 5)
        except OSError: pass


def lower_thread_priority():
    """The calling thread below normal (Linux: thread ids are process ids to setpriority)."""
    try:
        if WIN:
            import ctypes
            k = ctypes.windll.kernel32; k.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
            k.SetThreadPriority(ctypes.c_void_p(-2), -1)              # -2 = this thread; -1 = below normal
        elif LINUX:
            import threading
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 5)
    except Exception: pass


def reveal(target, select=False):
    """Shows a folder, or a file selected in its folder, in the file manager. False when there's none to open."""
    if WIN:
        subprocess.Popen(["explorer", "/select,", target] if select else ["explorer", target]); return True
    if select:      # the freedesktop file-manager interface can select a file; else just open its folder
        uri = "file://" + urllib.parse.quote(target)
        try:
            r = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
                                "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
                                f"array:string:{uri}", "string:"], capture_output=True, timeout=5)
            if r.returncode == 0: return True
        except (OSError, subprocess.SubprocessError): pass
        target = os.path.dirname(target)
    try: subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); return True
    except OSError: return False


def trash(paths):
    """Moves files to the Recycle Bin / trash, so a mistake can be undone. True if every file went."""
    if WIN:
        import ctypes
        from ctypes import wintypes
        class OP(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", ctypes.c_uint), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("aborted", wintypes.BOOL),
                        ("maps", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]
        FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI = 3, 0x40, 0x10, 0x4, 0x400
        op = OP(None, FO_DELETE, "\0".join(paths) + "\0\0", None,
                FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
        return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not op.aborted
    ok = True
    for p in paths:
        if shutil.which("gio"):
            try:
                if subprocess.run(["gio", "trash", "--", p], capture_output=True, timeout=30).returncode == 0: continue
            except (OSError, subprocess.SubprocessError): pass
        ok = _xdg_trash(p) and ok
    return ok


def _xdg_trash(path):
    """The freedesktop.org home trash, by hand (when gio isn't there): the file goes to Trash/files, with a
    .trashinfo beside it in Trash/info that file managers use to restore it. Only within the same drive."""
    base = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "Trash")
    files, info = os.path.join(base, "files"), os.path.join(base, "info")
    try:
        os.makedirs(files, exist_ok=True); os.makedirs(info, exist_ok=True)
        name, n = os.path.basename(path), 1
        stem, ext = os.path.splitext(name)
        while os.path.exists(os.path.join(files, name)) or os.path.exists(os.path.join(info, name + ".trashinfo")):
            n += 1; name = f"{stem}.{n}{ext}"
        with open(os.path.join(info, name + ".trashinfo"), "x", encoding="utf-8") as f:
            f.write(f"[Trash Info]\nPath={urllib.parse.quote(os.path.abspath(path))}\nDeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
        try: os.rename(path, os.path.join(files, name))       # a rename never copies, so never half-moves a file
        except OSError:
            os.remove(os.path.join(info, name + ".trashinfo")); return False
        return True
    except OSError:
        return False


def work_area():
    """(x, y, width, height) of the screen minus the taskbar/panels, or None when it can't be told."""
    if WIN:
        try:
            import ctypes
            r = (ctypes.c_long * 4)()
            ctypes.windll.user32.SystemParametersInfoW(0x30, 0, r, 0)        # SPI_GETWORKAREA
            return r[0], r[1], r[2] - r[0], r[3] - r[1]
        except Exception: return None
    return None


def app_browsers():
    """Chromium-family browsers that can host the page as an app window (no tabs or address bar), best first."""
    if WIN:
        roots = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        return [os.path.join(r, *parts) for parts in (("Microsoft", "Edge", "Application", "msedge.exe"),
                                                       ("Google", "Chrome", "Application", "chrome.exe")) for r in filter(None, roots)
                if os.path.isfile(os.path.join(r, *parts))]
    names = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "microsoft-edge-stable", "brave-browser")
    return [p for p in (shutil.which(n) for n in names) if p]


def steam_roots():
    """Where Steam lives on Linux, native or Flatpak (Windows reads the registry in setup_tools)."""
    h = os.path.expanduser("~")
    return [os.path.join(h, ".steam", "steam"), os.path.join(h, ".local", "share", "Steam"),
            os.path.join(h, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"), os.path.join(h, ".steam", "root"),
            os.path.join(h, "snap", "steam", "common", ".local", "share", "Steam")]
