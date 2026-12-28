"""Turns moments into MP4s: UDT cuts a short demo, WolfcamQL plays and records it, ffmpeg encodes.
Same pipeline as qlstats/render_kills_vs.py, made reusable."""
import ctypes as C, os, re, shutil, subprocess, time

NO_WINDOW, BELOW_NORMAL = 0x08000000, 0x00004000      # process flags: no console; below-normal priority
FFMPEG_TIMEOUT = 3600                                 # seconds; a stuck encode can't hold a job forever
import engine
from cut_clips import Cut, CutByTimeArg
from udt_patterns import ParseArg

# Render quality. Every recording: framebuffer object (r_useFbo) so anti-aliasing really applies and the capture can be
# bigger than the screen behind a small window, plus lossless HuffYUV capture (2-4x smaller temp files than raw).
LOOKS = {
    "mine": (),                                    # whatever Wolf Whisperer is set to
    "sharp": ("+set", "r_picmip", "0"),            # Wolf Whisperer look, but full-detail textures
    "cinematic": ("+set", "r_picmip", "0", "+set", "r_ext_texture_filter_anisotropic", "1", "+set", "r_ext_max_anisotropy", "16",
                  "+set", "r_textureMode", "GL_LINEAR_MIPMAP_LINEAR", "+set", "r_dynamiclight", "1",
                  "+set", "r_subdivisions", "1", "+set", "r_lodCurveError", "10000"),
}
QUALITY_CRF = {"editing": 12, "sharing": 18}
AUDIO_KBPS = 192


def capture_sizes(s):
    """((capture w, h), (output w, h)) for the render_res setting."""
    res = s.get("render_res", "1080")
    cap = (2560, 1440) if res in ("1440to1080", "1440") else (1920, 1080)
    out = (2560, 1440) if res == "1440" else (1920, 1080)
    return cap, out


def crf(s):
    return QUALITY_CRF.get(s.get("quality"), s.get("crf", 18))


def clip_window(m, s):
    """(start_ms, end_ms) of the clip for a moment: lead-in, lead-out, plus handles for transitions."""
    pre = (s["lead"] + s["handle"]) * 1000
    post = (s["tail"] + s["handle"]) * 1000
    return int(m["t0"] - pre), int(m["t1"] + post)


def old_base(m):
    """Names used before 0.5 (no moment id): who-date-map."""
    return re.sub(r"[^a-z0-9_.-]+", "-", f"{m['who']}-{m['date']}-{m['map']}".lower()).strip("-")


def file_name(m, out_dir, taken):
    """who-date-map-<first 6 of the moment id>.mp4: the id ties the video to its moment even if records are lost."""
    base = f"{old_base(m)}-{m['id'][:6]}"
    name, n = base, 2
    while name in taken or os.path.exists(os.path.join(out_dir, name + ".mp4")):
        name = f"{base}-{n}"; n += 1
    taken.add(name)
    return name + ".mp4"


WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work")   # app.py points this at its data folder


def backup_cfg(wqd):
    cfg = os.path.join(wqd, "q3config.cfg"); backup = cfg + ".before-highlights"
    if os.path.exists(backup) or os.path.exists(backup + ".none"): return
    if os.path.exists(cfg): shutil.copy2(cfg, backup)
    else: open(backup + ".none", "w").close()        # a fresh WolfcamQL has no config yet: remove ours afterwards


def restore_cfg(wqd):
    """WolfcamQL saves our +set overrides into q3config.cfg on quit; put the user's copy back."""
    cfg = os.path.join(wqd, "q3config.cfg"); backup = cfg + ".before-highlights"
    if os.path.exists(backup + ".none"):
        if os.path.exists(cfg): os.remove(cfg)
        os.remove(backup + ".none"); return
    if not os.path.exists(backup): return
    shutil.copy2(backup, cfg)          # exactly as it was; audio rate is passed on the command line instead
    os.remove(backup)


def cut_demo(dll, src, gs, start, end, out_path):
    """Cuts [start, end] ms (server time) of game state gs (0-based) of src into out_path. True if it worked."""
    with engine._lock:
        u = engine.udt(dll)
        u.udtCreateContext.restype = C.c_void_p
        ctx = C.c_void_p(u.udtCreateContext())
        arr = (Cut * 1)(Cut(out_path.encode("utf-8"), None, int(start), int(end), int(gs), 0))
        pa = ParseArg(OutputFolderPath=os.path.dirname(out_path).encode("utf-8"))
        rc = u.udtCutDemoFileByTime(ctx, C.byref(pa), C.byref(CutByTimeArg(arr, None, 1, 0)), src.encode("utf-8"))
        u.udtDestroyContext(ctx)
    return rc == 0 and os.path.isfile(out_path)


