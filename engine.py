"""Scanning engine for QL Highlights: one UDT pass per batch of demos, then every enabled finder runs on the result.

Finders (all keyed on SteamIDs, so in-game aliases don't matter):
  kills     - your kills on chosen players
  deaths    - chosen players killing you
  weapons   - your kills with the weapons ticked (any victim)
  fragrun   - N+ of your kills with at most G seconds between them
  impressive- Clan Arena rounds with N+ Impressives (from the scoreboard)
  flick / midair / multirail - UDT's own pattern analyzers, run for the demo taker
  railstreak- N+ rail hits in a row without a miss (slow: pure-Python snapshot reader, ~1 s per demo)
"""
import bisect, ctypes as C, hashlib, os, re, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # helper modules live next to this file (also for worker processes)
from udt_patterns import (ParseArg, MultiParseArg, PatternInfo, PatternSearchArg, SearchResults,
                          FlickArg, MidAirArg)                       # noqa: E402
from udt_rawcmds import Range, Item, Buffers, RAWCOMMANDS, RAWCONFIGSTRINGS  # noqa: E402
from kills_vs import Obit, ObitBuffers, OBITUARIES, steam           # noqa: E402
import impressives as _imp                                           # noqa: E402

CS_PLAYERS, CS_ROUND = 529, 661
DEMO_EXT = (".dm_91", ".dm_90", ".dm_73")
ENGINE_VERSION = 7   # 7: Quad Damage splash no longer counts as a direct rocket; 6: freeze tag thaws no longer count as kills; 2: weapon + opponents on every moment; 3: whole opponent names (0.10.8), Last standing; 4: Last standing roster fix; 5: rail kills start at the first hit
FINDERS = ("kills", "deaths", "weapons", "fragrun", "roundkills", "impressive", "clutch", "flick", "midair", "multirail", "railstreak", "lgkills", "railkills", "pixelrail", "directs")
WEAPON_FINDERS = ("lgkills", "railkills", "pixelrail")   # need weaponstats (snapshot entities, ~4 s per demo)
NEW_FINDERS = ("pixelrail", "directs", "weapons")   # left out of cache signatures while off, so adding them didn't make every scan start over


def sig_cfg(cfg):
    """Finder settings as cache signatures see them: finders added later count only once switched on."""
    return {k: v for k, v in cfg.items() if not (k in NEW_FINDERS and not (v or {}).get("on"))}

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
                if txt(osb, o.ModName, o.ModNameLength).strip().lower() == "thaw": continue   # freeze tag thaws aren't kills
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


def _patterns_run(u, paths, pis):
    """Single UDT pattern search pass for one or more PatternInfo entries."""
    arr = (C.c_char_p * len(paths))(*[p.encode("utf-8") for p in paths])
    errs = (C.c_int32 * len(paths))()
    parr = (PatternInfo * len(pis))(*pis)
    sarg = PatternSearchArg(parr, None, len(pis), 0, 1, 1, -1, 0)     # -1 = demo taker; offsets must be >= 1 s
    ctx = C.c_void_p()
    hits = []
    if u.udtFindPatternsInDemoFiles(C.byref(ctx), C.byref(ParseArg()), C.byref(MultiParseArg(arr, errs, len(paths), 1)),
                                    C.byref(sarg)) == 0:
        res = SearchResults(); u.udtGetSearchResults(ctx, C.byref(res))
        for k in range(res.MatchCount):
            m = res.Matches[k]
            hits.append((m.DemoInputIndex, m.GameStateIndex, m.StartTimeMs + 1000, m.EndTimeMs - 1000, m.Patterns))
        u.udtDestroySearchContext(ctx)
    return hits


