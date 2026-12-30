"""Per-demo match stats for the Matches tab, from UDT's JSON analysis (GameState + Obituaries + Stats + raw commands
and config strings). One record per demo: your line of the scoreboard, everyone's line, the result, and who you killed
and who killed you, by SteamID. About 0.1 s per demo.
Also matches QL's end-of-match screenshots (baseq3/screenshots, named like the demo but with the match-end time)."""
import bisect, ctypes as C, datetime as dt, json, os, re, shutil, tempfile
import engine

PLUGINS = (1, 2, 3, 4, 5)        # GameState, Obituaries, Stats, RawCommands, RawConfigStrings
CS_PLAYERS = 529
NAMES_V = 2          # index records older than this have UDT's shortened names ("Wai Chang" -> "Chang")
STAMP = re.compile(r"(\d{4})_(\d{2})_(\d{2})-(\d{2})_(\d{2})_(\d{2})")
NAME = re.compile(r"^(?P<type>[A-Za-z0-9]+)-(?:.*-)?(?P<map>[^-]+)-\d{4}_\d{2}_\d{2}-\d{2}_\d{2}_\d{2}")
_STEAM_RE = re.compile(r"\\st\\(\d+)")
_NAME_RE = re.compile(r"(?:^|\\)n\\([^\\]*)")
_COLOR_RE = re.compile(r"\^.")
_CS_RE = re.compile(r'cs (\d+) "(.*)', re.S)
_ROUND_RE = re.compile(r'cs 661 "\\round\\\d+"')


WEAPONS = (("rail", "Rail"), ("lightning", "LG"), ("rocket", "Rocket"), ("grenade", "Grenade"), ("plasma", "Plasma"),
           ("heavy machine", "HMG"), ("machine", "MG"), ("shotgun", "Shotgun"), ("gauntlet", "Gauntlet"), ("bfg", "BFG"),
           ("nail", "Nailgun"), ("chain", "Chaingun"), ("prox", "Prox mine"), ("telefrag", "Telefrag"))


def weapon_of(cause):
    c = (cause or "").lower()
    return next((w for k, w in WEAPONS if k in c), "Other")


def stamp(fname):
    m = STAMP.search(fname)
    return dt.datetime(*map(int, m.groups())) if m else None


class _ParseArg(C.Structure):
    _pack_ = 1
    _fields_ = [("PlugIns", C.POINTER(C.c_uint32)), ("OutputFolderPath", C.c_char_p), ("MessageCb", C.c_void_p),
                ("ProgressCb", C.c_void_p), ("ProgressContext", C.c_void_p), ("CancelOperation", C.c_void_p),
                ("PerformanceStats", C.c_void_p), ("Reserved1", C.c_void_p), ("PlugInCount", C.c_uint32),
                ("GameStateIndex", C.c_int32), ("FileOffset", C.c_uint32), ("Flags", C.c_uint32),
                ("MinProgressTimeMs", C.c_uint32), ("Reserved2", C.c_int32)]

class _MultiParseArg(C.Structure):
    _pack_ = 1
    _fields_ = [("FilePaths", C.POINTER(C.c_char_p)), ("OutputErrorCodes", C.POINTER(C.c_int32)),
                ("FileCount", C.c_uint32), ("MaxThreadCount", C.c_uint32)]

class _JSONArg(C.Structure):
    _pack_ = 1
    _fields_ = [("ConsoleOutput", C.c_uint32), ("Reserved1", C.c_int32)]


def _steam(val):
    m = _STEAM_RE.search(val)
    return m.group(1) if m else None


def _name(val):
    m = _NAME_RE.search(val)
    return _COLOR_RE.sub("", m.group(1)) if m else ""


def _slot_history(j):
    """{gs: [(time, slot, steamid, name)]} from the gamestate config strings plus later 'cs 529+n' updates."""
    ev = {}
    for c in j.get("rawConfigStrings", []):
        i = c["index"]
        if CS_PLAYERS <= i < CS_PLAYERS + 64:
            ev.setdefault(c["gameStateNumber"], []).append((-1, i - CS_PLAYERS, _steam(c["rawString"]), _name(c["rawString"])))
    for c in j.get("rawCommands", []):
        m = _CS_RE.match(c["rawCommand"])
        if m and CS_PLAYERS <= int(m.group(1)) < CS_PLAYERS + 64:
            v = m.group(2).rstrip('"\n')
            ev.setdefault(c["gameStateNumber"], []).append((c["serverTime"], int(m.group(1)) - CS_PLAYERS, _steam(v), _name(v)))
    for k in ev: ev[k].sort(key=lambda e: e[0])
    return ev