def watch(settings, src):
    """Opens a demo in WolfcamQL to watch, with the user's own settings and look (nothing is overridden or recorded)."""
    exe = settings.get("wolfcam_exe") or ""
    if not os.path.isfile(exe): raise RuntimeError("WolfcamQL isn't set up. Add it in Settings → Tools, or run setup again.")
    wq = os.path.dirname(exe); wqd = os.path.join(wq, "wolfcam-ql"); demos = os.path.join(wqd, "demos")
    os.makedirs(demos, exist_ok=True)
    for f in os.listdir(demos):                          # earlier copies, unless WolfcamQL still has one open
        if f.startswith("qlh_watch"):
            try: os.remove(os.path.join(demos, f))
            except OSError: pass
    name = f"qlh_watch_{int(time.time())}"
    shutil.copy2(src, os.path.join(demos, name + os.path.splitext(src)[1]))
    hook = os.path.join(wqd, "cgamepostinit.cfg")         # a render's leftover hook would record and quit
    if os.path.exists(hook) and "hl_tmp" in open(hook, encoding="utf-8", errors="replace").read(): os.remove(hook)
    pid = os.path.join(wqd, "wolfcamql.pid")
    if os.path.exists(pid): os.remove(pid)
    ww = ("+exec", "defaultwolfwhisperer.cfg") if os.path.isfile(os.path.join(wqd, "defaultwolfwhisperer.cfg")) else ()
    # nextdemo runs when the demo ends: quit, so the window closes by itself (a temporary setting, never saved)
    p = subprocess.Popen([exe, "+set", "fs_homepath", wq, *ww, "+set", "nextdemo", "quit", "+demo", name], cwd=wq)
    import threading
    threading.Thread(target=bring_to_front, args=(p,), daemon=True).start()


def bring_to_front(proc, seconds=40):
    """Windows won't let a background program put a new window in front, so WolfcamQL can open behind the app or
    minimized. Watch for its window and restore it to the front, until it has stayed in front for a few seconds."""
    try:
        import ctypes, ctypes.wintypes as W
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        u.GetForegroundWindow.restype = W.HWND
        u.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        for fn in (u.IsWindowVisible, u.IsIconic, u.SetForegroundWindow, u.BringWindowToTop): fn.argtypes = [W.HWND]
        u.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
        u.AttachThreadInput.argtypes = [W.DWORD, W.DWORD, W.BOOL]
        def window():
            found = []
            @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
            def each(h, _):
                pid = W.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                if pid.value == proc.pid and u.IsWindowVisible(h): found.append(h); return False
                return True
            u.EnumWindows(each, 0)
            return found[0] if found else None
        settled, t0 = 0, time.time()
        while proc.poll() is None and time.time() - t0 < seconds:
            time.sleep(0.5)
            h = window()
            if not h: continue
            if u.GetForegroundWindow() == h and not u.IsIconic(h):
                settled += 1
                if settled >= 6: return            # in front for 3 s: loaded and staying there
                continue
            settled = 0
            if u.IsIconic(h): u.ShowWindow(h, 9)  # SW_RESTORE
            fg = u.GetForegroundWindow()
            mine = k.GetCurrentThreadId(); theirs = u.GetWindowThreadProcessId(fg, None) if fg else 0
            if theirs and theirs != mine: u.AttachThreadInput(mine, theirs, True)   # borrow the right to change focus
            u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x12, 0, 2, 0)              # a tap of Alt unlocks it too
            u.BringWindowToTop(h); u.SetForegroundWindow(h)
            if theirs and theirs != mine: u.AttachThreadInput(mine, theirs, False)
    except Exception:
        pass


