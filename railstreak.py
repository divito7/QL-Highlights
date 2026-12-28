"""Consecutive railgun hit streaks for the recording player, from playerState in each demo.
Shot = rail ammo drops by 1 while holding the railgun (and the playerState is the recorder's own, not a followed player).
Hit  = PERS_HITS (persistant[1]) rises in that same snapshot (a rail through 2 players adds 2).
Check: persistant[8] is the game's Impressive counter; we compare its increments on shot frames with Q3's rule
(accurateCount += players hit; every 2 -> Impressive; miss resets).
Usage: python railstreak.py [limit]   env FILTER=<substr>, WORKERS=<n>
Writes patterns/rail_streaks.csv (every streak >= MIN_STREAK, default 3) and patterns/rail_shots_summary.csv (per demo)."""
import csv, os, re, sys, time
from multiprocessing import Pool
from qldemo import read_demo
from udt_patterns import DEMOS, HERE

RAIL, PERS_HITS, PERS_IMP = 7, 1, 8
PERS_SPAWNS, PERS_DEATHS = 4, 7        # Quake Live: spawn count (each life, and each CA round), times killed
MIN_STREAK = int(os.environ.get("MIN_STREAK", 3))
CROSS_ROUNDS = bool(int(os.environ.get("CROSS_ROUNDS", 0)))  # 1 = let streaks carry over rounds and deaths


class Streaks:
    """Rail hits in a row without a miss, fed one rail shot at a time; the one set of streak rules for every scan.
    split: a streak also ends when the round changes, or when the player died or respawned since their last rail
    shot (any game type), so a streak never spans two lives or two rounds. Without it, only a miss ends a streak."""
    def __init__(self, min_streak, split=True):
        self.min, self.split, self.out, self.best = min_streak, split, [], 0
        self.gs, self.rnd, self.cur, self.last = -1, 0, [], None

    def close(self):
        if len(self.cur) >= self.min:
            c = self.cur
            self.out.append({"gameState": self.gs, "hits": len(c), "startMs": c[0][0], "endMs": c[-1][0],
                             "rounds": c[0][1] if c[0][1] == c[-1][1] else f"{c[0][1]}-{c[-1][1]}"})
        self.best = max(self.best, len(self.cur)); self.cur = []

    def gamestate(self, cs661):
        self.close(); self.gs += 1; self.last = None
        rm = re.search(r"\\round\\(\d+)", cs661 or ""); self.rnd = int(rm.group(1)) if rm else 0

    def command(self, text):
        m = re.match(r'cs 661 "(.*)"', text)
        if m and "\\time\\" not in m.group(1):
            rm = re.search(r"\\round\\(\d+)", m.group(1))
            if rm: self.rnd = int(rm.group(1))

    def shot(self, t, pers, hits):
        """One rail shot by the player at time t; pers: their persistant stats then; hits: players it hit."""
        life = (self.rnd, pers[PERS_SPAWNS], pers[PERS_DEATHS])
        if self.split and self.last is not None and life != self.last: self.close()
        self.last = life
        if hits > 0: self.cur.append((t, self.rnd))
        else: self.close()

    def finish(self):
        self.close(); return self.out


def scan(fname, min_streak=None, split=None):
    """(streaks, summary) for one demo (a name in DEMOS, or a full path)."""
    path = os.path.join(DEMOS, fname)
    st = Streaks(MIN_STREAK if min_streak is None else min_streak, (not CROSS_ROUNDS) if split is None else split)
    streaks, summ = [], {"demo": fname, "shots": 0, "hits": 0, "imp_actual": 0, "imp_model": 0, "best": 0, "error": ""}
    try:
        me = -1; prev = None; rnd = 0
        acc = 0; last_rnd = None
        for ev in read_demo(path):
            kind = ev[0]
            if kind == "gamestate":
                st.gamestate(ev[1]["cs"].get(661, "")); me = ev[1]["clientNum"]; prev = None; acc = 0; rnd = st.rnd
            elif kind == "cmd":
                st.command(ev[2]); rnd = st.rnd
            else:
                t, ps = ev[1], ev[2]
                if prev is not None and ps.get("clientNum") == me and prev.get("clientNum") == me:
                    if ps.get("weapon") == RAIL and ps["ammo"][RAIL] == prev["ammo"][RAIL] - 1:
                        if rnd != last_rnd: acc = 0     # QL resets its rail counter each round (verified vs Impressive counter)
                        last_rnd = rnd
                        nh = ps["pers"][PERS_HITS] - prev["pers"][PERS_HITS]
                        di = ps["pers"][PERS_IMP] - prev["pers"][PERS_IMP]
                        summ["shots"] += 1; summ["imp_actual"] += max(di, 0)
                        st.shot(t, ps["pers"], nh)
                        if nh > 0:
                            summ["hits"] += 1
                            acc += nh
                            while acc >= 2: acc -= 2; summ["imp_model"] += 1
                        else: acc = 0
                prev = ps
        streaks = [dict(demo=fname, **s) for s in st.finish()]
        summ["best"] = st.best
    except Exception as e:
        summ["error"] = f"{type(e).__name__}: {e}"
    return streaks, summ

def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    files = sorted(f for f in os.listdir(DEMOS) if f.endswith(".dm_91") and "_CUT_" not in f and f.startswith("CA-"))
    if os.environ.get("FILTER"): files = [f for f in files if os.environ["FILTER"] in f]
    if limit: files = files[:limit]
    allst, sums, t0 = [], [], time.time()
    with Pool(int(os.environ.get("WORKERS", max(1, os.cpu_count() - 2)))) as pool:
        for i, (st, sm) in enumerate(pool.imap_unordered(scan, files, chunksize=4), 1):
            allst += st; sums.append(sm)
            if i % 200 == 0 or i == len(files):
                print(f"{i}/{len(files)} streaks={len(allst)} best={max(s['best'] for s in sums)} "
                      f"errors={sum(1 for s in sums if s['error'])} {time.time() - t0:.0f}s", flush=True)
    out = os.environ.get("OUTNAME", "rail")
    allst.sort(key=lambda s: (-s["hits"], s["demo"]))
    with open(os.path.join(HERE, "patterns", out + "_streaks.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["hits", "demo", "gameState", "rounds", "startMs", "endMs"]); w.writeheader(); w.writerows(allst)
    sums.sort(key=lambda s: s["demo"])
    with open(os.path.join(HERE, "patterns", out + "_shots_summary.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sums[0])); w.writeheader(); w.writerows(sums)
    print("done", len(allst), "streaks")

if __name__ == "__main__":
    main()
