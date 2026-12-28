"""Rank pattern hits by the strictest tier they also matched, then cut each into its own demo.
Output: clips/<pattern>/<rank>_<tier>_<demo>_<mm-ss>.dm_91 and clips/<pattern>.csv"""
import csv, ctypes as C, os, re, sys
from udt_patterns import DLL, DEMOS, HERE, ParseArg

class Cut(C.Structure):
    _pack_ = 1
    _fields_ = [("FilePath", C.c_char_p), ("Reserved1", C.c_void_p), ("StartTimeMs", C.c_int32),
                ("EndTimeMs", C.c_int32), ("GameStateIndex", C.c_int32), ("Reserved2", C.c_int32)]

class CutByTimeArg(C.Structure):
    _pack_ = 1
    _fields_ = [("Cuts", C.POINTER(Cut)), ("Reserved1", C.c_void_p), ("CutCount", C.c_uint32), ("Reserved2", C.c_int32)]

P = os.path.join(HERE, "patterns")
PRE_MS, POST_MS = 2000, 1000  # extra lead-in/out on top of UDT's 3 s each side

def load(name):
    with open(os.path.join(P, name + ".csv"), encoding="utf-8") as fh:
        return [dict(r, gameState=int(r["gameState"]), startMs=int(r["startMs"]), endMs=int(r["endMs"])) for r in csv.DictReader(fh)]

def overlaps(a, b):
    return a["demo"] == b["demo"] and a["gameState"] == b["gameState"] and a["startMs"] < b["endMs"] and b["startMs"] < a["endMs"]

# tier specs: (key, [(threshold, csvname)...]) ascending; first key is primary sort
TIERS = {
    "flick": [("dps", [(400, "flick"), (600, "flick_s600"), (800, "flick_s800"), (1000, "flick_s1000"), (1300, "flick_s1300"), (1600, "flick_s1600")]),
              ("deg", [(20, "flick"), (40, "flick_a40"), (60, "flick_a60"), (90, "flick_a90")])],
    "fragrun": [("frags", [(3, "fragrun"), (4, "fragrun_n4"), (5, "fragrun_n5"), (6, "fragrun_n6")])],
    "midair": [("airms", [(250, "midair"), (500, "midair_t500"), (800, "midair_t800"), (1200, "midair_t1200")]),
               ("dist", [(200, "midair"), (500, "midair_d500"), (800, "midair_d800"), (1200, "midair_d1200")])],
}

def date_of(demo):
    m = re.search(r"(\d{4})_(\d\d)_(\d\d)", demo)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""

def main():
    udt = C.CDLL(DLL); udt.udtInitLibrary()
    udt.udtCreateContext.restype = C.c_void_p
    ctx = C.c_void_p(udt.udtCreateContext())
    for name, specs in TIERS.items():
        hits = load(name)
        tierdata = {k: [(t, load(f)) for t, f in lv] for k, lv in specs}
        for h in hits:
            for k, lv in tierdata.items():
                h[k] = max(t for t, rows in lv if any(overlaps(h, r) for r in rows))
        keys = [k for k, _ in specs]
        hits.sort(key=lambda h: tuple(-h[k] for k in keys) + (h["demo"],))
        outdir = os.path.join(HERE, "clips", name); os.makedirs(outdir, exist_ok=True)
        bydemo = {}
        for i, h in enumerate(hits, 1):
            base = re.sub(r"\.dm_91$", "", h["demo"])
            tier = "_".join(f"{h[k]}{k}" for k in keys)
            sec = max(0, h["startMs"]) // 1000
            h["rank"] = i
            h["clip"] = f"{i:04d}_{tier}_{base}_{sec // 60:02d}-{sec % 60:02d}.dm_91"
            h["date"] = date_of(h["demo"])
            bydemo.setdefault(h["demo"], []).append(h)
        ok = 0
        for demo, hs in bydemo.items():
            hs = sorted(hs, key=lambda h: (h["gameState"], h["startMs"]))
            cuts = (Cut * len(hs))(*[Cut(os.path.join(outdir, h["clip"]).encode("utf-8"), None,
                                         h["startMs"] - PRE_MS, h["endMs"] + POST_MS, h["gameState"], 0) for h in hs])
            arg = CutByTimeArg(cuts, None, len(hs), 0)
            pa = ParseArg(OutputFolderPath=outdir.encode("utf-8"))
            rc = udt.udtCutDemoFileByTime(ctx, C.byref(pa), C.byref(arg), os.path.join(DEMOS, demo).encode("utf-8"))
            if rc == 0: ok += len(hs)
            else: print("cut failed", demo, rc)
        with open(os.path.join(HERE, "clips", name + ".csv"), "w", newline="", encoding="utf-8") as fh:
            cols = ["rank"] + keys + ["date", "clip", "demo", "gameState", "startMs", "endMs"]
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(hits)
        made = len([f for f in os.listdir(outdir) if f.endswith(".dm_91")])
        print(f"{name}: {len(hits)} hits, cut ok {ok}, files {made}; top:", [h["clip"] for h in hits[:3]], flush=True)
    udt.udtDestroyContext(ctx); udt.udtShutDownLibrary()

if __name__ == "__main__":
    main()
