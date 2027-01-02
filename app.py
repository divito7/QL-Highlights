"""QL Highlights: find highlight moments in Quake Live demos with UDT and render them to MP4 with WolfcamQL.
Run:  python app.py      (or double-click "QL Highlights.cmd")
The page is served only on 127.0.0.1 and every API call needs the random key in the page's address."""
import hashlib, http.client, http.server, json, os, re, secrets, shutil, socket, subprocess, sys, threading, time, traceback, webbrowser
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import engine, render, demoindex, setup_tools, updates, plat           # noqa: E402

VERSION = "0.10.27"
FROZEN = getattr(sys, "frozen", False)                  # running as the packaged QL Highlights.exe
LAUNCHER = os.environ.get("QLH_LAUNCHER", "")           # the Linux download's launcher (ql-highlights.py), when started by it
PACKAGED = FROZEN or bool(LAUNCHER)                     # a download (updates, restart, quits once its window is gone)
# read-only files that ship with the app (page, UDT): inside the exe, or the Linux download's app folder (set by its launcher)
RES = os.environ.get("QLH_RES") or getattr(sys, "_MEIPASS", HERE)
CODE = os.environ.get("QLH_CODE") or RES                # the page comes from an installed code update when there is one
RUNTIME = int(os.environ.get("QLH_RUNTIME") or 0)       # set by the exe's launcher; 0 when run from source (no updates)
# Where settings, scans and caches live, for the packaged app and when run from source alike (so both see the same
# scans and stats). QLH_DATA points elsewhere, e.g. for tests.
DATA = os.environ.get("QLH_DATA") or plat.data_dir()
os.makedirs(DATA, exist_ok=True)
TOOLS = os.path.join(DATA, "tools")                     # WolfcamQL / FFmpeg downloaded by the setup wizard
BUNDLED_UDT = os.path.join(RES, "udt", plat.lib("UDT"))
SETTINGS = os.path.join(DATA, "settings.json")
CACHE = os.path.join(DATA, "cache")
SESSION = os.path.join(DATA, ".session")
MOMENTS = os.path.join(DATA, "moments.json")
SCANS = os.path.join(DATA, "scans")            # one JSON per saved scan: its settings and its moments
RENDERS = os.path.join(DATA, "renders.json")   # moment id -> rendered file, shared by every scan
VIDEOS = os.path.join(DATA, "videos.json")     # video file -> how it was made (moment, settings, encoder, times)
DINDEX = os.path.join(DATA, "demoindex.json")   # per-demo match stats for the Matches tab
THUMBS = os.path.join(DATA, "cache", "thumbs")
render.WORK = os.path.join(DATA, "work")
SCAN_ID = re.compile(r"^\d{8}-\d{6}$")
VIDEO_ID = re.compile(r"-([0-9a-f]{6})(?:-\d+)?\.mp4$")   # moment id at the end of video names (0.5+)
FINDER_NAMES = {"kills": "Kills on", "deaths": "Deaths from", "weapons": "Weapon kills", "fragrun": "Frag runs", "roundkills": "Kills per round", "impressive": "Impressives", "clutch": "Last standing",
                "midair": "Mid-airs", "multirail": "Multi-rails", "flick": "Flicks", "railstreak": "Rail streaks",
                "lgkills": "LG kills", "railkills": "Rail kills", "pixelrail": "Pixel rails", "directs": "Direct rockets"}
MIN_KEY = {"fragrun": "min", "roundkills": "min", "impressive": "min", "clutch": "min", "multirail": "min", "railstreak": "min", "lgkills": "min", "railkills": "min", "directs": "min"}
MAX_KEY = {"pixelrail": "max"}   # finders whose limit is a most, shown as "≤ n%"
PORT = 8766
# Game modes with their own finder settings (the Scan page's tabs). Clan Arena's are settings["finders"]; every mode not
# listed here (TDM, CTF, FFA, demos of unknown mode) uses them too. Round finders read Clan Arena's rounds and scoreboard,
# so they're Clan Arena only for now.
MODES = {"ca": "Clan Arena", "duel": "Duel", "ft": "Freeze Tag"}
CA_ONLY = ("roundkills", "impressive", "clutch")

DEFAULTS = {
    "setup_done": False,        # the setup wizard opens until this is set
    "demo_dir": "",
    "date_from": "", "date_to": "", "skip_clips": True,
    "range": "custom",          # a named range (resolved to dates when scanning) or "custom" = date_from/date_to
    "demo_mode": "range",       # "range" or "pick" (only the demos in "picked")
    "picked": [],
    "me": "",
    "players": [],
    "finders": {"kills": {"on": True}, "deaths": {"on": False},
                "weapons": {"on": False, **{w: False for w in engine.WEAPON_MODS}}, "fragrun": {"on": True, "min": 3, "gap": 3}, "roundkills": {"on": False, "min": 4},
                "impressive": {"on": True, "min": 4}, "clutch": {"on": False, "min": 1}, "flick": {"on": False, "speed": 800, "angle": 40},
                "midair": {"on": True, "distance": 300, "airms": 300}, "multirail": {"on": True, "min": 2},
                "railstreak": {"on": False, "min": 5, "split": True},
                "lgkills": {"on": False, "min": 50, "shots": 10}, "railkills": {"on": False, "min": 1},
                "pixelrail": {"on": False, "max": 25}, "directs": {"on": False, "min": 2}},
    "mode_finders": {},         # "duel" / "ft" -> only what you changed from your Clan Arena finders
    # Your scan defaults (Settings → Scan defaults), shaped like finders / mode_finders. Their thresholds are what Scan
    # this game, Scan these games, the Matches tab's highlights and the Rounds view use; their on/off is where the
    # Scan page starts when you reset it. Empty until the first start, which copies your Scan page settings.
    "default_finders": {}, "default_mode_finders": {},
    # Scan profiles (the Scan page's Profile list): [{name, finders: {mode: finder settings, each tab whole},
    # on: [SteamIDs for Kills on players], don: [SteamIDs for Deaths from players]}]
    "scan_profiles": [],
    "lead": 5, "tail": 5, "handle": 2,
    "output_dir": os.path.join(os.path.expanduser("~"), "Videos", "Wolfcam", "highlights"),
    "udt_dll": BUNDLED_UDT,
    "wolfcam_exe": "",
    "ffmpeg_exe": "",
    "width": 1920, "height": 1080, "fps": 60, "crf": 18, "keep_demo_clips": True, "watch_ww": False,
    "video_presets": [],        # your own render presets: {name, look, render_res, quality, blur, discord_mb, fps}
    "last_preset": "",          # what the render window picked last time
    "encoder": "auto",          # video encoder: auto (GPU for Editing/Sharing, x264 for Discord), gpu or cpu
    "render_front": False,      # bring WolfcamQL's window to the front while it records (else it may stay behind)
    "fast_render": True,        # render with WolfcamQL-Fast (tools/wolfcamql-fast) when it's there: no window, ~2x faster
    "fast_declined": False,     # "Don't ask again" on the startup offer to download WolfcamQL-Fast (Settings still offers it)
    "cpu_use": "balanced",
    "fov": 0,                   # field of view for Preview and renders; 0 = WolfcamQL's own cg_fov
    "clean": [],                # on-screen options (render.CLEAN keys) for Preview and renders
    "look": "mine", "render_res": "1080", "quality": "sharing", "blur": 0, "aa": 4, "discord_mb": 20,
}


RANGES = {"today": "Today", "yesterday": "Yesterday", "this_week": "This week", "last_week": "Last week",
          "this_month": "This month", "last_month": "Last month", "last_30": "Last 30 days", "last_90": "Last 3 months",
          "this_year": "This year", "all": "All", "custom": "Custom"}


def resolve_range(s, today=None):
    """(date_from, date_to) as YYYY-MM-DD ("" = open) for the settings' range. Weeks start on Monday."""
    import datetime as dt
    t = today or dt.date.today(); key = s.get("range", "custom"); f = lambda d: d.isoformat()
    if key == "today": return f(t), f(t)
    if key == "yesterday": y = t - dt.timedelta(1); return f(y), f(y)
    if key == "this_week": return f(t - dt.timedelta(t.weekday())), f(t)
    if key == "last_week":
        mon = t - dt.timedelta(t.weekday() + 7); return f(mon), f(mon + dt.timedelta(6))
    if key == "this_month": return f(t.replace(day=1)), f(t)
    if key == "last_month":
        end = t.replace(day=1) - dt.timedelta(1); return f(end.replace(day=1)), f(end)
    if key == "last_30": return f(t - dt.timedelta(29)), f(t)
    if key == "last_90": return f(t - dt.timedelta(90)), f(t)
    if key == "this_year": return f(t.replace(month=1, day=1)), f(t)
    if key == "all": return "", ""
    return s.get("date_from", ""), s.get("date_to", "")


VIDEO_KEYS = ("look", "render_res", "quality", "blur", "discord_mb", "fps", "fov", "clean")


def mmss_s(s):
    s = max(0, round(s)); return f"{s // 60}:{s % 60:02d}"


def clean_video(v):
    """The video settings of one clip from the render window, kept only if valid (anything else: Settings' value)."""
    out = {}
    if v.get("look") in render.LOOKS: out["look"] = v["look"]
    if v.get("render_res") in ("1080", "1440to1080", "1440"): out["render_res"] = v["render_res"]
    if v.get("quality") in ("discord", "sharing", "editing"): out["quality"] = v["quality"]
    lo_fov, hi_fov = render.FOV_RANGE
    for k, conv, ok in (("blur", int, lambda x: x in (0, 4, 8)), ("discord_mb", float, lambda x: 5 <= x <= 1000),
                        ("fps", int, lambda x: 24 <= x <= 240), ("fov", int, lambda x: lo_fov <= x <= hi_fov)):
        try:                                          # each on its own: one bad value doesn't drop the rest
            x = conv(v[k])
            if ok(x): out[k] = x
        except (KeyError, TypeError, ValueError): pass
    if isinstance(v.get("clean"), list): out["clean"] = [k for k in render.CLEAN if k in v["clean"]]
    if isinstance(v.get("preset"), str): out["preset"] = v["preset"][:60]
    return out


def rq_frac(c):
    """Roughly how much of a clip's work is done (0..1), from its step and WolfcamQL-Fast's progress: startup and
    rendering take most of it, then an encode (x264's two passes for Discord) or just moving the video into place."""
    s = c["state"]
    if s in ("done", "failed"): return 1.0
    if s == "cutting": return 0.02
    if s == "recording": return 0.05 + 0.6 * (c["pct"] if c["pct"] is not None else 0.3)
    return {"encoding": 0.75, "saving": 0.97}.get(s, 0.0)