def _slots_at(hist, t):
    s = {}
    for when, slot, sid, name in hist:
        if when > t: break
        s[slot] = (sid, name)
    return s


BURST_GAP = 3000      # kills at most this far apart make one burst (the Frag runs default)


def round_cards(path, gs, me, rounds, kills, clock, total_dmg=None):
    """Adds what the round cards show to each CA round of events(): when it really ended, win or loss and the team
    score after it, your damage and Impressives from the scoreboard (the difference between the one sent before the
    round and the one after it; None when one is missing), your hit times (only while the demo shows you), your kill
    and death times, your best burst and Last standing. The round dicts are changed in place."""
    import impressives, qldemo
    rec = qldemo.records(path)
    evs = sorted(((t, s) for t, g, s in rec["cmds"] if g == gs and t >= 0), key=lambda e: e[0])
    cs = {i: s for i, g, s in rec["cs"] if g == gs}
    team_of = lambda v: (re.search(r"\\t\\(\d+)", v) or [0, "0"])[1]
    slots = {i: (_steam(cs[CS_PLAYERS + i]), team_of(cs[CS_PLAYERS + i])) for i in range(64) if CS_PLAYERS + i in cs}
    sbs, marks, info = [], [], {}        # marks: (t, kind, value) for round ends and team scores
    starts = {r["t"] for r in rounds}
    score = {6: cs.get(6, "0"), 7: cs.get(7, "0")}
    for t, s in evs:
        if s.startswith("scores_ca "):
            try: sbs.append((t, impressives.scoreboard(s)))
            except (ValueError, IndexError): pass
            continue
        m = _CS_RE.match(s)
        if not m: continue
        idx, val = int(m.group(1)), m.group(2).rstrip('"\n')
        if CS_PLAYERS <= idx < CS_PLAYERS + 64: slots[idx - CS_PLAYERS] = (_steam(val), team_of(val))
        elif idx in (6, 7):
            if val != score[idx]: marks.append((t, "score", idx)); score[idx] = val
            marks.append((t, "scores", (score[6], score[7])))
        elif idx == 662 and val == "-1": marks.append((t, "end", None))
        elif idx == 661 and t in starts and "\\time\\" not in val:
            sl = next((k for k, v in slots.items() if v[0] == me), None)
            rn = re.search(r"\\round\\(\d+)", val)
            info[t] = (sl, slots[sl][1] if sl is not None else "0", int(rn.group(1)) if rn else 0)
    # the damage numbers the game shows over players hit: (time, attacker slot, amount); a telefrag shows 100,000,
    # which the game's own stats don't count
    plums = [(t, a, d) for g, t, _, a, d, w in rec.get("dmg", []) if g == gs and 0 < d < 10000]
    clutch = {c[1]: c for c in engine.clutches(rec, me) if c[0] == gs}
    block, before, last_after = [], None, None
    for i, r in enumerate(rounds):
        s, nxt = r["t"], r["te"]
        sl, team, real_n = info.get(s, (None, "0", 0))
        end = next((t for t, k, _ in marks if k == "end" and s < t <= nxt), None)
        r["end"] = end or nxt; r["ce"] = clock(r["end"])
        won = next((v for t, k, v in marks if k == "score" and s < t <= nxt + 200), None)
        r["res"] = "" if won is None or team not in ("1", "2") else ("W" if (won == 6) == (team == "1") else "L")
        sc = next((v for t, k, v in reversed(marks) if k == "scores" and t <= nxt + 200), None)
        r["score"] = ([int(sc[0]), int(sc[1])] if team == "1" else [int(sc[1]), int(sc[0])]) if sc and team in ("1", "2") else None
        r["dmg"] = r["imp"] = r["dmgj"] = None
        if not block:                      # damage: scoreboard before the first round of a block of rounds ...
            prev_end = rounds[i - 1]["end"] if i else -1
            before = last_after or next((b for t, b in reversed(sbs) if prev_end - 50 <= t <= s), None)
            if real_n == 1 and sl is not None: before = {sl: {"dmg": 0, "imp": 0}}     # a match's stats start at 0
        block.append(r)
        last_r = i == len(rounds) - 1      # the last round's scoreboard can come well after the match ends
        after = last_after = next((b for t, b in sbs if r["end"] - 50 <= t and (last_r or t <= nxt + 100)), None)
        if after or i == len(rounds) - 1:  # ... and the first one after a round: rounds without one in between join
            if sl is not None and before and after and sl in before and sl in after and after[sl]["dmg"] >= before[sl]["dmg"]:
                d, im = after[sl]["dmg"] - before[sl]["dmg"], after[sl]["imp"] - before[sl]["imp"]
                if len(block) == 1: r["dmg"], r["imp"] = d, im
                else:
                    for x in block: x["dmgj"] = {"r": f'{block[0]["n"]}–{block[-1]["n"]}', "dmg": d, "imp": im}
            block = []
        mine_d = [(t, d) for t, a, d in plums if a == sl and s <= t <= r["end"] + 200] if sl is not None else []
        r["hits"] = [[t, d] for t, d in mine_d]
        if plums:                          # damage from the damage numbers: exact for every round
            r["dmg"], r["dmgj"] = sum(d for _, d in mine_d), None
        mine = [k for k in kills if s <= k["t"] <= r["end"] + 200]
        r["kt"] = [k["t"] for k in mine if k["me"] == "k"]
        r["dt"] = next((k["t"] for k in mine if k["me"] == "d"), None)
        best, run = None, []
        for t in r["kt"]:
            run = run + [t] if run and t - run[-1] <= BURST_GAP else [t]
            if len(run) >= 2 and (not best or len(run) > best["n"] or (len(run) == best["n"] and run[-1] - run[0] < best["t1"] - best["t0"])):
                best = {"n": len(run), "t0": run[0], "t1": run[-1]}
        r["burst"] = best
        c = clutch.get(r["n"])
        r["last"] = {"n": c[4], "t": c[2], "timed": c[6]} if c else None
    if plums:
        for r in rounds: r["dmgj"] = None    # every round has its own damage: no joined blocks
    # demos that stop before the final scoreboard: the closing rounds get the match total minus the rest
    tail = []
    for r in reversed(rounds):
        if r["dmg"] is not None or r["dmgj"]: break
        tail.insert(0, r)
    if tail and total_dmg and not plums and all(r["dmg"] is not None or r["dmgj"] for r in rounds[:len(rounds) - len(tail)]):
        known = sum(r["dmg"] for r in rounds if r["dmg"] is not None) + sum({r["dmgj"]["r"]: r["dmgj"]["dmg"] for r in rounds if r["dmgj"]}.values())
        if total_dmg >= known:
            if len(tail) == 1: tail[0]["dmg"] = total_dmg - known
            else:
                for r in tail: r["dmgj"] = {"r": f'{tail[0]["n"]}–{tail[-1]["n"]}', "dmg": total_dmg - known, "imp": None}