def _patterns(u, paths, cfg):
    """UDT pattern search for the demo taker: {input_index: [(gs, start, end, pattern_type)]}."""
    want, keep = [], []
    if cfg["flick"]["on"]:
        keep.append(FlickArg(cfg["flick"]["speed"] * 3.14159265 / 180, 2, cfg["flick"]["angle"] * 3.14159265 / 180, 2))
        want.append(PatternInfo(C.cast(C.pointer(keep[-1]), C.c_void_p), None, PAT_FLICK, 0))
    if cfg["midair"]["on"]:
        keep.append(MidAirArg((1 << 3) | (1 << 4) | (1 << 8), cfg["midair"]["distance"], cfg["midair"]["airms"], 0))
        want.append(PatternInfo(C.cast(C.pointer(keep[-1]), C.c_void_p), None, PAT_MIDAIR, 0))
    # multi-rails come from the kill feed in find(): same results as UDT's search, without another read of the demo
    if not want: return {}
    # Search all enabled patterns in one UDT pass; only re-run separately for demos where two patterns overlap.
    out, overlap = {}, set()
    by_bit = {1 << pi.Type: pi.Type for pi in want}
    for di, gs, s, e, mask in _patterns_run(u, paths, want):
        if mask in by_bit:
            out.setdefault(di, []).append((gs, s, e, by_bit[mask]))
        else:
            overlap.add(di)
    for di in overlap:
        out[di] = []
        for pi in want:
            for _, gs, s, e, _ in _patterns_run(u, [paths[di]], [pi]):
                out[di].append((gs, s, e, pi.Type))
    return out


# ------------------------------------------------------------------------------------------------ finders
def _cs_events(rec):
    """{gamestate: [(time, configstring index, value)]}: the configstrings at the start (time -1) and every change."""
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
    return ev


_PNAME = re.compile(r"(?:^|\\)n\\([^\\]*)")


def direct_rockets(rec, me):
    """Your direct rocket hits (exactly 100 damage, 300 with Quad Damage: splash stays under 100 without Quad and is
    105-252 with it), grouped by round, or by life in modes without rounds: [(gs, round, [(t, victim sid or None,
    victim name, killed)])]. A demo holds everyone's damage numbers (gs, t, player shown, attacker, damage, weapon)
    but not who was hit: a direct that killed names its victim. (Directs on a Battle Suit, 50, are left out.)"""
    hits = sorted(x for x in rec.get("dmg", []) if x[5] == 5 and (x[4] == 100 or x[4] >= 300) and x[2] == x[3])
    if not hits: return []
    ev = _cs_events(rec)
    kills = {(o[0], o[1], o[2]): (o[3], o[6]) for o in rec["obits"] if o[4] == "rocket"}      # (gs, t, attacker) -> victim
    deaths = sorted((o[0], o[1], o[3]) for o in rec["obits"])        # (gs, t, target slot)
    groups = []
    for gs in sorted({h[0] for h in hits}):
        es = sorted(ev.get(gs, []), key=lambda e: e[0]); slots, names, rnd, j, cur, key = {}, {}, 0, 0, None, None
        life = 0; dj = [d for d in deaths if d[0] == gs]; di = 0
        for _, t, viewed, _a, dmg, w in (h for h in hits if h[0] == gs):
            while j < len(es) and es[j][0] <= t:
                _, idx, val = es[j]; j += 1
                if CS_PLAYERS <= idx < CS_PLAYERS + 64:
                    slots[idx - CS_PLAYERS] = steam(val)
                    m = _PNAME.search(val); names[idx - CS_PLAYERS] = re.sub(r"\^.", "", m.group(1)) if m else ""
                elif idx == CS_ROUND:
                    m = re.search(r"\\round\\(\d+)", val)
                    if m: rnd = int(m.group(1))
            if slots.get(viewed) != me: continue                      # the demo is showing someone else
            while di < len(dj) and dj[di][1] < t:                     # your deaths so far: lives, where there are no rounds
                if dj[di][2] == viewed: life += 1
                di += 1
            k = (gs, rnd) if rnd else (gs, "life", life)
            if k != key: cur = (gs, rnd, []); groups.append(cur); key = k
            kv = kills.get((gs, t, viewed))
            cur[2].append((t, slots.get(kv[0]) if kv else None, (kv[1] or names.get(kv[0], "")) if kv else "", bool(kv)))
    return groups


