"""Scanning engine for QL Highlights: one UDT pass per batch of demos, then every enabled finder runs on the result.

Finders (all keyed on SteamIDs, so in-game aliases don't matter):
  kills     - your kills on chosen players
  deaths    - chosen players killing you
  fragrun   - N+ of your kills with at most G seconds between them
  impressive- Clan Arena rounds with N+ Impressives (from the scoreboard)
  flick / midair / multirail - UDT's own pattern analyzers, run for the demo taker
  railstreak- N+ rail hits in a row without a miss (slow: pure-Python snapshot reader, ~1 s per demo)
"""
import ctypes as C, hashlib, os, re, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # helper modules live next to this file (also for worker processes)
from udt_patterns import (ParseArg, MultiParseArg, PatternInfo, PatternSearchArg, SearchResults,
                          FlickArg, MidAirArg)                       # noqa: E402
from udt_rawcmds import Range, Item, Buffers, RAWCOMMANDS, RAWCONFIGSTRINGS  # noqa: E402
from kills_vs import Obit, ObitBuffers, OBITUARIES, steam           # noqa: E402
import impressives as _imp                                           # noqa: E402

CS_PLAYERS, CS_ROUND = 529, 661
DEMO_EXT = (".dm_91", ".dm_90", ".dm_73")
ENGINE_VERSION = 2   # 2: weapon + opponents on every moment
FINDERS = ("kills", "deaths", "fragrun", "impressive", "flick", "midair", "multirail", "railstreak", "lgkills", "railkills")
WEAPON_FINDERS = ("lgkills", "railkills")   # need weaponstats (snapshot entities, ~4 s per demo)

class MultiRailArg(C.Structure):
    _pack_ = 1
    _fields_ = [("MinKillCount", C.c_uint32), ("Reserved1", C.c_int32)]

PAT_FRAGSEQ, PAT_MIDAIR, PAT_MULTIRAIL, PAT_FLICK = 1, 2, 3, 5

_lock = threading.Lock()   # UDT.dll is only safe single-threaded
_udt = None

def udt(dll):
    global _udt
    if _udt is None:
        _udt = C.CDLL(dll)
        _udt.udtInitLibrary()
    return _udt


def demo_date(fname):
    m = re.search(r"(\d{4})_(\d{2})_(\d{2})-\d{2}_\d{2}_\d{2}", fname)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""

def demo_map(fname):
    m = re.match(r"^[A-Za-z0-9]+-(?:.*?-)?([^-]+)-\d{4}_\d{2}_\d{2}-", fname)
    return m.group(1).lower() if m else ""

def mid(*parts):
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12]


# ------------------------------------------------------------------------------------------------ UDT parsing
def _parse(u, paths):
    """Obituaries + raw commands + gamestate configstrings for each demo: {input_index: rec}."""
    plugins = (C.c_uint32 * 3)(OBITUARIES, RAWCOMMANDS, RAWCONFIGSTRINGS)
    arr = (C.c_char_p * len(paths))(*[p.encode("utf-8") for p in paths])
    errs = (C.c_int32 * len(paths))()
    pa = ParseArg(PlugIns=C.cast(plugins, C.c_void_p), PlugInCount=3)
    ma = MultiParseArg(arr, errs, len(paths), 1)
    grp = C.c_void_p(); res = {}
    if u.udtParseDemoFiles(C.byref(grp), C.byref(pa), C.byref(ma)) != 0:
        return res
    txt = lambda sb, o, l: sb[o:o + l].decode("utf-8", "replace")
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
        for di in range(dn.value):
            inp = C.c_uint32(); u.udtGetDemoInputIndex(ctx, di, C.byref(inp))
            rec = {"obits": []}
            r = ob.Ranges[di]
            for k in range(r.FirstIndex, r.FirstIndex + r.Count):
                o = ob.Obits[k]
                rec["obits"].append((o.GameStateIndex, o.ServerTimeMs, o.AttackerIdx, o.TargetIdx,
                                     txt(osb, o.ModName, o.ModNameLength), txt(osb, o.AttackerName, o.AttackerNameLength),
                                     txt(osb, o.TargetName, o.TargetNameLength)))
            for pid, key in ((RAWCOMMANDS, "cmds"), (RAWCONFIGSTRINGS, "cs")):
                b, sb = raw[pid]; r = b.Ranges[di]
                rec[key] = [(b.Items[k].Val, b.Items[k].GameStateIndex, txt(sb, b.Items[k].Str, b.Items[k].Len))
                            for k in range(r.FirstIndex, r.FirstIndex + r.Count)]
            res[inp.value] = rec
    u.udtDestroyContextGroup(grp)
    return res


