"""Turns moments into MP4s: UDT cuts a short demo, WolfcamQL plays and records it, ffmpeg encodes.
Same pipeline as qlstats/render_kills_vs.py, made reusable."""
import ctypes as C, os, re, shutil, subprocess, tempfile, threading, time

from plat import NO_WINDOW, BELOW_NORMAL, WIN      # process flags: no console; below-normal priority (0 off Windows)
import plat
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
FOV_RANGE = (60, 170)
# On-screen options (Settings and the render window): what WolfcamQL shows in the video. Ticked ones are set for the
# render only; unticked, the user's own WolfcamQL setting stays.
CLEAN = {"hud": (("cg_draw2D", "0"),), "gun": (("cg_drawGun", "0"),), "gunstill": (("cg_drawGun", "2"),),
         "crosshair": (("cg_drawCrosshair", "0"),), "chat": (("cg_chatLines", "0"), ("cg_teamChatHeight", "0")),
         "fragmsg": (("cg_drawCenterPrint", "0"),), "medals": (("cg_drawRewards", "0"),),
         "names": (("cg_drawCrosshairNames", "0"),), "arrows": (("cg_drawFriend", "0"),),
         "announcer": (("s_announcerVolume", "0"),), "third": (("cg_thirdPerson", "1"),)}
# Hide HUD while frag messages stay: cg_draw2D 0 would hide those too (WolfcamQL's CG_Draw2D stops before drawing
# anything), so everything but the centre text is turned off on its own. cg_drawStatus 0 = the Quake Live HUD itself.
HUD_PARTS = (("cg_drawStatus", "0"), ("cg_drawCrosshair", "0"), ("cg_drawCrosshairNames", "0"),
             ("cg_drawCrosshairTeammateHealth", "0"), ("cg_weaponBar", "0"), ("cg_drawTimer", "0"), ("cg_lagometer", "0"),
             ("cg_drawRewards", "0"), ("cg_drawAttacker", "0"), ("cg_drawItemPickups", "0"), ("cg_drawFollowing", "0"),
             ("cg_drawClientItemTimer", "0"), ("cg_drawVote", "0"), ("cg_drawTeamVote", "0"), ("cg_drawAmmoWarning", "0"),
             ("cg_drawJumpSpeeds", "0"), ("cg_chatLines", "0"), ("cg_teamChatHeight", "0"), ("cg_drawFPS", "0"), ("cg_drawSpeed", "0"),
             ("cg_drawTeamOverlay", "0"))           # the team list in a corner (CA, TDM, CTF, FT)


def look_args(s):
    """The look's "+set" arguments, plus the field of view when one is set (0 or blank: WolfcamQL's own cg_fov) and the
    on-screen options ticked (CLEAN). They
    only ever go into the render home's autoexec.cfg, never the user's WolfcamQL files."""
    out = tuple(LOOKS.get(s.get("look", "mine"), ()))
    try: fov = int(s.get("fov") or 0)
    except (TypeError, ValueError): fov = 0
    if FOV_RANGE[0] <= fov <= FOV_RANGE[1]: out += ("+set", "cg_fov", str(fov))
    on = [k for k in CLEAN if k in (s.get("clean") or ())]
    if "gun" in on and "gunstill" in on: on.remove("gunstill")        # hidden wins
    if "hud" in on and "fragmsg" not in on:     # the HUD goes, frag messages stay: each part off instead of all 2D
        on.remove("hud")
        for cv, val in HUD_PARTS: out += ("+set", cv, val)
    for k in on:
        for cv, val in CLEAN[k]: out += ("+set", cv, val)
    return out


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


# GPU video encoders, in the order tried. Each is probed once per FFmpeg with a tiny test encode: FFmpeg lists all three
# whatever the graphics card, and only the card's own one works. Quality: the GPU's constant quantizer at the x264 CRF + 2
# matched x264 "slow" (SSIM 0.9875 vs 0.9866 at Editing, 0.9727 vs 0.9713 at Sharing), 5x faster, files ~40% larger.
# Windows: AMD (AMF), NVIDIA, Intel (Quick Sync). Linux: NVIDIA, then VAAPI (AMD and Intel, through Mesa or Intel's
# driver), then Vulkan video (Mesa's AMD and Intel drivers, where their encoding is on; Intel's still needs a debug
# switch in Mesa 26.3, so it fails its test and VAAPI is used)
GPU_ENCODERS = ({"h264_amf": "AMD", "h264_nvenc": "NVIDIA", "h264_qsv": "Intel"} if WIN else
                {"h264_nvenc": "NVIDIA", "h264_vaapi": "VAAPI", "h264_vulkan": "Vulkan"})
PIPE_ENCODERS = ("h264_amf", "h264_nvenc", "h264_qsv")      # what WolfcamQL-Fast's pipe knows; VAAPI and Vulkan go through vaapi_ffmpeg()
GPU_QP_OFFSET = 2
# measured against near-lossless renders of the same clip: AMD's AMF at x264's CRF + 2 matched x264 "slow"; Intel VAAPI
# needed + 4 (QP 22: SSIM 0.977 at 38.5 MB, x264 CRF 18: 0.976 at 33.0 MB)
QP_OFFSETS = {"h264_vaapi": 4, "h264_vulkan": 4}      # (Vulkan: not measured; as VAAPI, the same hardware encoders)


def gpu_qp_offset(enc):
    return QP_OFFSETS.get(enc, GPU_QP_OFFSET) if enc else 0
_gpu_found = {}


def vaapi_devices():
    return sorted(f"/dev/dri/{n}" for n in (os.listdir("/dev/dri") if os.path.isdir("/dev/dri") else ()) if n.startswith("renderD"))


def _vaapi_vendor(dev):
    try:
        with open(f"/sys/class/drm/{os.path.basename(dev)}/device/vendor") as fh: v = fh.read().strip().lower()
    except OSError: return "VAAPI"
    return {"0x1002": "AMD", "0x8086": "Intel", "0x10de": "NVIDIA"}.get(v, "VAAPI")


_gpu_lock = threading.Lock()


def gpu_encoder(ffmpeg):
    """The first GPU H.264 encoder that works with this FFmpeg on this PC, or None. Cached. For VAAPI, the render
    device that worked is remembered too (gpu_label names its maker). One probe at a time: the app warms this up at
    start, and a render asking meanwhile waits for the answer rather than seeing "none"."""
    with _gpu_lock:
        return _gpu_probe(ffmpeg)


def _gpu_probe(ffmpeg):
    if ffmpeg not in _gpu_found:
        _gpu_found[ffmpeg] = None
        tries = [(enc, None) for enc in GPU_ENCODERS if enc not in ("h264_vaapi", "h264_vulkan")]
        if "h264_vaapi" in GPU_ENCODERS: tries += [("h264_vaapi", d) for d in vaapi_devices()]
        if "h264_vulkan" in GPU_ENCODERS: tries += [("h264_vulkan", None)]
        for enc, dev in tries:
            pre, vf, rc = (["-vaapi_device", dev], ["-vf", "format=nv12,hwupload"], []) if dev else ([], [], [])
            if enc == "h264_vulkan":       # tested as the pipe uses it: constant quality
                pre, vf, rc = ["-init_hw_device", "vulkan=vk", "-filter_hw_device", "vk"], ["-vf", "format=nv12,hwupload"], ["-rc_mode", "cqp", "-qp", "24"]
            try:
                r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", *pre, "-f", "lavfi", "-i", "color=black:s=640x360:r=30",
                                    "-frames:v", "5", *vf, "-c:v", enc, *rc, "-f", "null", "-"], capture_output=True, creationflags=NO_WINDOW, timeout=30)
            except (OSError, subprocess.SubprocessError):
                continue
            if r.returncode == 0:
                _gpu_found[ffmpeg] = enc
                if dev: _gpu_found[(ffmpeg, "dev")] = dev
                break
    return _gpu_found[ffmpeg]


def forget_gpu(ffmpeg):
    """Tests this FFmpeg's GPU encoding again next time (it changed: the libva download)."""
    with _gpu_lock:
        for k in [k for k in _gpu_found if k == ffmpeg or (isinstance(k, tuple) and k[0] == ffmpeg)]: del _gpu_found[k]


def ffmpeg_choices(ffmpeg):
    """Linux: the FFmpegs that could encode, the set one first, then the system's and the app's download."""
    out = [ffmpeg] if ffmpeg else []
    if not WIN:
        for c in (shutil.which("ffmpeg"), os.path.join(os.path.dirname(WORK), "tools", "ffmpeg", "ffmpeg")):
            if c and os.path.isfile(c) and os.path.realpath(c) not in [os.path.realpath(x) for x in out]: out.append(c)
    return out


def gpu_ffmpeg(ffmpeg):
    """The FFmpeg to encode with: the set one, unless (Linux) its GPU encoding doesn't work here and another one's
    does (e.g. a distribution's FFmpeg without NVENC or VAAPI, with the app's download beside it)."""
    if WIN: return ffmpeg
    return next((c for c in ffmpeg_choices(ffmpeg) if gpu_encoder(c)), ffmpeg)