def merged(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = merged(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


_write_lock = threading.Lock()


def _write_json(path, data, **kw):
    """Writes JSON atomically (temp file + os.replace) so a crash never leaves a half-written file. One write at a
    time: two requests saving settings.json at once made Windows refuse the second replace ("Access is denied"),
    and that request failed. A file briefly held by another program (antivirus, backup) gets a few retries."""
    with _write_lock:
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, **kw)
        for i in range(40):
            try:
                os.replace(tmp, path); return
            except PermissionError:
                if i == 39:
                    os.remove(tmp); raise
                time.sleep(0.05)


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


class State:
    def __init__(self):
        saved = _read_json(SETTINGS, {})
        self.settings = merged(DEFAULTS, saved)
        if saved and "setup_done" not in saved: self.settings["setup_done"] = True     # set up before the wizard existed
        if os.path.isfile(BUNDLED_UDT): self.settings["udt_dll"] = BUNDLED_UDT       # always the UDT this version was tested with
        self.settings["mode_finders"] = {m: mode_diff(self.settings["finders"], v) for m, v in self.settings["mode_finders"].items()
                                         if m in MODES and m != "ca" and isinstance(v, dict)}
        if not (saved.get("default_finders") or {}):     # first start with scan defaults: they're what you use now,
            self.settings["default_finders"] = json.loads(json.dumps(self.settings["finders"]))   # so nothing is redone
            self.settings["default_mode_finders"] = json.loads(json.dumps(self.settings["mode_finders"]))
            if saved: self.save()
        self.settings["default_finders"] = merged(DEFAULTS["finders"], self.settings["default_finders"])
        self.settings["default_mode_finders"] = {m: mode_diff(self.settings["default_finders"], v)
                                                 for m, v in (self.settings.get("default_mode_finders") or {}).items()
                                                 if m in MODES and m != "ca" and isinstance(v, dict)}
        self.seen = time.time()          # last request from the page (the packaged app quits when nobody uses it)
        self.update = {"checked": 0, "info": None, "error": "", "installed": ""}
        self.moments = _read_json(MOMENTS, {"folder": "", "list": [], "scanned": 0})
        self.lock = threading.Lock()
        self.job_lock = threading.Lock()
        self.renders_lock = threading.Lock()
        renders = _read_json(RENDERS, None)
        if renders is None:   # first run of 0.3: take the files the old moments list knew about
            self.renders = {m["id"]: {"file": m["file"], "at": "", "title": m["title"], "map": m["map"], "date": m["date"], "scan": ""}
                            for m in self.moments.get("list", []) if m.get("file")}
            self.save_renders()
        else:
            self.renders = renders
        os.makedirs(SCANS, exist_ok=True)
        if self.moments.get("list") and not self.moments.get("scan"):   # results from before scan history
            snap = self.snapshot()
            self.moments.update(self.store_scan(snap, self.moments["list"], self.moments.get("scanned", 0),
                                                name="Last scan before history · " + auto_name(snap)))
            self.save_moments()
        self.job = {"kind": "", "running": False, "done": 0, "total": 0, "text": "Ready.", "log": [], "status": {}}
        self.cancel = False
        self.apply_cpu_use()
        try: self.reconcile_videos()    # videos with no record (older versions, lost records) -> their moments
        except OSError: pass
        def warm():                     # build the Matches data in the background so the tab opens instantly
            try: self.matches()
            except Exception: pass
        threading.Thread(target=warm, daemon=True).start()
        self.fast = {"state": "", "text": ""}
        self._nr = (0.0, "")                 # no_render(): (when checked, message)
        self.fast_lock = threading.Lock()
        self.render_lock = threading.Lock()      # held through a render: WolfcamQL-Fast isn't replaced under it
        self.rq = {"clips": [], "moments": [], "running": False, "t0": 0, "t1": 0, "stopped": False, "video": {}}   # the render queue
        # one record per video file (renders.json keeps only each moment's latest video); started from renders.json
        self.vids = _read_json(VIDEOS, None)
        if not isinstance(self.vids, dict):
            self.vids = {r["file"]: dict(r, mid=k) for k, r in self.renders.items() if r.get("file")}
            self.save_videos()
        self.ensure_fast()

    def no_render(self):
        """Why rendering, Watch and Preview can't run on this PC, or "" when they can. Windows: "" (setup provides its
        tools). Linux: they need WolfcamQL-Fast, Quake Live's paks, FFmpeg and the system's SDL2, FreeType and OpenAL.
        Checked at most every 5 s (the page asks on every poll)."""
        if plat.WIN: return ""
        now = time.time()
        if now - self._nr[0] < 5: return self._nr[1]
        s, miss = self.settings, []
        ff = self.have_ffmpeg()
        if not render.fast_wolfcam(s):
            miss.append("WolfcamQL-Fast" + ("" if ff else " and FFmpeg") + " (one download: Settings → Tools)")
        elif not ff: miss.append("FFmpeg (download it in Settings → Tools, or: " + setup_tools.linux_install_hint(["ffmpeg"]) + ")")
        if not render.ql_install(s): miss.append("Quake Live's game files (baseq3/pak00.pk3 in its Steam folder)")
        libs = setup_tools.linux_libs_missing()
        if libs: miss.append(" and ".join(libs) + " (" + setup_tools.linux_install_hint(libs) + ")")
        msg = ("Rendering, Watch and Preview on Linux need " + "; ".join(miss) + ". Scanning, Moments, Matches and "
               "demo clips work already.") if miss else ""
        self._nr = (now, msg)
        return msg

    def fast_status(self):
        """WolfcamQL-Fast for Settings and the render window: ok, missing (offer the download), busy or error."""
        if self.fast["state"] in ("busy", "error"): return self.fast
        have = setup_tools.wolfcam_fast_build(TOOLS)
        fast_ok = have == setup_tools.WCQF_BUILD or (not have and render.fast_wolfcam(dict(self.settings, fast_render=True)))
        ff = not plat.WIN and not self.have_ffmpeg()      # Linux without FFmpeg: it downloads with WolfcamQL-Fast
        if fast_ok and not ff: return {"state": "ok", "text": ""}           # (a copy put there by hand counts too)
        if plat.WIN: return {"state": "missing", "text": f"{setup_tools.WCQF_SIZE / 1e6:.0f} MB from this app's GitHub releases"}
        size = (setup_tools.WCQF_SIZE / 1e6 if not fast_ok else 0) + (65 if ff else 0)
        what = ("WolfcamQL-Fast and FFmpeg" if ff else "WolfcamQL-Fast") if not fast_ok else "FFmpeg"
        return {"state": "missing", "text": f"{what}, about {size:.0f} MB from GitHub releases"}

    def have_ffmpeg(self):
        """Linux: a usable FFmpeg, picking up the system's when none is set (Windows: setup handles it)."""
        s, system = self.settings, shutil.which("ffmpeg")
        ours = bool(s.get("ffmpeg_exe")) and os.path.realpath(s["ffmpeg_exe"]).startswith(os.path.realpath(TOOLS) + os.sep)
        if system and (ours or not (s.get("ffmpeg_exe") and os.path.isfile(s["ffmpeg_exe"]))):
            if s.get("ffmpeg_exe") != system:            # the system's wins over the app's download (its VAAPI matches)
                self.settings["ffmpeg_exe"] = system; self.save(); self.log(f"Using the system's FFmpeg: {system}")
            return True
        return bool(s.get("ffmpeg_exe")) and os.path.isfile(s["ffmpeg_exe"])

    def ensure_fast(self, force=False):
        """Downloads WolfcamQL-Fast only when asked (force: the Download / Try again buttons), or by itself to replace
        an installed build when an update pins a newer one: like the other tools, never unasked. Returns whether a
        download started. A running render keeps the old build until it ends (render_lock)."""
        have = setup_tools.wolfcam_fast_build(TOOLS)
        do_w = have != setup_tools.WCQF_BUILD and (force or bool(have))
        need_ff = force and not plat.WIN and not self.have_ffmpeg()
        # Linux: the app's own FFmpeg gets the libva it needs for AMD and Intel GPUs (by itself too: the user already
        # chose this FFmpeg, and it's a small fix for it)
        ffdir = os.path.join(TOOLS, "ffmpeg")
        ours = bool(self.settings.get("ffmpeg_exe")) and os.path.realpath(self.settings["ffmpeg_exe"]).startswith(os.path.realpath(ffdir) + os.sep)
        need_va = not plat.WIN and (need_ff or ours) and setup_tools.libva_build(ffdir) != setup_tools.LIBVA_BUILD
        if not (do_w or need_ff or need_va): return False
        with self.fast_lock:
            if self.fast["state"] == "busy": return False
            self.fast = {"state": "busy", "text": "Downloading WolfcamQL-Fast…" if do_w else "Downloading FFmpeg…" if need_ff
                         else "Downloading libva (GPU encoding)…"}
        def run():
            def progress(text, got, size): self.fast["text"] = text
            step = "WolfcamQL-Fast"
            try:
                if do_w:
                    setup_tools.install_wolfcam_fast(TOOLS, progress, guard=self.render_lock)
                    self.log("Installed WolfcamQL-Fast: renders are now about twice as fast." if plat.WIN else
                             "Installed WolfcamQL-Fast for Linux.")
                if need_ff:                                  # Linux without a system FFmpeg: BtbN's static build
                    step = "FFmpeg"
                    exe, name = setup_tools.install_ffmpeg(TOOLS, progress)
                    self.settings["ffmpeg_exe"] = exe; self.save(); self.log(f"Installed FFmpeg ({name}).")
                if need_va:
                    step = "libva (for GPU encoding)"
                    with self.render_lock:                   # (not while a render is using this FFmpeg)
                        exe = setup_tools.install_libva(ffdir, progress)
                    self.settings["ffmpeg_exe"] = exe; self.save()
                    self.log(f"Installed {setup_tools.LIBVA_BUILD} for the app's FFmpeg: AMD and Intel GPUs can encode videos.")
                    render.forget_gpu(exe)
                self.fast = {"state": "ok", "text": ""}; self._nr = (0.0, "")
            except Exception as e:                           # (Try again then fetches only what's still missing)
                self._nr = (0.0, "")
                self.fast = {"state": "error", "text": f"Couldn't download {step}: {e}"}; self.log(self.fast["text"])
        threading.Thread(target=run, daemon=True).start()
        return True

    def save(self):
        _write_json(SETTINGS, self.settings, indent=1)
        self.apply_cpu_use()

    def apply_cpu_use(self):
        mode = self.settings.get("cpu_use", "balanced")
        if mode != engine.CPU_USE:
            engine.CPU_USE = mode
            if not self.job["running"]: engine.stop_pool()      # the next slow job starts a pool of the new size

    def save_moments(self):
        _write_json(MOMENTS, self.moments)

    def save_videos(self):
        with self.renders_lock:
            _write_json(VIDEOS, self.vids, indent=0)

    def save_renders(self):
        with self.renders_lock:
            _write_json(RENDERS, self.renders, indent=0)

    def rq_snapshot(self):
        """The render queue for the page: each clip's step, progress and timing, and an estimate of the time left
        (from the seconds of clip rendered so far, which predicts better than a count of clips)."""
        with self.job_lock:
            clips = [dict(c) for c in self.rq["clips"]]
            out = {k: v for k, v in self.rq.items() if k not in ("clips", "video", "moments")}
        now = time.time()
        for c in clips: c["frac"] = rq_frac(c)
        work = sum(c["len"] * c["frac"] for c in clips)               # seconds of clip "done", counting part-done steps
        left_s = sum(c["len"] * (1 - c["frac"]) for c in clips if c["state"] not in ("failed", "stopped", "skipped"))
        took = (min(now, out["t1"] or now)) - out["t0"] if out["t0"] else 0
        rate = took / work if work > 1 and took > 5 else 0
        return dict(out, clips=clips, now=now, elapsed=took, left=rate * left_s if out["running"] and rate else 0)

    def job_snapshot(self):
        with self.job_lock:
            return {**self.job, "log": list(self.job["log"]), "status": dict(self.job["status"])}

    # -------------------------------------------------------------------------------------------- scan history
    def active_players(self, role="kills"):
        """Players picked for Kills on players ("kills") or Deaths from players ("deaths"), one entry per SteamID
        (a player's alt accounts share their name). "don" falls back to "on": before 0.10 one list served both."""
        ticked = (lambda p: p.get("on", True)) if role == "kills" else (lambda p: p.get("don", p.get("on", True)))
        return [{"label": p["label"], "steamid": sid_} for p in self.settings["players"] if ticked(p) for sid_ in player_ids(p)]

    def finders_for(self, mode, key="finders"):
        """A mode's finder settings: Clan Arena's are settings["finders"]; Duel's and Freeze Tag's are their own, with
        the Clan Arena-only finders off. key="default_finders": the same from your scan defaults."""
        ca = merged(DEFAULTS["finders"], self.settings.get(key) or {})
        if mode == "ca": return ca if key != "finders" else self.settings["finders"]
        # a mode never changed starts as a copy of your Clan Arena settings
        mk = "mode_finders" if key == "finders" else "default_mode_finders"
        own = merged(ca, (self.settings.get(mk) or {}).get(mode, {}))
        for k in CA_ONLY: own[k] = dict(own[k], on=False)
        return own

    def defaults_for(self, mode):
        """A mode's finder settings from your scan defaults (Settings → Scan defaults)."""
        return self.finders_for(mode, "default_finders")

    def modes_of(self, files, stats=None):
        """{file: mode} from the demo index's game type (read from the demo), else the file name's prefix."""
        idx = self.dindex()["demos"]
        if stats is None: stats = self.demo_stats()
        out = {}
        for f in files:
            r = idx.get(stats[f][2]) if f in stats else None
            out[f] = mode_of_type((r or {}).get("type") or os.path.basename(f).split("-", 1)[0])
        return out

    def scan_players(self, mode=None):
        """players (+ death_players only when that finder is on, so kill-only scans keep their old cache key). With a
        mode: that mode's Deaths from players; without: on in any mode (a saved scan's settings)."""
        out = {"players": self.active_players("kills")}
        modes = [mode] if mode else list(MODES)
        if any(self.finders_for(m).get("deaths", {}).get("on") for m in modes): out["death_players"] = self.active_players("deaths")
        return out

    def only_with_players(self, files, cfg):
        """When the only finders on (in cfg: one mode's) are Kills on players / Deaths from players, a demo without any
        of those players can't have a moment: skip it if the demo index says so. Demos not indexed yet are still scanned."""
        on = {k for k in FINDER_NAMES if isinstance(cfg.get(k), dict) and cfg[k].get("on")}
        if not on or not on <= {"kills", "deaths"}: return files
        want = {p["steamid"] for p in (cfg.get("players", []) if "kills" in on else []) + (cfg.get("death_players", []) if "deaths" in on else [])}
        if not want: return files
        idx = self.dindex()["demos"]; keep = []
        for f in files:
            try: r = idx.get(self.demo_key(f))
            except OSError: continue
            if r is None or any(pl.get("sid") in want for pl in r.get("players") or []): keep.append(f)
        self.log(f"Only demos with the picked players: {len(keep)} of {len(files)} in the range")
        return keep

    def snapshot(self):
        """The settings that decide what a scan finds."""
        s = self.settings
        pick = s.get("demo_mode") == "pick"
        dfrom, dto = ("", "") if pick else resolve_range(s)
        snap = {"demo_dir": s["demo_dir"], "date_from": dfrom, "date_to": dto, "skip_clips": s["skip_clips"],
                "me": s["me"], **self.scan_players(), "finders": s["finders"],
                "mode_finders": {m: self.finders_for(m) for m in MODES if m != "ca"}}
        if pick: snap["picked"] = sorted(s.get("picked", []))
        elif s.get("range", "custom") != "custom": snap["range"] = s["range"]
        return snap

    def store_scan(self, snap, moments, scanned, name=None):
        """Saves a scan to history; a scan with exactly the same settings replaces its earlier entry (keeping its name)."""
        sig = hashlib.sha1(json.dumps(snap, sort_keys=True).encode()).hexdigest()[:16]
        old = next((x for x in self.scan_index() if x["sig"] == sig), None)
        now = time.strftime("%Y-%m-%d %H:%M")
        sid = old["id"] if old else time.strftime("%Y%m%d-%H%M%S")
        entry = {"id": sid, "sig": sig, "name": old["name"] if old else (name or auto_name(snap)),
                 "created": old["created"] if old else now, "updated": now, "settings": snap, "scanned": scanned,
                 "list": [{k: v for k, v in m.items() if k != "file"} for m in moments]}
        _write_json(os.path.join(SCANS, sid + ".json"), entry)
        return {"scan": sid, "name": entry["name"], "updated": now}

    def load_scan(self, sid):
        if not SCAN_ID.match(sid or ""): return None
        return _read_json(os.path.join(SCANS, sid + ".json"), None)

    def scan_index(self):
        out = []
        for f in sorted(os.listdir(SCANS), reverse=True):
            if not (f.endswith(".json") and SCAN_ID.match(f[:-5])): continue
            e = self.load_scan(f[:-5])
            if not e: continue
            ids = [m["id"] for m in e["list"]]
            out.append({k: e[k] for k in ("id", "sig", "name", "created", "updated", "settings", "scanned")} |
                       {"moments": len(ids), "rendered": sum(1 for i in ids if self.rendered(i)),
                        "kinds": {k: sum(1 for m in e["list"] if m["finder"] == k) for k in {m["finder"] for m in e["list"]}}})
        return out

    def rendered(self, mid_):
        r = self.renders.get(mid_)
        return r["file"] if r and os.path.isfile(os.path.join(self.settings["output_dir"], r["file"])) else ""

    def with_files(self):
        out = []
        d = self.settings["demo_dir"]
        here = bool(d) and os.path.normcase(self.moments.get("folder") or d) == os.path.normcase(d)
        found = {}       # demo -> still in the demo folder (only those are indexed, so only they have a summary)
        for m in self.moments["list"]:
            f = self.rendered(m["id"]); r = self.renders.get(m["id"])
            dm = m.get("demo", "")
            if here and dm not in found: found[dm] = bool(dm) and os.path.isfile(os.path.join(d, dm))
            out.append(dict(m, file=f, missing="" if f or not r else r["file"],   # recorded, but the file is gone
                            match=here and found.get(dm, False)))
        return dict(self.moments, list=out)

    def reconcile_videos(self):
        """Ties videos in the output folder that have no record back to their moments: by the moment id in the name
        (0.5+), or for older names (who-date-map[-N]) when exactly one known moment fits. Moments come from saved scans,
        the open scan and the scan cache."""
        d = self.settings["output_dir"]
        if not os.path.isdir(d): return 0
        with self.renders_lock:
            known = {r["file"] for r in self.renders.values()}
            n_renders = len(self.renders)
        try: dir_mt = os.path.getmtime(d)
        except OSError: return 0
        rc_sig = (d, dir_mt, n_renders)
        if getattr(self, "_reconcile_sig", None) == rc_sig: return 0
        self._reconcile_sig = rc_sig
        new = [f for f in os.listdir(d) if f.lower().endswith(".mp4") and f not in known]
        if not new: return 0
        allm, scan_of = {}, {}
        for f in os.listdir(SCANS):
            e = self.load_scan(f[:-5]) if f.endswith(".json") else None
            for m in (e or {}).get("list", []): allm[m["id"]] = m; scan_of.setdefault(m["id"], e["name"])
        for m in self.moments.get("list", []): allm.setdefault(m["id"], m)
        if os.path.isdir(CACHE):
            for f in os.listdir(CACHE):
                c = _read_json(os.path.join(CACHE, f), None)
                if not isinstance(c, dict): continue
                for ms in c.values():
                    for m in ms: allm.setdefault(m["id"], m)
        n = 0
        with self.renders_lock:
            for f in new:
                mm = VIDEO_ID.search(f)
                if mm: cands = [m for i, m in allm.items() if i.startswith(mm.group(1))]
                else:
                    base = re.sub(r"(-\d+)?\.mp4$", "", f, flags=re.I)
                    cands = [m for m in allm.values() if render.old_base(m) == base]
                if len(cands) != 1 or cands[0]["id"] in self.renders: continue
                m = cands[0]; demo = os.path.splitext(f)[0] + ".dm_91"
                self.renders[m["id"]] = {"file": f, "title": m["title"], "map": m["map"], "date": m["date"],
                                         "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(os.path.join(d, f)))),
                                         "scan": scan_of.get(m["id"], ""), "found": True,
                                         "demo": f"demo-clips/{demo}" if os.path.isfile(os.path.join(d, "demo-clips", demo)) else ""}
                n += 1
        if n: self.save_renders(); self.log(f"Matched {n} older video(s) to their moments.")
        return n

    def open_scan(self, sid):
        e = self.load_scan(sid)
        if not e: return False
        self.moments = {"folder": e["settings"]["demo_dir"], "list": e["list"], "scanned": e["scanned"],
                        "scan": e["id"], "name": e["name"], "updated": e["updated"]}
        self.save_moments()
        return True

    def use_scan_settings(self, sid):
        """Copies a saved scan's settings onto the Scan tab; its players are ticked, the others unticked."""
        e = self.load_scan(sid)
        if not e: return False
        snap, s = e["settings"], self.settings
        for k in ("demo_dir", "date_from", "date_to", "skip_clips", "me"): s[k] = snap[k]
        s["demo_mode"] = "pick" if snap.get("picked") else "range"
        if snap.get("picked"): s["picked"] = list(snap["picked"])
        s["range"] = "custom"      # the dates that scan actually used
        s["finders"] = merged(DEFAULTS["finders"], snap["finders"])
        s["mode_finders"] = {m: mode_diff(s["finders"], v) for m, v in (snap.get("mode_finders") or {}).items() if m in MODES and m != "ca"}
        want = {p["steamid"]: p["label"] for p in snap["players"]}
        dwant = {p["steamid"]: p["label"] for p in snap.get("death_players", snap["players"])}
        for p in s["players"]:
            p["on"] = any(x in want for x in player_ids(p)); p["don"] = any(x in dwant for x in player_ids(p))
        have = {x for p in s["players"] for x in player_ids(p)}
        for sid_, l in {**want, **dwant}.items():
            if sid_ in have: continue
            same = next((p for p in s["players"] if p["label"] == l and (p["on"] or p["don"])), None)
            if same: same.setdefault("alts", []).append(sid_)
            else: s["players"].append({"label": l, "steamid": sid_, "alts": [], "on": sid_ in want, "don": sid_ in dwant})
            have.add(sid_)
        self.save()
        return True

    # -------------------------------------------------------------------------------------------- match index
    def dindex(self):
        if not hasattr(self, "_dindex"):
            try: self._dindex = json.load(open(DINDEX, encoding="utf-8"))
            except (OSError, ValueError): self._dindex = {"v": 1, "demos": {}}
        return self._dindex

    def demo_stats(self):
        """Single os.scandir() pass over demo_dir: {filename: (size, mtime_int, key)} for all matching demos."""
        s = self.settings; d = s["demo_dir"]; skip = s["skip_clips"]
        out = {}
        try:
            with os.scandir(d) as it:
                for ent in it:
                    f = ent.name
                    if not f.lower().endswith(engine.DEMO_EXT): continue
                    if skip and (re.match(r"^\d{3,}_", f) or "_CUT_" in f or f.startswith(("hl_", "kill_"))): continue
                    try:
                        st = ent.stat()
                        out[f] = (st.st_size, int(st.st_mtime), f"{f}|{st.st_size}|{int(st.st_mtime)}")
                    except OSError:
                        continue
        except OSError:
            pass
        return out

    def demo_key(self, f):
        p = os.path.join(self.settings["demo_dir"], f)
        return f"{f}|{os.path.getsize(p)}|{int(os.path.getmtime(p))}"

    def shots_dir(self):
        return self.settings.get("shots_dir") or os.path.join(os.path.dirname(self.settings["demo_dir"].rstrip("\\/")), "screenshots")

    def shots(self):
        d = self.shots_dir()
        stamp_ = os.path.getmtime(d) if os.path.isdir(d) else 0
        if getattr(self, "_shots", (None, None))[0] != (d, stamp_):
            self._shots = ((d, stamp_), demoindex.shot_index(d))
        return self._shots[1]

    def index_demos(self):
        """Indexes demos that have no record yet (or changed): UDT stats, then per-weapon accuracy in worker processes."""
        s = self.settings; folder = s["demo_dir"]; idx = self.dindex()["demos"]
        stats = self.demo_stats()
        files = sorted(stats)
        stale = lambda f: ((r := idx.get(stats[f][2])) is None or r.get("nv", 1) < demoindex.NAMES_V
                           or (r.get("type") == "FT" and "thaws" not in r))      # freeze tag games read before thaws were split out
        todo = sorted((f for f in files if stale(f)),            # newest first, so recent ranges fill in right away
                      key=lambda f: demoindex.stamp(f) or demoindex.dt.datetime.min, reverse=True)
        self.job.update(total=len(files), done=len(files) - len(todo), text=f"Indexing {len(todo)} demos, newest first ({len(files) - len(todo)} already indexed)")
        self.log(f"Index: {len(todo)} demos to read")
        tmp = os.path.join(DATA, "work", "jsonidx"); B, t0 = 40 * engine.workers(), time.time()   # a few dozen per worker
        from functools import partial
        for i in range(0, len(todo), B):
            if self.cancel: self.log("Indexing stopped; it continues where it left off next time."); break
            chunk = todo[i:i + B]
            recs = {}
            for _, part in engine.parallel_udt(partial(demoindex.index_part, s["udt_dll"], folder, me=s["me"], tmp=tmp), chunk, 8):
                recs.update(part)
            for f in chunk:                     # re-read for names only: keep the weapon numbers already worked out
                old = idx.get(stats[f][2])
                if old and "wacc" in old and recs.get(f, {}).get("played"):
                    recs[f]["wacc"] = old["wacc"]; recs[f]["av"] = old.get("av", 1)
            if s.get("index_weapons", True):
                want = [f for f in chunk if recs.get(f, {}).get("played") and recs[f].get("window") and "wacc" not in recs[f]]
                if want:
                    for f, acc in zip(want, engine._pool().map(partial(_weapon_acc, folder), [(f, recs[f]["window"]) for f in want])):
                        recs[f]["wacc"] = acc; recs[f]["av"] = weaponstats_v()
            for f, r in recs.items(): idx[stats[f][2]] = r
            self._dver = getattr(self, "_dver", 0) + 1
            self.job["done"] += len(chunk)
            rate = (time.time() - t0) / (i + len(chunk))
            upto = recs[chunk[-1]].get("date", "")
            self.job["text"] = (f"Indexing newest first: {self.job['done']}/{len(files)} demos, back to {upto}; "
                                f"about {rate * (len(todo) - i - len(chunk)) / 60:.0f} min left")
            if (i // B) % 3 == 2: self.save_dindex()
        self.recount_weapons(files, stats)
        self.save_dindex()
        self.job["text"] = f"Indexed {len(files)} demos." if not self.cancel else self.job["text"]
        self.log(self.job["text"])
        if not self.cancel and todo:        # the new games' highlights, for the Matches tab
            self.find_highlights(todo, keep_text=True)

    def recount_weapons(self, files, stats=None):
        """Re-counts per-weapon accuracy for indexed games counted the old way (no UDT re-read needed)."""
        if self.cancel or not self.settings.get("index_weapons", True): return
        from functools import partial
        idx = self.dindex()["demos"]; folder = self.settings["demo_dir"]; v = weaponstats_v()
        if stats is None: stats = self.demo_stats()
        keys = [(f, k) for f in files if f in stats and (r := idx.get(k := stats[f][2])) and r.get("played") and r.get("window")
                and "wacc" in r and r.get("av", 1) < v]
        if not keys: return
        self.log(f"Re-counting weapon accuracy in {len(keys)} games")
        B, t0 = 60, time.time()
        for i in range(0, len(keys), B):
            if self.cancel: break
            part = keys[i:i + B]
            for (f, k), acc in zip(part, engine._pool().map(partial(_weapon_acc, folder), [(f, idx[k]["window"]) for f, k in part])):
                idx[k]["wacc"] = acc; idx[k]["av"] = v
            self._dver = getattr(self, "_dver", 0) + 1
            rate = (time.time() - t0) / (i + len(part))
            self.job["text"] = (f"Re-counting weapon accuracy: {i + len(part)}/{len(keys)} games; "
                                f"about {rate * (len(keys) - i - len(part)) / 60:.0f} min left")
            if (i // B) % 5 == 4: self.save_dindex()

    def demo_path(self, f):
        f = os.path.basename(f or "")
        p = os.path.join(self.settings["demo_dir"], f)
        if not f.lower().endswith((".dm_91", ".dm_90", ".dm_73")) or not os.path.isfile(p): raise RuntimeError("Demo not found.")
        return p

    def events(self, f):
        """Event log of one demo (kept for the last few opened)."""
        p = self.demo_path(f); key = self.demo_key(os.path.basename(p))
        cache = self.__dict__.setdefault("_events", {})
        if key not in cache:
            if len(cache) >= 6: cache.pop(next(iter(cache)))
            ev = demoindex.events(self.settings["udt_dll"], p, self.settings["me"], os.path.join(DATA, "work", "events"))
            try: self.round_moments(p, ev)
            except Exception as ex: self.log(f"Highlights for {os.path.basename(p)}: {ex}"); ev["foundErr"] = str(ex)
            cache[key] = ev
        return cache[key]

    def round_moments(self, p, ev):
        """Every finder except Kills on / Deaths from players, with your thresholds, run on this one game (even finders
        you have off): ev["found"] lists all it found (Scan this game shows them), and each round of the event log
        lists its own (a flick rail, a mid-air, an LG kill...)."""
        s = self.settings
        mode = self.modes_of([os.path.basename(p)])[os.path.basename(p)] if os.path.dirname(p) == s["demo_dir"] else \
            mode_of_type(os.path.basename(p).split("-", 1)[0])
        found = engine._scan_part(s["udt_dll"], os.path.dirname(p), [os.path.basename(p)], self.hl_cfg(mode)).get(os.path.basename(p)) or []
        if os.path.dirname(p) == s["demo_dir"]:          # the Matches tab's Highlights column keeps it too
            hl = self.hl_cache(); hl[self.demo_key(os.path.basename(p))] = found; self.save_hl()
        ev["found"] = []
        for m in sorted(found, key=lambda m: m["t0"]):
            if m.get("gs") != ev.get("gs"): continue
            r = next((r for r in ev.get("rounds", []) if r["t"] <= m["t0"] <= r.get("end", r["te"]) + 500), None)
            x = {"f": m["finder"], "title": m["title"], "t0": m["t0"], "t1": m["t1"], "detail": m.get("detail", ""),
                 "weapon": m.get("weapon", ""), "opp": m.get("opponents", ""), "score": m.get("score"), "r": r["n"] if r else None}
            ev["found"].append(x)
            if r is not None: r.setdefault("found", []).append(x)

    # ---------------------------------------------------------------- highlights per game (Matches tab)
    def hl_cfg(self, mode="ca"):
        """Every finder a game's mode has except Kills on / Deaths from players, with that mode's thresholds: what
        Scan this game, the event log's rounds and the Matches tab's Highlights column look for."""
        s = self.settings
        fs = {k: dict(v, on=k not in ("kills", "deaths") and (mode == "ca" or k not in CA_ONLY)) for k, v in self.defaults_for(mode).items()
              if k != "weapons"}       # every kill with a weapon isn't a highlight
        return dict(fs, me=s["me"], players=[], death_players=[])

    def rail_kills_count(self, mode="ca"):
        """Rail kills count as a highlight only once their minimum is 2+ (at 1 every rail kill would)."""
        return (self.defaults_for(mode).get("railkills") or {}).get("min", 1) >= 2

    def hl_path(self):
        # a mode counts only when its thresholds differ from Clan Arena's, so adding the tabs didn't redo every game
        ca = self.hl_cfg()
        ca_rest = {k: dict(v, on=False) if k in CA_ONLY else v for k, v in ca.items()}
        other = [[m, self.hl_cfg(m)] for m in MODES if m != "ca" and self.hl_cfg(m) != ca_rest]
        sig = hashlib.sha1(json.dumps([engine.ENGINE_VERSION, ca] + other, sort_keys=True).encode()).hexdigest()[:16]
        return os.path.join(CACHE, f"hl-{sig}.json")

    def hl_cache(self):
        """{demo key: [moments]} for the current finder settings (other settings' files are left for when you go back)."""
        p = self.hl_path()
        if getattr(self, "_hl", (None,))[0] != p:
            try: d = json.load(open(p, encoding="utf-8"))
            except (OSError, ValueError): d = {}
            self._hl = (p, d)
        return self._hl[1]

    def save_hl(self):
        os.makedirs(CACHE, exist_ok=True)
        p, d = self._hl
        _write_json(p, d)
        self._hlver = getattr(self, "_hlver", 0) + 1

    def hl_todo(self, stats=None):
        """Your indexed games whose highlights haven't been looked for with the current settings."""
        idx, hl = self.dindex()["demos"], self.hl_cache()
        if stats is None: stats = self.demo_stats()
        out = []
        for f in sorted(stats):
            k = stats[f][2]; r = idx.get(k)
            if r and r.get("played") and k not in hl: out.append(f)
        return out

    def find_highlights(self, files=None, keep_text=False):
        """Looks for highlights in your games that don't have them yet (newest first), in worker processes."""
        s = self.settings; folder = s["demo_dir"]; hl = self.hl_cache()
        idx = self.dindex()["demos"]
        stats = self.demo_stats()
        sizes = {f: v[0] for f, v in stats.items()}
        todo = sorted(self.hl_todo(stats) if files is None else
                      [f for f in files if f in stats and stats[f][2] not in hl and (idx.get(stats[f][2]) or {}).get("played")],
                      key=lambda f: demoindex.stamp(f) or demoindex.dt.datetime.min, reverse=True)
        if not todo:
            if not keep_text: self.job["text"] = "Every game's highlights are already known."
            return
        self.job.update(total=len(todo), done=0, text=f"Finding highlights in {len(todo)} games, newest first")
        self.log(f"Highlights: {len(todo)} games to look through")
        B, t0 = 60, time.time()
        mode = self.modes_of(todo, stats)
        for m in MODES:               # each game with its own mode's finders
            mine, cfg = [f for f in todo if mode[f] == m], self.hl_cfg(m)
            for i in range(0, len(mine), B):
                if self.cancel: break
                chunk = mine[i:i + B]
                for f, ms in engine.scan_batch(s["udt_dll"], folder, chunk, cfg, sizes=sizes).items():
                    hl[stats[f][2]] = ms
                self.job["done"] += len(chunk)
                rate = (time.time() - t0) / self.job["done"]
                self.job["text"] = f"Finding highlights: {self.job['done']}/{len(todo)} games, about {rate * (len(todo) - self.job['done']) / 60:.0f} min left"
                if (i // B) % 5 == 4: self.save_hl()
        if self.cancel: self.log("Finding highlights stopped; it continues where it left off next time.")
        self.save_hl()
        if not self.cancel:
            n = sum(len(hl.get(self.demo_key(f)) or []) for f in todo)
            self.job["text"] = f"Found {n} highlights in {len(todo)} games."
        self.log(self.job["text"])

    def add_clip(self, b):
        """A part of a game picked in the event log (a round, a highlight, From/To) added to the Moments list, with its
        exact start and end, to render like any moment. Returns its id."""
        s = self.settings; p = self.demo_path(b.get("f")); f = os.path.basename(p)
        t0, t1, gs = int(b["t0"]), int(b["t1"]), int(b.get("gs", 0))
        # a highlight picked in a round keeps its finder (colour, filters) and gets the usual lead-in and lead-out
        hl = b.get("finder") if b.get("finder") in engine.FINDERS and b.get("finder") not in ("kills", "deaths", "weapons") else ""
        if hl and t1 < t0: raise RuntimeError("That highlight has no time.")
        if not hl and t1 - t0 < 1000: raise RuntimeError("The end has to be at least a second after the start.")
        if t1 - t0 > 10 * 60 * 1000: raise RuntimeError("That's over 10 minutes; pick a shorter part to render.")
        folder = os.path.dirname(p)
        if self.moments.get("folder") and os.path.normcase(self.moments["folder"]) != os.path.normcase(folder):
            self.moments = {"folder": folder, "list": [], "scanned": 0}   # the open list is from another demo folder
        title = str(b.get("title") or "Your clip")[:80]
        m = dict(id=engine.mid(f, hl or "custom", gs, t0, t1), finder=hl or "custom", demo=f, date=engine.demo_date(f),
                 map=engine.demo_map(f), gs=gs, t0=t0, t1=t1, round=b.get("round") or "", title=title, who="hl" if hl else "clip",
                 detail=str(b.get("detail") or "")[:120], score=b["score"] if hl and isinstance(b.get("score"), int) and not isinstance(b.get("score"), bool) else round((t1 - t0) / 1000),
                 weapon=str(b.get("weapon") or "")[:40] if hl else "", opponents=str(b.get("opp") or "")[:200] if hl else "", exact=not hl)
        self.moments.setdefault("folder", folder); L = self.moments.setdefault("list", [])
        if not any(x["id"] == m["id"] for x in L): L.insert(0, m)
        self.save_moments()
        if self.moments.get("scan"):              # the open saved scan keeps it too
            e = self.load_scan(self.moments["scan"])
            if e is not None and not any(x["id"] == m["id"] for x in e["list"]):
                e["list"].insert(0, m); _write_json(os.path.join(SCANS, e["id"] + ".json"), e)
        self.log(f"Added to Moments: {title} on {m['map']} ({m['date']})")
        return m["id"]

    def scan_games(self, files):
        """Scan these games (Matches tab): every highlight in exactly these games, like Scan this game, whatever the
        Scan tab is set to; known games are instant. The result opens on the Moments tab and is kept in Scans."""
        s = self.settings; folder = s["demo_dir"]
        files = [f for f in dict.fromkeys(files) if os.path.isfile(os.path.join(folder, f))]
        self.find_highlights(files, keep_text=True)
        hl = self.hl_cache(); mode = self.modes_of(files); rk = {m: self.rail_kills_count(m) for m in MODES}
        allm = [m for f in files for m in (hl.get(self.demo_key(f)) or []) if rk[mode[f]] or m["finder"] != "railkills"]
        allm.sort(key=lambda m: (m["date"], m["demo"], m["t0"]), reverse=True)
        done = sum(1 for f in files if self.demo_key(f) in hl)
        self.moments = {"folder": folder, "list": allm, "scanned": done}
        if not self.cancel:
            snap = {"demo_dir": folder, "date_from": "", "date_to": "", "skip_clips": s["skip_clips"], "me": s["me"],
                    "players": [], "death_players": [], "finders": self.hl_cfg_finders(), "picked": sorted(files),
                    "mode_finders": {m: self.hl_cfg_finders(m) for m in MODES if m != "ca"}}
            dates = sorted(engine.demo_date(f) for f in files if engine.demo_date(f))
            span = f"{dates[0]} → {dates[-1]}" if dates and dates[0] != dates[-1] else (dates[0] if dates else "")
            name = f"All highlights · {len(files)} game{'s' if len(files) != 1 else ''}" + (f" · {span}" if span else "")
            self.moments.update(self.store_scan(snap, allm, done, name=name))
        self.save_moments()
        self.job["text"] = f"Found {len(allm)} highlights in {done} games."
        self.log(self.job["text"])

    def hl_cfg_finders(self, mode="ca"):
        return {k: v for k, v in self.hl_cfg(mode).items() if k in FINDER_NAMES}

    def demo_action(self, save, b):
        """Watch a whole demo or a part of it in WolfcamQL, or save a part as its own demo in demo-clips."""
        if self.job["running"] and self.job["kind"] == "render": raise RuntimeError("WolfcamQL is busy rendering. Try again when it's done.")
        p = self.demo_path(b.get("f"))
        t0, t1 = b.get("t0"), b.get("t1")
        if t0 is None:
            if save: raise RuntimeError("Choose a part of the game first.")
            render.watch(self.settings, p); return {"ok": True}
        t0, t1, gs = int(t0), int(t1), int(b.get("gs", 0))
        if t1 - t0 < 1000: raise RuntimeError("The end has to be at least a second after the start.")
        if t1 - t0 > 30 * 60 * 1000: raise RuntimeError("That's over 30 minutes; pick a shorter part.")
        if save:
            ev = self.events(b["f"]); st_ = ev.get("start") or t0
            base = re.sub(r"[^A-Za-z0-9_.()-]+", "-", os.path.splitext(os.path.basename(p))[0])
            name = f"{base}_{_clock((t0 - st_) // 1000)}-{_clock((t1 - st_) // 1000)}.dm_91"
            out = os.path.join(self.settings["output_dir"], "demo-clips", name)
            os.makedirs(os.path.dirname(out), exist_ok=True)
        else:
            out = os.path.join(DATA, "work", "watch", "qlh_part.dm_91")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if os.path.exists(out): os.remove(out)
        if not render.cut_demo(self.settings["udt_dll"], p, gs, t0, t1, out): raise RuntimeError("UDT couldn't cut that part of the demo.")
        if not save or b.get("open"): render.watch(self.settings, out)
        return {"ok": True, "file": "demo-clips/" + os.path.basename(out) if save else ""}

    def save_dindex(self):
        _write_json(DINDEX, self.dindex(), separators=(",", ":"))

    def matches_version(self):
        """Changes whenever the Matches data would: new index records, demos or screenshots added or removed."""
        d, sd = self.settings["demo_dir"], self.shots_dir()
        mt = lambda p: os.path.getmtime(p) if os.path.isdir(p) else 0
        return f"{getattr(self, '_dver', 0)}-{getattr(self, '_hlver', 0)}-{self.hl_path()[-21:-5]}-{mt(d):.0f}-{mt(sd):.0f}-{d}"

    def matches(self, since=""):
        """Played games in the current folder (compact) + SteamID -> names, for the Matches tab. Built once per version."""
        v = self.matches_version()
        if since and since == v: return {"version": v, "unchanged": True}
        cached = getattr(self, "_mcache", None)
        if cached and cached["version"] == v: return cached
        idx = self.dindex()["demos"]; shots = self.shots(); out, names, missing, seen, stale = [], {}, 0, {}, 0
        hl = self.hl_cache(); stats = self.demo_stats(); all_files = sorted(stats)
        pid = {}             # SteamID -> number: each game lists who was in it as numbers into "pids" (small to send)
        for f in all_files:
            dk = stats[f][2]; r = idx.get(dk)
            if r is None: missing += 1; continue
            if r.get("nv", 1) < demoindex.NAMES_V or (r.get("type") == "FT" and "thaws" not in r) or ("wacc" in r and r.get("av", 1) < weaponstats_v()): stale += 1
            if not r.get("played"): continue                     # only your games are shown; the rest stay indexed
            row = {k: r[k] for k in ("file", "when", "date", "map", "type", "dur", "result", "played", "me", "fb", "fd", "rounds",
                                     "fragsW", "deathsW", "wacc", "killed", "killedBy", "forfeit", "thaws") if k in r}
            row["shot"] = demoindex.shot_for(f, shots)
            found = hl.get(dk)       # this game's highlights: [finder, weapon, title]; absent = not looked for
            if found is not None:
                gs = (r.get("window") or [1])[0] - 1
                rk = self.rail_kills_count(mode_of_type(r.get("type") or f.split("-", 1)[0]))
                row["hl"] = [[m["finder"], m.get("weapon", ""), m["title"]] for m in found
                             if m.get("gs", 0) == gs and (rk or m["finder"] != "railkills")]
            others = [pl for pl in r.get("players") or [] if pl.get("sid") and pl["sid"] != self.settings["me"]]
            row["ps"] = [pid.setdefault(pl["sid"], len(pid)) for pl in others]
            # for head-to-head, by position in ps: s = your team, o = against you, x = spectating; and their score
            mine = (r.get("me") or {}).get("team")
            row["pt"] = "".join("x" if pl.get("team") in ("spectator", "spectators", "", None) else
                                ("s" if pl.get("team") == mine else "o") if mine in ("red", "blue") and pl.get("team") in ("red", "blue") else "o"
                                for pl in others)
            row["psc"] = [pl.get("score", 0) for pl in others]
            out.append(row)
            for sid, n in (r.get("names") or {}).items():
                c = names.setdefault(sid, {}); c[n] = c.get(n, 0) + 1
            for pl in r.get("players") or []:
                if pl.get("sid") and pl["sid"] != self.settings["me"]:
                    seen[pl["sid"]] = seen.get(pl["sid"], 0) + 1
                    if pl.get("name"): c = names.setdefault(pl["sid"], {}); c[pl["name"]] = c.get(pl["name"], 0) + 1
        people = {sid: {"name": max(c, key=c.get), "aliases": sorted(c, key=lambda k: -c[k])[:8], "games": seen.get(sid, 0)} for sid, c in names.items()}
        self._mcache = {"list": out, "people": people, "pids": list(pid), "unindexed": missing, "stale": stale, "indexed": len(all_files) - missing, "version": v,
                        "hlTodo": sum(1 for x in out if "hl" not in x)}
        return self._mcache

    SHOT_SIZES = {"thumb": 320, "pop": 1400}
    SHOT_EXT = (".jpg", ".jpeg", ".png", ".tga")
    SCOREBOARD = (0.13, 0.02, 0.87, 0.75)   # where QL's match summary sits in the screenshot (fractions)

    def thumb(self, shot, size="thumb"):
        """A screenshot: 'full' as taken, or cropped to the scoreboard and scaled ('thumb', 'pop'), cached."""
        name = os.path.basename(str(shot or ""))
        if not name or os.path.splitext(name)[1].lower() not in self.SHOT_EXT: return None
        sdir = os.path.realpath(self.shots_dir())
        src = os.path.realpath(os.path.join(sdir, name))
        if not src.startswith(sdir + os.sep) or not os.path.isfile(src): return None
        if size == "full" or size not in self.SHOT_SIZES: return src
        os.makedirs(THUMBS, exist_ok=True)
        dst = os.path.join(THUMBS, f"{size}-{name}")
        if not os.path.exists(dst):
            try: from PIL import Image
            except ImportError: return src        # no Pillow (a Linux Python without it): the screenshot as taken
            with Image.open(src) as im:
                w, h = im.size; l, t, r, b = self.SCOREBOARD
                im = im.crop((int(l * w), int(t * h), int(r * w), int(b * h)))
                im.thumbnail((self.SHOT_SIZES[size], self.SHOT_SIZES[size]), Image.LANCZOS)
                im.convert("RGB").save(dst + ".part", "JPEG", quality=85 if size == "thumb" else 90)
            os.replace(dst + ".part", dst)
        return dst

    def log(self, text):
        with self.job_lock:
            self.job["log"] = (self.job["log"] + [time.strftime("%H:%M:%S ") + text])[-200:]

    # -------------------------------------------------------------------------------------------- scanning
    def all_demos(self):
        s = self.settings; d = s["demo_dir"]
        return [f for f in sorted(os.listdir(d)) if f.lower().endswith(engine.DEMO_EXT) and not
                (s["skip_clips"] and (re.match(r"^\d{3,}_", f) or "_CUT_" in f or f.startswith(("hl_", "kill_"))))]

    def demo_files(self):
        s = self.settings
        if s.get("demo_mode") == "pick":
            have = set(os.listdir(s["demo_dir"]))
            return sorted(f for f in s.get("picked", []) if f in have)
        dfrom, dto = resolve_range(s)
        out = []
        for f in self.all_demos():
            date = engine.demo_date(f)
            if (dfrom or dto) and not date: continue
            if dfrom and date < dfrom: continue
            if dto and date > dto: continue
            out.append(f)
        return out

    def demo_list(self):
        """Every demo in the folder for the picker, newest first."""
        stats = self.demo_stats(); out = []; shots = self.shots()
        for f in sorted(stats):
            m = re.search(r"(\d{4})_(\d{2})_(\d{2})-(\d{2})_(\d{2})_\d{2}", f)
            out.append({"name": f, "when": f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}" if m else "",
                        "type": f.split("-", 1)[0] if "-" in f else "", "map": engine.demo_map(f),
                        "shot": demoindex.shot_for(f, shots),
                        "mb": round(stats[f][0] / 1e6, 1)})
        out.sort(key=lambda x: (x["when"], x["name"]), reverse=True)
        return out

    def scan(self):
        """Scans the demos in range, each with its game mode's finders (Clan Arena, Duel, Freeze Tag): one cache per
        mode's settings, so changing one mode's finders rescans only that mode's games."""
        s = self.settings; folder = s["demo_dir"]
        os.makedirs(CACHE, exist_ok=True)
        stats = self.demo_stats()
        sizes = {f: v[0] for f, v in stats.items()}
        key = lambda f: f"{os.path.join(folder, f)}|{stats[f][0]}|{stats[f][1]}" if f in stats else (
            f"{os.path.join(folder, f)}|{os.path.getsize(os.path.join(folder, f))}|{int(os.path.getmtime(os.path.join(folder, f)))}")
        in_range = self.demo_files()
        mode = self.modes_of(in_range, stats)
        groups, caches = [], {}   # (mode, cfg, cache path, cache, files); modes with the same settings share one cache
        for m in MODES:
            # only ticked players; "on" is left out so the cache key is the same for the same set of players
            cfg = dict(self.finders_for(m), me=s["me"], **self.scan_players(m))
            fs = self.only_with_players([f for f in in_range if mode[f] == m], cfg)
            if not fs: continue
            sig = hashlib.sha1(json.dumps([engine.ENGINE_VERSION, engine.sig_cfg(cfg)], sort_keys=True).encode()).hexdigest()[:16]
            cpath = os.path.join(CACHE, sig + ".json")
            if cpath not in caches: caches[cpath] = _read_json(cpath, {})
            groups.append((m, cfg, cpath, caches[cpath], fs))
        files = [f for g in groups for f in g[4]]
        todo = [(g, f) for g in groups for f in g[4] if key(f) not in g[3]]
        self.job.update(total=len(files), done=len(files) - len(todo),
                        text=f"Scanning {len(todo)} demos ({len(files) - len(todo)} already known)")
        by_mode = ", ".join(f"{len(g[4])} {MODES[g[0]]}" for g in groups)
        self.log(f"Scan: {len(files)} demos in range ({by_mode}), {len(todo)} new")
        t0, done_new = time.time(), 0
        for g in groups:
            m, cfg, cpath, cache, fs = g
            mine = [f for gg, f in todo if gg is g]
            slow = any(cfg[k]["on"] for k in ("railstreak", "lgkills", "railkills", "pixelrail"))
            B = 60 if slow else 25            # bigger batches keep the worker processes busy
            for i in range(0, len(mine), B):
                if self.cancel: break
                chunk = mine[i:i + B]
                for f, ms in engine.scan_batch(s["udt_dll"], folder, chunk, cfg, sizes=sizes).items():
                    cache[key(f)] = ms
                self.job["done"] += len(chunk); done_new += len(chunk)
                rate = (time.time() - t0) / done_new
                self.job["text"] = f"Scanning: {self.job['done']}/{len(files)} demos, about {rate * (len(todo) - done_new) / 60:.0f} min left"
                if (i // B) % 8 == 7: _write_json(cpath, cache)
            _write_json(cpath, cache)
        if self.cancel: self.log("Scan stopped.")
        allm = [mm for g in groups for f in g[4] if key(f) in g[3] for mm in g[3][key(f)]]
        allm.sort(key=lambda m: (m["date"], m["demo"], m["t0"]), reverse=True)
        scanned = sum(1 for g in groups for f in g[4] if key(f) in g[3])
        self.moments = {"folder": folder, "list": allm, "scanned": scanned}
        if not self.cancel:   # a stopped scan is incomplete: show it, but keep it out of history
            self.moments.update(self.store_scan(self.snapshot(), allm, scanned))
        self.save_moments()
        self.job["text"] = f"Found {len(allm)} moments in {self.moments['scanned']} demos."
        self.log(self.job["text"])

    def render(self, ids, video=None, moments=None, folder=None):
        with self.render_lock:
            self._render(ids, video, moments, folder)

    def rerender_moments(self, files):
        """The moments behind these videos, from their records, for Re-render on the Videos tab: (moments, folder)."""
        with self.renders_lock:
            recs = [self.vids.get(f) or {} for f in files]
        ms = [dict(r["moment"], _scan=r.get("scan", "")) for r in recs if isinstance(r.get("moment"), dict)]
        folders = {r.get("folder") for r in recs if isinstance(r.get("moment"), dict)}
        if not ms: return [], None
        if len(folders) != 1: raise RuntimeError("Those videos come from different demo folders; re-render them one folder at a time.")
        gone = [m["demo"] for m in ms if not os.path.isfile(os.path.join(list(folders)[0] or "", m["demo"]))]
        if gone: raise RuntimeError(f"The demo {gone[0]} isn't in {list(folders)[0]} any more, so this clip can't be rendered again.")
        return list({m["id"]: m for m in ms}.values()), folders.pop()

    def _render(self, ids, video=None, moments=None, folder=None):
        folder = folder or self.moments["folder"]
        want = [m for m in (moments if moments is not None else self.moments["list"]) if m["id"] in set(ids)]
        want.sort(key=lambda m: (m["date"], m["demo"], m["t0"]))
        self.job.update(total=len(want), done=0, status={m["id"]: "waiting" for m in want},
                        text=f"Rendering {len(want)} clips")
        r = render.Renderer(self.settings, self.log)
        t0 = time.time()
        def clip_len(m):
            a, b = render.clip_window(m, self.settings); return round((b - a) / 1000, 1)
        with self.job_lock:
            self.rq = {"running": True, "t0": t0, "t1": 0, "stopped": False, "video": video or {}, "moments": [dict(m) for m in want],
                       "clips": [{"id": m["id"], "title": m["title"], "map": m["map"], "date": m["date"], "who": m.get("who", ""),
                                  "len": clip_len(m), "state": "waiting", "pct": None, "started": 0, "step_at": 0, "ended": 0,
                                  "encoder": "", "file": "", "msg": "",
                                  "preset": (video or {}).get(m["id"], {}).get("preset", ""), "steps": {}} for m in want],
                       "folder": folder}
        rq_by = {c["id"]: c for c in self.rq["clips"]}
        cur = {"id": None}
        def on_pct(p):                       # WolfcamQL-Fast's progress through the clip (its audio so far); None: none
            c = rq_by.get(cur["id"])
            if c: c["pct"] = None if p is None else max(0.0, min(1.0, p))
        r.on_pct = on_pct
        def progress(i, mid_, state, file, enc=None):     # (called from the encode worker too: two clips can be underway)
            now = time.time()
            enc = enc if enc is not None else getattr(r, "encoder_used", "")
            with self.job_lock:
                self.job["status"][mid_] = state
                c = rq_by[mid_]
                if state == "recording": cur["id"] = mid_          # the live percentage belongs to the clip recording
                if not c["started"]: c["started"] = now
                if state != c["state"]:
                    if c["state"] not in ("waiting",) and c["step_at"]:     # how long each step took (the render log shows it)
                        c["steps"][c["state"]] = round(c["steps"].get(c["state"], 0) + now - c["step_at"], 1)
                    c["step_at"], c["pct"] = now, None
                if state == "saving": c["save_only"] = True        # WolfcamQL-Fast's video kept as it is: no encode
                if state.startswith("failed"): c["fail_at"] = c["state"]       # the step it failed in
                c["state"] = "failed" if state.startswith("failed") else state
                if state.startswith("failed"): c["msg"] = state.split(":", 1)[1].strip() if ":" in state else state
                if state == "done" or state.startswith("failed"):
                    c["ended"] = now; c["encoder"] = enc; c["file"] = file or ""
            if file:
                m = next(x for x in want if x["id"] == mid_)
                demo = os.path.splitext(file)[0] + ".dm_91"   # render.py cuts to .dm_91
                with self.renders_lock:
                    self.renders[mid_] = {"file": file, "at": time.strftime("%Y-%m-%d %H:%M"), "title": m["title"], "map": m["map"],
                                          "preset": (video or {}).get(mid_, {}).get("preset", ""),
                                          "encoder": enc,
                                          "date": m["date"], "scan": m.get("_scan") or self.moments.get("name", ""),
                                          "demo": f"demo-clips/{demo}" if os.path.isfile(os.path.join(self.settings["output_dir"], "demo-clips", demo)) else ""}
                    v = (video or {}).get(mid_) or {}          # the clip's settings; any not given came from Settings
                    self.vids[file] = dict(self.renders[mid_], mid=mid_, folder=folder, len=rq_by[mid_]["len"],
                                           # fov "": the clip followed Settings' FOV, so Re-render keeps following it
                                           v={k: v.get(k, "" if k == "fov" else self.settings.get(k)) for k in VIDEO_KEYS},
                                           moment={k: x for k, x in m.items() if k not in ("file", "_scan")},
                                           took=round(time.time() - rq_by[mid_]["started"]) if rq_by[mid_]["started"] else None)
                self.save_renders(); self.save_videos()
            if state == "done" or state.startswith("failed"):
                with self.job_lock:
                    self.job["done"] += 1
                c = rq_by[mid_]; names = {"cutting": "cut", "recording": "render", "encoding": "encode", "saving": "save"}
                took = " · ".join(f"{names[k]} {v:.0f} s" for k, v in c["steps"].items() if k in names)
                self.log(f"{i + 1}/{len(want)} {state} {file}" + (f" ({mmss_s(c['ended'] - c['started'])}: {took})" if took and c["ended"] else ""))
            with self.job_lock:
                left = (time.time() - t0) / max(1, self.job["done"]) * (len(want) - self.job["done"]) if self.job["done"] else 0
                self.job["text"] = f"Clip {i + 1} of {len(want)}: {state}" + (f" · about {left / 60:.0f} min left" if left else "")
        try:
            n = r.run(want, folder, progress, lambda: self.cancel, video or {})
        finally:
            with self.job_lock:
                self.rq.update(running=False, t1=time.time(), stopped=bool(self.cancel))
                for c in self.rq["clips"]:
                    if c["state"] not in ("done", "failed"):
                        c["fail_at"] = c["state"]; c["state"] = "stopped" if c["started"] or self.cancel else "skipped"
        self.job["text"] = f"Rendered {n} of {len(want)} clips." + (" Stopped." if self.cancel else "")
        self.log(self.job["text"])

    def preview(self, mid_):
        m = next((x for x in self.moments["list"] if x["id"] == mid_), None)
        if not m: self.job["text"] = "That moment is gone; scan again."; return
        r = render.Renderer(self.settings, self.log)
        self.job.update(total=1, text=f"Preview: cutting {m['title']} on {m['map']}…")
        p, clip = r.preview(m, self.moments["folder"])
        if not p: self.job["text"] = "Preview failed: " + clip; return
        self.job["text"] = f"Preview playing in the WolfcamQL window: {m['title']} on {m['map']} ({m['date']}). It closes by itself."
        t0 = time.time()
        try:
            while p.poll() is None:
                time.sleep(0.5)
                if self.cancel or time.time() - t0 > 180: p.kill(); p.wait()
        finally:
            r.cleanup_wolfcam(clip)
        self.job["text"] = "Preview finished."

    def start(self, kind, fn, *a):
        with self.lock:
            if self.job["running"]: return False
            self.cancel = False
            self.job.update(kind=kind, running=True, done=0, total=0, status={})
        def run():
            plat.lower_thread_priority()          # the job's own thread below normal too (demo reading happens here)
            try: fn(*a)
            except Exception as ex:
                self.job["text"] = f"Error: {ex}"
                self.log(traceback.format_exc()[-800:])
            finally:
                if kind in ("index", "games", "highlights", "scan"):
                    engine.stop_pool(force=False)     # free idle worker RAM between jobs
                self.job["running"] = False
        threading.Thread(target=run, daemon=True).start()
        return True

    def fill_video_moments(self):
        """Videos made before 0.10.18 have no moment saved (Re-render needs it): found by their moment id in saved
        scans and the open scan; looked for once per app start."""
        if getattr(self, "_filled", False): return
        self._filled = True
        d = self.settings["output_dir"]
        if not os.path.isdir(d): return
        files = set(os.listdir(d))
        with self.renders_lock:
            for f, r in self.renders.items():          # videos only renders.json knows (matched older names)
                if r.get("file") in files and r["file"] not in self.vids: self.vids[r["file"]] = dict(r, mid=f)
            need = {r["mid"]: f for f, r in self.vids.items() if f in files and r.get("mid") and not isinstance(r.get("moment"), dict)}
        if not need: return
        found = {}
        for m in self.moments.get("list", []):
            if m["id"] in need: found[m["id"]] = (m, self.moments.get("folder"))
        for e in (self.load_scan(f[:-5]) for f in os.listdir(SCANS) if f.endswith(".json") and SCAN_ID.match(f[:-5])):
            folder = (e or {}).get("settings", {}).get("demo_dir")
            for m in (e or {}).get("list", []):
                if m["id"] in need and m["id"] not in found: found[m["id"]] = (m, folder)
        with self.renders_lock:
            for mid_, (m, folder) in found.items():
                if folder: self.vids[need[mid_]].update(moment={k: x for k, x in m.items() if k != "file"}, folder=folder)
        if found: self.save_videos(); self.log(f"Found the moments of {len(found)} older video(s), so they can be rendered again.")

    def videos(self):
        d = self.settings["output_dir"]
        if not os.path.isdir(d): return []
        self.fill_video_moments()
        fs = [f for f in os.listdir(d) if f.lower().endswith(".mp4")]
        fs.sort(key=lambda f: os.path.getmtime(os.path.join(d, f)), reverse=True)
        with self.renders_lock:
            by_file = {r["file"]: r for r in self.renders.values()}
            vids = dict(self.vids)
        out = []
        for f in fs[:500]:
            r = vids.get(f) or by_file.get(f, {})
            demo = r.get("demo", "")
            ln = r.get("len")
            if ln is None and isinstance(r.get("moment"), dict):      # older videos: the clip's length from its moment
                try: a, b = render.clip_window(r["moment"], self.settings); ln = round((b - a) / 1000, 1)
                except (KeyError, TypeError, ValueError): ln = None
            out.append({"name": f, "mb": round(os.path.getsize(os.path.join(d, f)) / 1e6, 1), "title": r.get("title", ""),
                        "map": r.get("map", ""), "date": r.get("date", ""), "scan": r.get("scan", ""), "at": r.get("at", ""),
                        "demo": demo if demo and os.path.isfile(os.path.join(d, demo)) else "",
                        "preset": r.get("preset", ""), "v": r.get("v") or {}, "encoder": r.get("encoder", ""),
                        "len": ln, "took": r.get("took"), "redo": isinstance(r.get("moment"), dict) and os.path.isfile(os.path.join(r.get("folder") or "", r["moment"].get("demo", ""))),
                        "gone": isinstance(r.get("moment"), dict) and not os.path.isfile(os.path.join(r.get("folder") or "", r["moment"].get("demo", ""))),
                        "mid": r.get("mid", ""),
                        "trim": [round((r.get("moment") or {}).get(k, 0) / 1000, 1) for k in ("trim0", "trim1")] if isinstance(r.get("moment"), dict) else [0, 0],
                        # the game it came from, for the match summary (only demos in the demo folder are indexed)
                        "match": (r["moment"].get("demo", "") if isinstance(r.get("moment"), dict) and os.path.normcase(r.get("folder") or "")
                                  == os.path.normcase(self.settings["demo_dir"]) and os.path.isfile(os.path.join(self.settings["demo_dir"], r["moment"].get("demo", ""))) else ""),
                        "finder": (r.get("moment") or {}).get("finder", "") if isinstance(r.get("moment"), dict) else ""})
        return out

    def delete_videos(self, names, with_demo):
        """Moves videos (and their demo clips) to the Recycle Bin and forgets them. Only files in the video folder."""
        d = os.path.realpath(self.settings["output_dir"])
        if self.job.get("running") and self.job.get("kind") == "render":
            return {"error": "A render is running. Delete videos when it has finished."}
        with self.renders_lock:
            by_file = {r["file"]: k for k, r in self.renders.items()}
            paths, gone = [], []
            for n in names:
                p = os.path.realpath(os.path.join(d, n))
                if os.path.dirname(p) != d or not p.lower().endswith(".mp4") or not os.path.isfile(p): continue
                paths.append(p); gone.append(n)
                k = by_file.get(n)
                demo = self.renders.get(k, {}).get("demo", "") if k else ""
                if with_demo and demo:
                    q = os.path.realpath(os.path.join(d, demo))
                    if q.startswith(os.path.join(d, "demo-clips") + os.sep) and os.path.isfile(q): paths.append(q)
        if not paths: return {"error": "Nothing to delete."}
        if not plat.trash(paths): return {"error": "Could not move the files to the " + ("Recycle Bin" if plat.WIN else "trash") + " (is one open in a player?)."}
        with self.renders_lock:
            for n in gone:
                if not os.path.exists(os.path.join(d, n)):
                    if by_file.get(n): self.renders.pop(by_file[n], None)
                    self.vids.pop(n, None)
        self.save_renders(); self.save_videos()
        self.log(f"Moved {len(gone)} video(s) to the {'Recycle Bin' if plat.WIN else 'trash'}.")
        return {"ok": True, "deleted": len(gone)}

    def check(self):
        s, out = self.settings, []
        for k, label in (("udt_dll", "UDT"),) + ((("wolfcam_exe", "WolfcamQL"), ("ffmpeg_exe", "FFmpeg")) if plat.WIN else ()):
            if not s[k]: out.append(f"{label} is not set up yet (Settings → Run setup again).")
            elif not os.path.isfile(s[k]): out.append(f"{label} not found: {s[k]}")
        if not s["demo_dir"]: out.append("No demo folder chosen yet (Settings → Run setup again).")
        elif not os.path.isdir(s["demo_dir"]): out.append(f"Demo folder not found: {s['demo_dir']}")
        return out

    # ---------- updates (packaged app only) ----------
    def update_info(self, force=False):
        u = self.update
        if RUNTIME and (force or time.time() - u["checked"] > 3600):
            u["checked"] = time.time()
            try: u["info"] = updates.check(VERSION, RUNTIME); u["error"] = ""   # this platform's own code update
            except Exception as ex: u["error"] = str(ex)[:200]
        i = u["info"]
        return {"current": VERSION, "source": not RUNTIME, "error": u["error"], "installed": u["installed"],
                "available": i and {k: i[k] for k in ("version", "notes", "page", "code")}}

    def install_update(self):
        i = self.update["info"]
        if not (i and i.get("code")): raise RuntimeError("No update to install.")
        self.job["text"] = f"Downloading QL Highlights {i['version']}…"
        updates.install(i, DATA, RUNTIME)
        self.update["installed"] = i["version"]
        self.job["text"] = f"QL Highlights {i['version']} is installed. Restart to use it."

    # ---------- setup wizard ----------
    def setup_info(self):
        s = self.settings
        wolf = setup_tools.wolfcam_candidates(s.get("wolfcam_exe", ""), TOOLS) if plat.WIN else []
        ff = setup_tools.ffmpeg_candidates(s.get("ffmpeg_exe", ""), TOOLS, [w["exe"] for w in wolf]) if plat.WIN else []
        ql = setup_tools.quakelive_dirs()
        return {"accounts": setup_tools.accounts(), "quakelive": ql, "wolfcam": wolf, "ffmpeg": ff,
                "udt": {"path": s["udt_dll"], "ok": os.path.isfile(s["udt_dll"]), "bundled": os.path.normcase(s["udt_dll"]) == os.path.normcase(BUNDLED_UDT)},
                "demo_count": setup_tools.count_demos(s["demo_dir"]) if s["demo_dir"] else 0,
                "indexed": len(self.dindex()["demos"]), "frozen": PACKAGED, "data": DATA,
                "platform": plat.NAME, "no_render": self.no_render()}

    def install(self, what):
        def progress(text, got, size):
            self.job.update(text=text, done=got, total=size)
        if what == "wolfcam":
            exe, name = setup_tools.install_wolfcam(TOOLS, progress)
            self.settings["wolfcam_exe"] = exe; self.save()
            ql = setup_tools.quakelive_dirs()
            n = setup_tools.copy_paks(exe, ql[0]) if ql else 0
            self.job["text"] = f"Installed {name}" + (f" and copied {n} Quake Live files into it." if ql else
                                                        ". Quake Live was not found: install it through Steam, then press Check again.")
        elif what == "ffmpeg":
            exe, name = setup_tools.install_ffmpeg(TOOLS, progress)
            self.settings["ffmpeg_exe"] = exe; self.save()
            self.job["text"] = f"Installed FFmpeg ({name})."
        elif what == "paks":
            ql = setup_tools.quakelive_dirs()
            if not ql: raise RuntimeError("Quake Live was not found. Install it through Steam first.")
            n = setup_tools.copy_paks(self.settings["wolfcam_exe"], ql[0])
            self.job["text"] = f"Copied {n} Quake Live files into WolfcamQL." if n else "WolfcamQL already has the Quake Live files."
        self.log(self.job["text"])


def _clock(c):
    return f"{'-' if c < 0 else ''}{abs(c) // 60}m{abs(c) % 60:02d}s"


def weaponstats_v():
    import weaponstats
    return weaponstats.ACC_V


def _weapon_acc(folder, item):
    import weaponstats
    f, window = item
    try: return weaponstats.weapon_accuracy(os.path.join(folder, f), window)
    except Exception: return {}


def player_ids(p):
    """A player's SteamIDs: the main one, then any alt accounts."""
    out = []
    for x in [p.get("steamid", "")] + list(p.get("alts") or []):
        x = str(x).strip()
        if x and x not in out: out.append(x)
    return out


def mode_of_type(t):
    """The Scan page tab for a game type (from the demo index, else the file name's prefix)."""
    t = (t or "").upper()
    return "duel" if t in ("1V1", "DUEL") else "ft" if t in ("FT", "FREEZE", "FREEZETAG") else "ca"


WEAPON_LABELS = {"gauntlet": "Gauntlet", "mg": "MG", "hmg": "HMG", "sg": "SG", "gl": "GL", "rl": "RL", "lg": "LG", "rg": "RG",
                 "pg": "PG", "bfg": "BFG", "cg": "CG", "ng": "NG", "pm": "PM"}


def weapons_label(f):
    """Weapon kills with the weapons ticked: "GL, RL kills"."""
    ws = [WEAPON_LABELS[w] for w in engine.WEAPON_MODS if f.get(w)]
    return f"{', '.join(ws)} kills" if ws else "Weapon kills (none ticked)"


def auto_name(snap):
    """A readable name for a scan, e.g. "2026-11-23 → today · Kills on Alice, Bob · Frag runs 3+"."""
    rng = f"{snap['date_from'] or 'all'} → {snap['date_to'] or 'today'}" if snap["date_from"] or snap["date_to"] else "All demos"
    if snap.get("range") in RANGES: rng = f"{RANGES[snap['range']]} ({snap['date_from']} → {snap['date_to']})" if snap["date_from"] else RANGES[snap["range"]]
    if snap.get("picked"): rng = f"{len(snap['picked'])} picked demo{'s' if len(snap['picked']) != 1 else ''}"
    who = ", ".join(dict.fromkeys(p["label"] for p in snap["players"])) or "nobody"
    dwho = ", ".join(dict.fromkeys(p["label"] for p in snap.get("death_players", snap["players"]))) or "nobody"
    parts = []
    for k, label in FINDER_NAMES.items():
        f = snap["finders"].get(k, {})
        if not f.get("on"): continue
        if k in ("kills", "deaths"): parts.append(f"{label} {who if k == 'kills' else dwho}")
        elif k == "weapons": parts.append(weapons_label(f))
        elif k in MIN_KEY: parts.append(f"{label} {f.get(MIN_KEY[k])}+")
        elif k in MAX_KEY: parts.append(f"{label} ≤{f.get(MAX_KEY[k])}%")
        else: parts.append(label)
    def label_of(k, f):
        if k == "weapons": return weapons_label(f)
        if k in MAX_KEY: return f"{FINDER_NAMES[k]} ≤{f.get(MAX_KEY[k])}%"
        return f"{FINDER_NAMES[k]} {f.get(MIN_KEY[k])}+" if k in MIN_KEY else FINDER_NAMES[k] + (" players" if k in ("kills", "deaths") else "")
    ca = {k: f for k, f in snap["finders"].items() if f.get("on") and k in FINDER_NAMES and k not in CA_ONLY}
    for mode, fs in (snap.get("mode_finders") or {}).items():
        own = {k: f for k, f in fs.items() if f.get("on") and k in FINDER_NAMES and k not in CA_ONLY}
        def lab(k, f):
            extra = [f"{o} {x}" for o, x in f.items() if o not in ("on", MIN_KEY.get(k), MAX_KEY.get(k)) and (ca.get(k) or {}).get(o) != x
                     and k != "weapons"]
            return label_of(k, f) + (f" ({', '.join(extra)})" if extra else "")
        if own != ca: parts.append(f"{MODES.get(mode, mode)}: " + (", ".join(lab(k, f) for k, f in own.items()) or "nothing"))
    return " · ".join([rng] + (parts or ["no finders"]))


_BAD_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_EXE_RE = {"wolfcam_exe": re.compile(r"^wolfcam[\w.-]*\.exe$", re.I),
           "ffmpeg_exe": re.compile(r"^ffmpeg[\w.-]*\.exe$" if plat.WIN else r"^ffmpeg[\w.-]*$", re.I)}
_SETTING_STR = ("demo_dir", "date_from", "date_to", "me", "output_dir", "last_preset")
_SETTING_BOOL = ("setup_done", "skip_clips", "keep_demo_clips", "watch_ww", "render_front", "fast_render", "fast_declined")
_SETTING_NUM = {"lead": (0, 120), "tail": (0, 120), "handle": (0, 60), "fps": (24, 240), "fov": (0, 170),
                "crf": (0, 51), "aa": (0, 16), "discord_mb": (5, 1000)}
_SETTING_ENUM = {"range": set(RANGES), "demo_mode": {"range", "pick"}, "encoder": {"auto", "gpu", "cpu"},
                 "cpu_use": {"light", "balanced", "full"}, "look": set(render.LOOKS),
                 "render_res": {"1080", "1440to1080", "1440"}, "quality": {"discord", "sharing", "editing"},
                 "blur": {0, 4, 8}}


def _clean_str(v, maxlen=500):
    if not isinstance(v, str) or _BAD_CTRL.search(v): return None
    return v[:maxlen]


def mode_diff(ca, fs):
    """A mode's finder settings as only the options that differ from Clan Arena's (round finders left out)."""
    out = {}
    for k, v in fs.items():
        if k in CA_ONLY or k not in DEFAULTS["finders"]: continue
        d = {o: x for o, x in v.items() if (ca.get(k) or {}).get(o) != x}
        if d: out[k] = d
    return out


def mode_diff_keep(old_ca, fs):
    """A tab's settings without the options that were simply showing Clan Arena's (old) value."""
    return {k: {o: x for o, x in v.items() if (old_ca.get(k) or {}).get(o) != x} for k, v in fs.items()}


def clean_finders(d):
    """Finder settings from the page, kept to known finders and options of the right type and range."""
    fs = {}
    for fk, fv in d.items():
        if fk not in DEFAULTS["finders"] or not isinstance(fv, dict): continue
        fdef = DEFAULTS["finders"][fk]; clean_f = {}
        for ok, ov in fv.items():
            if ok not in fdef: continue
            if isinstance(fdef[ok], bool) and isinstance(ov, bool): clean_f[ok] = ov
            elif isinstance(fdef[ok], (int, float)) and not isinstance(ov, bool):
                try:
                    nv = float(ov) if isinstance(fdef[ok], float) else int(ov)
                    if 0 <= nv <= 100000: clean_f[ok] = nv
                except (TypeError, ValueError): pass
        if clean_f: fs[fk] = clean_f
    return fs


def clean_settings(body, current):
    """Allowlists and validates settings coming from /api/settings (rejects unknown keys and dangerous overrides)."""
    if not isinstance(body, dict): return {}
    out = {}
    for k in _SETTING_STR:
        if k in body:
            s = _clean_str(body[k])
            if s is not None: out[k] = s
    if "me" in out and out["me"] and not re.fullmatch(r"7656119\d{10}", out["me"]):
        out.pop("me")
    for k in ("date_from", "date_to"):
        if k in out and out[k] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", out[k]):
            out.pop(k)
    for k, pat in _EXE_RE.items():
        if k in body:
            s = _clean_str(body[k])
            if s == "" or (s is not None and pat.match(os.path.basename(s))):
                out[k] = s
    if "udt_dll" in body and not os.path.isfile(BUNDLED_UDT):
        s = _clean_str(body["udt_dll"])
        if s == "" or (s is not None and os.path.basename(s).lower() == plat.lib("UDT").lower()):
            out["udt_dll"] = s
    for k in _SETTING_BOOL:
        if k in body and isinstance(body[k], bool): out[k] = body[k]
    for k, (lo, hi) in _SETTING_NUM.items():
        if k in body:
            try:
                v = float(body[k]) if k == "discord_mb" else int(body[k])
                if k == "fov" and v: v = min(max(v, render.FOV_RANGE[0]), render.FOV_RANGE[1])   # 1-59 would be ignored by renders
                if lo <= v <= hi: out[k] = v
            except (TypeError, ValueError): pass
    if isinstance(body.get("clean"), list): out["clean"] = [k for k in render.CLEAN if k in body["clean"]]
    for k, allowed in _SETTING_ENUM.items():
        if k in body:
            v = body[k]
            if k == "blur":
                try: v = int(v)
                except (TypeError, ValueError): continue
            if v in allowed: out[k] = v
    if "picked" in body and isinstance(body["picked"], list):
        out["picked"] = [os.path.basename(x) for x in body["picked"][:20000]
                         if isinstance(x, str) and not _BAD_CTRL.search(x) and "/" not in x and "\\" not in x]
    if "players" in body and isinstance(body["players"], list):
        pl = []
        for p in body["players"][:500]:
            if not isinstance(p, dict): continue
            lbl = _clean_str(p.get("label", ""), 120)
            sid = _clean_str(p.get("steamid", ""), 20)
            if not lbl or not sid or not re.fullmatch(r"7656119\d{10}", sid): continue
            alts = [a for a in (p.get("alts") or [])[:50] if isinstance(a, str) and re.fullmatch(r"7656119\d{10}", a)]
            pl.append({"label": lbl, "steamid": sid, "alts": alts,
                       "on": bool(p.get("on", True)), "don": bool(p.get("don", p.get("on", True)))})
        out["players"] = pl
    for fk, mk in (("finders", "mode_finders"), ("default_finders", "default_mode_finders")):   # the Scan page's, your defaults
        if mk in body and isinstance(body[mk], dict):
            mf = {m: clean_finders(v) for m, v in body[mk].items() if m in MODES and m != "ca" and isinstance(v, dict)}
            old_ca = merged(DEFAULTS["finders"], current.get(fk) or {})
            ca = merged(old_ca, clean_finders(body.get(fk) or {}))
            # the page sends each tab whole: an option is the tab's own only if it differs from Clan Arena's value both
            # before and after this save, so Duel and Freeze Tag follow a Clan Arena change wherever you never changed them
            out[mk] = dict(current.get(mk) or {}, **{m: mode_diff(ca, mode_diff_keep(old_ca, v)) for m, v in mf.items()})
        if fk in body and isinstance(body[fk], dict):
            fs = clean_finders(body[fk])
            if fs: out[fk] = fs
    if "scan_profiles" in body and isinstance(body["scan_profiles"], list):
        sid_ok = lambda x: isinstance(x, str) and re.fullmatch(r"7656119\d{10}", x)
        profs, seen = [], set()
        for sp in body["scan_profiles"][:50]:
            if not isinstance(sp, dict) or not isinstance(sp.get("finders"), dict): continue
            nm = (_clean_str(sp.get("name", ""), 60) or "").strip()
            if not nm or nm.lower() in seen or nm.lower() == "my defaults": continue
            seen.add(nm.lower())
            profs.append({"name": nm, "finders": {m: clean_finders(v) for m, v in sp["finders"].items() if m in MODES and isinstance(v, dict)},
                          "on": [x for x in (sp.get("on") or [])[:200] if sid_ok(x)], "don": [x for x in (sp.get("don") or [])[:200] if sid_ok(x)]})
        out["scan_profiles"] = profs
    if "video_presets" in body and isinstance(body["video_presets"], list):
        vps = []
        for vp in body["video_presets"][:100]:
            if not isinstance(vp, dict): continue
            nm = _clean_str(vp.get("name", ""), 60)
            if not nm: continue
            cv = clean_video(vp); cv["name"] = nm
            vps.append(cv)
        out["video_presets"] = vps
    return out


def handler(st, key, port):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _ok_origin(self):
            allowed = (f"127.0.0.1:{port}", f"localhost:{port}")
            if self.headers.get("Host") not in allowed: return False
            origin = self.headers.get("Origin")
            if origin and origin not in (f"http://{h}" for h in allowed): return False
            return True

        def _send(self, code, body, ctype="application/json", csp=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer"); self.send_header("X-Frame-Options", "DENY")
            if csp: self.send_header("Content-Security-Policy", csp)
            self.end_headers(); self.wfile.write(data)

        def _video(self, name):
            """A video of the output folder, in parts as the player asks (Range), so it can seek without loading it all."""
            d = os.path.realpath(st.settings["output_dir"]); p = os.path.realpath(os.path.join(d, name))
            if os.path.dirname(p) != d or not p.lower().endswith(".mp4") or not os.path.isfile(p):
                return self._send(404, {"error": "not found"})
            size = os.path.getsize(p); a, b = 0, size - 1
            m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
            if m and (m.group(1) or m.group(2)):
                if m.group(1): a = int(m.group(1)); b = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else: a = max(0, size - int(m.group(2)))
                if a > b or a >= size:
                    self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.end_headers(); return
            self.send_response(206 if m else 200)
            self.send_header("Content-Type", "video/mp4"); self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(b - a + 1)); self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer"); self.send_header("X-Frame-Options", "DENY")
            if m: self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
            self.end_headers()
            try:
                with open(p, "rb") as fh:
                    fh.seek(a); left = b - a + 1
                    while left > 0:
                        chunk = fh.read(min(1 << 20, left))
                        if not chunk: break
                        self.wfile.write(chunk); left -= len(chunk)
            except (ConnectionError, OSError): pass       # the player stopped or seeked elsewhere

        def do_GET(self):
            if not self._ok_origin(): return self._send(403, {"error": "forbidden"})
            u = urlparse(self.path)
            if u.path == "/":
                if not secrets.compare_digest(parse_qs(u.query).get("k", [""])[0], key):
                    return self._send(403, b"Open QL Highlights from its shortcut.", "text/plain")
                nonce = secrets.token_urlsafe(16)
                with open(os.path.join(CODE, "ui.html"), encoding="utf-8") as fh:
                    page = fh.read().replace("__KEY__", key).replace("__VERSION__", VERSION).replace("__NONCE__", nonce)
                csp = (f"default-src 'none'; script-src 'nonce-{nonce}'; script-src-attr 'none'; "
                       "style-src 'unsafe-inline'; img-src 'self' data:; media-src 'self'; connect-src 'self'; "
                       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
                return self._send(200, page.encode(), "text/html; charset=utf-8", csp=csp)
            if u.path == "/favicon.ico":
                for f, ctype in ((os.path.join(RES, "icon.ico"), "image/x-icon"), (os.path.join(os.path.dirname(RES), "icon.png"), "image/png")):
                    try:
                        with open(f, "rb") as fh: return self._send(200, fh.read(), ctype)
                    except OSError: pass
                return self._send(404, {"error": "not found"})
            if u.path == "/api/shot":      # images are loaded by <img>, so the key comes in the query
                q = parse_qs(u.query)
                if not secrets.compare_digest(q.get("k", [""])[0], key): return self._send(403, {"error": "forbidden"})
                try: p = st.thumb(q.get("f", [""])[0], q.get("size", ["thumb"])[0])
                except Exception: p = None
                if not p: return self._send(404, {"error": "not found"})
                ext = os.path.splitext(p)[1].lower()
                mime = "image/png" if ext == ".png" else "image/x-tga" if ext == ".tga" else "image/jpeg"
                with open(p, "rb") as fh:
                    return self._send(200, fh.read(), mime)
            if u.path == "/api/video":
                q = parse_qs(u.query)
                if not secrets.compare_digest(q.get("k", [""])[0], key): return self._send(403, {"error": "forbidden"})
                return self._video(q.get("f", [""])[0])
            if u.path == "/api/ping":
                return self._send(200, {"app": "ql-highlights", "version": VERSION})
            if not secrets.compare_digest(self.headers.get("X-Key", ""), key): return self._send(403, {"error": "forbidden"})
            st.seen = time.time()
            if u.path == "/api/setup": return self._send(200, st.setup_info())
            if u.path == "/api/update": return self._send(200, st.update_info(parse_qs(u.query).get("force") == ["1"]))
            if u.path == "/api/state":
                ww = bool(render.wolf_whisperer(st.settings.get("wolfcam_exe")))     # the Watch-in-Wolf-Whisperer option
                return self._send(200, {"settings": dict(st.settings, mode_finders={m: st.finders_for(m) for m in MODES if m != "ca"}, default_mode_finders={m: st.defaults_for(m) for m in MODES if m != "ca"}, builtin_finders=DEFAULTS["finders"], has_ww=ww, wolfcam_fov=render.user_fov(st.settings.get("wolfcam_exe")), has_fast=bool(render.fast_wolfcam(dict(st.settings, fast_render=True)))), "job": st.job_snapshot(), "fast": st.fast_status(), "rq": st.rq_snapshot(), "problems": st.check(),
                                        "platform": plat.NAME, "no_render": st.no_render(),
                                        "counts": {"moments": len(st.moments["list"]), "scanned": st.moments.get("scanned", 0)}})
            if u.path == "/api/moments": return self._send(200, st.with_files())
            if u.path == "/api/scans": return self._send(200, {"list": st.scan_index(), "open": st.moments.get("scan", "")})
            if u.path == "/api/videos":
                try: st.reconcile_videos()
                except OSError: pass
                return self._send(200, {"dir": st.settings["output_dir"], "list": st.videos()})
            if u.path == "/api/matches":
                try: return self._send(200, st.matches(parse_qs(u.query).get("since", [""])[0]))
                except OSError as ex: return self._send(200, {"list": [], "people": {}, "unindexed": 0, "error": str(ex)})
            if u.path == "/api/people":        # everyone in your indexed games, most-seen first, for the player picker
                try: ppl = st.matches().get("people", {})
                except OSError: ppl = {}
                top = sorted(ppl.items(), key=lambda kv: -kv[1].get("games", 0))[:6000]
                return self._send(200, {"list": [[sid_, v["name"], [a for a in v.get("aliases", [])[1:6] if a.strip()][:4], v.get("games", 0)] for sid_, v in top]})
            if u.path == "/api/match":
                f = parse_qs(u.query).get("f", [""])[0]
                try: r = st.dindex()["demos"].get(st.demo_key(os.path.basename(f)))
                except OSError: r = None
                return self._send(200, r or {"error": "Not indexed."})
            if u.path == "/api/events":
                try: return self._send(200, st.events(parse_qs(u.query).get("f", [""])[0]))
                except Exception as ex: return self._send(200, {"error": f"Couldn't read this demo: {ex}"})
            if u.path == "/api/demos":
                try: return self._send(200, {"list": st.demo_list()})
                except OSError as ex: return self._send(200, {"list": [], "error": str(ex)})
            if u.path == "/api/count":
                try:
                    dfrom, dto = resolve_range(st.settings)
                    files = st.demo_files(); modes = st.modes_of(files)
                    return self._send(200, {"demos": len(files), "from": dfrom, "to": dto,
                                            "modes": {m: sum(1 for f in files if modes[f] == m) for m in MODES}})
                except OSError as ex: return self._send(200, {"demos": 0, "error": str(ex)})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._ok_origin() or not secrets.compare_digest(self.headers.get("X-Key", ""), key):
                return self._send(403, {"error": "forbidden"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, {"error": "invalid content length"})
            if n < 0: return self._send(400, {"error": "invalid content length"})
            if n > 5_000_000: return self._send(413, {"error": "request too large"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, UnicodeDecodeError):
                return self._send(400, {"error": "invalid json"})
            if not isinstance(body, dict):
                return self._send(400, {"error": "expected json object"})
            p = urlparse(self.path).path
            if p == "/api/settings":
                if st.job["running"]: return self._send(409, {"error": "Wait for the current job to finish."})
                clean = clean_settings(body, st.settings)
                st.settings = merged(DEFAULTS, merged(st.settings, clean))
                for mk in ("mode_finders", "default_mode_finders"):        # replaced, so a change undone goes away
                    if mk in clean: st.settings[mk] = clean[mk]
                st.save()
                return self._send(200, {"ok": True})
            if p == "/api/fast/install":     # Download / Try again (Settings, render window)
                return self._send(200, {"ok": st.ensure_fast(force=True), "fast": st.fast_status()})
            st.seen = time.time()
            if p == "/api/setup/install":
                what = body.get("what")
                if what not in ("wolfcam", "ffmpeg", "paks"): return self._send(400, {"error": "unknown"})
                if not plat.WIN and what != "ffmpeg":
                    return self._send(400, {"error": "Setup downloads the Windows tools; on Linux, WolfcamQL-Fast downloads from Settings → Tools."})
                return self._send(200, {"ok": st.start("install", st.install, what)})
            if p == "/api/pick":            # a real folder/file dialog; the page cannot see paths itself
                kind = "folder" if body.get("kind") == "folder" else "file"
                try: return self._send(200, {"path": setup_tools.pick(kind, str(body.get("title", ""))[:120], str(body.get("start", ""))[:400],
                                                                       str(body.get("filter", ""))[:200])})
                except (RuntimeError, OSError) as ex: return self._send(200, {"path": "", "error": str(ex)})
            if p in ("/api/watch", "/api/render", "/api/render/retry", "/api/preview") and st.no_render():
                return self._send(400, {"error": st.no_render()})
            if p == "/api/demo_count":
                d = str(body.get("dir", ""))
                return self._send(200, {"demos": setup_tools.count_demos(d) if os.path.isdir(d) else -1})
            if p == "/api/update/install":
                return self._send(200, {"ok": st.start("update", st.install_update)})
            if p == "/api/restart":            # start the app again (it waits for this one to close), then quit
                if not PACKAGED or st.job["running"]: return self._send(409, {"error": "Not now."})
                subprocess.Popen([sys.executable, "--after", str(os.getpid())] if FROZEN else
                                 [sys.executable, LAUNCHER, "--after", str(os.getpid())], start_new_session=not plat.WIN)
                threading.Thread(target=lambda: (time.sleep(0.5), quit_app()), daemon=True).start()
                return self._send(200, {"ok": True})
            if p == "/api/quit":
                st.cancel = True
                threading.Thread(target=lambda: (time.sleep(0.5), quit_app()), daemon=True).start()
                return self._send(200, {"ok": True})
            if p == "/api/index":
                return self._send(200, {"ok": st.start("index", st.index_demos)})
            if p == "/api/addclip":
                try: return self._send(200, {"ok": True, "id": st.add_clip(body)})
                except (KeyError, ValueError, TypeError): return self._send(200, {"error": "Pick a part of the game first."})
                except Exception as ex: return self._send(200, {"error": str(ex)})
            if p == "/api/scangames":
                files = [f for f in body.get("files", []) if isinstance(f, str) and "/" not in f and "\\" not in f]
                if not files: return self._send(400, {"error": "No games to scan."})
                return self._send(200, {"ok": st.start("games", st.scan_games, files)})
            if p == "/api/highlights":
                return self._send(200, {"ok": st.start("highlights", st.find_highlights)})
            if p == "/api/scan":
                return self._send(200, {"ok": st.start("scan", st.scan)})
            if p in ("/api/watch", "/api/democlip"):
                try: return self._send(200, st.demo_action(p == "/api/democlip", body))
                except Exception as ex: return self._send(200, {"error": str(ex)})
            if p == "/api/render":
                ids = [i for i in body.get("ids", []) if isinstance(i, str)]
                moments = folder = None
                if isinstance(body.get("videos"), list):        # Re-render on the Videos tab: each video's own moment
                    try: moments, folder = st.rerender_moments([f for f in body["videos"][:200] if isinstance(f, str)])
                    except RuntimeError as ex: return self._send(400, {"error": str(ex)})
                    if not moments: return self._send(400, {"error": "Those videos were made before 0.10.18, so the app doesn't know their moment. Render them from the Moments tab."})
                    ids = [m["id"] for m in moments]
                    tr = body.get("trim")
                    if isinstance(tr, list) and len(tr) == 2:      # Re-render's trim: seconds to move the start and the end
                        try: t0, t1 = (int(round(min(60, max(-60, float(x))) * 1000)) for x in tr)
                        except (TypeError, ValueError): t0 = t1 = 0
                        for m in moments:
                            m["trim0"], m["trim1"] = 0, 0
                            a, b = render.clip_window(m, st.settings)
                            if (b + t1) - (a + t0) < 1000: return self._send(400, {"error": "That trim leaves less than a second of video."})
                            m["trim0"], m["trim1"] = t0, t1
                if not ids: return self._send(400, {"error": "Pick some moments first."})
                video = {i: clean_video(v) for i, v in (body.get("video") or {}).items() if i in ids and isinstance(v, dict)}
                if isinstance(body.get("front"), bool): st.settings["render_front"] = body["front"]
                if body.get("encoder") in ("auto", "gpu", "cpu"): st.settings["encoder"] = body["encoder"]
                if isinstance(body.get("last_preset"), str): st.settings["last_preset"] = body["last_preset"][:60]
                st.save()
                return self._send(200, {"ok": st.start("render", st.render, ids, video, moments, folder)})
            if p == "/api/render/retry":     # the render panel's "Retry failed": same clips, same video settings
                with st.job_lock:
                    ids = [c["id"] for c in st.rq["clips"] if c["state"] in ("failed", "stopped", "skipped")]
                    video = {i: v for i, v in st.rq.get("video", {}).items() if i in ids}
                    moments = [m for m in st.rq.get("moments", []) if m["id"] in ids]; folder = st.rq.get("folder")
                if not ids: return self._send(400, {"error": "Nothing to retry."})
                return self._send(200, {"ok": st.start("render", st.render, ids, video, moments, folder)})
            if p == "/api/gpu":
                exe = st.settings.get("ffmpeg_exe", "")
                if exe and os.path.isfile(exe): exe = render.gpu_ffmpeg(exe)   # Linux: the FFmpeg renders really encode with
                enc = render.gpu_encoder(exe) if exe and os.path.isfile(exe) else None
                return self._send(200, {"gpu": render.gpu_label(exe, enc) if enc else ""})
            if p == "/api/preview":
                mid_ = body.get("id")
                if not isinstance(mid_, str): return self._send(400, {"error": "No moment given."})
                return self._send(200, {"ok": st.start("preview", st.preview, mid_)})
            if p.startswith("/api/scans/"):
                if st.job["running"]: return self._send(409, {"error": "Wait for the current job to finish."})
                sid, act = body.get("id", ""), p.rsplit("/", 1)[1]
                if not isinstance(sid, str) or not st.load_scan(sid): return self._send(400, {"error": "That scan is gone."})
                if act == "open": st.open_scan(sid)
                elif act == "use": st.use_scan_settings(sid)
                elif act == "rename":
                    name = str(body.get("name", "")).strip()[:200]
                    if not name: return self._send(400, {"error": "Give it a name."})
                    e = st.load_scan(sid); e["name"] = name
                    _write_json(os.path.join(SCANS, sid + ".json"), e)
                    if st.moments.get("scan") == sid: st.moments["name"] = name; st.save_moments()
                elif act == "delete":
                    os.remove(os.path.join(SCANS, sid + ".json"))
                    if st.moments.get("scan") == sid: st.moments["scan"] = ""; st.moments["name"] += " (deleted from history)"; st.save_moments()
                else: return self._send(404, {"error": "not found"})
                return self._send(200, {"ok": True})
            if p == "/api/cancel":
                st.cancel = True; return self._send(200, {"ok": True})
            if p == "/api/videos/delete":
                return self._send(200, st.delete_videos(list(body.get("files", []))[:500], bool(body.get("demo", True))))
            if p == "/api/open":
                d = os.path.realpath(st.settings["output_dir"]); f = body.get("file", "")
                target = os.path.realpath(os.path.join(d, f)) if f else d
                if not (target == d or target.startswith(d + os.sep)) or not os.path.exists(target):
                    return self._send(400, {"error": "Not found."})
                if not plat.reveal(target, select=bool(f)): return self._send(200, {"error": f"No file manager to open it with. It's in {os.path.dirname(target) if f else target}"})
                return self._send(200, {"ok": True})
            self._send(404, {"error": "not found"})
    return H


MY_PORT = None


def quit_app():
    engine.stop_pool()
    try:        # only this copy's own session: a newer copy may already have started and written its own
        if (_read_json(SESSION, None) or {}).get("port") == MY_PORT: os.remove(SESSION)
    except (OSError, AttributeError): pass
    os._exit(0)


def window_box():
    """Size and place for the app window: as much of the screen as the Scan tab needs (so it opens without a
    scrollbar on common screens), centred in the work area (the screen minus the taskbar)."""
    x0, y0, wa, ha = plat.work_area() or (0, 0, 1600, 1000)
    w, h = min(1480, wa - 40), min(1180, ha - 30)
    return w, h, x0 + (wa - w) // 2, y0 + max(0, (ha - h) // 2)


def open_window(url):
    """The page in its own app window (Edge, else Chrome: no tabs or address bar) with its own profile, so the
    window is a process we can watch. Falls back to the default browser. Returns the process or None."""
    for exe in plat.app_browsers():
        w, h, x, y = window_box()
        return subprocess.Popen([exe, "--app=" + url, "--user-data-dir=" + os.path.join(DATA, "window"), "--no-first-run",
                                 "--no-default-browser-check", f"--window-size={w},{h}", f"--window-position={x},{y}",
                                 "--disable-features=Translate"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    webbrowser.open(url)
    return None


def main():
    # already running? verify it is QL Highlights before reopening its window
    try:
        sess = _read_json(SESSION, None)
        if isinstance(sess, dict) and "port" in sess and "url" in sess:
            conn = http.client.HTTPConnection("127.0.0.1", int(sess["port"]), timeout=1)
            try:
                conn.request("GET", "/api/ping", headers={"Host": f"127.0.0.1:{int(sess['port'])}"})
                resp = conn.getresponse()
                info = json.loads(resp.read(4096) or b"{}")
                if resp.status == 200 and info.get("app") == "ql-highlights":
                    if not os.environ.get("QLH_NOBROWSER"): open_window(sess["url"])
                    print("QL Highlights is already running."); return
            finally:
                conn.close()
    except (OSError, ValueError, KeyError, TypeError):
        pass
    st = State(); key = secrets.token_urlsafe(24)
    def warm_gpu():         # the GPU encoder check takes a second or two: done now, not when the first render starts
        ff = st.settings.get("ffmpeg_exe") or ""
        if not plat.WIN and not ff: st.have_ffmpeg(); ff = st.settings.get("ffmpeg_exe") or ""
        if ff and os.path.isfile(ff): render.gpu_ffmpeg(ff) if not plat.WIN else render.gpu_encoder(ff)
    threading.Thread(target=warm_gpu, daemon=True).start()
    try:     # a render or preview that never finished (closed or crashed mid-clip) left WolfcamQL's files swapped
        exe = st.settings.get("wolfcam_exe") or ""
        if os.path.isfile(exe):
            fixed = render.repair_cfg(os.path.join(render.wolfcam_home(exe), "wolfcam-ql"))
            if fixed: st.log("Put back WolfcamQL settings left by an unfinished render: " + ", ".join(fixed))
    except OSError as e: st.log(f"Could not check WolfcamQL's settings: {e}")
    # no address reuse on Windows: there it would let a second copy bind the port a running copy listens on, and
    # requests would then reach the wrong copy. A second copy takes a free port instead.
    Server = type("Server", (http.server.ThreadingHTTPServer,), {"allow_reuse_address": not plat.WIN})
    try: srv = Server(("127.0.0.1", PORT), None); port = PORT
    except OSError: srv = Server(("127.0.0.1", 0), None); port = srv.server_address[1]
    srv.RequestHandlerClass = handler(st, key, port)
    url = f"http://127.0.0.1:{port}/?k={key}"
    global MY_PORT
    MY_PORT = port
    _write_json(SESSION, {"port": port, "url": url})
    print(f"QL Highlights {VERSION} running on http://127.0.0.1:{port}/\nClose the QL Highlights window (or this one) to quit.", flush=True)
    if PACKAGED:     # maybe no console window to close: quit once the page has been gone a while and nothing is running
        def idle():
            while True:
                time.sleep(30)
                if time.time() - st.seen > 15 * 60 and not st.job["running"]: quit_app()
        threading.Thread(target=idle, daemon=True).start()
    win = None if os.environ.get("QLH_NOBROWSER") else open_window(url)
    if win:          # closing the window quits the app, once a running scan/render/index has finished
        def watch():
            win.wait()          # (Edge may hand the window to an instance that is already open: then the page still polls)
            while st.job["running"] or time.time() - st.seen < 8: time.sleep(2)
            quit_app()
        threading.Thread(target=watch, daemon=True).start()
    try: srv.serve_forever()
    finally:
        try:
            if (_read_json(SESSION, None) or {}).get("port") == MY_PORT: os.remove(SESSION)
        except (OSError, AttributeError): pass


if __name__ == "__main__":
    main()