class Renderer:
    def __init__(self, settings, log):
        self.s, self.log = settings, log
        self.wq = os.path.dirname(settings["wolfcam_exe"])
        self.wqd = os.path.join(self.wq, "wolfcam-ql")

    def cut(self, m, folder, out_path):
        start, end = clip_window(m, self.s)
        with engine._lock:
            u = engine.udt(self.s["udt_dll"])
            u.udtCreateContext.restype = C.c_void_p
            ctx = C.c_void_p(u.udtCreateContext())
            arr = (Cut * 1)(Cut(out_path.encode("utf-8"), None, start, end, m["gs"], 0))
            pa = ParseArg(OutputFolderPath=os.path.dirname(out_path).encode("utf-8"))
            rc = u.udtCutDemoFileByTime(ctx, C.byref(pa), C.byref(CutByTimeArg(arr, None, 1, 0)),
                                        os.path.join(folder, m["demo"]).encode("utf-8"))
            u.udtDestroyContext(ctx)
        return rc == 0 and os.path.isfile(out_path), (end - start) / 1000, end

    def launch(self, demo_name, hook, w, h, extra=()):
        """Starts WolfcamQL windowed on a demo in its demos folder; hook = commands run once the demo loads."""
        with open(os.path.join(self.wqd, "cgamepostinit.cfg"), "w") as fh:
            fh.write("\n".join(hook) + "\n")
        pid = os.path.join(self.wqd, "wolfcamql.pid")      # left by a force-close -> "Abnormal Exit" prompt
        if os.path.exists(pid): os.remove(pid)
        ww = ("+exec", "defaultwolfwhisperer.cfg") if os.path.isfile(os.path.join(self.wqd, "defaultwolfwhisperer.cfg")) else ()
        args = [self.s["wolfcam_exe"], "+set", "fs_homepath", self.wq, *ww,
                "+set", "r_mode", "-1", "+set", "r_customwidth", str(w), "+set", "r_customheight", str(h),
                "+set", "r_fullscreen", "0", "+set", "cg_drawFPS", "0", "+set", "cg_drawSpeed", "0",
                "+set", "s_sdlSpeed", "44100", *LOOKS.get(self.s.get("look", "mine"), ()), *extra, "+demo", demo_name]
        return subprocess.Popen(args, cwd=self.wq, creationflags=BELOW_NORMAL)

    def cleanup_wolfcam(self, clip=None):
        for f in ("cgamepostinit.cfg", "wolfcamql.pid"):
            p = os.path.join(self.wqd, f)
            if os.path.exists(p): os.remove(p)
        if clip:
            for p in (clip, os.path.join(self.wqd, "demos", os.path.basename(clip))):
                if os.path.exists(p): os.remove(p)

    def record(self, demo_name, clip_end_ms, clip_s, cancel):
        vdir = os.path.join(self.wqd, "videos")
        os.makedirs(vdir, exist_ok=True)              # a fresh WolfcamQL has no videos folder until it records
        for f in os.listdir(vdir):
            if f.startswith("hl_tmp"): os.remove(os.path.join(vdir, f))
        (w, h), _ = capture_sizes(self.s)
        need = w * h * 3 * self.s["fps"] * (clip_s + 2) // 2 + 2_000_000_000     # lossless capture ~half of raw, plus room
        free = shutil.disk_usage(vdir).free
        if free < need:
            raise RuntimeError(f"Not enough free disk space for the capture: {free / 1e9:.1f} GB free on the drive with "
                               f"WolfcamQL, about {need / 1e9:.0f} GB needed. Free some space and render again.")
        (w, h), _ = capture_sizes(self.s)
        blur = int(self.s.get("blur", 0) or 0)
        p = self.launch(demo_name, ["video avi name hl_tmp", f"at {clip_end_ms - 120} stopvideo", f"at {clip_end_ms - 60} quit"],
                        w, h, ("+set", "cl_aviFrameRate", str(self.s["fps"]), "+set", "cl_aviCodec", "huffyuv",
                               "+set", "cl_aviAllowLargeFiles", "1", "+set", "r_useFbo", "1",
                               "+set", "r_fboAntiAlias", str(self.s.get("aa", 4)),
                               "+set", "r_visibleWindowWidth", "1280", "+set", "r_visibleWindowHeight", "720",
                               "+set", "mme_blurFrames", str(blur), "+set", "mme_blurOverlap", "0"))
        last, still, t0 = -1, 0, time.time()
        frame_s = w * h * 3 * self.s["fps"]          # raw size per second: an upper bound now that capture is HuffYUV
        limit = 120 + clip_s * 6 * max(1, blur) * (2 if w > 1920 else 1)   # generous: blur renders `blur` frames per frame
        while p.poll() is None:
            time.sleep(1)
            size = sum(os.path.getsize(os.path.join(vdir, f)) for f in os.listdir(vdir) if f.startswith("hl_tmp") and f.endswith(".avi"))
            still = still + 1 if size and size == last else 0
            last = size
            if cancel() or still >= 4 + blur or size / frame_s > clip_s + 2 or time.time() - t0 > limit:
                p.kill(); p.wait(); break
        pid = os.path.join(self.wqd, "wolfcamql.pid")
        if os.path.exists(pid): os.remove(pid)
        avis = sorted(f for f in os.listdir(vdir) if f.startswith("hl_tmp") and f.endswith(".avi"))
        return [os.path.join(vdir, a) for a in avis]

    def preview(self, m, folder):
        """Cuts the clip and plays it in a 1280x720 WolfcamQL window (no recording); it closes at the clip's end.
        Returns (Popen, clip path) or (None, error)."""
        work = WORK; os.makedirs(work, exist_ok=True)
        clip = os.path.join(work, f"pv_{m['id']}.dm_91")
        ok, clip_s, end = self.cut(m, folder, clip)
        if not ok: return None, "Could not cut the demo."
        shutil.copy2(clip, os.path.join(self.wqd, "demos", os.path.basename(clip)))
        backup_cfg(self.wqd)
        return self.launch(os.path.basename(clip)[:-6], [f"at {end - 60} quit"], 1280, 720), clip

    def encode(self, avi, clip_s, mp4, mid_=""):
        part = mp4 + ".part"
        cap, out = capture_sizes(self.s)
        scale = ["-vf", f"scale={out[0]}:{out[1]}:flags=lanczos"] if cap != out else []
        head = [self.s["ffmpeg_exe"], "-hide_banner", "-loglevel", "error", "-y", "-i", avi, "-t", f"{clip_s:.2f}",
                "-r", str(self.s["fps"]), *scale, "-c:v", "libx264", "-preset", "slow"]
        tail = ["-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2", "-b:a", f"{AUDIO_KBPS}k", "-movflags", "+faststart",
                "-metadata", f"comment=QL Highlights moment {mid_}", "-f", "mp4", part]
        if self.s.get("quality") == "discord":
            # two-pass to a size: 95% of the cap (Discord may count binary MB), minus the audio
            cap_bits = float(self.s.get("discord_mb", 20)) * 1e6 * 8 * 0.95
            v_kbps = max(500, min(40000, int(cap_bits / clip_s / 1000 - AUDIO_KBPS)))
            log = os.path.join(os.path.dirname(part), "x264pass")
            rate = ["-b:v", f"{v_kbps}k", "-maxrate", f"{int(v_kbps * 1.5)}k", "-bufsize", f"{v_kbps * 2}k", "-passlogfile", log]
            p1 = subprocess.run(head + rate + ["-pass", "1", "-an", "-f", "null", "NUL"], capture_output=True, text=True,
                                creationflags=NO_WINDOW | BELOW_NORMAL, timeout=FFMPEG_TIMEOUT)
            rc = p1 if p1.returncode else subprocess.run(head + rate + ["-pass", "2"] + tail, capture_output=True, text=True,
                                                         creationflags=NO_WINDOW | BELOW_NORMAL, timeout=FFMPEG_TIMEOUT)
            for f in os.listdir(os.path.dirname(part)):
                if f.startswith("x264pass"): os.remove(os.path.join(os.path.dirname(part), f))
        else:
            rc = subprocess.run(head + ["-crf", str(crf(self.s))] + tail, capture_output=True, text=True, creationflags=NO_WINDOW | BELOW_NORMAL, timeout=FFMPEG_TIMEOUT)
        if rc.returncode == 0:
            os.replace(part, mp4); return True
        if os.path.exists(part): os.remove(part)
        self.log("ffmpeg: " + rc.stderr.strip()[-300:])
        return False

    def run(self, moments, folder, progress, cancel):
        """Renders each moment; calls progress(index, moment_id, state, file). Restores the user's WolfcamQL config at the end."""
        out_dir = self.s["output_dir"]; os.makedirs(out_dir, exist_ok=True)
        os.makedirs(os.path.join(self.wqd, "demos"), exist_ok=True)     # nor, sometimes, a demos folder
        work = WORK; os.makedirs(work, exist_ok=True)
        backup_cfg(self.wqd)
        taken, done = set(), 0
        try:
            for i, m in enumerate(moments):
                if cancel(): break
                progress(i, m["id"], "cutting", "")
                clip = os.path.join(work, f"hl_{m['id']}.dm_91")
                ok, clip_s, end = self.cut(m, folder, clip)
                if not ok:
                    progress(i, m["id"], "failed: could not cut the demo", ""); continue
                shutil.copy2(clip, os.path.join(self.wqd, "demos", os.path.basename(clip)))
                progress(i, m["id"], "recording", "")
                avis = self.record(os.path.basename(clip)[:-6], end, clip_s, cancel)
                if not avis:
                    progress(i, m["id"], "failed: WolfcamQL made no video", ""); continue
                progress(i, m["id"], "encoding", "")
                name = file_name(m, out_dir, taken)
                ok = self.encode(avis[0], clip_s, os.path.join(out_dir, name), m["id"])
                for a in os.listdir(os.path.join(self.wqd, "videos")):
                    if a.startswith("hl_tmp"): os.remove(os.path.join(self.wqd, "videos", a))
                if ok and self.s.get("keep_demo_clips", True):   # the short demo, next to its video
                    dd = os.path.join(out_dir, "demo-clips"); os.makedirs(dd, exist_ok=True)
                    shutil.copy2(clip, os.path.join(dd, os.path.splitext(name)[0] + os.path.splitext(clip)[1]))
                self.cleanup_wolfcam(clip)
                done += ok
                progress(i, m["id"], "done" if ok else "failed: encoding", name if ok else "")
        finally:
            self.cleanup_wolfcam()
            restore_cfg(self.wqd)
        return done