def _patterns(u, paths, cfg):
    """UDT pattern search for the demo taker: {input_index: [(gs, start, end, bitmask)]}."""
    want, keep = [], []
    if cfg["flick"]["on"]:
        keep.append(FlickArg(cfg["flick"]["speed"] * 3.14159265 / 180, 2, cfg["flick"]["angle"] * 3.14159265 / 180, 2))
        want.append(PatternInfo(C.cast(C.pointer(keep[-1]), C.c_void_p), None, PAT_FLICK, 0))
    if cfg["midair"]["on"]:
        keep.append(MidAirArg((1 << 3) | (1 << 4) | (1 << 8), cfg["midair"]["distance"], cfg["midair"]["airms"], 0))
        want.append(PatternInfo(C.cast(C.pointer(keep[-1]), C.c_void_p), None, PAT_MIDAIR, 0))
    if cfg["multirail"]["on"]:
        keep.append(MultiRailArg(max(2, cfg["multirail"]["min"]), 0))
        want.append(PatternInfo(C.cast(C.pointer(keep[-1]), C.c_void_p), None, PAT_MULTIRAIL, 0))
    out = {}
    for pi in want:                         # one search per pattern so their time spans stay separate
        arr = (C.c_char_p * len(paths))(*[p.encode("utf-8") for p in paths])
        errs = (C.c_int32 * len(paths))()
        sarg = PatternSearchArg(C.pointer(pi), None, 1, 0, 1, 1, -1, 0)     # -1 = demo taker; offsets must be >= 1 s
        ctx = C.c_void_p()
        if u.udtFindPatternsInDemoFiles(C.byref(ctx), C.byref(ParseArg()), C.byref(MultiParseArg(arr, errs, len(paths), 1)),
                                        C.byref(sarg)) == 0:
            res = SearchResults(); u.udtGetSearchResults(ctx, C.byref(res))
            for k in range(res.MatchCount):
                m = res.Matches[k]
                out.setdefault(m.DemoInputIndex, []).append((m.GameStateIndex, m.StartTimeMs + 1000, m.EndTimeMs - 1000, pi.Type))
            u.udtDestroySearchContext(ctx)
    return out


# ------------------------------------------------------------------------------------------------ finders
def _timeline(rec):
    """Kills with SteamIDs and round: [(gs, t, att_sid, vic_sid, mod, round, att_name, vic_name)]."""
    ev, pend = {}, {}
    for idx, gs, s in rec["cs"]:
        ev.setdefault(gs, []).append((-1, idx, s))
    for t, gs, s in rec["cmds"]:
        m = re.match(r'(b?cs\d?) (\d+) "(.*)', s.rstrip("\n"), re.S)
        if not m: continue
        kind, idx, val = m.group(1), int(m.group(2)), m.group(3)
        if val.endswith('"'): val = val[:-1]
        if kind in ("bcs0", "bcs1"):
            pend[idx] = pend.get(idx, "") + val if kind == "bcs1" else val; continue
        if kind == "bcs2": val = pend.pop(idx, "") + val
        ev.setdefault(gs, []).append((t, idx, val))
    out, obits = [], sorted(rec["obits"])
    for gs in sorted({o[0] for o in obits}):
        es = sorted(ev.get(gs, []), key=lambda e: e[0]); slots, rnd, j = {}, 0, 0
        for o in (o for o in obits if o[0] == gs):
            _, t, a, v, mod, an, vn = o
            while j < len(es) and es[j][0] <= t:
                _, idx, val = es[j]; j += 1
                if CS_PLAYERS <= idx < CS_PLAYERS + 64: slots[idx - CS_PLAYERS] = steam(val)
                elif idx == CS_ROUND:
                    m = re.search(r"\\round\\(\d+)", val)
                    if m: rnd = int(m.group(1))
            if a != v:
                out.append((gs, t, slots.get(a), slots.get(v), mod, rnd, an, vn, a, v))
    return out