def record(fname, j, me):
    """Index record for one demo's UDT JSON."""
    rec = {"nv": NAMES_V, "file": fname, "date": engine.demo_date(fname), "map": engine.demo_map(fname),
           "when": (stamp(fname) or dt.datetime(1970, 1, 1)).strftime("%Y-%m-%d %H:%M"), "played": False}
    matches = j.get("matchStats") or []
    if not matches: return rec
    hist = _slot_history(j)
    best = None
    for m in matches:          # the match you played in (longest if several), else the last one
        gsn = m.get("gameStateIndex", 0) + 1
        slots = _slots_at(hist.get(gsn, []), m.get("endTime", 0))
        mine = next((p for p in m.get("playerStats", []) if slots.get(p["clientNumber"], (None,))[0] == me
                     and p.get("team") in ("red", "blue", "free")), None)
        key = (mine is not None, m.get("duration", 0))
        if best is None or key > best[0]: best = (key, m, gsn, slots, mine)
    _, m, gsn, slots, mine = best
    if m.get("map"): rec["map"] = m["map"].lower()
    rec.update(type=m.get("gameTypeShort", ""), dur=round(m.get("duration", 0) / 1000), forfeit=bool(m.get("forfeited")),
               winner=m.get("winner", ""), first=[m.get("firstPlaceScore"), m.get("secondPlaceScore")])
    players = []
    for p in m.get("playerStats", []):
        sid, nm = slots.get(p["clientNumber"], (None, ""))
        players.append({"sid": sid or "", "name": nm or p.get("cleanName"), "team": p.get("team", ""), "score": p.get("score", 0),
                        "kills": p.get("kills", 0), "deaths": p.get("deaths", 0), "acc": p.get("accuracy", 0),
                        "dmg": p.get("damageGiven", 0), "imp": p.get("impressives", 0), "exc": p.get("excellents", 0)})
    rec["players"] = sorted(players, key=lambda p: -p["score"])
    if mine and (mine.get("kills") or mine.get("deaths") or mine.get("damageGiven")):
        rec["played"] = True
        rec["me"] = {"team": mine.get("team"), "score": mine.get("score", 0), "kills": mine.get("kills", 0), "deaths": mine.get("deaths", 0),
                     "acc": mine.get("accuracy", 0), "dmg": mine.get("damageGiven", 0), "imp": mine.get("impressives", 0),
                     "exc": mine.get("excellents", 0), "gaunt": mine.get("gauntlets", 0), "perfect": mine.get("perfect", 0),
                     "best": mine.get("bestWeapon", ""), "bestAcc": mine.get("bestWeaponAccuracy", 0),
                     "name": slots.get(mine["clientNumber"], (None, ""))[1] or mine.get("cleanName", "")}
        w = (m.get("winner") or "").lower()
        if mine.get("team") in ("red", "blue"):
            a, b = m.get("firstPlaceScore"), m.get("secondPlaceScore")
            rec["result"] = "D" if a is not None and a == b else ("W" if w == mine["team"] else "L")
        else:
            rec["result"] = "W" if w and w == (mine.get("cleanName") or "").lower() else "L" if m.get("gameTypeShort") == "1v1" else ""
        # who you killed / who killed you, inside this match
        killed, killed_by, names, frags_w, deaths_w = {}, {}, {}, {}, {}
        h = hist.get(gsn, [])
        # CA rounds: who drew first blood (first death after each round start)
        starts = sorted(c["serverTime"] for c in j.get("rawCommands", []) if c["gameStateNumber"] == gsn
                        and _ROUND_RE.match(c["rawCommand"]))
        obits = [o for o in j.get("obituaries", []) if o["gameStateNumber"] == gsn]
        first = {}
        for o in obits:
            if o["causeOfDeath"] in ("team switch", "thaw"): continue
            r = bisect.bisect_right(starts, o["serverTime"])
            if r and r not in first: first[r] = o
        fb = fd = 0
        for o in first.values():
            s = _slots_at(h, o["serverTime"])
            a = o.get("attackerClientNumber", -1)       # UDT leaves it out for deaths to the map (falls, lava...)
            if a >= 0 and s.get(a, (None,))[0] == me and a != o["targetClientNumber"]: fb += 1
            if s.get(o["targetClientNumber"], (None,))[0] == me: fd += 1
        rec.update(rounds=len(starts), fb=fb, fd=fd)
        t_start, t_end = m.get("startTime", 0), m.get("endTime", 1 << 40)
        s, hi, thaws, my_kills = {}, 0, 0, 0
        for o in obits:
            ot = o["serverTime"]
            if not (t_start <= ot <= t_end): continue
            a, v = o.get("attackerClientNumber", -1), o["targetClientNumber"]
            if a == v or a < 0 or a >= 64: continue
            while hi < len(h) and h[hi][0] <= ot:
                _, slot, sid, nm = h[hi]; s[slot] = (sid, nm); hi += 1
            asid, vsid = s.get(a, (None,))[0], s.get(v, (None,))[0]
            if o["causeOfDeath"] == "thaw":     # freeze tag: a teammate thawed, its own stat rather than a kill
                if asid == me: thaws += 1
                continue
            w = weapon_of(o["causeOfDeath"])
            if asid == me and vsid != me: my_kills += 1           # every kill, players without a SteamID too
            if asid == me and vsid and vsid != me:
                killed[vsid] = killed.get(vsid, 0) + 1; names[vsid] = s[v][1] or o.get("targetCleanName")
                frags_w[w] = frags_w.get(w, 0) + 1
            elif vsid == me and asid and asid != me:
                killed_by[asid] = killed_by.get(asid, 0) + 1; names[asid] = s[a][1] or o.get("attackerCleanName")
                deaths_w[w] = deaths_w.get(w, 0) + 1
        if rec.get("type") == "FT":
            rec["thaws"] = thaws
            # Only when the game's own count is exactly kills + thaws is it counting thaws: then it's corrected, here
            # and in the scoreboard table, so both agree. Otherwise the game's figure stands.
            me_row = rec.get("me")
            if thaws and isinstance(me_row, dict) and me_row.get("kills") == my_kills + thaws:
                me_row["kills"] = my_kills
                for p in rec.get("players") or []:
                    if p.get("sid") == me and p.get("kills") == my_kills + thaws: p["kills"] = my_kills
        rec.update(killed=killed, killedBy=killed_by, names=names, fragsW=frags_w, deathsW=deaths_w,
                   window=[gsn, m.get("startTime", 0), m.get("endTime", 0)])
    return rec


