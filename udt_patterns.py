"""Find (and optionally cut) UDT patterns for the demo's own player across all demos.
Usage:
  python udt_patterns.py find <pattern> [limit]   -> patterns/<pattern>.csv
  python udt_patterns.py cut  <pattern> [limit]   -> clips/<pattern>/*.dm_91
pattern: flick | midair | fragrun
Run single-threaded: UDT.dll 1.3.1 crashes with MaxThreadCount > 1 when called via ctypes."""
import ctypes as C, csv, math, os, sys, time

DLL = ""
DEMOS = ""
HERE = os.path.dirname(os.path.abspath(__file__))

class ParseArg(C.Structure):
    _pack_ = 1
    _fields_ = [("PlugIns", C.c_void_p), ("OutputFolderPath", C.c_char_p),
                ("MessageCb", C.c_void_p), ("ProgressCb", C.c_void_p), ("ProgressContext", C.c_void_p),
                ("CancelOperation", C.c_void_p), ("PerformanceStats", C.c_void_p), ("Reserved1", C.c_void_p),
                ("PlugInCount", C.c_uint32), ("GameStateIndex", C.c_int32), ("FileOffset", C.c_uint32),
                ("Flags", C.c_uint32), ("MinProgressTimeMs", C.c_uint32), ("Reserved2", C.c_int32)]

class MultiParseArg(C.Structure):
    _pack_ = 1
    _fields_ = [("FilePaths", C.POINTER(C.c_char_p)), ("OutputErrorCodes", C.POINTER(C.c_int32)),
                ("FileCount", C.c_uint32), ("MaxThreadCount", C.c_uint32)]

class PatternInfo(C.Structure):
    _pack_ = 1
    _fields_ = [("TypeSpecificInfo", C.c_void_p), ("Reserved1", C.c_void_p), ("Type", C.c_uint32), ("Reserved2", C.c_int32)]

class StringRule(C.Structure):
    _pack_ = 1
    _fields_ = [("Value", C.c_char_p), ("Reserved1", C.c_void_p), ("ComparisonMode", C.c_uint32), ("Flags", C.c_uint32)]

class PatternSearchArg(C.Structure):
    _pack_ = 1
    _fields_ = [("Patterns", C.POINTER(PatternInfo)), ("PlayerNameRules", C.POINTER(StringRule)),
                ("PatternCount", C.c_uint32), ("PlayerNameRuleCount", C.c_uint32),
                ("StartOffsetSec", C.c_uint32), ("EndOffsetSec", C.c_uint32),
                ("PlayerIndex", C.c_int32), ("Flags", C.c_uint32)]

class PatternMatch(C.Structure):
    _pack_ = 1
    _fields_ = [("DemoInputIndex", C.c_uint32), ("GameStateIndex", C.c_uint32), ("StartTimeMs", C.c_int32),
                ("EndTimeMs", C.c_int32), ("Patterns", C.c_uint32), ("Reserved1", C.c_int32)]

class SearchResults(C.Structure):
    _pack_ = 1
    _fields_ = [("Matches", C.POINTER(PatternMatch)), ("Reserved1", C.c_void_p),
                ("MatchCount", C.c_uint32), ("Reserved2", C.c_int32)]

class FlickArg(C.Structure):
    _pack_ = 1
    _fields_ = [("MinSpeed", C.c_float), ("MinSpeedSnapshotCount", C.c_uint32),
                ("MinAngleDelta", C.c_float), ("MinAngleDeltaSnapshotCount", C.c_uint32)]

class MidAirArg(C.Structure):
    _pack_ = 1
    _fields_ = [("AllowedWeapons", C.c_uint32), ("MinDistance", C.c_uint32),
                ("MinAirTimeMs", C.c_uint32), ("Reserved1", C.c_int32)]

class FragRunArg(C.Structure):
    _pack_ = 1
    _fields_ = [("MinFragCount", C.c_uint32), ("TimeBetweenFragsSec", C.c_uint32), ("TimeMode", C.c_uint32),
                ("Flags", C.c_uint32), ("AllowedMeansOfDeaths", C.c_uint32), ("Reserved1", C.c_int32)]