def _timeline(rec):
    """Kills with SteamIDs and round: [(gs, t, att_sid, vic_sid, mod, round, att_name, vic_name)]."""
    ev = _cs_events(rec)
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


# Weapon kills: the finder's option for each weapon -> the kill feed's means of death (splash counts as the weapon)
WEAPON_MODS = {"gauntlet": ("gauntlet",), "mg": ("machine gun",), "hmg": ("heavy machine gun",), "sg": ("shotgun",),
               "gl": ("grenade", "grenade splash"), "rl": ("rocket", "rocket splash"), "lg": ("lightning", "lightning discharge"),
               "rg": ("railgun",), "pg": ("plasma", "plasma splash"), "bfg": ("bfg", "bfg splash"), "cg": ("chaingun",),
               "ng": ("nailgun",), "pm": ("proximity mine",)}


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
    by_gs, times_gs = {}, {}
    for x in tl:
        if x[2] == me:
            by_gs.setdefault(x[0], []).append(x)
    for gs, lst in by_gs.items():
        if any(lst[i][1] > lst[i + 1][1] for i in range(len(lst) - 1)):
            lst.sort(key=lambda x: x[1])
        times_gs[gs] = [x[1] for x in lst]
    for m in moments:
        if m.get("weapon") or m.get("opponents"): continue
        lst = by_gs.get(m["gs"])
        if lst:
            ts = times_gs[m["gs"]]
            lo = bisect.bisect_left(ts, m["t0"] - pad)
            hi = bisect.bisect_right(ts, m["t1"] + pad)
            ks = lst[lo:hi]
        else:
            ks = []
        m["weapon"] = ", ".join(dict.fromkeys(weapon_name(x[4]) for x in ks)) or \
            ("Railgun" if m["finder"] in ("impressive", "railstreak", "multirail", "flick") else "")
        m["opponents"] = _counted(player_name(x[3], x[7], players) for x in ks)
        m["kills"] = len(ks)
        if not m.get("round") and ks: m["round"] = "-".join(dict.fromkeys(str(x[5]) for x in ks if x[5])) or ""
        if m["finder"] == "multirail" and ks: m["detail"] = f"{len(ks)} kills"
        elif m["finder"] in ("midair", "flick") and ks: m["detail"] = ""


_TEAM = re.compile(r"\\t\\(\d+)")
_RSTART = re.compile(r'cs 661 "\\round\\(\d+)"')


