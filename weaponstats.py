"""Per-kill weapon stats for the recording player, from snapshots (playerState + entities) via qldemo.

LG  - the burst of fire that ended in the kill: shots = LG ammo drops (one per 50 ms), hits = PERS_HITS rises while
      holding the LG. A burst ends at a pause of more than BURST_GAP ms. Hits count anyone hit, not only the victim.
Rail- which player each of your rails hit: every rail shot makes a rail-trail event (eType 63, clientNum = shooter)
      and every hit a rail impact event (eType 60, weapon 7, otherEntityNum = player hit). When other players' rails
      land in the same snapshot, only impacts lying on your own rail line are kept.
About 4 s per demo (entities have to be decoded), so it only runs for demos that have an LG or rail kill of yours."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # qldemo lives next to this file (also for worker processes)
import math, re, struct
from qldemo import read_demo

LG, RAIL, PERS_HITS = 6, 7, 1
ET_RAILTRAIL, ET_RAILHIT = 63, 60
BURST_GAP = 300


def fval(v):
    """qldemo returns small integral floats as ints and other floats as raw IEEE bits."""
    if v is None: return 0.0
    if -4096 <= v < 4096: return float(v)
    return struct.unpack("<f", struct.pack("<I", v & 0xFFFFFFFF))[0]


def vec(e, base):
    return tuple(fval(e.get(f"{base}{i}")) for i in range(3))


def seg_dist(p, a, b):
    ab = [b[i] - a[i] for i in range(3)]; ap = [p[i] - a[i] for i in range(3)]
    L = sum(x * x for x in ab) or 1.0
    u = max(0.0, min(1.0, sum(ab[i] * ap[i] for i in range(3)) / L))
    return math.dist(p, [a[i] + u * ab[i] for i in range(3)])


def target(e, ents):
    """(origin, solid) of the player a rail hit landed on: from the Rust reader's extra fields, or (Python reader, every
    entity known) the player's own entity; (None, 0) when not known."""
    if "t_pos0" in e: return vec(e, "t_pos"), e.get("t_solid", 0) or 0
    v = ents.get(e.get("otherEntityNum", -1))
    if v and "pos.trBase0" in v: return vec(v, "pos.trBase"), v.get("solid", 0) or 0
    return None, 0


def analyse(path, entities=True, min_streak=0, split_streaks=True):
    """[{"me": clientNum, "lg": [(t, shots, hits)], "rail": [(t, [victim slots])], "rail_shots": [t],
    "railgeo": [(t, start, end, [(victim, hit point, victim origin or None, victim solid or 0)])]}] per gamestate
    (railgeo only with entities: where each of your hitting rails went, for pixel rails).
    When min_streak > 0, returns (gamestates, rail_streaks) from the same pass (railstreak.Streaks' rules)."""
    out, cur, prev = [], None, None
    streaks = None
    if min_streak:
        from railstreak import Streaks
        streaks = Streaks(min_streak, split_streaks)
    for ev in read_demo(path, entities=entities):
        kind = ev[0]
        if kind == "gamestate":
            if streaks: streaks.gamestate(ev[1]["cs"].get(661, ""))
            cur = {"me": ev[1]["clientNum"], "lg": [], "rail": [], "rail_shots": [], "railgeo": []}; out.append(cur); prev = None
            continue
        if kind == "cmd":
            if streaks: streaks.command(ev[2])
            continue
        if kind != "snap" or cur is None: continue
        t, ps = ev[1], ev[2]
        ents = ev[3] if entities else None
        me = cur["me"]
        if prev and ps.get("clientNum", 0) == me and prev[0].get("clientNum", 0) == me:
            w, p0 = ps.get("weapon"), prev[0]
            nh = ps["pers"][PERS_HITS] - p0["pers"][PERS_HITS]
            if w == LG:
                shot = 1 if ps["ammo"][LG] == p0["ammo"][LG] - 1 else 0
                if shot or nh > 0: cur["lg"].append((t, shot, max(nh, 0)))
            elif w == RAIL and ps["ammo"][RAIL] == p0["ammo"][RAIL] - 1:
                cur["rail_shots"].append(t)
                if streaks: streaks.shot(t, ps["pers"], nh)
                if entities and nh > 0:
                    new = [e for k, e in ents.items() if k >= 64 and (k not in prev[1] or prev[1][k] is not e)]
                    trail = next((e for e in new if e.get("eType") == ET_RAILTRAIL and e.get("clientNum", 0) == me), None)
                    hits = [e for e in new if e.get("eType") == ET_RAILHIT and e.get("weapon") == RAIL]
                    if trail and len(hits) > nh:      # someone else's rail landed too: keep the ones on my line
                        a, b = vec(trail, "origin2_"), vec(trail, "pos.trBase")
                        hits.sort(key=lambda e: seg_dist(vec(e, "pos.trBase"), a, b))
                        hits = hits[:nh]
                    cur["rail"].append((t, [e.get("otherEntityNum", 0) for e in hits]))
                    if trail:
                        cur["railgeo"].append((t, vec(trail, "origin2_"), vec(trail, "pos.trBase"),
                                               [(e.get("otherEntityNum", 0), vec(e, "pos.trBase")) + target(e, ents) for e in hits]))
        prev = (ps, ents)
    if streaks:
        return out, streaks.finish()
    return out