def gpu_note(ffmpeg):
    """Linux: why the GPU isn't encoding, when no FFmpeg here can use it: almost always a missing driver part.
    "" when a GPU encoder works, or there's no GPU device to use."""
    if WIN or gpu_encoder(ffmpeg) or not vaapi_devices(): return ""
    vendors = {_vaapi_vendor(d) for d in vaapi_devices()}
    import setup_tools
    _, fam = setup_tools.linux_distro()
    amd = {"debian": "mesa-va-drivers", "fedora": "mesa-va-drivers-freeworld (RPM Fusion)", "arch": "libva-mesa-driver",
           "opensuse": "Mesa-dri"}.get(fam, "Mesa's VA-API driver")
    intel = {"debian": "intel-media-va-driver", "fedora": "intel-media-driver", "arch": "intel-media-driver",
             "opensuse": "intel-media-driver"}.get(fam, "intel-media-driver")
    parts = ([f"NVIDIA: NVIDIA's own driver (NVENC; nouveau can't encode)"] if "NVIDIA" in vendors else []) + \
            ([f"AMD: {amd}"] if "AMD" in vendors else []) + ([f"Intel: {intel}"] if "Intel" in vendors else [])
    return ("Your GPU isn't encoding these videos (x264 instead, a little slower). Usually a driver part for video "
            "encoding is missing: " + ("; ".join(parts) or f"AMD: {amd}; Intel: {intel}") + ". The app tests the GPU "
            "again when it next starts.")


def gpu_label(ffmpeg, enc):
    """Who makes the GPU an encoder runs on: AMD, NVIDIA, Intel (or VAAPI / Vulkan when it can't tell)."""
    if enc == "h264_vaapi": return _vaapi_vendor(_gpu_found.get((ffmpeg, "dev"), ""))
    if enc == "h264_vulkan":
        v = {_vaapi_vendor(d) for d in vaapi_devices()} - {"VAAPI"}
        return (v.pop() if len(v) == 1 else "Vulkan")
    return GPU_ENCODERS.get(enc, "GPU")


VAAPI_WRAPPER = """#!/usr/bin/env python3
# Written by QL Highlights. WolfcamQL-Fast's pipe encodes with x264 on Linux: this runs the same FFmpeg command with
# the GPU's encoder instead: VAAPI (device in QLH_VAAPI_DEVICE) or Vulkan (QLH_GPU_ENC=h264_vulkan, constant quality
# only). Other FFmpeg commands (the audio mux) pass through.
import os, sys
ff, a = os.environ.get("QLH_FFMPEG") or "ffmpeg", sys.argv[1:]
gpu, dev = os.environ.get("QLH_GPU_ENC") or "h264_vaapi", os.environ.get("QLH_VAAPI_DEVICE", "")
if "pipe:0" in a and "-vf" in a and "-c:v" in a and a[-2:-1] == ["-an"]:
    i, c = a.index("-vf"), a.index("-c:v")
    enc = a[c:-2]; opt = lambda k: enc[enc.index(k) + 1] if k in enc else None
    if gpu == "h264_vaapi" and dev:
        if opt("-b:v"):
            rc = ["-rc_mode", "VBR", "-b:v", opt("-b:v"), "-maxrate", opt("-maxrate") or opt("-b:v")]
        else:
            rc = ["-rc_mode", "CQP", "-qp", opt("-crf") or "20"]
        a = ["-vaapi_device", dev] + a[:i] + ["-vf", a[i + 1] + ",format=nv12,hwupload", "-c:v", "h264_vaapi"] + rc + a[-2:]
    elif gpu == "h264_vulkan" and not opt("-b:v"):
        a = (["-init_hw_device", "vulkan=vk", "-filter_hw_device", "vk"] + a[:i] + ["-vf", a[i + 1] + ",format=nv12,hwupload",
             "-c:v", "h264_vulkan", "-rc_mode", "cqp", "-qp", opt("-crf") or "20"] + a[-2:])
os.execvp(ff, [ff] + a)
"""


def vaapi_ffmpeg():
    """The VAAPI wrapper for WolfcamQL-Fast's cl_ffmpegPath (written fresh, so an update's version is the one used)."""
    p = os.path.join(os.path.dirname(WORK), "tools", "ffmpeg-vaapi")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as fh: fh.write(VAAPI_WRAPPER)
    os.chmod(p, 0o755)
    return p


def gpu_args(enc, qp=None, kbps=None):
    """Encoder arguments: constant quality (qp) or an average bitrate (kbps, for a size cap)."""
    if enc == "h264_amf":
        a = ["-c:v", enc, "-usage", "transcoding", "-quality", "quality"]
        return a + (["-rc", "cqp", "-qp_i", str(qp), "-qp_p", str(qp + 2), "-qp_b", str(qp + 4)] if kbps is None else
                    ["-rc", "vbr_peak", "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.5)}k", "-bufsize", f"{kbps * 2}k"])
    if enc == "h264_nvenc":
        a = ["-c:v", enc, "-preset", "p6", "-tune", "hq"]
        return a + (["-rc", "constqp", "-qp", str(qp)] if kbps is None else
                    ["-rc", "vbr", "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.5)}k", "-bufsize", f"{kbps * 2}k"])
    a = ["-c:v", enc, "-preset", "slower"]
    return a + (["-global_quality", str(qp)] if kbps is None else ["-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.5)}k"])


def use_gpu(s):
    """Encoder choice: 'auto' uses the GPU for Editing and Sharing quality, x264 for Discord's size cap (where x264's
    two passes look clearly better: SSIM 0.939 vs 0.923); 'gpu' always; 'cpu' never."""
    pick = s.get("encoder", "auto")
    return pick == "gpu" or (pick == "auto" and s.get("quality") != "discord")


SHORT_SLACK = 1.5      # a video this much shorter than its clip means the recording stopped early


def mp4_seconds(path):
    """An MP4's length from its movie header (moov/mvhd), or None. Our videos have it at the front (+faststart)."""
    import struct
    try:
        with open(path, "rb") as fh:
            end = os.fstat(fh.fileno()).st_size; pos, stop = 0, end
            while pos + 8 <= stop:
                fh.seek(pos); size, kind = struct.unpack(">I4s", fh.read(8)); head = 8
                if size == 1: size = struct.unpack(">Q", fh.read(8))[0]; head = 16
                elif size == 0: size = stop - pos
                if size < head: return None
                if kind == b"moov": pos, stop = pos + head, pos + size; continue     # look inside
                if kind == b"mvhd":
                    ver = fh.read(1)[0]; fh.read(3)
                    fh.read(16 if ver == 1 else 8)
                    scale, dur = struct.unpack(">IQ" if ver == 1 else ">II", fh.read(12 if ver == 1 else 8))
                    return dur / scale if scale else None
                pos += size
    except (OSError, struct.error, IndexError): pass
    return None


def video_seconds(ffmpeg, path):
    """A finished video's length in seconds (from its MP4 header, else FFmpeg's reading of it), or None if it can't tell."""
    s = mp4_seconds(path)
    if s: return s
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True, timeout=60,
                           creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError): return None
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None


def clip_window(m, s):
    """(start_ms, end_ms) of the clip for a moment: lead-in, lead-out, plus handles for transitions. A clip picked by
    hand in the event log ("exact") keeps its own start and end: only the handles are added. A trim set on Re-render
    moves either end."""
    if m.get("exact"):
        a, b = m["t0"] - s["handle"] * 1000, m["t1"] + s["handle"] * 1000
    else:
        a, b = m["t0"] - (s["lead"] + s["handle"]) * 1000, m["t1"] + (s["tail"] + s["handle"]) * 1000
    # Trim from Re-render (Videos tab): ms to move the start and the end (negative = earlier); never under a second
    a += m.get("trim0", 0); b = max(b + m.get("trim1", 0), a + 1000)
    return int(a), int(b)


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


def render_cfg(wqd, sets):
    """Puts a render's settings at the end of the render home's autoexec.cfg (a fresh copy of the user's, or a new
    file; never the user's own) rather than on the command line: WolfcamQL takes only 31 "+" commands and 1024
    characters from it and silently drops the rest. With the Cinematic look that dropped +demo, and WolfcamQL-Fast
    sat in its hidden menu. autoexec.cfg runs at startup before the renderer and sound start, so resolution, look and
    sound settings there apply as they would on the command line. sets: [(cvar, value)]; returns the lines written."""
    p = os.path.join(wqd, "autoexec.cfg")
    own = ""
    if os.path.isfile(p):
        if os.stat(p).st_nlink > 1: os.remove(p)       # a link: never write through it
        else:
            with open(p, encoding="utf-8", errors="replace") as fh: own = fh.read()
    lines = [f'set {k} "{str(v).replace(chr(34), "")}"' for k, v in sets]
    with open(p, "w", encoding="utf-8") as fh:
        fh.write((own.rstrip("\n") + "\n\n" if own.strip() else "") + "// QL Highlights render settings\n" + "\n".join(lines) + "\n")
    return lines