def weapon_name(mod):
    """UDT's "rocket splash" -> "Rocket (splash)"."""
    mod = mod.strip()
    return (mod.replace(" splash", " (splash)")[:1].upper() + mod.replace(" splash", " (splash)")[1:]) if mod else ""


def _counted(items):
    """["Alice", "Bob", "Alice"] -> "Alice ×2, Bob"."""
    c = {}
    for x in items:
        if x: c[x] = c.get(x, 0) + 1
    return ", ".join(f"{k} ×{n}" if n > 1 else k for k, n in c.items())


def player_name(sid, name, players):
    """Your label for a tracked player (with the alias when it differs), else the in-game name."""
    lbl = players.get(sid)
    if lbl: return lbl if lbl.lower() == (name or "").lower() else f"{lbl} (as {name})"
    return name or "?"


def enrich(moments, tl, cfg, pad=300):
    """Fills weapon + opponents from your kills inside each moment's time span (moments that have them already are kept)."""
    me = cfg["me"].strip()
    players = {p["steamid"].strip(): p["label"].strip() for p in cfg["players"] + cfg.get("death_players", []) if p.get("steamid", "").strip()}
    for m in moments:
        if m.get("weapon") or m.get("opponents"): continue
        ks = [x for x in tl if x[0] == m["gs"] and x[2] == me and m["t0"] - pad <= x[1] <= m["t1"] + pad]
        m["weapon"] = ", ".join(dict.fromkeys(weapon_name(x[4]) for x in ks)) or \
            ("Railgun" if m["finder"] in ("impressive", "railstreak", "multirail", "flick") else "")
        m["opponents"] = _counted(player_name(x[3], x[7], players) for x in ks)
        m["kills"] = len(ks)
        if not m.get("round") and ks: m["round"] = "-".join(dict.fromkeys(str(x[5]) for x in ks if x[5])) or ""
        if m["finder"] == "multirail" and ks: m["detail"] = f"{len(ks)} kills"
        elif m["finder"] in ("midair", "flick") and ks: m["detail"] = ""


def life_starts(rec):
    """{gs: sorted round-start times} and {gs: [(death time, victim slot)]} - a player's life starts at the later of the two."""
    rs, deaths = {}, {}
    for t, gs, s in rec["cmds"]:
        m = re.match(r'cs 661 "(.*)', s, re.S)
        if m and "\\time\\" not in m.group(1) and re.search(r"\\round\\\d+", m.group(1)): rs.setdefault(gs, []).append(t)
    for o in rec["obits"]: deaths.setdefault(o[0], []).append((o[1], o[3]))
    return rs, deaths


def weapon_moments(demo, rec, tl, ws, cfg, moments):
    """LG kills / rail kills with their stats, and the same stats on Kills-on-players moments."""
    import weaponstats
    me = cfg["me"].strip()
    players = {p["steamid"].strip(): p["label"].strip() for p in cfg["players"] if p.get("steamid", "").strip()}
    rs, deaths = life_starts(rec)
    out = []
    for gs, t, a, v, mod, rnd, an, vn, aslot, vslot in tl:
        if a != me or gs >= len(ws) or mod not in ("lightning", "railgun"): continue
        g = ws[gs]
        life = max([x for x in rs.get(gs, []) if x <= t] + [d for d, s in deaths.get(gs, []) if s == vslot and d < t] + [0])
        opp = player_name(v, vn, players)
        if mod == "lightning":
            sh, hi = weaponstats.lg_burst(g, t)
            if not sh: continue
            pct = round(100 * hi / sh)
            stat, val = f"{hi}/{sh} LG · {pct}%", pct
            keep = cfg["lgkills"]["on"] and pct >= cfg["lgkills"]["min"] and sh >= cfg["lgkills"]["shots"]
            title, finder, who = f"LG kill · {pct}%", "lgkills", f"lg{pct}"
        else:
            hi, sh = weaponstats.rail_on_victim(g, vslot, t, life)
            stat, val = f"{hi} rail{'s' if hi != 1 else ''} on them · {sh} shot{'s' if sh != 1 else ''}", hi
            keep = cfg["railkills"]["on"] and hi >= cfg["railkills"]["min"]
            title, finder, who = f"Rail kill · {hi} hit{'s' if hi != 1 else ''}", "railkills", f"rail{hi}"
        for m in moments:                       # same kill already listed (Kills on players): add the stat
            if m["finder"] == "kills" and m["gs"] == gs and m["t0"] == t: m["stat"], m["statval"] = stat, val
        if keep:
            out.append(dict(id=mid(demo, finder, gs, t, who), finder=finder, demo=demo, date=demo_date(demo), map=demo_map(demo),
                            gs=gs, t0=t, t1=t, round=rnd, title=title, who=who, detail="", score=val,
                            weapon=weapon_name(mod), opponents=opp, kills=1, stat=stat, statval=val))
    return out