ACC_WEAPONS = {2: "MG", 4: "Grenade", 5: "Rocket", 6: "LG", 7: "Rail", 8: "Plasma", 9: "BFG", 11: "Nailgun",
               13: "Chaingun", 14: "HMG"}
# The game counts a hit per shot that hits someone, not per player hit. The hit counter (PERS_HITS) rises once per
# player damaged, so a rail through two players, or a rocket splashing two, would count twice. For these weapons a
# snapshot adds at most one hit (they fire far slower than the 25 ms between snapshots).
ONE_HIT_PER_SHOT = {4, 5, 7, 9}
ACC_V = 2       # bump when the counting changes: stored numbers are re-counted


def weapon_accuracy(path, window):
    """{weapon: [shots, hits]} for the recording player inside window = [gamestate number (1-based), start ms, end ms].
    Shots = ammo drops while holding the weapon, hits = the game's hit counter rising meanwhile (playerState only, ~1 s)."""
    gsn, t0, t1 = window
    acc, gi, prev, me = {}, 0, None, None
    rail_open = None        # time of my last rail shot that hasn't hit yet: a hit can register a snapshot late
    for ev in read_demo(path):
        if ev[0] == "gamestate":
            gi += 1; me = ev[1]["clientNum"]; prev = None
            if gi > gsn: break
            continue
        if ev[0] != "snap" or gi != gsn: continue
        t, ps = ev[1], ev[2]
        if prev and t0 <= t <= t1 and ps.get("clientNum", 0) == me and prev.get("clientNum", 0) == me:
            w = ps.get("weapon")
            if w in ACC_WEAPONS and w == prev.get("weapon"):
                drop = prev["ammo"][w] - ps["ammo"][w]
                nh = ps["pers"][PERS_HITS] - prev["pers"][PERS_HITS]
                shot = 0 < drop < 50
                if w in ONE_HIT_PER_SHOT: nh = min(nh, 1)
                if w == 7:                       # rail: one hit per shot, a late hit goes to the shot just before it
                    if shot: rail_open = None if nh > 0 else t
                    elif nh > 0:
                        if rail_open is not None and t - rail_open <= 100: rail_open = None
                        else: nh = 0
                if shot or nh > 0:
                    a = acc.setdefault(ACC_WEAPONS[w], [0, 0])
                    if shot: a[0] += drop
                    if nh > 0: a[1] += nh
        prev = ps
    return {w: v for w, v in acc.items() if v[0]}


def lg_burst(g, t_kill):
    """(shots, hits) of the LG burst ending at a kill."""
    fr = [x for x in g["lg"] if x[0] <= t_kill + 25]
    shots_t = [x[0] for x in fr if x[1]]
    if not shots_t: return 0, 0
    start = shots_t[-1]
    for a in reversed(shots_t[:-1]):
        if start - a > BURST_GAP: break
        start = a
    if t_kill - shots_t[-1] > BURST_GAP: return 0, 0   # no firing right before the kill
    win = [x for x in fr if start <= x[0]]
    return sum(x[1] for x in win), sum(x[2] for x in win)


def rail_on_victim(g, victim, t_kill, life_start, times=False):
    """(rails that hit the victim, rail shots fired) between the victim's spawn/round start and the kill;
    with times, also the hit times, so a clip can start at the first one."""
    at = [t for t, vs in g["rail"] if life_start < t <= t_kill + 25 for _ in range(vs.count(victim))]
    shots = sum(1 for t in g["rail_shots"] if life_start < t <= t_kill + 25)
    return (len(at), shots, at) if times else (len(at), shots)