def clutches(rec, me):
    """CA rounds your team won while you were its last player alive: [(gs, round, t_last, t_end, enemies alive then,
    your kills after, won on time)]. Who starts a round comes from the scoreboard sent during the countdown before it (players on
    red or blue marked alive; the player configstrings if there's none), who is still alive from the kill feed; the
    round's winner is the team whose score (configstring 6 red, 7 blue) goes up as it ends. Everyone on red or blue
    in that scoreboard starts the round (its alive flag still shows the last round); a teammate it missed who kills or
    dies later means you weren't last. Won on time: enemies were still alive when the round timer gave your team the
    win. Rounds where your team started with one player don't count (every round would)."""
    out = []
    by_gs, rtl = {}, {}
    for idx, gs, s in rec["cs"]:
        by_gs.setdefault(gs, []).append((-1, 0, "cs", idx, s))
        m = re.search(r"\\roundtimelimit\\(\d+)", s, re.I) if idx == 0 else None
        if m: rtl[gs] = int(m.group(1)) * 1000
    for t, gs, s in rec["cmds"]:
        m = re.match(r'cs (\d+) "(.*)"\s*$', s, re.S)
        if not m: continue
        idx = int(m.group(1))
        if idx == CS_ROUND:
            r = _RSTART.match(s)
            if r: by_gs.setdefault(gs, []).append((t, 0, "start", int(r.group(1)), ""))    # round start first at a tie
            elif "\\time\\" in s: by_gs.setdefault(gs, []).append((t, 0, "countdown", 0, ""))
        elif idx in (6, 7) or CS_PLAYERS <= idx < CS_PLAYERS + 64:
            by_gs.setdefault(gs, []).append((t, 2, "cs", idx, m.group(2)))
    for t, gs, s in rec["cmds"]:
        if s.startswith("scores_ca "):
            try:
                n = s.split()[1:]; F = 16
                rows = [n[3 + i * F: 3 + (i + 1) * F] for i in range(int(n[0]))]
                # everyone on red or blue starts the round; field 15 ("alive") still shows the last round during the
                # countdown, so players who died then would be missed
                roster = {int(r[0]): int(r[1]) for r in rows if len(r) == F and r[1] in ("1", "2")}
            except (ValueError, IndexError): continue
            by_gs.setdefault(gs, []).append((t, 2, "sb", roster, ""))
    for gs, t, a, v, *_ in rec["obits"]:
        by_gs.setdefault(gs, []).append((t, 1, "kill", a, v))
    for gs, evs in by_gs.items():
        evs.sort(key=lambda e: (e[0], e[1]))
        sid, team, score = {}, {}, {}
        rnd = alive = last = decided = sb = None; ended = countdown = began = -1; dead = set()
        def finish():
            nonlocal alive, last, decided
            x = decided[1]
            mine = next((s for s, i in sid.items() if i == me), None)
            if last and mine is not None and team.get(mine) == (1 if x == 6 else 2):
                # won on time: the round lasted its whole time limit, with enemies still alive (then they count too);
                # otherwise every enemy you faced died (one who left the game or the team before that doesn't count)
                timed = bool(rtl.get(gs)) and decided[0] - began >= rtl[gs] - 1000 and last[1] > last[3]
                out.append((gs, rnd, last[0], decided[0], last[1] if timed else last[3], last[2], timed))
            ended = decided[0]
            alive = last = decided = None
        for t, _, kind, x, y in evs:
            # commands carry the previous snapshot's time: the kill that decides a round can come up to a snapshot after
            # the score change, so the round is closed at the first event after that
            if decided and t > decided[0] + 100: finish()
            if kind == "cs":
                if CS_PLAYERS <= x < CS_PLAYERS + 64:
                    slot = x - CS_PLAYERS; sid[slot] = steam(y) if y else None
                    tm = _TEAM.search(y or ""); team[slot] = int(tm.group(1)) if tm else 0
                elif x in (6, 7):
                    old = score.get(x); score[x] = y
                    if alive is not None and old is not None and y != old and t >= 0 and not decided:
                        decided = (t, x)                                   # the round is decided
            elif kind == "sb":
                sb = (t, x)
            elif kind == "countdown":
                countdown = t
            elif kind == "start":
                rnd = x; last = None; dead = set(); began = t
                if sb and sb[0] >= countdown > ended:             # sent during this round's countdown: who is playing
                    for s, tm in sb[1].items(): team[s] = tm
                    alive = set(sb[1])
                else: alive = {s for s, tm in team.items() if tm in (1, 2) and sid.get(s)}
                mine = next((s for s, i in sid.items() if i == me), None)
                if mine is None or mine not in alive or sum(1 for s in alive if team[s] == team[mine]) < 2: alive = None
            elif kind == "kill" and alive is not None:
                a, v = x, y
                mine = next((s for s, i in sid.items() if i == me), None)
                # a teammate the roster missed kills or dies: they were alive, so you weren't last (one who already died
                # this round can still score: a trade in the same instant, or a grenade landing after their death)
                for s in (a, v):
                    if s >= 0 and s != mine and s not in alive and s not in dead and team.get(s) == team.get(mine):
                        alive.add(s); last = None
                if last and a >= 0 and sid.get(a) == me and a != v: last[2] += 1
                if last and team.get(v) in (1, 2) and team.get(v) != team.get(mine) and v in alive:
                    if t > last[0] or a == mine: last[3] += 1     # an enemy who was still alive when you became last
                    else: last[1] -= 1                            # one your teammate took down as he died: not yours to face
                alive.discard(v); dead.add(v)
                mine = next((s for s, i in sid.items() if i == me), None)
                if mine is None or mine not in alive:                 # you died: no clutch this round
                    if not decided: alive = last = None
                    continue
                if last is None and [s for s in alive if team.get(s) == team[mine]] == [mine]:
                    last = [t, sum(1 for s in alive if team.get(s) not in (team[mine], 0)), 0, 0]
        if decided: finish()
    return out