def plus_sets(args):
    """[(cvar, value)] from a "+set name value ..." argument list."""
    return [(args[i + 1], args[i + 2]) for i in range(len(args) - 2) if args[i] == "+set"]


def own_configs(wqd):
    """Command-line config runs: Wolf Whisperer's look if it's there, then the user's autoexec.cfg again so their own
    settings win over it (WolfcamQL already ran autoexec.cfg at startup, before any of these)."""
    out = ()
    if not wqd: return out
    if os.path.isfile(os.path.join(wqd, "defaultwolfwhisperer.cfg")): out += ("+exec", "defaultwolfwhisperer.cfg")
    if out and os.path.isfile(os.path.join(wqd, "autoexec.cfg")): out += ("+exec", "autoexec.cfg")
    return out


def wolfcam_home(exe):
    """WolfcamQL's home folder (fs_homepath): where its configs, autoexec.cfg, demos and videos live, under wolfcam-ql.
    Wolf Whisperer starts it with the install folder as home; on its own WolfcamQL uses %APPDATA%\\wolfcamql."""
    wq = os.path.dirname(exe)
    appdata = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "wolfcamql")
    if os.path.isfile(os.path.join(wq, "wolfcam-ql", "defaultwolfwhisperer.cfg")): return wq
    if os.path.isfile(os.path.join(appdata, "wolfcam-ql", "q3config.cfg")): return appdata
    if any(os.path.isfile(os.path.join(wq, "wolfcam-ql", f)) for f in ("q3config.cfg", "autoexec.cfg")): return wq   # run portable
    return appdata


_FOV_LINE = re.compile(r'^\s*(?:seta?\s+)?cg_fov\s+"?(\d+(?:\.\d+)?)"?', re.I | re.M)


def user_fov(exe):
    """The FOV the user's WolfcamQL plays demos with (cg_fov), read the way it loads its configs: q3config.cfg, then
    Wolf Whisperer's look, then autoexec.cfg (the last one wins). 0 when it can't be found. A demo doesn't hold the
    player's FOV (cg_fov stays on their PC), so this is what the FOV fields show when no FOV is set."""
    if not exe: return 0
    wqd = os.path.join(wolfcam_home(exe), "wolfcam-ql"); fov = 0
    for f in ("q3config.cfg", "defaultwolfwhisperer.cfg", "autoexec.cfg"):
        try:
            with open(os.path.join(wqd, f), encoding="latin-1") as fh: found = _FOV_LINE.findall(fh.read())
        except OSError: continue
        if found: fov = int(float(found[-1]))
    return fov if FOV_RANGE[0] <= fov <= FOV_RANGE[1] else 0


def render_home():
    """WolfcamQL's home for renders and previews, in the app's data folder. It starts with copies of the user's
    configs, so clips have their look, and WolfcamQL saves its settings, demos and videos here: the user's own
    WolfcamQL files are only ever read."""
    return os.path.join(os.path.dirname(WORK), "wolfcam-home")


def fast_home():
    """WolfcamQL-Fast's own render home: kept apart from render_home(), which holds links to the user's older
    WolfcamQL files that would override WolfcamQL-Fast's own."""
    return render_home() + "-fast"


FAST_EXE = "wolfcamql.exe" if WIN else "wolfcamql.bin"


def fast_wolfcam(s):
    """WolfcamQL-Fast's program when renders should use it, else "". It renders without a window and pipes frames
    straight into FFmpeg: no multi-GB capture file and no separate encode. It lives in the app's tools folder. On Linux
    it's the only way to render (there's no stock WolfcamQL to fall back on), so the setting can't turn it off."""
    if s.get("fast_render") is False and WIN: return ""
    p = s.get("fast_wolfcam_exe") or os.path.join(os.path.dirname(WORK), "tools", "wolfcamql-fast", FAST_EXE)
    return p if os.path.isfile(p) else ""


def ql_install(s):
    """Quake Live's install folder (holding baseq3/pak00.pk3, the maps and models WolfcamQL plays demos with): found from
    the demos folder (…/Quake Live/<SteamID>/baseq3/demos), else in the Steam libraries. "" if not found."""
    d = s.get("demo_dir") or ""
    for _ in range(4):
        d = os.path.dirname(d)
        if d and os.path.isfile(os.path.join(d, "baseq3", "pak00.pk3")): return d
    try:
        import setup_tools
        for d in setup_tools.quakelive_dirs():
            if os.path.isfile(os.path.join(d, "baseq3", "pak00.pk3")): return d
    except Exception: pass
    return ""


def linux_args(ql):
    """Linux: where Quake Live is, so WolfcamQL finds the demo's Steam Workshop items in Steam's own folder (Windows
    finds it through the registry). Only settable at startup, so on the command line."""
    return ["+set", "fs_quakelivedir", os.path.join(ql, "baseq3")] if ql and not WIN else []


# Linux: never fetch Workshop items (WolfcamQL would run steamcmd, and crashes when that fails); ones Steam has are used
LINUX_SETS = [] if WIN else [("cl_downloadWorkshops", "0")]


def watch_home():
    """WolfcamQL-Fast's home for watching and previews on Linux, apart from renders' (a render may be running)."""
    return render_home() + "-watch"


FAST_AUDIO_KBPS = 256       # WolfcamQL-Fast's AAC audio rate (it muxes the audio itself)
_NO_LINK = (".log", ".pid", ".tmp")


def _fresh_configs(user_home, home):
    """Fresh copies of the user's configs (top of wolfcam-ql) in a render home; returns its wolfcam-ql folder."""
    wqd = os.path.join(home, "wolfcam-ql"); user_wqd = os.path.join(user_home, "wolfcam-ql") if user_home else ""
    for d in ("demos", "videos"): os.makedirs(os.path.join(wqd, d), exist_ok=True)
    for f in os.listdir(wqd):
        if f.lower().endswith(".cfg"): os.remove(os.path.join(wqd, f))
    if user_wqd and os.path.isdir(user_wqd):
        for f in os.listdir(user_wqd):
            p = os.path.join(user_wqd, f)
            if f.lower().endswith(".cfg") and os.path.isfile(p) and ".before-highlights" not in f: shutil.copy2(p, os.path.join(wqd, f))
    return wqd


def sync_home(user_home, install):
    """Fresh copies of the user's configs in the render home before every launch (a render's settings never carry
    over to the next clip). If their home isn't the install folder WolfcamQL reads anyway, their other files there
    (custom paks, HUDs, sounds) are hard-linked in: read-only for WolfcamQL, nothing is written to them."""
    home = render_home(); wqd = _fresh_configs(user_home, home)
    if os.path.normcase(os.path.abspath(user_home)) == os.path.normcase(os.path.abspath(install)): return home, wqd
    _link_files(user_home, home)
    return home, wqd


def sync_fast_home(user_home, install, fast_dir, ql_dir="", home=None):
    """The WolfcamQL-Fast render home: the user's configs, then their WolfcamQL files (Quake Live's paks in baseq3,
    custom paks, HUDs, sounds) hard-linked in from their home and install folder. Files WolfcamQL-Fast ships itself
    and the old version's game DLLs are left out: mixed with its own they'd break it. The user's files are only read.
    Without Quake Live's paks among them (always on Linux, which has no stock WolfcamQL), Quake Live's own paks are
    linked in from its install folder (ql_dir)."""
    home = home or fast_home(); wqd = _fresh_configs(user_home, home)
    def skip(sub, rel):
        return rel.lower().endswith((".dll", ".so", ".dylib")) or os.path.exists(os.path.join(fast_dir, sub, rel))
    seen = set()
    for src in (user_home, install):
        if not src: continue
        key = os.path.normcase(os.path.abspath(src))
        if key not in seen: seen.add(key); _link_files(src, home, skip)
    if ql_dir and not any(src and os.path.isfile(os.path.join(src, "baseq3", "pak00.pk3")) for src in (user_home, install)):
        _link_files(ql_dir, home, lambda sub, rel: sub != "baseq3" or not rel.lower().endswith(".pk3") or os.sep in rel)
    return home, wqd


def _link_files(src_home, home, skip=None):
    """Hard-links src_home's wolfcam-ql and baseq3 files into home (configs are copied), apart from demos, videos,
    screenshots, its top-level configs (_fresh_configs copies those) and any skip(sub, relative path) refuses."""
    for sub in ("wolfcam-ql", "baseq3"):
        src = os.path.join(src_home, sub)
        for root, dirs, files in os.walk(src):
            rel = os.path.relpath(root, src)
            if rel == ".": dirs[:] = [d for d in dirs if d.lower() not in ("demos", "videos", "screenshots")]
            for f in files:
                low = f.lower()
                if (rel == "." and sub == "wolfcam-ql" and low.endswith(".cfg")) or low.endswith(_NO_LINK) or ".before-highlights" in low: continue
                if skip and skip(sub, os.path.normpath(os.path.join(rel, f))): continue
                s, d = os.path.join(root, f), os.path.join(home, sub, rel, f)
                try:
                    if os.path.lexists(d):            # (also a link whose file is gone: replaced)
                        if os.path.exists(d) and os.path.getsize(d) == os.path.getsize(s) and int(os.path.getmtime(d)) == int(os.path.getmtime(s)): continue
                        os.remove(d)
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    if low.endswith(".cfg"): shutil.copy2(s, d)            # text WolfcamQL could write: a copy, never a link
                    else:
                        try: os.link(s, d)
                        except OSError:            # another drive: Linux links to it; Windows copies what's small
                            if not WIN: os.symlink(s, d)
                            elif os.path.getsize(s) < 64_000_000: shutil.copy2(s, d)
                except OSError: pass


