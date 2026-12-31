"""First-run setup: finds what QL Highlights needs on this PC and fetches what is missing.

Nothing here runs by itself; the setup wizard (and Settings) call these. Downloads come only from the projects' own
GitHub release pages and are checked (SHA-256 where the project publishes one, size otherwise) before use.
"""
import contextlib, glob, hashlib, json, os, re, shutil, string, subprocess, urllib.request, zipfile

try:
    import winreg
except ImportError:          # not Windows: detection simply finds less
    winreg = None

UA = {"User-Agent": "QL-Highlights-setup"}
WOLFCAM_API = "https://api.github.com/repos/brugal/wolfcamql/releases?per_page=10"
FFMPEG_API = "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest"
SID = re.compile(r"^7656119\d{10}$")
# WolfcamQL-Fast (github.com/TenckHitomi/wolfcamql-fast, GPL-2.0), built by this project's GitHub Actions workflow from a
# reviewed commit and published on this project's releases with its source. Pinned: a new build means a new tag and checksum.
WCQF_TAG = "wolfcamql-fast-8d4e71a"
# one pre-release, a build per platform. Linux: built on Ubuntu 22.04 with SDL2, FreeType and OpenAL Soft bundled
# (build 2; build 1 needed them from the system). WCQF_BUILD is what an installed copy records, so a new build replaces it.
WCQF_ASSET = "wolfcamql-fast-win64.zip" if os.name == "nt" else "wolfcamql-fast-linux-x86_64-b2.zip"
WCQF_URL = f"https://github.com/divito7/QL-Highlights/releases/download/{WCQF_TAG}/{WCQF_ASSET}"
WCQF_SIZE = 26890518 if os.name == "nt" else 10216207
WCQF_SHA256 = ("54dd6c973f581d7d2754d0e64c84b639a18f391b2de3f74cdab7e23a073246c6" if os.name == "nt" else
               "07fd39cdc5a407bcfe509bcee4ff3497d3428b33451710726a97d0df8fba50da")