def index_part(dll, folder, files, me, tmp):
    """index_batch in a worker process: each process gets its own scratch folder."""
    return index_batch(dll, folder, files, me, f"{tmp}_{os.getpid()}")


def index_batch(dll, folder, files, me, tmp):
    """{file: record} for a batch of demo file names."""
    os.makedirs(tmp, exist_ok=True)
    for f in os.listdir(tmp):
        try: os.remove(os.path.join(tmp, f))
        except OSError: pass
    out = {}
    try:
        with engine._lock:
            u = engine.udt(dll)
            plugins = (C.c_uint32 * len(PLUGINS))(*PLUGINS)
            paths = (C.c_char_p * len(files))(*[os.path.join(folder, f).encode("utf-8") for f in files])
            errs = (C.c_int32 * len(files))()
            pa = _ParseArg(PlugIns=plugins, OutputFolderPath=tmp.encode("utf-8"), PlugInCount=len(PLUGINS), GameStateIndex=-1)
            u.udtSaveDemoFilesAnalysisDataToJSON(C.byref(pa), C.byref(_MultiParseArg(paths, errs, len(files), 1)), C.byref(_JSONArg(0, 0)))
        for f in files:
            p = os.path.join(tmp, os.path.splitext(f)[0] + ".json")
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    j = json.load(fh)
            except (OSError, ValueError):
                out[f] = {"nv": NAMES_V, "file": f, "date": engine.demo_date(f), "map": engine.demo_map(f), "played": False, "error": True}; continue
            try: out[f] = record(f, j, me)
            except Exception as ex: out[f] = {"nv": NAMES_V, "file": f, "date": engine.demo_date(f), "map": engine.demo_map(f), "played": False, "error": str(ex)[:200]}
            try: os.remove(p)
            except OSError: pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# ------------------------------------------------------------------------------------------------ event log