def user_hook(wqd):
    """The user's own cgamepostinit.cfg, which a render runs before its own commands (not a hook an older version
    left behind)."""
    if not wqd: return ""
    for p in (os.path.join(wqd, "cgamepostinit.cfg.before-highlights"), os.path.join(wqd, "cgamepostinit.cfg")):
        if os.path.exists(p) and not os.path.exists(os.path.join(wqd, "cgamepostinit.cfg.before-highlights.none")):
            try: text = open(p, encoding="utf-8", errors="replace").read().rstrip("\n")
            except OSError: return ""
            return "" if _ours(text) else text
    return ""


# settings a render or preview sets on WolfcamQL's command line (launch, record, LOOKS): WolfcamQL saves them into
# q3config.cfg when it quits, so these are what a leftover backup is used to put back
RENDER_CVARS = {"r_mode", "r_customwidth", "r_customheight", "r_fullscreen", "cg_drawfps", "cg_drawspeed", "s_sdlspeed",
                "cl_aviframerate", "cl_avicodec", "cl_aviallowlargefiles", "r_usefbo", "r_fboantialias",
                "r_visiblewindowwidth", "r_visiblewindowheight", "mme_blurframes", "mme_bluroverlap", "cg_fov"} | \
               {v.lower() for look in LOOKS.values() for k, v in zip(look, look[1:]) if k == "+set"}
_SETA = re.compile(r'^\s*seta?\s+(\S+)', re.I)
_BIND = re.compile(r'^\s*bind\s+(\S+)', re.I)


def _ours(hook_text):
    """True if a cgamepostinit.cfg is one a render or preview wrote (it ends by quitting at a set time)."""
    lines = [l.strip() for l in hook_text.splitlines() if l.strip()]
    return bool(lines) and (re.match(r"^at \d+ quit$", lines[-1]) is not None or any("hl_tmp" in l for l in lines))


def repair_cfg(wqd):
    """A backup left by a render or preview of an older version (0.10.8 and before swapped the user's files) that never
    finished (the app closed or crashed mid-clip). Copying it back
    whole would undo everything changed in WolfcamQL since, so put back only what a render changes: its own
    settings, and the key binds if a render's unbindall wiped them; keep the rest of the current files. Returns the
    names of the files repaired."""
    done = []
    q3 = os.path.join(wqd, "q3config.cfg"); qb = q3 + ".before-highlights"
    if os.path.exists(qb + ".none"):
        os.remove(qb + ".none"); done.append("q3config.cfg")       # there was none before: keep the one there now
    elif os.path.exists(qb):
        if os.path.exists(q3):
            old = open(qb, encoding="utf-8", errors="replace").read().splitlines()
            cur = open(q3, encoding="utf-8", errors="replace").read().splitlines()
            ocv = {m.group(1).lower(): l for l in old if (m := _SETA.match(l))}
            obinds = [l for l in old if _BIND.match(l)]
            nbinds = sum(1 for l in cur if _BIND.match(l))
            take_binds = nbinds < len(obinds) / 2                       # a render's unbindall left (almost) none
            out, seen = [], set()
            for l in cur:
                m = _SETA.match(l)
                if m and m.group(1).lower() in RENDER_CVARS:
                    k = m.group(1).lower(); seen.add(k)
                    if k in ocv: out.append(ocv[k])
                    continue                                            # not in the old file: drop it
                if take_binds and (_BIND.match(l) or l.strip().lower() == "unbindall"): continue
                out.append(l)
            out += [ocv[k] for k in sorted(RENDER_CVARS & set(ocv) - seen)]
            if take_binds: out = ["unbindall"] + obinds + out
            with open(q3, "w", encoding="utf-8", newline="\n") as fh: fh.write("\n".join(out) + "\n")
        else: shutil.copy2(qb, q3)
        os.remove(qb); done.append("q3config.cfg")
    hk = os.path.join(wqd, "cgamepostinit.cfg"); hb = hk + ".before-highlights"
    if os.path.exists(hb) or os.path.exists(hb + ".none"):
        cur = open(hk, encoding="utf-8", errors="replace").read() if os.path.exists(hk) else ""
        if os.path.exists(hk) and _ours(cur):                           # still ours: the user's own back (or none)
            if os.path.exists(hb): shutil.copy2(hb, hk)
            else: os.remove(hk)
        for p in (hb, hb + ".none"):
            if os.path.exists(p): os.remove(p)
        done.append("cgamepostinit.cfg")
    return done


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


def openal_driver(fdir):
    """OpenAL for WolfcamQL-Fast: its own copy (Windows: OpenAL64.dll; Linux: the bundled libopenal.so.1, by full path
    so the system's, if any, isn't picked instead), else the system's by name."""
    name = "OpenAL64.dll" if WIN else "libopenal.so.1"
    return name if WIN or not os.path.isfile(os.path.join(fdir, name)) else os.path.join(fdir, name)


def watch_fast(settings, src, hook=(), sets=()):
    """Linux: plays a demo in a 1280x720 WolfcamQL-Fast window, in its own watch home (a render may be running in
    its). hook: commands once the demo loads; sets: [(cvar, value)] for its autoexec.cfg. It quits when the demo ends.
    Returns the process."""
    exe = fast_wolfcam(settings)
    if not exe: raise RuntimeError("WolfcamQL-Fast isn't installed: download it in Settings → Tools.")
    ql = ql_install(settings)
    if not ql: raise RuntimeError("Quake Live's game files weren't found (baseq3/pak00.pk3 in its Steam folder). Is Quake Live installed?")
    fdir = os.path.dirname(exe)
    home, wqd = sync_fast_home("", "", fdir, ql, home=watch_home())
    demos = os.path.join(wqd, "demos")
    for f in os.listdir(demos):                          # earlier copies, unless one is still open
        if f.startswith("qlh_watch"):
            try: os.remove(os.path.join(demos, f))
            except OSError: pass
    name = f"qlh_watch_{int(time.time())}"
    shutil.copy2(src, os.path.join(demos, name + os.path.splitext(src)[1]))
    if hook:
        with open(os.path.join(wqd, "cgamepostinit.cfg"), "w") as fh: fh.write("\n".join(hook) + "\n")
    pid = os.path.join(wqd, "wolfcamql.pid")
    if os.path.exists(pid): os.remove(pid)
    render_cfg(wqd, [("r_mode", "-1"), ("r_customwidth", "1280"), ("r_customheight", "720"), ("r_fullscreen", "0"),
                     ("cg_drawFPS", "0"), ("cg_drawSpeed", "0"), ("s_alDriver", openal_driver(fdir)), *LINUX_SETS, *sets])
    return subprocess.Popen([exe, "+set", "fs_basepath", fdir, "+set", "fs_homepath", home, *linux_args(ql),
                             "+set", "nextdemo", "quit", "+demo", name], cwd=fdir)


def watch(settings, src):
    """Opens a demo in WolfcamQL to watch, with the user's own settings and look (nothing is overridden or recorded)."""
    if not WIN: watch_fast(settings, src); return
    exe = settings.get("wolfcam_exe") or ""
    if not os.path.isfile(exe): raise RuntimeError("WolfcamQL isn't set up. Add it in Settings → Tools, or run setup again.")
    wq = os.path.dirname(exe); home = wolfcam_home(exe); wqd = os.path.join(home, "wolfcam-ql"); demos = os.path.join(wqd, "demos")
    os.makedirs(demos, exist_ok=True)
    for f in os.listdir(demos):                          # earlier copies, unless WolfcamQL still has one open
        if f.startswith("qlh_watch"):
            try: os.remove(os.path.join(demos, f))
            except OSError: pass
    name = f"qlh_watch_{int(time.time())}"
    shutil.copy2(src, os.path.join(demos, name + os.path.splitext(src)[1]))
    repair_cfg(wqd)                                      # an older version's leftover render hook would record and quit
    pid = os.path.join(wqd, "wolfcamql.pid")
    if os.path.exists(pid): os.remove(pid)
    wwx = wolf_whisperer(exe)
    if settings.get("watch_ww") and wwx:
        demo = name + os.path.splitext(src)[1]
        if wolf_whisperer_running():                     # a second copy only hands over .dm_73 demos: tell the open one
            with open(os.path.join(wqd, "newdemo.txt"), "w") as fh: fh.write(demo)
        else:
            subprocess.Popen([wwx, os.path.join(demos, demo)], cwd=os.path.dirname(wwx))
        return
    ww = own_configs(wqd)
    # nextdemo runs when the demo ends: quit, so the window closes by itself (a temporary setting, never saved)
    p = subprocess.Popen([exe, "+set", "fs_homepath", home, *ww, "+set", "nextdemo", "quit", "+demo", name], cwd=wq, **show_normal())
    threading.Thread(target=bring_to_front, args=(p,), daemon=True).start()


