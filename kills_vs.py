"""Find every kill by ME on chosen victims (by SteamID) across Quake Live demos, via UDT Obituaries.
Usage: python kills_vs.py [demo_dir] [since YYYY_MM_DD]
Writes patterns/kills_vs.csv (one row per kill) and prints a summary."""
import ctypes as C, os, re, sys, csv, time
from collections import Counter
from udt_patterns import DLL, ParseArg, MultiParseArg
from udt_rawcmds import Range, Item, Buffers, RAWCOMMANDS, RAWCONFIGSTRINGS

ME = ""
VICTIMS = {}
DEMOS = ""
OBITUARIES = 2
CS_PLAYERS, CS_ROUND = 529, 661

class Obit(C.Structure):
    _pack_ = 1
    _fields_ = [("AttackerName", C.c_uint32), ("AttackerNameLength", C.c_uint32),
                ("TargetName", C.c_uint32), ("TargetNameLength", C.c_uint32),
                ("ModName", C.c_uint32), ("ModNameLength", C.c_uint32),
                ("GameStateIndex", C.c_int32), ("ServerTimeMs", C.c_int32),
                ("AttackerIdx", C.c_int32), ("TargetIdx", C.c_int32), ("Mod", C.c_int32),
                ("AttackerTeam", C.c_int32), ("TargetTeam", C.c_int32), ("Reserved1", C.c_int32)]
class ObitBuffers(C.Structure):
    _pack_ = 1
    _fields_ = [("Obits", C.POINTER(Obit)), ("Ranges", C.POINTER(Range)), ("StringBuffer", C.POINTER(C.c_uint8)),
                ("Reserved1", C.c_void_p), ("ObitCount", C.c_uint32), ("StringBufferSize", C.c_uint32)]

def steam(val):
    m = re.search(r"\\st\\(\d+)", val)
    return m.group(1) if m else None

def analyse(rec):
    """rec: obits [(gs, t, aIdx, tIdx, mod, aName, tName)], cmds [(t, gs, text)], cs [(idx, gs, text)].
    Returns kills by ME on VICTIMS: (gs, t, round, victim, victimName, mod)."""
    # events per gamestate, time-ordered: player slot changes + round starts
    ev = {}
    for idx, gs, s in rec["cs"]:
        ev.setdefault(gs, []).append((-1, idx, s))
    pend = {}
    for t, gs, s in rec["cmds"]:
        s = s.rstrip("\n")
        m = re.match(r'(b?cs\d?) (\d+) "(.*)', s, re.S)
        if not m: continue
        kind, idx, val = m.group(1), int(m.group(2)), m.group(3)
        if val.endswith('"'): val = val[:-1]
        if kind in ("bcs0", "bcs1"):            # big configstring split over several commands
            pend[idx] = pend.get(idx, "") + val if kind == "bcs1" else val; continue
        if kind == "bcs2": val = pend.pop(idx, "") + val
        ev.setdefault(gs, []).append((t, idx, val))
    out = []
    obits = sorted(rec["obits"])
    for gs in sorted({o[0] for o in obits}):
        es = sorted(ev.get(gs, []), key=lambda e: e[0])
        slots, rnd, j = {}, 0, 0
        for o in (o for o in obits if o[0] == gs):
            _, t, a, v, mod, an, vn = o
            while j < len(es) and es[j][0] <= t:
                _, idx, val = es[j]; j += 1
                if CS_PLAYERS <= idx < CS_PLAYERS + 64: slots[idx - CS_PLAYERS] = steam(val)
                elif idx == CS_ROUND:
                    m = re.search(r"\\round\\(\d+)", val)
                    if m: rnd = int(m.group(1))
            if a != v and slots.get(a) == ME and slots.get(v) in VICTIMS:
                out.append((gs, t, rnd, VICTIMS[slots[v]], vn, mod))
    return out