def events(dll, path, me, tmp):
    """Chat, kills and CA rounds of one demo (the match you played in, else the longest), for the event log.
    Times: t = server time in ms (what cuts use), c = seconds since the match started (negative in warm-up)."""
    os.makedirs(tmp, exist_ok=True)
    req_tmp = tempfile.mkdtemp(prefix="ev_", dir=tmp)
    try:
        pl = (0, 1, 2, 3, 4, 5)
        with engine._lock:
            u = engine.udt(dll)
            plugins = (C.c_uint32 * len(pl))(*pl)
            paths = (C.c_char_p * 1)(path.encode("utf-8")); errs = (C.c_int32 * 1)()
            pa = _ParseArg(PlugIns=plugins, OutputFolderPath=req_tmp.encode("utf-8"), PlugInCount=len(pl), GameStateIndex=-1)
            u.udtSaveDemoFilesAnalysisDataToJSON(C.byref(pa), C.byref(_MultiParseArg(paths, errs, 1, 1)), C.byref(_JSONArg(0, 0)))
        jp = os.path.join(req_tmp, os.path.splitext(os.path.basename(path))[0] + ".json")
        with open(jp, encoding="utf-8", errors="replace") as fh:
            j = json.load(fh)
    finally:
        shutil.rmtree(req_tmp, ignore_errors=True)
    rec = record(os.path.basename(path), j, me)
    if rec.get("window"): gsn, t0, t1 = rec["window"]
    else:
        ms = sorted(j.get("matchStats") or [], key=lambda m: -m.get("duration", 0))
        gsn, t0, t1 = (ms[0].get("gameStateIndex", 0) + 1, ms[0].get("startTime", 0), ms[0].get("endTime", 0)) if ms else (1, 0, 0)
    hist = _slot_history(j).get(gsn, [])
    starts = sorted(c["serverTime"] for c in j.get("rawCommands", []) if c["gameStateNumber"] == gsn
                    and re.match(r'cs 661 "\\round\\\d+"', c["rawCommand"]))
    rnd = lambda t: bisect.bisect_right(starts, t) if starts else 0
    clock = lambda t: round((t - t0) / 1000) if t0 else None
    hist_times = [e[0] for e in hist]
    hist_snaps = []
    _cur = {}
    for _, slot, s_id, s_nm in hist:
        _cur[slot] = (s_id, s_nm)
        hist_snaps.append(dict(_cur))
    def slots_at_fast(t):
        idx = bisect.bisect_right(hist_times, t) - 1
        return hist_snaps[idx] if idx >= 0 else {}
    name = lambda slot, t, clean: (slots_at_fast(t).get(slot, (None, ""))[1] or clean or "")
    sid = lambda slot, t: slots_at_fast(t).get(slot, (None,))[0]
    kills = []
    for o in j.get("obituaries", []):
        if o["gameStateNumber"] != gsn or o["causeOfDeath"] == "team switch": continue
        t, a, v = o["serverTime"], o.get("attackerClientNumber", -1), o["targetClientNumber"]
        world = a < 0 or a >= 64 or a == v
        asid, vsid = (None if world else sid(a, t)), sid(v, t)
        kills.append({"t": t, "c": clock(t), "r": rnd(t), "a": "" if world else name(a, t, o.get("attackerCleanName")),
                      "at": "" if world else o.get("attackerTeam", ""), "v": name(v, t, o.get("targetCleanName")),
                      "vt": o.get("targetTeam", ""), "w": weapon_of(o["causeOfDeath"]), "how": o["causeOfDeath"],
                      "me": ("t" if asid == me else "") if o["causeOfDeath"] == "thaw"   # freeze tag thaw: not a kill or death
                      else "k" if asid == me and vsid != me else "d" if vsid == me else ""})
    chat = [{"t": c["serverTime"], "c": clock(c["serverTime"]), "r": rnd(c["serverTime"]),
             "n": name(c["clientNumber"], c["serverTime"], c.get("cleanPlayerName")) if 0 <= c.get("clientNumber", -1) < 64 else c.get("cleanPlayerName", ""),
             "team": bool(c.get("teamChat")), "me": sid(c.get("clientNumber", -1), c["serverTime"]) == me, "msg": c.get("cleanMessage", "")}
            for c in j.get("chat", []) if c["gameStateNumber"] == gsn]
    rounds = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else (t1 or s)
        ks = [k for k in kills if s <= k["t"] < e and k["how"] != "thaw"]
        rounds.append({"n": i + 1, "t": s, "te": e, "c": clock(s), "ce": clock(e), "kills": len(ks),
                       "mine": sum(k["me"] == "k" for k in ks), "died": any(k["me"] == "d" for k in ks)})
    if rounds:
        try: round_cards(path, gsn - 1, me, rounds, kills, clock, (rec.get("me") or {}).get("dmg"))
        except Exception as ex: rounds[0]["cardErr"] = str(ex)          # the plain round list still works
    return {"gs": gsn - 1, "start": t0, "end": t1, "kills": kills, "chat": chat, "rounds": rounds,
            "first": min([k["t"] for k in kills] + [c["t"] for c in chat] + [t0 or 0]), "last": max([k["t"] for k in kills] + [t1 or 0])}


# ------------------------------------------------------------------------------------------------ screenshots
def shot_index(shots_dir):
    """{(type, map): sorted [(datetime, file)]} of QL's end-of-match screenshots."""
    idx = {}
    if not os.path.isdir(shots_dir): return idx
    for f in os.listdir(shots_dir):
        if not f.lower().endswith(".jpg"): continue
        m, t = NAME.match(f), stamp(f)
        if m and t: idx.setdefault((m.group("type").lower(), m.group("map").lower()), []).append((t, f))
    for v in idx.values(): v.sort()
    return idx


def shot_for(demo, idx, window_min=90):
    """The first screenshot of the same type and map taken after the demo started (within window_min)."""
    m, t = NAME.match(demo), stamp(demo)
    if not (m and t): return ""
    shots = idx.get((m.group("type").lower(), m.group("map").lower()), [])
    i = bisect.bisect_right(shots, (t, "\uffff"))          # first shot taken after the demo started
    return shots[i][1] if i < len(shots) and shots[i][0] <= t + dt.timedelta(minutes=window_min) else ""