def wolf_whisperer(exe):
    """WolfWhisperer.exe if this WolfcamQL is the one inside a Wolf Whisperer install (it sits a folder up), else None."""
    p = os.path.join(os.path.dirname(os.path.dirname(exe or "")), "WolfWhisperer.exe")
    return p if exe and os.path.isfile(p) and os.path.isfile(os.path.join(os.path.dirname(exe), "wolfcam-ql", "defaultwolfwhisperer.cfg")) else None


def wolf_whisperer_running():
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq WolfWhisperer.exe", "/NH"], capture_output=True, text=True,
                             creationflags=NO_WINDOW, timeout=10).stdout
        return "wolfwhisperer.exe" in out.lower()
    except (OSError, subprocess.SubprocessError): return False


def show_normal():
    """Popen keyword arguments that make a program's first window open normally (not minimized or hidden), whatever
    state this app itself was started in. Windows only; {} elsewhere."""
    if not WIN: return {}
    si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW; si.wShowWindow = 1   # SW_SHOWNORMAL
    return {"startupinfo": si}


def bring_to_front(proc, seconds=60):
    """Windows won't let a background program put a new window in front, so WolfcamQL can open behind the app or
    minimized, and it may make its window again while the demo loads. For as long as WolfcamQL runs (up to seconds),
    bring each new window of it to the front and restore it whenever it's minimized. Once it has been in front, a
    window you switch away from yourself is left where it is."""
    try:
        import ctypes, ctypes.wintypes as W
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        u.GetForegroundWindow.restype = W.HWND
        u.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        for fn in (u.IsWindowVisible, u.IsIconic, u.SetForegroundWindow, u.BringWindowToTop): fn.argtypes = [W.HWND]
        u.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
        u.AttachThreadInput.argtypes = [W.DWORD, W.DWORD, W.BOOL]
        u.SwitchToThisWindow.argtypes = [W.HWND, W.BOOL]
        u.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        TOP, NOTOP, FLAGS = W.HWND(-1), W.HWND(-2), 0x0001 | 0x0002 | 0x0040   # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
        def window():
            found = []
            @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
            def each(h, _):
                pid = W.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                if pid.value == proc.pid and u.IsWindowVisible(h): found.append(h); return False
                return True
            u.EnumWindows(each, 0)
            return found[0] if found else None
        def front(h):
            if u.IsIconic(h): u.ShowWindow(h, 9)                       # SW_RESTORE
            fg = u.GetForegroundWindow()
            mine = k.GetCurrentThreadId(); theirs = u.GetWindowThreadProcessId(fg, None) if fg else 0
            attached = bool(theirs and theirs != mine and u.AttachThreadInput(mine, theirs, True))
            try: u.BringWindowToTop(h); u.SetForegroundWindow(h)
            finally:
                if attached: u.AttachThreadInput(mine, theirs, False)
            if u.GetForegroundWindow() != h:                           # refused: the other way, and at least on top
                u.SwitchToThisWindow(h, True)
                u.SetWindowPos(h, TOP, 0, 0, 0, 0, FLAGS); u.SetWindowPos(h, NOTOP, 0, 0, 0, 0, FLAGS)
        last, settled, t0 = None, 0, time.time()       # settled: polls in a row this window has been in front
        while proc.poll() is None and time.time() - t0 < seconds:
            time.sleep(0.5)
            h = window()
            if not h: continue
            if h != last: last, settled = h, 0                         # a new window (WolfcamQL made it again)
            if u.GetForegroundWindow() == h and not u.IsIconic(h): settled += 1; continue
            if u.IsIconic(h) or settled < 6: front(h)                  # minimized, or not yet shown in front for 3 s
    except Exception:
        pass