# Pattern type ids: Chat0 FragSequences1 MidAirFrags2 MultiFragRails3 FlagCaptures4 FlickRailFrags5 Matches6
def make_pattern(name):
    if name == "flick":
        a = FlickArg(math.radians(float(os.environ.get("FLICK_SPEED_DEG", 800))), 2,
                     math.radians(float(os.environ.get("FLICK_ANGLE_DEG", 40))), 2)
        return 5, a
    if name == "midair":
        weapons = (1 << 3) | (1 << 4) | (1 << 8)  # grenade, rocket, BFG
        return 2, MidAirArg(weapons, int(os.environ.get("MIDAIR_DIST", 300)), int(os.environ.get("MIDAIR_AIRMS", 300)), 0)
    if name == "fragrun":
        mods = ((1 << 21) - 1) & ~(1 << 13) & ~(1 << 19)  # all but telefrag/thaw
        return 1, FragRunArg(int(os.environ.get("RUN_FRAGS", 4)), int(os.environ.get("RUN_GAP_SEC", 3)), 0, 0, mods, 0)
    raise SystemExit("unknown pattern " + name)

def main():
    mode, name = sys.argv[1], sys.argv[2]
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else None
    udt = C.CDLL(DLL)
    udt.udtInitLibrary()
    udt.udtGetErrorCodeString.restype = C.c_char_p
    files = sorted(f for f in os.listdir(DEMOS) if f.endswith(".dm_91") and "_CUT_" not in f)
    if os.environ.get("LIST"):
        allow = set(open(os.environ["LIST"], encoding="utf-8").read().split("\n")); files = [f for f in files if f in allow]
    if os.environ.get("FILTER"): files = [f for f in files if os.environ["FILTER"] in f]
    if limit: files = files[:limit]
    ptype, parg = make_pattern(name)
    pinfo = PatternInfo(C.cast(C.pointer(parg), C.c_void_p), None, ptype, 0)
    rule = StringRule(os.environ.get("PLAYER_NAME", "").encode(), None, 1, 2)  # Contains, ignore color codes, case-insensitive
    pre, post = (3, 3) if name != "fragrun" else (3, 3)
    nrules = int(os.environ.get("NAMERULE", 1))
    sarg = PatternSearchArg(C.pointer(pinfo), C.pointer(rule) if nrules else None, 1, nrules, pre, post, int(os.environ.get("PIDX", -1)), 0)
    outdir = os.path.join(HERE, "clips", name) if mode == "cut" else os.path.join(HERE, "patterns")
    os.makedirs(outdir, exist_ok=True)
    rows, fails, t0, B = [], 0, time.time(), 200
    for i in range(0, len(files), B):
        chunk = files[i:i + B]
        paths = (C.c_char_p * len(chunk))(*[os.path.join(DEMOS, f).encode("utf-8") for f in chunk])
        errs = (C.c_int32 * len(chunk))()
        pa = ParseArg(OutputFolderPath=outdir.encode("utf-8"))
        ma = MultiParseArg(paths, errs, len(chunk), 1)
        if mode == "find":
            ctx = C.c_void_p()
            rc = udt.udtFindPatternsInDemoFiles(C.byref(ctx), C.byref(pa), C.byref(ma), C.byref(sarg))
            if rc == 0:
                res = SearchResults()
                udt.udtGetSearchResults(ctx, C.byref(res))
                for k in range(res.MatchCount):
                    m = res.Matches[k]
                    rows.append({"demo": chunk[m.DemoInputIndex], "gameState": m.GameStateIndex,
                                 "startMs": m.StartTimeMs, "endMs": m.EndTimeMs,
                                 "lengthSec": round((m.EndTimeMs - m.StartTimeMs) / 1000, 1)})
                udt.udtDestroySearchContext(ctx)
        else:
            rc = udt.udtCutDemoFilesByPattern(C.byref(pa), C.byref(ma), C.byref(sarg))
        fails += sum(1 for e in errs if e != 0)
        print(f"{name} {mode} {i + len(chunk)}/{len(files)} rc={rc} hits={len(rows)} fails={fails} {time.time() - t0:.0f}s", flush=True)
    if mode == "find":
        with open(os.path.join(outdir, os.environ.get("OUTNAME", name) + ".csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["demo", "gameState", "startMs", "endMs", "lengthSec"])
            w.writeheader(); w.writerows(rows)
        print("hits:", len(rows))
    udt.udtShutDownLibrary()

if __name__ == "__main__":
    main()