def parse(u, paths):
    plugins = (C.c_uint32 * 3)(OBITUARIES, RAWCOMMANDS, RAWCONFIGSTRINGS)
    arr = (C.c_char_p * len(paths))(*[p.encode("utf-8") for p in paths])
    errs = (C.c_int32 * len(paths))()
    pa = ParseArg(PlugIns=C.cast(plugins, C.c_void_p), PlugInCount=3)
    ma = MultiParseArg(arr, errs, len(paths), 1)
    grp = C.c_void_p()
    res = {}
    if u.udtParseDemoFiles(C.byref(grp), C.byref(pa), C.byref(ma)) != 0:
        return res, list(errs)
    n = C.c_uint32(); u.udtGetContextCountFromGroup(grp, C.byref(n))
    for ci in range(n.value):
        ctx = C.c_void_p(); u.udtGetContextFromGroup(grp, ci, C.byref(ctx))
        dn = C.c_uint32(); u.udtGetDemoCountFromContext(ctx, C.byref(dn))
        ob = ObitBuffers(); u.udtGetContextPlugInBuffers(ctx, OBITUARIES, C.byref(ob))
        osb = C.string_at(ob.StringBuffer, ob.StringBufferSize) if ob.StringBufferSize else b""
        raw = {}
        for pid in (RAWCOMMANDS, RAWCONFIGSTRINGS):
            b = Buffers(); u.udtGetContextPlugInBuffers(ctx, pid, C.byref(b))
            raw[pid] = (b, C.string_at(b.StringBuffer, b.StringBufferSize) if b.StringBufferSize else b"")
        txt = lambda sb, o, l: sb[o:o + l].decode("utf-8", "replace")
        for di in range(dn.value):
            inp = C.c_uint32(); u.udtGetDemoInputIndex(ctx, di, C.byref(inp))
            rec = {"obits": []}
            r = ob.Ranges[di]
            for k in range(r.FirstIndex, r.FirstIndex + r.Count):
                o = ob.Obits[k]
                rec["obits"].append((o.GameStateIndex, o.ServerTimeMs, o.AttackerIdx, o.TargetIdx,
                                     txt(osb, o.ModName, o.ModNameLength),
                                     txt(osb, o.AttackerName, o.AttackerNameLength),
                                     txt(osb, o.TargetName, o.TargetNameLength)))
            for pid, key in ((RAWCOMMANDS, "cmds"), (RAWCONFIGSTRINGS, "cs")):
                b, sb = raw[pid]; r = b.Ranges[di]
                rec[key] = [(b.Items[k].Val, b.Items[k].GameStateIndex, txt(sb, b.Items[k].Str, b.Items[k].Len))
                            for k in range(r.FirstIndex, r.FirstIndex + r.Count)]
            res[inp.value] = rec
    u.udtDestroyContextGroup(grp)
    return res, list(errs)

def main():
    src = sys.argv[1] if len(sys.argv) > 1 else DEMOS
    since = sys.argv[2] if len(sys.argv) > 2 else "0000_00_00"   # YYYY_MM_DD, from the demo filename
    files = sorted(f for f in os.listdir(src) if f.endswith((".dm_91", ".dm_90", ".dm_73"))
                   and (re.search(r"(\d{4}_\d{2}_\d{2})-\d{2}_\d{2}_\d{2}", f) or re.match("", "0")).group(0)[:10] >= since)
    limit = None
    if limit: files = files[:limit]
    u = C.CDLL(DLL); u.udtInitLibrary()
    os.makedirs("patterns", exist_ok=True)
    rows, fails, t0, B = [], 0, time.time(), 25
    for i in range(0, len(files), B):
        chunk = files[i:i + B]
        res, errs = parse(u, [os.path.join(src, f) for f in chunk])
        for k, f in enumerate(chunk):
            if k not in res: fails += 1; continue
            for gs, t, rnd, who, vn, mod in analyse(res[k]):
                rows.append({"demo": f, "gamestate": gs, "server_time_ms": t, "round": rnd,
                             "victim": who, "victim_name": vn, "weapon": mod})
        if (i // B) % 20 == 0 or i + B >= len(files):
            print(f"{min(i + B, len(files))}/{len(files)} kills={len(rows)} fails={fails} {time.time() - t0:.0f}s", flush=True)
    u.udtShutDownLibrary()
    with open("patterns/kills_vs.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["demo", "gamestate", "server_time_ms", "round", "victim", "victim_name", "weapon"])
        w.writeheader(); w.writerows(rows)
    print("\nKills by victim:", dict(Counter(r["victim"] for r in rows)))
    for v in VICTIMS.values():
        vr = [r for r in rows if r["victim"] == v]
        print(f"\n{v}: {len(vr)} kills in {len({r['demo'] for r in vr})} demos")
        print("  weapons:", Counter(r["weapon"] for r in vr).most_common(8))
        print("  top demos:", Counter(r["demo"] for r in vr).most_common(5))

if __name__ == "__main__":
    main()