def find(demo, rec, pats, cfg):
    """All moments in one demo."""
    me = cfg["me"].strip()
    players = {p["steamid"].strip(): p["label"].strip() for p in cfg["players"] if p.get("steamid", "").strip()}
    # Deaths from players has its own list (before 0.10 both used "players")
    dplayers = {p["steamid"].strip(): p["label"].strip() for p in cfg.get("death_players", cfg["players"]) if p.get("steamid", "").strip()}
    out = []
    def add(finder, gs, t0, t1, title, who, detail="", rnd="", score=0, weapon="", opponents=""):
        out.append(dict(id=mid(demo, finder, gs, t0, who), finder=finder, demo=demo, date=demo_date(demo), map=demo_map(demo),
                        gs=gs, t0=t0, t1=t1, round=rnd, title=title, who=who, detail=detail, score=score,
                        weapon=weapon, opponents=opponents))
    tl = _timeline(rec) if rec else []
    if rec:
        if cfg["kills"]["on"]:
            for gs, t, a, v, mod, rnd, an, vn, *_ in tl:
                if a == me and v in players:
                    add("kills", gs, t, t, f"Killed {players[v]}", players[v].lower(), "", rnd,
                        weapon=weapon_name(mod), opponents=player_name(v, vn, players))
        if cfg["deaths"]["on"]:
            for gs, t, a, v, mod, rnd, an, vn, *_ in tl:
                if v == me and a in dplayers:
                    add("deaths", gs, t, t, f"Killed by {dplayers[a]}", "by-" + dplayers[a].lower(), "", rnd,
                        weapon=weapon_name(mod), opponents=player_name(a, an, dplayers))
        if cfg["fragrun"]["on"]:
            n, gap = cfg["fragrun"]["min"], cfg["fragrun"]["gap"] * 1000
            mine = [(gs, t, mod, rnd) for gs, t, a, v, mod, rnd, an, vn, *_ in tl if a == me]
            run = []
            for k in mine + [None]:
                if k and run and k[0] == run[-1][0] and k[1] - run[-1][1] <= gap:
                    run.append(k); continue
                if len(run) >= n:
                    add("fragrun", run[0][0], run[0][1], run[-1][1], f"{len(run)} kills in {(run[-1][1] - run[0][1]) / 1000:.1f} s",
                        f"fragrun{len(run)}", "", run[0][3], len(run))
                run = [k] if k else []
        if cfg["impressive"]["on"]:
            _imp.STEAMID = me
            for r in _imp.analyse(rec):
                if r["impressives"] >= cfg["impressive"]["min"]:
                    add("impressive", r["gameState"], r["startMs"], r["endMs"], f"{r['impressives']} Impressives",
                        f"impressive{r['impressives']}", f"{r['kills']} kills · {r['damage']} damage", r["rounds"], r["impressives"])
    names = {PAT_FLICK: ("flick", "Flick rail"), PAT_MIDAIR: ("midair", "Mid-air"), PAT_MULTIRAIL: ("multirail", "Multi-kill rail")}
    for gs, s, e, typ in pats:
        f, title = names[typ]
        add(f, gs, s, e, title, f, f"{(e - s) / 1000:.1f} s")
    enrich(out, tl, cfg)
    return out


def rail_streaks(path, cfg):
    import railstreak
    railstreak.MIN_STREAK = cfg["railstreak"]["min"]
    st, _ = railstreak.scan(path)
    fn = os.path.basename(path)
    return [dict(id=mid(fn, "railstreak", s["gameState"], s["startMs"]), finder="railstreak", demo=fn, date=demo_date(fn),
                 map=demo_map(fn), gs=s["gameState"], t0=s["startMs"], t1=s["endMs"], round=s["rounds"],
                 title=f"{s['hits']} rails in a row", who=f"railstreak{s['hits']}", detail="", score=s["hits"]) for s in st]