def life_starts(rec):
    """{gs: sorted round-start times} and {gs: [(death time, victim slot)]} - a player's life starts at the later of the two."""
    rs, deaths = {}, {}
    for t, gs, s in rec["cmds"]:
        m = re.match(r'cs 661 "(.*)', s, re.S)
        if m and "\\time\\" not in m.group(1) and re.search(r"\\round\\\d+", m.group(1)): rs.setdefault(gs, []).append(t)
    for o in rec["obits"]: deaths.setdefault(o[0], []).append((o[1], o[3]))
    return rs, deaths


_MAPNAME = re.compile(r"\\mapname\\([^\\]+)", re.I)

def map_names(rec, demo):
    """{gamestate: map name} from the server info, else the demo's file name."""
    out = {}
    for idx, gs, text in (rec or {}).get("cs", []):
        if idx == 0:
            m = _MAPNAME.search(text)
            if m: out[gs] = m.group(1).strip().lower()
    return out, demo_map(demo).lower()


def pixel_share(g, vslot, t, maps, gs, folder):
    """How much of the player was in sight (0..1) when your rail killed them, or None when not known."""
    import mapsight
    names, fallback = maps
    shot = [x for x in g.get("railgeo", []) if t - 100 <= x[0] <= t + 50 and any(h[0] == vslot for h in x[3])]
    if not shot: return None
    st, a, b, hs = min(shot, key=lambda x: abs(x[0] - t))
    v, hit, org, sol = next(h for h in hs if h[0] == vslot)
    if org is None: return None
    try: return mapsight.sight(names.get(gs, fallback), folder, a, b, hit, org, sol)
    except Exception: return None


def weapon_moments(demo, rec, tl, ws, cfg, moments, folder=None):
    """LG kills / rail kills / pixel rails with their stats, and the same stats on Kills-on-players moments."""
    import weaponstats
    me = cfg["me"].strip()
    players = {p["steamid"].strip(): p["label"].strip() for p in cfg["players"] if p.get("steamid", "").strip()}
    rs, deaths = life_starts(rec)
    maps = map_names(rec, demo)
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
            hi, sh, at = weaponstats.rail_on_victim(g, vslot, t, life, times=True)
            # the clip starts at the first of those hits: they can be spread over the victim's whole life, and
            # a clip from just before the kill showed only the last one or two
            t_first = min(at + [t])
            stat, val = f"{hi} rail{'s' if hi != 1 else ''} on them · {sh} shot{'s' if sh != 1 else ''}", hi
            keep = cfg["railkills"]["on"] and hi >= cfg["railkills"]["min"]
            title, finder, who = f"Rail kill · {hi} hit{'s' if hi != 1 else ''}", "railkills", f"rail{hi}"
            if t - t_first >= 1000: title += f" in {(t - t_first) / 1000:.0f} s"
        for m in moments:                       # same kill already listed (Kills on players): add the stat
            if m["finder"] == "kills" and m["gs"] == gs and m["t0"] == t: m["stat"], m["statval"] = stat, val
        if keep:
            t0 = t_first if mod == "railgun" else t
            out.append(dict(id=mid(demo, finder, gs, t, who), finder=finder, demo=demo, date=demo_date(demo), map=demo_map(demo),
                            gs=gs, t0=t0, t1=t, round=rnd, title=title, who=who, detail="", score=val,
                            weapon=weapon_name(mod), opponents=opp, kills=1, stat=stat, statval=val))
        px = cfg.get("pixelrail") or {}
        if mod == "railgun" and px.get("on") and folder:
            r = pixel_share(g, vslot, t, maps, gs, folder)
            if r is not None and r * 100 <= px.get("max", 25):
                pct = max(1, round(r * 100))       # in the id too: kept at 1 minimum so earlier renders still match
                shown = f"{pct}%" if round(r * 100) >= 1 else "under 1%"
                out.append(dict(id=mid(demo, "pixelrail", gs, t, f"px{pct}"), finder="pixelrail", demo=demo, date=demo_date(demo),
                                map=demo_map(demo), gs=gs, t0=t, t1=t, round=rnd, title=f"Pixel rail · {shown} in sight",
                                who=f"px{pct}", detail="", score=100 - pct, weapon=weapon_name(mod), opponents=opp, kills=1,
                                stat=f"{shown} of them in sight", statval=pct))
    return out


