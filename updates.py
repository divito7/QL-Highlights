"""App updates from this project's GitHub releases.

Each release carries:
  QL_Highlights_<v>.zip          the whole app (new users; or when the runtime inside the exe changed)
  app-<v>-r<runtime>.zip         just the app's code and page (a few hundred KB)
  app-<v>-r<runtime>.zip.sig     an Ed25519 signature of that zip by the release key (kept off GitHub)

On Linux the code update is app-<v>-linux-r<runtime>.zip (with the Linux demo reader, libqlhdemo.so, instead of
qlhdemo.dll), checked the same way, for the Linux download's launcher (packaging/linux/ql-highlights.py).

A code update is installed only if its runtime number matches the exe's and its signature checks out against
PUBLIC_KEY below. It goes to %LOCALAPPDATA%\\QL Highlights\\app\\<v>\\ and the exe starts from it next time
(packaging/launch.py). If anything is off, the app offers the full download instead.
"""
import io, json, os, re, shutil, urllib.request, zipfile
from urllib.parse import urlparse
import ed25519

REPO = "divito7/QL-Highlights"
PUBLIC_KEY = "010a402ab8e58ee4812d3840edc640072b0c3d81a9a160a788396313911268a6"   # the release key's public half (private half never leaves the release PC)
UA = {"User-Agent": "QL-Highlights-updater", "Accept": "application/vnd.github+json"}
import sys
PLATFORM = "windows" if os.name == "nt" else "linux" if sys.platform.startswith("linux") else ""      # others: no code updates
_ALLOWED_EXT = (".py", ".html", ".json") + ((".dll",) if PLATFORM == "windows" else (".so",))


def code_asset(version, runtime):
    """This platform's code update for that release."""
    return f"app-{version}-r{runtime}.zip" if PLATFORM == "windows" else f"app-{version}-linux-r{runtime}.zip"
_MAX_EXTRACT_BYTES = 100_000_000
_ALLOWED_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlparse(newurl)
        host = (u.hostname or "").lower()
        if u.scheme != "https" or not (host in _ALLOWED_HOSTS or host.endswith(".githubusercontent.com")):
            raise RuntimeError(f"Blocked unexpected redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_SafeRedirect)


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def latest():
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest", headers=UA)
    with _OPENER.open(req, timeout=20) as r:
        rel = json.load(r)
    assets = {a["name"]: a for a in rel.get("assets") or []}
    page = rel.get("html_url", "")
    if not isinstance(page, str) or not page.startswith(f"https://github.com/{REPO}/"):
        page = f"https://github.com/{REPO}/releases/latest"
    return {"version": rel["tag_name"].lstrip("v"), "notes": rel.get("body") or "", "page": page,
            "assets": {n: a["browser_download_url"] for n, a in assets.items()}}


def check(current, runtime):
    """None, or {"version", "notes", "page", "code": bool (a code update fits this exe)}."""
    if not PUBLIC_KEY or REPO.startswith("OWNER/") or not PLATFORM: return None
    rel = latest()
    if not re.fullmatch(r"\d+\.\d+\.\d+", rel["version"]): return None       # also keeps it safe as a folder name
    if vtuple(rel["version"]) <= vtuple(current): return None
    name = code_asset(rel["version"], runtime)
    rel["code"] = name in rel["assets"] and name + ".sig" in rel["assets"]
    rel["code_asset"] = name
    return rel


def _get(url, limit=50_000_000):
    if not url.startswith(f"https://github.com/{REPO}/releases/download/"):
        raise RuntimeError("Unexpected download location.")
    with _OPENER.open(urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]}), timeout=60) as r:
        data = r.read(limit + 1)
    if len(data) > limit: raise RuntimeError("Update is larger than expected.")
    return data


def install(rel, data_dir, runtime):
    """Downloads, verifies and unpacks a code update; returns its folder."""
    name = rel["code_asset"]
    blob = _get(rel["assets"][name]); sig = _get(rel["assets"][name + ".sig"], 1000)
    sig = bytes.fromhex(sig.decode().strip()) if len(sig) != 64 else sig
    if not ed25519.verify(bytes.fromhex(PUBLIC_KEY), blob, sig):
        raise RuntimeError("The update's signature does not match the QL Highlights release key. Not installing it.")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        man = json.loads(z.read("manifest.json"))
        if man.get("version") != rel["version"] or man.get("runtime") != runtime or man.get("platform", "windows") != PLATFORM:
            raise RuntimeError("The update does not fit this version of the program. Download the full release instead.")
        root = os.path.join(data_dir, "app"); dest = os.path.join(root, rel["version"]); tmp = dest + ".part"
        shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
        total = 0
        for info in z.infolist():
            n = info.filename
            if n.endswith("/") or "/" in n or "\\" in n or ":" in n or n.startswith("."): continue      # flat folder only
            if os.path.splitext(n)[1].lower() not in _ALLOWED_EXT: continue
            total += info.file_size
            if total > _MAX_EXTRACT_BYTES:
                shutil.rmtree(tmp, ignore_errors=True)
                raise RuntimeError("Update is larger than expected.")
            with open(os.path.join(tmp, n), "wb") as fh:
                fh.write(z.read(info))
    shutil.rmtree(dest, ignore_errors=True); os.rename(tmp, dest)
    with open(os.path.join(root, "current.txt"), "w", encoding="utf-8") as fh:
        fh.write(rel["version"])
    for old in os.listdir(root):          # keep only the newest code
        p = os.path.join(root, old)
        if os.path.isdir(p) and old != rel["version"]: shutil.rmtree(p, ignore_errors=True)
    return dest