def _safe_streaks(path, cfg):
    try: return rail_streaks(path, cfg)
    except Exception: return []


_executor = None
# How much of the PC the slow finders and the demo index may use: a share of the cores, always at below-normal
# priority so games, browsers and the desktop stay responsive while it works.
CPU_USE = "balanced"


def workers(mode=None):
    n = os.cpu_count() or 4
    return max(1, {"light": n // 4, "balanced": n // 2, "full": min(n - 2, 16)}.get(mode or CPU_USE, n // 2))


def lower_priority():
    """This process at below-normal priority (Windows); harmless elsewhere."""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)          # -1 = this process
    except Exception: pass


def _pool():
    global _executor
    if _executor is None:
        from concurrent.futures import ProcessPoolExecutor
        _executor = ProcessPoolExecutor(workers(), initializer=lower_priority)
    return _executor


def stop_pool():
    """Ends the worker processes (on quit: they would otherwise outlive the app; or to resize the pool)."""
    global _executor
    ex, _executor = _executor, None
    if ex is None: return
    for p in list((getattr(ex, "_processes", None) or {}).values()):
        try: p.terminate()
        except Exception: pass
    try: ex.shutdown(wait=False, cancel_futures=True)
    except Exception: pass


def _udt_part(dll, paths, cfg, needs_parse):
    """The UDT half of a scan for some demos: (kill feed records, pattern hits), keyed by index into paths."""
    with _lock:
        u = udt(dll)
        return (_parse(u, paths) if needs_parse else {}), _patterns(u, paths, cfg)


def split(items, n):
    """items in n nearly equal consecutive slices, as (offset, slice)."""
    n = max(1, min(n, len(items))); k, out, o = len(items) / n, [], 0
    for j in range(n):
        e = round((j + 1) * k); out.append((o, items[o:e])); o = e
    return [x for x in out if x[1]]


def parallel_udt(fn, items, min_each=4):
    """Runs fn(slice) for slices of items in the worker processes, each with its own UDT (UDT 1.3.1 can't use
    threads when called from Python, but separate processes are fine). Falls back to this process if a worker
    dies, e.g. UDT crashing on a broken demo. Returns [(offset, result)]."""
    parts = split(items, min(workers(), len(items) // min_each or 1))
    if len(parts) > 1:
        try: return list(zip([o for o, _ in parts], _pool().map(fn, [p for _, p in parts])))
        except Exception:
            stop_pool()
    return [(o, fn(p)) for o, p in parts]


def scan_batch(dll, folder, files, cfg):
    """{file: [moments]} for a batch of demo file names in one folder."""
    paths = [os.path.join(folder, f) for f in files]
    needs_parse = any(cfg[k]["on"] for k in FINDERS)   # the kill feed gives every moment its weapon + opponents
    from functools import partial
    recs, pats = {}, {}
    for o, (r, p) in parallel_udt(partial(_udt_part, dll, cfg=cfg, needs_parse=needs_parse), paths):
        recs.update({o + i: v for i, v in r.items()}); pats.update({o + i: v for i, v in p.items()})
    # weapon stats: only demos with an LG or rail kill of yours, decoded in parallel
    ws, tls = {}, {i: _timeline(r) for i, r in recs.items()}
    if any(cfg[k]["on"] for k in WEAPON_FINDERS):
        me = cfg["me"].strip()
        want = [i for i, tl in tls.items() if any(x[2] == me and x[4] in ("lightning", "railgun") for x in tl)]
        if want:
            import weaponstats
            for i, res in zip(want, _pool().map(weaponstats.analyse, [paths[i] for i in want])):
                ws[i] = res
    streaks = {}
    if cfg["railstreak"]["on"]:     # pure-Python snapshot decoding: several demos at once
        from functools import partial
        streaks = dict(enumerate(_pool().map(partial(_safe_streaks, cfg=cfg), paths)))
    out = {}
    for i, f in enumerate(files):
        ms = find(f, recs.get(i), pats.get(i, []), cfg)
        if i in ws: ms += weapon_moments(f, recs[i], tls[i], ws[i], cfg, ms)
        if streaks.get(i):
            enrich(streaks[i], tls.get(i, []), cfg)
            ms += streaks[i]
        out[f] = ms
    return out