def find(demo, rec, pats, cfg, tl=None):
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
    if tl is None: tl = _timeline(rec) if rec else []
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
        wk = cfg.get("weapons") or {}
        if wk.get("on"):
            mods = {x: w for w, ms in WEAPON_MODS.items() if wk.get(w) for x in ms}
            for gs, t, a, v, mod, rnd, an, vn, *_ in tl:
                w = mods.get(mod.strip().lower())
                if a == me and w and v != me:
                    who, splash = player_name(v, vn, players), mod.strip().lower().endswith("splash")
                    add("weapons", gs, t, t, f"{weapon_name(mod.replace(' splash', ''))} kill{' (splash)' if splash else ''} · {who}",
                        f"{w}-{(players.get(v) or vn or 'kill').lower()}", "", rnd, weapon=weapon_name(mod), opponents=who)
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
        if cfg.get("roundkills", {}).get("on"):    # rounds (Clan Arena and other round modes) with N+ of your kills
            rounds = {}
            for gs, t, a, v, mod, rnd, an, vn, *_ in tl:
                if a == me and rnd: rounds.setdefault((gs, rnd), []).append((t, v, vn, mod))
            for (gs, rnd), ks in sorted(rounds.items()):
                if len(ks) >= cfg["roundkills"]["min"]:
                    span = (ks[-1][0] - ks[0][0]) / 1000
                    guns = [weapon_name(k[3]) for k in ks]
                    add("roundkills", gs, ks[0][0], ks[-1][0], f"{len(ks)} kills in round {rnd}" + (f" · {span:.0f} s" if span >= 1 else ""),
                        f"roundkills{len(ks)}", _counted(guns), rnd, len(ks), guns[0] if len(set(guns)) == 1 else "",
                        _counted(player_name(k[1], k[2], players) for k in ks))
        if cfg["impressive"]["on"]:
            _imp.STEAMID = me
            for r in _imp.analyse(rec):
                if r["impressives"] >= cfg["impressive"]["min"]:
                    add("impressive", r["gameState"], r["startMs"], r["endMs"], f"{r['impressives']} Impressives",
                        f"impressive{r['impressives']}", f"{r['kills']} kills · {r['damage']} damage", r["rounds"], r["impressives"])
    if rec and cfg.get("directs", {}).get("on"):
        for gs, rnd, hs in direct_rockets(rec, me):
            if len(hs) < cfg["directs"]["min"]: continue
            n, k = len(hs), sum(1 for h in hs if h[3])
            span = (hs[-1][0] - hs[0][0]) / 1000
            where = f" in round {rnd}" if rnd else ""
            add("directs", gs, hs[0][0], hs[-1][0], f"{n} direct rocket{'s' if n != 1 else ''}{where}" + (f" · {span:.0f} s" if span >= 1 else ""),
                f"directs{n}", f"{k} kill{'s' if k != 1 else ''}" if k else "", rnd or "", n, "Rocket",
                _counted(player_name(h[1], h[2], players) for h in hs if h[3]))
    if rec and cfg.get("clutch", {}).get("on"):
        for gs, rnd, t0, t1, n, k, timed in clutches(rec, me):
            if n >= cfg["clutch"]["min"]:
                add("clutch", gs, t0, t1, f"Last standing · won 1v{n}" + (" on time" if timed else ""), f"clutch1v{n}",
                    f"{k} kill{'s' if k != 1 else ''} after", rnd, n)
    if rec and cfg["multirail"]["on"]:     # one rail shot = your rail kills at the same server time
        shots = {}
        for gs, t, a, v, mod, *_ in tl:
            if a == me and mod == "railgun": shots[(gs, t)] = shots.get((gs, t), 0) + 1
        for (gs, t), n in sorted(shots.items()):
            if n >= max(2, cfg["multirail"]["min"]): pats = pats + [(gs, t, t, PAT_MULTIRAIL)]
    names = {PAT_FLICK: ("flick", "Flick rail"), PAT_MIDAIR: ("midair", "Mid-air"), PAT_MULTIRAIL: ("multirail", "Multi-kill rail")}
    for gs, s, e, typ in pats:
        f, title = names[typ]
        add(f, gs, s, e, title, f, f"{(e - s) / 1000:.1f} s")
    enrich(out, tl, cfg)
    return out