class Renderer:
    def __init__(self, settings, log):
        self.s, self.log = settings, log
        exe = settings.get("wolfcam_exe") or ""
        have = bool(exe) and os.path.isfile(exe)           # Linux has none: WolfcamQL-Fast and Quake Live's own paks
        self.wq = os.path.dirname(exe) if have else ""                      # install folder (the program, game data)
        self.user_home = wolfcam_home(exe) if have else ""                  # the user's configs: only read
        self.user_wqd = os.path.join(self.user_home, "wolfcam-ql") if have else ""
        self.ql = ql_install(settings)                                      # Quake Live's paks, when WolfcamQL lacks them
        self.home = render_home()                                           # renders' own: configs, demos, videos
        self.wqd = os.path.join(self.home, "wolfcam-ql")
        self.on_pct = None                  # called with 0..1 as WolfcamQL-Fast gets through a clip

    def cut(self, m, folder, out_path):
        start, end = clip_window(m, self.s)
        with engine._lock:
            u = engine.udt(self.s["udt_dll"])
            u.udtCreateContext.restype = C.c_void_p
            ctx = C.c_void_p(u.udtCreateContext())
            arr = (Cut * 1)(Cut(out_path.encode("utf-8"), None, start, end, m["gs"], 0))
            pa = ParseArg(OutputFolderPath=os.path.dirname(out_path).encode("utf-8"))
            rc = u.udtCutDemoFileByTime(ctx, C.byref(pa), C.byref(CutByTimeArg(arr, None, 1, 0)),
                                        os.path.join(folder, os.path.basename(m["demo"])).encode("utf-8"))
            u.udtDestroyContext(ctx)
        return rc == 0 and os.path.isfile(out_path), (end - start) / 1000, end

    def launch(self, demo_name, hook, w, h, extra=(), front=False):
        """Starts WolfcamQL windowed on a demo in its demos folder; hook = commands run once the demo loads."""
        sync_home(self.user_home, self.wq)
        own = user_hook(self.user_wqd)                # the user's own post-load settings run first, then ours
        with open(os.path.join(self.wqd, "cgamepostinit.cfg"), "w") as fh:
            fh.write((own + "\n" if own else "") + "\n".join(hook) + "\n")
        pid = os.path.join(self.wqd, "wolfcamql.pid")      # left by a force-close -> "Abnormal Exit" prompt
        if os.path.exists(pid): os.remove(pid)
        ww = own_configs(self.user_wqd)
        render_cfg(self.wqd, plus_sets(["+set", "r_mode", "-1", "+set", "r_customwidth", str(w), "+set", "r_customheight", str(h),
                "+set", "r_fullscreen", "0", "+set", "cg_drawFPS", "0", "+set", "cg_drawSpeed", "0",
                "+set", "s_sdlSpeed", "44100", *look_args(self.s), *extra]))
        # own_configs re-runs autoexec.cfg after Wolf Whisperer's config, so these settings still come last
        ww = ww if "autoexec.cfg" in ww else ww + ("+exec", "autoexec.cfg")
        args = [self.s["wolfcam_exe"], "+set", "fs_homepath", self.home, *ww, "+demo", demo_name]
        return subprocess.Popen(args, cwd=self.wq, creationflags=BELOW_NORMAL, **(show_normal() if front else {}))

    def cleanup_wolfcam(self, clip=None):
        fwqd = os.path.join(fast_home(), "wolfcam-ql")
        for p in (os.path.join(self.wqd, "wolfcamql.pid"), os.path.join(fwqd, "wolfcamql.pid")):
            if os.path.exists(p): os.remove(p)
        if clip:
            for p in (clip, os.path.join(self.wqd, "demos", os.path.basename(clip)), os.path.join(fwqd, "demos", os.path.basename(clip))):
                if os.path.exists(p): os.remove(p)

    def record(self, demo_name, clip_end_ms, clip_s, cancel):
        vdir = os.path.join(self.wqd, "videos")
        os.makedirs(vdir, exist_ok=True)              # a fresh WolfcamQL has no videos folder until it records
        for f in os.listdir(vdir):
            if f.startswith("hl_tmp"): os.remove(os.path.join(vdir, f))
        (w, h), _ = capture_sizes(self.s)
        codec = self.s.get("capture_codec", "huffyuv")      # "uncompressed": raw frames, no CPU work per frame, 2x the disk
        need = w * h * 3 * self.s["fps"] * (clip_s + 2) // (1 if codec == "uncompressed" else 2) + 2_000_000_000
        free = shutil.disk_usage(vdir).free
        if free < need:
            raise RuntimeError(f"Not enough free disk space for the capture: {free / 1e9:.1f} GB free on the drive with "
                               f"the app's data folder, about {need / 1e9:.0f} GB needed. Free some space and render again.")
        (w, h), _ = capture_sizes(self.s)
        blur = int(self.s.get("blur", 0) or 0)
        # unbindall: keys pressed while the window is recording (alt-tab, typing elsewhere) can't show menus or info
        # screens in the video. Binds come back with the user's q3config.cfg when the render ends.
        p = self.launch(demo_name, ["unbindall", "video avi name hl_tmp", f"at {clip_end_ms - 120} stopvideo", f"at {clip_end_ms - 60} quit"],
                        w, h, ("+set", "cl_aviFrameRate", str(self.s["fps"]), "+set", "cl_aviCodec", codec,
                               "+set", "cl_aviAllowLargeFiles", "1", "+set", "r_useFbo", "1",
                               "+set", "r_fboAntiAlias", str(self.s.get("aa", 4)),
                               "+set", "r_visibleWindowWidth", "1280", "+set", "r_visibleWindowHeight", "720",
                               "+set", "mme_blurFrames", str(blur), "+set", "mme_blurOverlap", "0"),
                        front=bool(self.s.get("render_front")))
        if self.s.get("render_front"):          # the render window's "Show WolfcamQL while it records"
            threading.Thread(target=bring_to_front, args=(p,), daemon=True).start()
        last, still, t0 = -1, 0, time.time()
        frame_s = w * h * 3 * self.s["fps"]          # raw size per second: an upper bound now that capture is HuffYUV
        limit = 120 + clip_s * 6 * max(1, blur) * (2 if w > 1920 else 1)   # generous: blur renders `blur` frames per frame
        # WolfcamQL stops the video and quits by itself at the clip's end (the hook above); these only catch a hang.
        # A capture that stops growing for a while isn't proof of one: a long clip at 1440p is several GB, and Windows
        # can hold WolfcamQL's writes for seconds while it catches up on the disk (4 s here cut long clips short).
        stall = 30 + 4 * blur
        while p.poll() is None:
            time.sleep(1)
            size = sum(os.path.getsize(os.path.join(vdir, f)) for f in os.listdir(vdir) if f.startswith("hl_tmp") and f.endswith(".avi"))
            still = still + 1 if size and size == last else 0
            last = size
            why = ("cancelled" if cancel() else f"the capture stopped growing for {still} s" if still >= stall
                   else "the capture is longer than the clip" if size / frame_s > clip_s + 2
                   else f"it ran over {limit:.0f} s" if time.time() - t0 > limit else "")
            if why:
                if why != "cancelled":
                    self.log(f"Stopped WolfcamQL {time.time() - t0:.0f} s into recording a {clip_s:.0f} s clip: {why} "
                             f"({size / 1e9:.1f} GB captured).")
                p.kill(); p.wait(); break
        pid = os.path.join(self.wqd, "wolfcamql.pid")
        if os.path.exists(pid): os.remove(pid)
        avis = sorted(f for f in os.listdir(vdir) if f.startswith("hl_tmp") and f.endswith(".avi"))
        return [os.path.join(vdir, a) for a in avis]

    def record_fast(self, exe, demo_name, clip_end_ms, clip_s, cancel, clip=None):
        """Renders the clip with WolfcamQL-Fast: no window (unless "Show WolfcamQL while it records"), frames piped into
        FFmpeg as they're drawn, 48 kHz audio muxed in at the end. Returns (finished mp4 or None, why it failed)."""
        fdir = os.path.dirname(exe)
        if getattr(self, "_fast_synced", None) == fdir:        # linked earlier in this batch: only fresh configs
            home = fast_home(); wqd = _fresh_configs(self.user_home, home)
        else:
            home, wqd = sync_fast_home(self.user_home, self.wq, fdir, self.ql); self._fast_synced = fdir
        shutil.copy2(clip or os.path.join(self.wqd, "demos", demo_name + ".dm_91"), os.path.join(wqd, "demos", demo_name + ".dm_91"))
        vdir = os.path.join(wqd, "videos")
        for f in os.listdir(vdir):
            if f.startswith("hl_tmp"): os.remove(os.path.join(vdir, f))
        own = user_hook(self.user_wqd)
        with open(os.path.join(wqd, "cgamepostinit.cfg"), "w") as fh:
            fh.write((own + "\n" if own else "") + "\n".join(
                ["unbindall", "video pipe name hl_tmp", f"at {clip_end_ms - 120} stopvideo", f"at {clip_end_ms - 60} quit"]) + "\n")
        pid = os.path.join(wqd, "wolfcamql.pid")
        if os.path.exists(pid): os.remove(pid)
        (w, h), out = capture_sizes(self.s)
        blur = int(self.s.get("blur", 0) or 0)
        kbps, qp = 0, crf(self.s)
        if self.two_pass():
            # Discord with x264: a near-lossless video first (GPU when there is one), then x264's two passes from it
            # in finish_fast. Single-pass straight from the game looked worse (SSIM 0.904 vs 0.915 at 8 MB).
            enc, qp = gpu_encoder(self.s["ffmpeg_exe"]), QUALITY_CRF["editing"]
        else:
            enc = gpu_encoder(self.s["ffmpeg_exe"]) if use_gpu(self.s) else None
            if use_gpu(self.s) and not enc and self.s.get("encoder") == "gpu":
                self.log("No GPU encoder works on this PC; encoding with x264 instead.")
            note = gpu_note(self.s["ffmpeg_exe"]) if use_gpu(self.s) and not enc else ""
            if note and not getattr(self, "_noted", False): self._noted = True; self.log(note)
            if enc == "h264_vulkan" and self.s.get("quality") == "discord":
                enc = None                             # (Vulkan's bitrate mode failed in tests: x264 keeps it under the cap)
            if self.s.get("quality") == "discord":      # GPU chosen for Discord: a bitrate under the cap (95% of it)
                cap_bits = float(self.s.get("discord_mb", 20)) * 1e6 * 8 * 0.95
                kbps = max(500, min(40000, int(cap_bits / clip_s / 1000 - FAST_AUDIO_KBPS)))
        ff = self.s["ffmpeg_exe"]; pipe_enc, ffpath, env = enc or "libx264", ff, None
        if enc and enc not in PIPE_ENCODERS:     # VAAPI: the pipe's x264 command, rewritten for the GPU by the wrapper
            pipe_enc, ffpath = "libx264", vaapi_ffmpeg()
            env = dict(os.environ, QLH_FFMPEG=ff, QLH_GPU_ENC=enc, QLH_VAAPI_DEVICE=_gpu_found.get((ff, "dev"), ""))
        front = bool(self.s.get("render_front"))
        # nextdemo quit: finishing the video takes a moment, long enough for the demo's last frames to run out, so
        # "at ... quit" can be skipped; the demo ending quits instead of leaving WolfcamQL in its (hidden) menu.
        sets = plus_sets(["+set", "logfile", "1", "+set", "nextdemo", "quit",
                "+set", "r_mode", "-1", "+set", "r_customwidth", str(w), "+set", "r_customheight", str(h),
                "+set", "r_fullscreen", "0", "+set", "cg_drawFPS", "0", "+set", "cg_drawSpeed", "0",
                *look_args(self.s),
                "+set", "r_headless", "0" if front else "1", "+set", "cl_demoFastLoad", "1",
                "+set", "r_visibleWindowWidth", "1280", "+set", "r_visibleWindowHeight", "720",
                "+set", "s_useOpenAL", "1", "+set", "s_alDriver", openal_driver(os.path.dirname(exe)),
                "+set", "s_alLoopback", "1", "+set", "s_alLoopbackRate", "48000",
                "+set", "cl_aviFrameRate", str(self.s["fps"]), "+set", "r_useFbo", "1",
                "+set", "r_fboAntiAlias", str(self.s.get("aa", 4)),
                "+set", "cl_ffmpegPath", ffpath, "+set", "cl_pipeEncoder", pipe_enc,
                "+set", "cl_pipeQp", str(qp + gpu_qp_offset(enc)), "+set", "cl_pipeBitrateKbps", str(kbps),
                "+set", "cl_pipeScale", f"{out[0]}x{out[1]}" if out != (w, h) else "",
                "+set", "mme_blurFrames", str(blur), "+set", "mme_blurOverlap", "0"]) + LINUX_SETS
        render_cfg(wqd, sets)
        ww = own_configs(self.user_wqd)
        ww = ww if "autoexec.cfg" in ww else ww + ("+exec", "autoexec.cfg")
        # only what has to be on the command line (where to find files) plus the configs and the demo: 5-7 "+" commands
        args = [exe, "+set", "fs_basepath", fdir, "+set", "fs_homepath", home, *linux_args(self.ql), *ww, "+demo", demo_name]
        p = subprocess.Popen(args, cwd=fdir, creationflags=BELOW_NORMAL, env=env)
        plat.lower_child_priority(p.pid)
        if front: threading.Thread(target=bring_to_front, args=(p,), daemon=True).start()
        # Only a hang is caught here: the files it writes (video so far, audio so far) stop growing, the audio runs
        # past the clip, or it runs far longer than it should.
        limit = 120 + clip_s * 6 * max(1, blur) * (2 if w > 1920 else 1)
        stall, last, still, t0, why, started = 30 + 4 * blur, -1, 0, time.time(), "", False
        wav = os.path.join(vdir, "hl_tmp.audio.wav")
        tick = 0
        while p.poll() is None:
            time.sleep(0.25); tick += 1
            if tick % 4: continue                  # the checks below count seconds
            try: size = sum(os.path.getsize(os.path.join(vdir, f)) for f in os.listdir(vdir) if f.startswith("hl_tmp"))
            except OSError: continue
            still = still + 1 if size and size == last else 0
            last = size
            try: audio_s = os.path.getsize(wav) / (48000 * 4)
            except OSError: audio_s = 0          # not written yet, or renamed as it finishes
            if self.on_pct and clip_s: self.on_pct(audio_s / clip_s)
            started = started or bool(size)
            why = ("cancelled" if cancel() else f"its output stopped growing for {still} s" if still >= stall
                   else f"it wrote nothing in {time.time() - t0:.0f} s (it normally starts within 15 s)" if not started and time.time() - t0 > 60 + 4 * blur
                   else "it ran past the clip's end" if audio_s > clip_s + 5
                   else f"it ran over {limit:.0f} s" if time.time() - t0 > limit else "")
            if why:
                p.kill(); p.wait(); break
        try: os.remove(pid)
        except OSError: pass
        final = os.path.join(vdir, "hl_tmp.mp4")
        if not why and os.path.isfile(final) and os.path.getsize(final) > 0: return final, ""
        if not why:
            why = f"it exited with code {p.returncode} and no video"
            flog = os.path.join(vdir, "hl_tmp.ffmpeg.log")
            try:
                with open(flog, encoding="utf-8", errors="replace") as fh: tail = fh.read().strip()[-200:]
                if tail: why += "; FFmpeg: " + tail
            except OSError: pass
        return None, why

    def two_pass(self):
        """Discord quality encoded with x264 (the encoder setting's auto or CPU): two passes to the size cap."""
        return self.s.get("quality") == "discord" and not use_gpu(self.s)

    def finish_fast(self, mp4, clip_s, out_path, mid_, cancel):
        """Moves WolfcamQL-Fast's video into place. For Discord with x264, and for a GPU Discord video that came out
        over the size cap, x264's two passes make the final video from it."""
        cap = float(self.s.get("discord_mb", 20)) * 1e6
        over = self.s.get("quality") == "discord" and os.path.getsize(mp4) > cap
        if self.two_pass() or over:
            if over and not self.two_pass():
                self.log(f"{os.path.basename(out_path)} came out at {os.path.getsize(mp4) / 1e6:.1f} MB, over the "
                         f"{cap / 1e6:.0f} MB cap: encoding it again with x264 to fit.")
            s0 = self.s
            try:     # x264's two passes (encoder "cpu"), at the video's own size: it is already scaled
                self.s = dict(s0, encoder="cpu", render_res="1080" if s0.get("render_res") == "1440to1080" else s0.get("render_res"))
                ok = self.encode([mp4], clip_s, out_path, mid_, cancel=cancel, fast_src=True)
            finally:
                self.s = s0
            os.remove(mp4)
            self.encoder_used = "x264, WolfcamQL-Fast"
            return ok
        e = gpu_encoder(self.s["ffmpeg_exe"]) if use_gpu(self.s) else None
        if e == "h264_vulkan" and self.s.get("quality") == "discord": e = None     # (x264 made it: see record_fast)
        self.encoder_used = (f"{gpu_label(self.s['ffmpeg_exe'], e)} GPU" if e else "x264") + ", WolfcamQL-Fast"
        shutil.move(mp4, out_path)
        return True

    def preview(self, m, folder):
        """Cuts the clip and plays it in a 1280x720 WolfcamQL window (no recording); it closes at the clip's end.
        Returns (Popen, clip path) or (None, error)."""
        work = WORK; os.makedirs(work, exist_ok=True)
        clip = os.path.join(work, f"pv_{m['id']}.dm_91")
        ok, clip_s, end = self.cut(m, folder, clip)
        if not ok: return None, "Could not cut the demo."
        if not WIN:
            try: return watch_fast(self.s, clip, [f"at {end - 60} quit"], plus_sets(list(look_args(self.s)))), clip
            except RuntimeError as e: return None, str(e)
        os.makedirs(os.path.join(self.wqd, "demos"), exist_ok=True)
        shutil.copy2(clip, os.path.join(self.wqd, "demos", os.path.basename(clip)))
        p = self.launch(os.path.basename(clip)[:-6], [f"at {end - 60} quit"], 1280, 720, front=True)
        threading.Thread(target=bring_to_front, args=(p,), daemon=True).start()     # it's for watching: show it
        return p, clip

    def _run_ffmpeg(self, cmd, cancel=None):
        """Runs FFmpeg with cancel polling and timeout, capturing stderr via a temp file (avoids pipe deadlocks)."""
        t0 = time.time()
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as errf:
            idle = getattr(self, "idle", False)      # the encode worker: the clip recording meanwhile comes first
            p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=errf, creationflags=NO_WINDOW | (plat.IDLE if idle else BELOW_NORMAL))
            plat.lower_child_priority(p.pid, idle)
            while p.poll() is None:
                if (cancel and cancel()) or time.time() - t0 > FFMPEG_TIMEOUT:
                    p.kill(); p.wait()
                    return -1, "cancelled" if (cancel and cancel()) else "timed out"
                time.sleep(0.1)
            errf.seek(0)
            return p.returncode, errf.read()

    def encode(self, avis, clip_s, mp4, mid_="", cancel=None, fast_src=False):
        """fast_src: the source is WolfcamQL-Fast's MP4 (constant frame rate, its AAC audio kept as it is)."""
        if isinstance(avis, str): avis = [avis]
        part = mp4 + ".part"
        cap, out = capture_sizes(self.s)
        scale = ["-vf", f"scale={out[0]}:{out[1]}:flags=lanczos"] if cap != out else []
        work = WORK; os.makedirs(work, exist_ok=True)
        concat_file = None
        if len(avis) == 1:
            in_args = ["-i", avis[0]]
        else:
            concat_file = os.path.join(work, f"concat_{mid_ or 'clip'}_{os.getpid()}.txt")
            with open(concat_file, "w", encoding="utf-8") as fh:
                for a in avis:
                    escaped = a.replace("\\", "/").replace("'", "'\\''")
                    fh.write(f"file '{escaped}'\n")
            in_args = ["-f", "concat", "-safe", "0", "-i", concat_file]
        src = [self.s["ffmpeg_exe"], "-hide_banner", "-loglevel", "error", "-y", *in_args, "-t", f"{clip_s:.2f}",
               *([] if fast_src else ["-r", str(self.s["fps"])]), *scale]
        head = src + ["-c:v", "libx264", "-preset", "medium"]    # "slow": 60% longer for SSIM +0.0003
        audio_kbps = FAST_AUDIO_KBPS if fast_src else AUDIO_KBPS
        tail = [*(["-c:a", "copy"] if fast_src else ["-c:a", "aac", "-ac", "2", "-b:a", f"{AUDIO_KBPS}k"]), "-movflags", "+faststart",
                "-metadata", f"comment=QL Highlights moment {mid_}", "-f", "mp4", part]
        discord = self.s.get("quality") == "discord"
        cap_bits = float(self.s.get("discord_mb", 20)) * 1e6 * 8 * 0.95
        v_kbps = max(500, min(40000, int(cap_bits / clip_s / 1000 - audio_kbps)))
        try:
            enc = gpu_encoder(self.s["ffmpeg_exe"]) if use_gpu(self.s) else None
            if enc not in PIPE_ENCODERS: enc = None          # (VAAPI is only wired into WolfcamQL-Fast's pipe)
            if use_gpu(self.s) and not enc and self.s.get("encoder") == "gpu":
                self.log("No GPU encoder works on this PC; encoding with x264 instead.")
            if enc:
                a = gpu_args(enc, kbps=v_kbps) if discord else gpu_args(enc, qp=crf(self.s) + GPU_QP_OFFSET)
                rc, err = self._run_ffmpeg(src + a + ["-pix_fmt", "nv12" if enc == "h264_qsv" else "yuv420p"] + tail, cancel)
                if rc == 0:
                    os.replace(part, mp4); self.encoder_used = GPU_ENCODERS[enc] + " GPU"; return True
                if cancel and cancel():
                    if os.path.exists(part): os.remove(part)
                    return False
                self.log(f"GPU encode ({GPU_ENCODERS[enc]}) failed, using x264: " + err.strip()[-200:])
                if os.path.exists(part): os.remove(part)
            self.encoder_used = "x264"
            tail = ["-pix_fmt", "yuv420p"] + tail
            if discord:
                # two-pass to a size: 95% of the cap (Discord may count binary MB), minus the audio. Preset "fast":
                # 17% quicker than "medium" for SSIM -0.001 (14 s clip, 20 MB: 15.7 s vs 18.8 s, 0.965 vs 0.966).
                head = src + ["-c:v", "libx264", "-preset", "fast"]
                pass_base = f"x264pass_{mid_ or 'clip'}_{os.getpid()}"
                log = os.path.join(work, pass_base)
                rate = ["-b:v", f"{v_kbps}k", "-maxrate", f"{int(v_kbps * 1.5)}k", "-bufsize", f"{v_kbps * 2}k", "-passlogfile", log]
                try:
                    rc, err = self._run_ffmpeg(head + rate + ["-pass", "1", "-an", "-f", "null", os.devnull], cancel)
                    if rc == 0:
                        rc, err = self._run_ffmpeg(head + rate + ["-pass", "2"] + tail, cancel)
                finally:
                    for f in os.listdir(work):
                        if f.startswith(pass_base):
                            try: os.remove(os.path.join(work, f))
                            except OSError: pass
            else:
                rc, err = self._run_ffmpeg(head + ["-crf", str(crf(self.s))] + tail, cancel)
            if rc == 0:
                os.replace(part, mp4); return True
            if os.path.exists(part): os.remove(part)
            if not (cancel and cancel()):
                self.log("ffmpeg: " + err.strip()[-300:])
            return False
        finally:
            if concat_file and os.path.exists(concat_file):
                try: os.remove(concat_file)
                except OSError: pass

    def _post(self, i, m, ok, clip, name, clip_s, s, progress, cancel, enc):
        """A clip's last steps once its video is made (or not): keep its demo, check its length, report it. Touches only
        this clip's own files, so the encode worker can run it while the next clip records. Returns 1 if it's done."""
        out_dir = s["output_dir"]
        if not ok and cancel():          # stopped mid-encode: the clip is stopped, not failed
            for p in (clip, os.path.join(self.wqd, "demos", os.path.basename(clip))):
                if os.path.exists(p): os.remove(p)
            return 0
        if ok and s.get("keep_demo_clips", True):   # the short demo, next to its video
            dd = os.path.join(out_dir, "demo-clips"); os.makedirs(dd, exist_ok=True)
            shutil.copy2(clip, os.path.join(dd, os.path.splitext(name)[0] + os.path.splitext(clip)[1]))
        for p in (clip, os.path.join(self.wqd, "demos", os.path.basename(clip))):
            if os.path.exists(p): os.remove(p)
        state = "done" if ok else "failed: encoding"
        if ok:      # the video ends at the clip's length unless the recording stopped early
            got = video_seconds(s["ffmpeg_exe"], os.path.join(out_dir, name))
            if got is not None and got < clip_s - SHORT_SLACK:
                state = f"failed: recording stopped early ({got:.0f} of {clip_s:.0f} s); the short video was kept"
                self.log(f"{name}: the recording stopped early, {got:.1f} of {clip_s:.1f} s. The short video was kept; "
                         "delete it and render again.")
                ok = False
        progress(i, m["id"], state, name if state == "done" or state.startswith("failed: recording") else "", enc)
        return int(bool(ok))

    def run(self, moments, folder, progress, cancel, video=None):
        """Renders each moment; calls progress(index, moment_id, state, file, encoder). video = {moment id: video
        settings} from the render window (look, resolution, quality, blur, Discord limit, frame rate), over Settings'.
        A clip that needs encoding after WolfcamQL-Fast (x264's two passes for Discord) is encoded by a worker while
        the next clip records; at most one more waits its turn, so finished recordings don't pile up."""
        import copy, queue
        if not WIN:
            ff = gpu_ffmpeg(self.s["ffmpeg_exe"])
            if ff != self.s["ffmpeg_exe"]:
                self.log(f"Encoding with {ff}: its GPU encoding works here, {self.s['ffmpeg_exe']}'s doesn't.")
                self.s = dict(self.s, ffmpeg_exe=ff)
        base = self.s
        out_dir = self.s["output_dir"]; os.makedirs(out_dir, exist_ok=True)
        os.makedirs(os.path.join(self.wqd, "demos"), exist_ok=True)     # nor, sometimes, a demos folder
        work = WORK; os.makedirs(work, exist_ok=True)
        taken, done, done_lock = set(), [0], threading.Lock()
        self._fast_synced = None
        jobs = queue.Queue(maxsize=1)

        def worker():
            while True:
                item = jobs.get()
                if item is None: jobs.task_done(); return
                try: encode_one(*item)
                finally: jobs.task_done()

        def encode_one(i, m, s, mp4, clip, name, clip_s):
            w = copy.copy(self); w.s = s; w.on_pct = None; w.idle = True; ok = False
            try:
                if not cancel(): ok = w.finish_fast(mp4, clip_s, os.path.join(s["output_dir"], name), m["id"], cancel)
            except Exception as e:
                self.log(f"{name}: encoding failed: {e}")
            finally:
                if os.path.exists(mp4): os.remove(mp4)
            try: n = self._post(i, m, ok, clip, name, clip_s, s, progress, cancel, getattr(w, "encoder_used", ""))
            except Exception as e:
                self.log(f"{name}: {e}"); n = 0
            with done_lock: done[0] += n
        th = threading.Thread(target=worker, daemon=True); th.start()

        def clear_tmp():
            for vd in (os.path.join(self.wqd, "videos"), os.path.join(fast_home(), "wolfcam-ql", "videos")):
                for a in (os.listdir(vd) if os.path.isdir(vd) else ()):
                    if a.startswith("hl_tmp"):
                        try: os.remove(os.path.join(vd, a))
                        except OSError: pass
        try:
            for i, m in enumerate(moments):
                if cancel(): break
                self.s = dict(base, **{k: v for k, v in (video or {}).get(m["id"], {}).items() if k != "preset"})
                progress(i, m["id"], "cutting", "")
                clip = os.path.join(work, f"hl_{m['id']}.dm_91")
                ok, clip_s, end = self.cut(m, folder, clip)
                if not ok:
                    progress(i, m["id"], "failed: could not cut the demo", ""); continue
                progress(i, m["id"], "recording", "")
                name = file_name(m, out_dir, taken)
                ok, fast = None, fast_wolfcam(self.s)
                if fast:
                    mp4, why = self.record_fast(fast, os.path.basename(clip)[:-6], end, clip_s, cancel, clip=clip)
                    fdemo = os.path.join(fast_home(), "wolfcam-ql", "demos", os.path.basename(clip))
                    if os.path.exists(fdemo): os.remove(fdemo)
                    if mp4:
                        cap = float(self.s.get("discord_mb", 20)) * 1e6
                        if self.two_pass() or (self.s.get("quality") == "discord" and os.path.getsize(mp4) > cap):
                            held = os.path.join(work, f"enc_{m['id']}.mp4")     # out of the way of the next recording
                            shutil.move(mp4, held)      # a rename when both are on one drive
                            progress(i, m["id"], "encoding", "")
                            jobs.put((i, m, dict(self.s), held, clip, name, clip_s))
                            continue
                        progress(i, m["id"], "saving", "")
                        ok = self.finish_fast(mp4, clip_s, os.path.join(out_dir, name), m["id"], cancel)
                    elif why == "cancelled":
                        self.cleanup_wolfcam(clip); break
                    elif not self.wq:                            # Linux: no stock WolfcamQL to fall back on
                        self.log(f"WolfcamQL-Fast couldn't render {name} ({why}).")
                        self.cleanup_wolfcam(clip)
                        progress(i, m["id"], f"failed: WolfcamQL-Fast couldn't render it ({why})", ""); continue
                    else:
                        self.log(f"WolfcamQL-Fast couldn't render {name} ({why}); rendering it with WolfcamQL instead.")
                        if self.on_pct: self.on_pct(None)        # the fallback has no progress to show
                elif not self.wq:
                    self.cleanup_wolfcam(clip)
                    progress(i, m["id"], "failed: WolfcamQL-Fast isn't installed (Settings → Tools)", ""); continue
                if ok is None:                                   # stock WolfcamQL: it reads the demo from its own home
                    shutil.copy2(clip, os.path.join(self.wqd, "demos", os.path.basename(clip)))
                    avis = self.record(os.path.basename(clip)[:-6], end, clip_s, cancel)
                    if not avis:
                        self.cleanup_wolfcam(clip)
                        progress(i, m["id"], "failed: WolfcamQL made no video", ""); continue
                    progress(i, m["id"], "encoding", "")
                    jobs.join()             # an earlier clip's two-pass encode finishes first: not two x264s at once
                    ok = self.encode(avis, clip_s, os.path.join(out_dir, name), m["id"], cancel=cancel)
                if not ok and cancel():
                    clear_tmp(); self.cleanup_wolfcam(clip); break
                clear_tmp()
                n = self._post(i, m, ok, clip, name, clip_s, self.s, progress, cancel, getattr(self, "encoder_used", ""))
                with done_lock: done[0] += n
        finally:
            jobs.put(None); th.join()                   # the last encodes finish (or stop) before the batch ends
            self.s = base
            self.cleanup_wolfcam()

        return done[0]