WCQF_BUILD = WCQF_TAG if os.name == "nt" else WCQF_TAG + "/linux-b2"
WCQF_EXE = "wolfcamql.exe" if os.name == "nt" else "wolfcamql.bin"
# Linux: libva for the FFmpeg the app downloads. BtbN's static FFmpeg loads the system's libva for AMD and Intel GPU
# encoding and needs a newer one than Ubuntu 22.04/24.04 and Debian 12 have (vaMapBuffer2), so it couldn't use the GPU
# there. Built from libva's release source by packaging/linux/build_libva.sh; on the WolfcamQL-Fast release.
LIBVA_BUILD = "libva-2.24.1"
LIBVA_ASSET = f"qlh-{LIBVA_BUILD}-linux-x86_64.tar.gz"
LIBVA_URL = f"https://github.com/divito7/QL-Highlights/releases/download/{WCQF_TAG}/{LIBVA_ASSET}"
LIBVA_SIZE = 83790
LIBVA_SHA256 = "a1f412e56c25846679b0ac1fd8a346eac522b1c199bd624e85dcddc3babb48f7"
# the app's FFmpeg on Linux: this script, with the real program beside it as ffmpeg.bin, so it finds the libva above
FFMPEG_SCRIPT = """#!/bin/sh
# Written by QL Highlights: runs the FFmpeg beside it with the libva it downloaded (lib/), for AMD and Intel GPUs.
d=$(dirname "$0")
LD_LIBRARY_PATH="$d/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" exec "$d/ffmpeg.bin" "$@"
"""
from plat import NO_WINDOW, WIN, steam_roots   # noqa: E402  (0 off Windows)
MAX_EXTRACT_BYTES = 1_000_000_000     # 1 GB uncompressed cap per downloaded archive
_ALLOWED_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urlparse
        u = urlparse(newurl)
        host = (u.hostname or "").lower()
        if u.scheme != "https" or not (host in _ALLOWED_HOSTS or host.endswith(".githubusercontent.com")):
            raise RuntimeError(f"Blocked unexpected redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_SafeRedirect)


# ---------- Steam, Quake Live and the player's demos ----------

def _reg(root, path, name):
    if not winreg: return None
    for view in (0, winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            continue
    return None


def steam_root():
    p = _reg(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath") if winreg else None
    p = p or (_reg(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath") if winreg else None)
    known = [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"] if WIN else steam_roots()
    for c in filter(None, [p, *known]):
        c = os.path.normpath(c)
        c = next((k for k in known if os.path.normcase(k) == os.path.normcase(c)), c)     # nicer casing for display
        if os.path.isdir(c): return c if WIN else os.path.realpath(c)       # ~/.steam/steam is a link to the real one
    return ""


def _vdf_values(path, key):
    try: txt = open(path, encoding="utf-8", errors="replace").read()
    except OSError: return []
    return [v.replace("\\\\", "\\") for v in re.findall(r'"%s"\s+"([^"]*)"' % key, txt, re.I)]


def steam_libraries():
    root = steam_root()
    libs = [root] if root else []
    for p in _vdf_values(os.path.join(root, "steamapps", "libraryfolders.vdf"), "path") if root else []:
        p = os.path.normpath(p)
        if not WIN: p = os.path.realpath(p)
        if os.path.normcase(p) not in (os.path.normcase(l) for l in libs) and os.path.isdir(p): libs.append(p)
    return libs


def steam_users():
    """steamid -> {"name", "recent"} from Steam's own list of accounts that signed in on this PC."""
    root = steam_root(); out = {}
    if not root: return out
    try: txt = open(os.path.join(root, "config", "loginusers.vdf"), encoding="utf-8", errors="replace").read()
    except OSError: return out
    for sid, body in re.findall(r'"(7656119\d{10})"\s*\{([^}]*)\}', txt):
        name = re.search(r'"PersonaName"\s+"([^"]*)"', body, re.I)
        recent = re.search(r'"MostRecent"\s+"1"', body, re.I)
        out[sid] = {"name": name.group(1) if name else "", "recent": bool(recent)}
    return out


def quakelive_dirs():
    out = []
    for lib in steam_libraries():
        d = os.path.join(lib, "steamapps", "common", "Quake Live")
        if os.path.isfile(os.path.join(d, "baseq3", "pak00.pk3")) or os.path.isdir(d): out.append(d)
    return out


def _count(folder, pattern):
    try: return sum(1 for f in os.listdir(folder) if re.fullmatch(pattern, f, re.I))
    except OSError: return 0


def accounts():
    """Every Quake Live account folder on this PC with its demos folder and how many demos it holds."""
    users = steam_users(); out = []
    for ql in quakelive_dirs():
        try: names = os.listdir(ql)
        except OSError: continue
        for n in names:
            if not SID.match(n): continue
            demos = os.path.join(ql, n, "baseq3", "demos")
            out.append({"steamid": n, "name": users.get(n, {}).get("name", ""), "recent": users.get(n, {}).get("recent", False),
                        "demo_dir": demos, "demos": _count(demos, r".+\.dm_9[01]"),
                        "shots": _count(os.path.join(ql, n, "baseq3", "screenshots"), r".+\.(jpg|png|tga)")})
    out.sort(key=lambda a: (-a["demos"], not a["recent"]))
    return out


def count_demos(folder):
    return _count(folder, r".+\.dm_9[01]")


# ---------- WolfcamQL (renders the clips) ----------

def _wolfcam_info(exe, source):
    exe = os.path.normpath(exe); root = os.path.dirname(exe)
    try: version = open(os.path.join(root, "version.txt"), encoding="utf-8", errors="replace").read().strip().splitlines()[0][:40]
    except (OSError, IndexError): version = ""
    ww = os.path.isfile(os.path.join(root, "wolfcam-ql", "defaultwolfwhisperer.cfg"))
    return {"exe": exe, "source": "Wolf Whisperer" if ww else source, "version": version, "wolfwhisperer": ww,
            "paks": os.path.isfile(os.path.join(root, "baseq3", "pak00.pk3"))}


def wolfcam_candidates(current="", tools_dir=""):
    seen, out = set(), []
    def add(exe, source):
        if exe and os.path.isfile(exe) and os.path.normcase(os.path.normpath(exe)) not in seen:
            seen.add(os.path.normcase(os.path.normpath(exe))); out.append(_wolfcam_info(exe, source))
    add(current, "Current setting")
    if winreg:   # the Wolf Whisperer installer registers itself for uninstall; that gives its folder
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for base in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
                try: k = winreg.OpenKey(root, base)
                except OSError: continue
                with k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            sub = winreg.EnumKey(k, i)
                            if "wolf" not in sub.lower(): continue
                            with winreg.OpenKey(k, sub) as s:
                                loc = winreg.QueryValueEx(s, "InstallLocation")[0]
                            add(os.path.join(loc, "WolfcamQL", "wolfcamql.exe"), "Wolf Whisperer")
                            add(os.path.join(loc, "wolfcamql.exe"), "WolfcamQL")
                        except OSError:
                            continue
    for d in string.ascii_uppercase:
        if os.path.exists(f"{d}:\\"):
            add(f"{d}:\\Wolf Whisperer\\WolfcamQL\\wolfcamql.exe", "Wolf Whisperer")
    for pf in filter(None, [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")]):
        add(os.path.join(pf, "Wolf Whisperer", "WolfcamQL", "wolfcamql.exe"), "Wolf Whisperer")
    if tools_dir: add(os.path.join(tools_dir, "wolfcamql", "wolfcamql.exe"), "WolfcamQL (downloaded by QL Highlights)")
    return out


def copy_paks(wolfcam_exe, ql_dir):
    """WolfcamQL plays demos with Quake Live's own maps and models: its readme says to copy the Quake Live paks into baseq3."""
    src = os.path.join(ql_dir, "baseq3"); dst = os.path.join(os.path.dirname(wolfcam_exe), "baseq3")
    paks = glob.glob(os.path.join(src, "*.pk3"))
    if not paks: raise RuntimeError(f"No Quake Live paks in {src}. Is Quake Live installed through Steam?")
    os.makedirs(dst, exist_ok=True); n = 0
    for p in paks:
        t = os.path.join(dst, os.path.basename(p))
        if not os.path.exists(t) or os.path.getsize(t) != os.path.getsize(p):
            shutil.copy2(p, t); n += 1
    return n


# ---------- FFmpeg (makes the MP4s) ----------

def ffmpeg_info(exe):
    try:
        r = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW)
        first = (r.stdout or "").splitlines()[0] if r.stdout else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        return None
    m = re.search(r"version\s+(\S+)", first)
    v = m.group(1) if m else "?"
    major = re.match(r"n?(\d+)\.", v); nightly = re.match(r"N-(\d+)", v)
    new = (int(nightly.group(1)) >= 90000) if nightly else (major is not None and int(major.group(1)) >= 4)   # N-90000 ~ FFmpeg 4.0 (2018)
    x264 = "--enable-libx264" in r.stdout
    return {"exe": os.path.normpath(exe), "version": v[:40], "ok": new and x264,
            "why": "" if new and x264 else ("too old" if not new else "has no H.264 encoder (libx264)")}


def ffmpeg_candidates(current="", tools_dir="", wolfcam_exes=()):
    seen, out = set(), []
    def add(exe, source):
        if not exe or not os.path.isfile(exe): return
        key = os.path.normcase(os.path.normpath(exe))
        if key in seen: return
        seen.add(key); info = ffmpeg_info(exe)
        if info: info["source"] = source; out.append(info)
    add(current, "Current setting")
    if tools_dir: add(os.path.join(tools_dir, "ffmpeg", "ffmpeg.exe"), "Downloaded by QL Highlights")
    add(shutil.which("ffmpeg") or "", "On the PATH")
    for c in (r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"):
        add(c, "Found on this PC")
    for w in wolfcam_exes:      # Wolf Whisperer ships an FFmpeg too (often an old one)
        for f in glob.glob(os.path.join(os.path.dirname(os.path.dirname(w)), "Stuff", "FFmpeg", "**", "ffmpeg.exe"), recursive=True):
            add(f, "Wolf Whisperer's FFmpeg")
    out.sort(key=lambda i: not i["ok"])
    return out


# ---------- downloads ----------

def _get_json(url):
    req = urllib.request.Request(url, headers={**UA, "Accept": "application/vnd.github+json"})
    with _OPENER.open(req, timeout=30) as r:
        return json.load(r)


def _download(url, out, size, progress, label):
    req = urllib.request.Request(url, headers=UA); h = hashlib.sha256(); got = 0
    with _OPENER.open(req, timeout=60) as r, open(out, "wb") as fh:
        size = size or int(r.headers.get("Content-Length") or 0)
        while True:
            b = r.read(1 << 20)
            if not b: break
            fh.write(b); h.update(b); got += len(b)
            progress(f"{label}: {got / 1e6:.0f} of {size / 1e6:.0f} MB", got, size)
    if size and got != size: raise RuntimeError(f"{label}: download was cut short ({got} of {size} bytes). Try again.")
    return h.hexdigest()


def _extract(zpath, dest, keep=lambda name: True):
    """Unzips into dest, dropping the zip's single top folder, refusing paths that leave dest or exceed size limit."""
    with zipfile.ZipFile(zpath) as z:
        infos = [i for i in z.infolist() if not i.filename.endswith("/")]
        names = [i.filename for i in infos]
        tops = {n.split("/", 1)[0] for n in z.namelist()}
        strip = len(tops) == 1 and all("/" in n for n in names)
        dest_real = os.path.realpath(dest)
        total = 0
        for info in infos:
            n = info.filename
            rel = n.split("/", 1)[1] if strip else n
            if not keep(rel): continue
            if ":" in rel: raise RuntimeError("The download has an unsafe file path; not installing it.")
            total += info.file_size
            if total > MAX_EXTRACT_BYTES: raise RuntimeError("The download expands larger than expected; not installing it.")
            t = os.path.realpath(os.path.join(dest, rel))
            if not t.startswith(dest_real + os.sep): raise RuntimeError("The download has an unsafe file path; not installing it.")
            os.makedirs(os.path.dirname(t), exist_ok=True)
            with z.open(info) as src, open(t, "wb") as fh:
                left = MAX_EXTRACT_BYTES - (total - info.file_size)
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk: break
                    left -= len(chunk)
                    if left < 0: raise RuntimeError("The download expands larger than expected; not installing it.")
                    fh.write(chunk)


def install_wolfcam(tools_dir, progress):
    rel = _get_json(WOLFCAM_API)
    a = next((a for r in rel if not r.get("draft") for a in r.get("assets") or []
              if re.fullmatch(r"wolfcamql-[\w.]+\.zip", a["name"], re.I)), None)
    if not a or not a["browser_download_url"].startswith("https://github.com/brugal/wolfcamql/"):
        raise RuntimeError("No WolfcamQL download found on github.com/brugal/wolfcamql/releases.")
    os.makedirs(tools_dir, exist_ok=True)
    zpath = os.path.join(tools_dir, "wolfcamql-download.zip")
    digest = _download(a["browser_download_url"], zpath, a.get("size", 0), progress, "Downloading WolfcamQL")
    want = (a.get("digest") or "").removeprefix("sha256:")
    if want and want.lower() != digest: os.remove(zpath); raise RuntimeError("WolfcamQL download did not match its published checksum.")
    dest = os.path.join(tools_dir, "wolfcamql")
    progress("Unpacking WolfcamQL", 0, 0)
    _extract(zpath, dest); os.remove(zpath)
    exe = os.path.join(dest, "wolfcamql.exe")
    if not os.path.isfile(exe):
        found = glob.glob(os.path.join(dest, "**", "wolfcamql.exe"), recursive=True)
        if not found: raise RuntimeError("The WolfcamQL download has no wolfcamql.exe.")
        exe = found[0]
    return os.path.normpath(exe), a["name"]


def wolfcam_fast_build(tools_dir):
    """The build tag of the WolfcamQL-Fast in the tools folder, or "" when it isn't there (or wasn't installed by us)."""
    d = os.path.join(tools_dir, "wolfcamql-fast")
    try:
        with open(os.path.join(d, ".qlh-build"), encoding="utf-8") as fh: tag = fh.read().strip()
    except OSError: return ""
    return tag if os.path.isfile(os.path.join(d, WCQF_EXE)) else ""


def install_wolfcam_fast(tools_dir, progress, guard=None):
    """Downloads the pinned WolfcamQL-Fast build from this project's releases, checks its SHA-256 and puts it in
    the tools folder's wolfcamql-fast (replacing an older build). Returns the exe. guard: a lock held while the old
    build is swapped out (the app's render lock, so a render running meanwhile keeps its files)."""
    os.makedirs(tools_dir, exist_ok=True)
    zpath = os.path.join(tools_dir, "wolfcamql-fast-download.zip")
    digest = _download(WCQF_URL, zpath, WCQF_SIZE, progress, "Downloading WolfcamQL-Fast")
    if digest != WCQF_SHA256:
        os.remove(zpath); raise RuntimeError("The WolfcamQL-Fast download did not match its checksum; not installing it.")
    new, dest = os.path.join(tools_dir, "wolfcamql-fast.new"), os.path.join(tools_dir, "wolfcamql-fast")
    shutil.rmtree(new, ignore_errors=True)
    progress("Unpacking WolfcamQL-Fast", 0, 0)
    try: _extract(zpath, new)
    finally: os.remove(zpath)
    if not os.path.isfile(os.path.join(new, WCQF_EXE)): raise RuntimeError(f"The WolfcamQL-Fast download has no {WCQF_EXE}.")
    if not WIN: os.chmod(os.path.join(new, WCQF_EXE), 0o755)      # (zips don't keep it)
    with open(os.path.join(new, ".qlh-build"), "w", encoding="utf-8") as fh: fh.write(WCQF_BUILD)
    with guard or contextlib.nullcontext():
        if os.path.isdir(dest): shutil.rmtree(dest)
        os.replace(new, dest)
    return os.path.join(dest, WCQF_EXE)


# WolfcamQL-Fast brings SDL2, FreeType and OpenAL; from the system it needs only OpenGL (the graphics driver, on
# every desktop), and FFmpeg, which the app downloads when the system has none.
LINUX_LIBS = (("libGL.so.1", "OpenGL (your graphics driver)"),)
# what to install by hand, per distribution family (/etc/os-release ID and ID_LIKE)
_PKG_CMDS = (("debian ubuntu linuxmint pop elementary zorin kali neon", "sudo apt install {}"),
             ("fedora rhel centos rocky almalinux nobara", "sudo dnf install {}"),
             ("arch manjaro endeavouros cachyos garuda", "sudo pacman -S {}"),
             ("opensuse suse", "sudo zypper install {}"))
_PKG_NAMES = {"ffmpeg": {"default": "ffmpeg"}, "OpenGL (your graphics driver)":
              {"debian": "libgl1", "fedora": "mesa-libGL", "arch": "mesa", "opensuse": "Mesa-libGL1"}}
_libs_ok = set()


def linux_distro():
    """(name, family) from /etc/os-release, e.g. ("Ubuntu 24.04 LTS", "debian"); family "" when it's not one we know."""
    info = {}
    try:
        for line in open("/etc/os-release", encoding="utf-8"):
            k, _, v = line.strip().partition("=")
            if k: info[k] = v.strip().strip('"')
    except OSError: pass
    ids = (info.get("ID", "") + " " + info.get("ID_LIKE", "")).lower().split()
    for names, _ in _PKG_CMDS:
        if any(i in names.split() for i in ids): return info.get("PRETTY_NAME", ""), names.split()[0]
    return info.get("PRETTY_NAME", ""), ""


def linux_install_hint(what):
    """The command that installs these (["ffmpeg", ...]) on this distribution, or a general line when it's unknown."""
    _, fam = linux_distro()
    cmd = next((c for names, c in _PKG_CMDS if names.split()[0] == fam), "")
    pk = [_PKG_NAMES.get(w, {}).get(fam) or _PKG_NAMES.get(w, {}).get("default") or w for w in what]
    if not cmd: return "install " + ", ".join(pk) + " with your package manager"
    hint = cmd.format(" ".join(pk))
    if "ffmpeg" in what and fam in ("fedora", "opensuse"):         # their own ffmpeg lacks H.264 (x264)
        hint += " (from RPM Fusion, for H.264)" if fam == "fedora" else " (from Packman, for H.264)"
    return hint


def linux_libs_missing():
    """Linux: the system libraries WolfcamQL-Fast needs that can't be loaded. Found ones are remembered."""
    if WIN: return []
    import ctypes
    out = []
    for so, what in LINUX_LIBS:
        if so in _libs_ok: continue
        try: ctypes.CDLL(so); _libs_ok.add(so)
        except OSError: out.append(what)
    return out


def install_ffmpeg(tools_dir, progress):
    """FFmpeg from BtbN's builds (Windows: the shared GPL build; Linux: the static GPL build, used when the system
    has no FFmpeg), checked against its published checksum. Returns (exe, asset name)."""
    rel = _get_json(FFMPEG_API)
    assets = {a["name"]: a for a in rel.get("assets") or []}
    osn, ext = ("win64", "zip") if WIN else ("linux64", "tar.xz")
    def pick(shared):
        best = None
        for n in assets:
            m = re.fullmatch(r"ffmpeg-n(\d+)\.(\d+)-latest-%s-gpl%s-\1\.\2\.%s" % (osn, "-shared" if shared else "", re.escape(ext)), n)
            if m and (best is None or (int(m.group(1)), int(m.group(2))) > best[0]): best = ((int(m.group(1)), int(m.group(2))), n)
        return best and best[1]
    master = f"ffmpeg-master-latest-{osn}-gpl{'-shared' if WIN else ''}.{ext}"
    name = (pick(True) or pick(False)) if WIN else pick(False)
    name = name or (master if master in assets else None)
    if not name: raise RuntimeError(f"No {'Windows' if WIN else 'Linux'} FFmpeg build found on github.com/BtbN/FFmpeg-Builds/releases.")
    a = assets[name]; url = a["browser_download_url"]
    if not re.match(r"https://github\.com/(BtbN|FFmpeg-Builds)/FFmpeg-Builds/", url):
        raise RuntimeError("Unexpected FFmpeg download location; not installing it.")
    sums = {}
    if "checksums.sha256" in assets:
        sum_url = assets["checksums.sha256"]["browser_download_url"]
        if not re.match(r"https://github\.com/(BtbN|FFmpeg-Builds)/FFmpeg-Builds/", sum_url):
            raise RuntimeError("Unexpected FFmpeg checksum location; not installing it.")
        req = urllib.request.Request(sum_url, headers=UA)
        with _OPENER.open(req, timeout=30) as r:
            for line in r.read(1_000_000).decode("utf-8", "replace").splitlines():
                p = line.split()
                if len(p) == 2: sums[p[1].lstrip("*")] = p[0].lower()
    want = sums.get(name) or (a.get("digest") or "").removeprefix("sha256:")
    os.makedirs(tools_dir, exist_ok=True)
    if not want: raise RuntimeError("FFmpeg's download has no published checksum; not installing it.")
    zpath = os.path.join(tools_dir, "ffmpeg-download." + ext)
    digest = _download(url, zpath, a.get("size", 0), progress, "Downloading FFmpeg")
    if want.lower() != digest: os.remove(zpath); raise RuntimeError("FFmpeg download did not match its published checksum.")
    dest = os.path.join(tools_dir, "ffmpeg")
    if os.path.isdir(dest): shutil.rmtree(dest, ignore_errors=True)
    progress("Unpacking FFmpeg", 0, 0)
    try:
        if WIN: _extract(zpath, dest, keep=lambda rel: rel.startswith("bin/") or rel == "LICENSE.txt")
        else: _extract_tar(zpath, dest, keep=lambda rel: rel in ("bin/ffmpeg", "bin/ffprobe", "LICENSE.txt"))
    finally: os.remove(zpath)
    for f in os.listdir(os.path.join(dest, "bin")):          # flatten bin/ so the exe sits at tools\ffmpeg\ffmpeg.exe
        shutil.move(os.path.join(dest, "bin", f), os.path.join(dest, f))
    os.rmdir(os.path.join(dest, "bin"))
    exe = os.path.normpath(os.path.join(dest, "ffmpeg.exe" if WIN else "ffmpeg"))
    if not WIN:
        for f in ("ffmpeg", "ffprobe"):
            if os.path.isfile(os.path.join(dest, f)): os.chmod(os.path.join(dest, f), 0o755)
    if not os.path.isfile(exe): raise RuntimeError("The FFmpeg download has no ffmpeg program.")
    return exe, name


def libva_build(ffdir):
    """The libva build next to the app's downloaded FFmpeg (tools/ffmpeg), or ""."""
    try:
        with open(os.path.join(ffdir, "lib", ".qlh-build"), encoding="utf-8") as fh: return fh.read().strip()
    except OSError: return ""


def install_libva(ffdir, progress):
    """Linux: puts the pinned libva in ffdir/lib (checked against its SHA-256) and makes ffdir/ffmpeg the script that
    runs ffmpeg.bin with it. The GPU's VA driver stays the system's own: libva loads older drivers."""
    tmp = os.path.join(ffdir, "libva-download.tar.gz")
    digest = _download(LIBVA_URL, tmp, LIBVA_SIZE, progress, "Downloading libva (GPU encoding)")
    if digest != LIBVA_SHA256:
        os.remove(tmp); raise RuntimeError("The libva download did not match its checksum; not installing it.")
    lib, new = os.path.join(ffdir, "lib"), os.path.join(ffdir, "lib.new")
    shutil.rmtree(new, ignore_errors=True)
    try: _extract_tar(tmp, new)
    finally: os.remove(tmp)
    if not os.path.isfile(os.path.join(new, "libva.so.2")): raise RuntimeError("The libva download has no libva.so.2.")
    with open(os.path.join(new, ".qlh-build"), "w", encoding="utf-8") as fh: fh.write(LIBVA_BUILD)
    shutil.rmtree(lib, ignore_errors=True); os.replace(new, lib)
    exe, real = os.path.join(ffdir, "ffmpeg"), os.path.join(ffdir, "ffmpeg.bin")
    with open(exe, "rb") as fh: is_elf = fh.read(4) == b"\x7fELF"
    if is_elf: os.replace(exe, real)                       # (already the script: an update of libva only)
    with open(exe + ".tmp", "w", encoding="utf-8", newline="\n") as fh: fh.write(FFMPEG_SCRIPT)
    os.chmod(exe + ".tmp", 0o755); os.chmod(real, 0o755)
    os.replace(exe + ".tmp", exe)
    return exe


def _extract_tar(tpath, dest, keep=lambda name: True):
    """Unpacks a .tar.xz into dest like _extract: drops the single top folder, only regular files, no paths that
    leave dest, within the size limit."""
    import tarfile
    dest_real, total = os.path.realpath(dest), 0
    with tarfile.open(tpath, "r:*") as t:
        for m in t:
            if not m.isfile(): continue                    # (no links, devices or folders: folders are made below)
            parts = m.name.split("/", 1)
            rel = parts[1] if len(parts) == 2 else parts[0]
            if not keep(rel): continue
            total += m.size
            if total > MAX_EXTRACT_BYTES: raise RuntimeError("The download expands larger than expected; not installing it.")
            out = os.path.realpath(os.path.join(dest, rel))
            if not out.startswith(dest_real + os.sep): raise RuntimeError("The download has an unsafe file path; not installing it.")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with t.extractfile(m) as src, open(out, "wb") as fh: shutil.copyfileobj(src, fh, 1 << 20)


# ---------- native file/folder pickers (the page cannot see real paths) ----------

def _pick_linux(kind, title, start, filt):
    """zenity (GNOME and most desktops) or kdialog (KDE). "" when neither is installed or nothing was picked."""
    start = start if start and os.path.exists(start) else os.path.expanduser("~")
    if kind == "folder" and os.path.isfile(start): start = os.path.dirname(start)
    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--title", str(title or "")]
        if kind == "folder": cmd += ["--directory", "--filename", start.rstrip("/") + "/"]
        else:
            cmd += ["--filename", start]
            pats = " ".join(p for p in str(filt or "").split("|")[1::2] if p and p != "*.*")
            if pats: cmd += ["--file-filter", f"{str(filt).split('|')[0]} | {pats.replace(';', ' ')}", "--file-filter", "All files | *"]
    elif shutil.which("kdialog"):
        cmd = ["kdialog", "--title", str(title or ""), "--getexistingdirectory" if kind == "folder" else "--getopenfilename", start]
    else:
        raise RuntimeError("No file dialog found: install zenity (or kdialog), or type the path.")
    r = subprocess.run(cmd, capture_output=True, timeout=3600)
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""

def pick(kind, title="", start="", filt=""):
    """Opens a folder or file dialog on top of everything; returns the chosen path or ""."""
    if not WIN: return _pick_linux(kind, title, start, filt)
    env = dict(os.environ, QLH_TITLE=str(title or ""), QLH_START=str(start or ""), QLH_FILTER=str(filt or "All files|*.*"))
    if kind == "folder":
        body = ("$d = New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description = $env:QLH_TITLE; "
                "$d.UseDescriptionForTitle = $true; $d.ShowNewFolderButton = $true; "
                "if ($env:QLH_START -and (Test-Path -LiteralPath $env:QLH_START)) { $d.SelectedPath = $env:QLH_START }; "
                "if ($d.ShowDialog($o) -eq 'OK') { $d.SelectedPath }")
    else:
        body = ("$d = New-Object System.Windows.Forms.OpenFileDialog; $d.Title = $env:QLH_TITLE; $d.Filter = $env:QLH_FILTER; "
                "if ($env:QLH_START -and (Test-Path -LiteralPath $env:QLH_START)) { $d.InitialDirectory = (Split-Path -LiteralPath $env:QLH_START) }; "
                "if ($d.ShowDialog($o) -eq 'OK') { $d.FileName }")
    ps = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; "
          "[Windows.Forms.Application]::EnableVisualStyles(); "
          "$o = New-Object System.Windows.Forms.Form -Property @{TopMost = $true; ShowInTaskbar = $false; WindowState = 'Minimized'}; "
          "$o.Show(); $o.Hide(); " + body)
    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True, timeout=3600,
                       creationflags=NO_WINDOW, env=env)
    return r.stdout.decode("utf-8", "replace").strip()