def _streak_moments(fn, st):
    return [dict(id=mid(fn, "railstreak", s["gameState"], s["startMs"]), finder="railstreak", demo=fn, date=demo_date(fn),
                 map=demo_map(fn), gs=s["gameState"], t0=s["startMs"], t1=s["endMs"], round=s["rounds"],
                 title=f"{s['hits']} rails in a row", who=f"railstreak{s['hits']}", detail="", score=s["hits"]) for s in st]


def rail_streaks(path, cfg):
    import railstreak
    st, _ = railstreak.scan(path, cfg["railstreak"]["min"], cfg["railstreak"].get("split", True))
    return _streak_moments(os.path.basename(path), st)


def _safe_streaks(path, cfg):
    try: return rail_streaks(path, cfg)
    except Exception: return []


_executor = None
# How much of the PC the slow finders and the demo index may use: a share of the cores, always at below-normal
# priority so games, browsers and the desktop stay responsive while it works.
CPU_USE = "balanced"


def workers(mode=None):
    n = os.cpu_count() or 4
    return max(1, {"light": min(4, max(1, n // 4)), "balanced": n // 2, "full": min(n - 2, 16)}.get(mode or CPU_USE, n // 2))


def lower_priority():
    """This process at below-normal priority, so scanning never makes the PC sluggish."""
    import plat; plat.lower_process_priority()


def _pool():
    global _executor
    if _executor is None:
        from concurrent.futures import ProcessPoolExecutor
        import multiprocessing          # spawn everywhere: forking (Linux's default) copies the server's threads and locks
        _executor = ProcessPoolExecutor(workers(), mp_context=multiprocessing.get_context("spawn"), initializer=lower_priority)
    return _executor


def stop_pool(force=False):
    """Ends the worker processes (on quit or crash recovery: force=True terminates immediately; after a job
    or resize, force=False waits cleanly so workers don't leave orphaned scratch folders)."""
    global _executor
    ex, _executor = _executor, None
    if ex is None: return
    if force:
        for p in list((getattr(ex, "_processes", None) or {}).values()):
            try: p.terminate()
            except Exception: pass
        try: ex.shutdown(wait=False, cancel_futures=True)
        except Exception: pass
    else:
        try: ex.shutdown(wait=True, cancel_futures=True)
        except Exception: pass


def _records(u, paths):
    """The kill feed + commands + configstrings: from the Rust reader (one fast read), else from UDT."""
    import qldemo
    if not qldemo._rust(): return _parse(u, paths)
    out = {}
    for i, p in enumerate(paths):
        try: out[i] = qldemo.records(p)
        except Exception: pass                      # unreadable demo: no moments from it, as with UDT
    return out


def _udt_part(dll, paths, cfg, needs_parse):
    """The demo-reading half of a scan for some demos: (kill feed records, pattern hits), keyed by index into paths.
    With the Rust reader both come from one read of each demo; else from UDT."""
    import qldemo
    pats_on = cfg["flick"]["on"] or cfg["midair"]["on"]
    if qldemo.can_find_patterns():
        recs, pats = {}, {}
        if needs_parse or pats_on:
            for i, p in enumerate(paths):
                try: r = qldemo.records(p, cfg, want_records=needs_parse)
                except Exception: continue          # unreadable demo: no moments from it, as with UDT
                if r["pats"]: pats[i] = r["pats"]
                if needs_parse: recs[i] = r
        return recs, pats
    with _lock:
        u = udt(dll)
        return (_records(u, paths) if needs_parse else {}), _patterns(u, paths, cfg)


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
            stop_pool(force=True)
    return [(o, fn(p)) for o, p in parts]


def _scan_part(dll, folder, files, cfg):
    """Reads a slice of demos and runs all enabled finders on them, inside one worker process."""
    paths = [os.path.join(folder, f) for f in files]
    needs_parse = any(cfg.get(k, {}).get("on") for k in FINDERS)
    recs, pats = _udt_part(dll, paths, cfg, needs_parse)
    tls = {i: _timeline(r) for i, r in recs.items()}
    me = cfg["me"].strip()
    want_ws = any(cfg.get(k, {}).get("on") for k in WEAPON_FINDERS)
    want_rs = cfg["railstreak"]["on"]
    need_ents = cfg["railkills"]["on"] or cfg["kills"]["on"] or cfg.get("pixelrail", {}).get("on")
    min_streak = cfg["railstreak"]["min"] if want_rs else 0
    split_streaks = cfg["railstreak"].get("split", True)
    if want_ws:
        import weaponstats
    out = {}
    for i, f in enumerate(files):
        tl = tls.get(i, [])
        ms = find(f, recs.get(i), pats.get(i, []), cfg, tl=tl)
        st_ms = None
        if want_ws and any(x[2] == me and x[4] in ("lightning", "railgun") for x in tl):
            if min_streak:
                ws_i, st = weaponstats.analyse(paths[i], entities=need_ents, min_streak=min_streak, split_streaks=split_streaks)
                st_ms = _streak_moments(f, st)
            else:
                ws_i = weaponstats.analyse(paths[i], entities=need_ents)
            ms += weapon_moments(f, recs[i], tl, ws_i, cfg, ms, folder=folder)
        if want_rs and st_ms is None:
            st_ms = _safe_streaks(paths[i], cfg)
        if st_ms:
            enrich(st_ms, tl, cfg)
            ms += st_ms
        out[f] = ms
    return out


def scan_batch(dll, folder, files, cfg, sizes=None):
    """{file: [moments]} for a batch of demo file names in one folder."""
    from functools import partial
    w = min(workers(), len(files) // 4 or 1)
    size_of = (lambda f: sizes.get(f, 0)) if sizes is not None else (lambda f: os.path.getsize(os.path.join(folder, f)))
    by_size = sorted(files, key=size_of, reverse=True)
    balanced = [f for r in range(w) for f in by_size[r::w]]
    out = {}
    for _, part in parallel_udt(partial(_scan_part, dll, folder, cfg=cfg), balanced):
        out.update(part)
    return out
