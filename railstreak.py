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
MIN_STREAK = int(os.environ.get("MIN_STREAK", 3))
CROSS_ROUNDS = bool(int(os.environ.get("CROSS_ROUNDS", 0)))  # 1 = let streaks carry over between rounds

def scan(fname):
    path = os.path.join(DEMOS, fname)
    streaks, summ = [], {"demo": fname, "shots": 0, "hits": 0, "imp_actual": 0, "imp_model": 0, "best": 0, "error": ""}
    try:
        me = gsi = -1; prev = None; rnd = 0; in_round = False
        cur = []  # current streak shots: (t, round)
        acc = 0; last_rnd = None
        def close():
            nonlocal cur
            if len(cur) >= MIN_STREAK:
                streaks.append({"demo": fname, "gameState": gsi, "hits": len(cur), "startMs": cur[0][0], "endMs": cur[-1][0],
                                "rounds": cur[0][1] if cur[0][1] == cur[-1][1] else f"{cur[0][1]}-{cur[-1][1]}"})
            summ["best"] = max(summ["best"], len(cur)); cur = []
        for ev in read_demo(path):
            kind = ev[0]
            if kind == "gamestate":
                close(); gsi += 1; me = ev[1]["clientNum"]; prev = None; acc = 0
                rm = re.search(r"\\round\\(\d+)", ev[1]["cs"].get(661, "")); rnd = int(rm.group(1)) if rm else 0
            elif kind == "cmd":
                m = re.match(r'cs 661 "(.*)"', ev[2])
                if m and "\\time\\" not in m.group(1):
                    rm = re.search(r"\\round\\(\d+)", m.group(1))
                    if rm: rnd = int(rm.group(1))
            else:
                t, ps = ev[1], ev[2]
                if prev is not None and ps.get("clientNum") == me and prev.get("clientNum") == me:
                    if ps.get("weapon") == RAIL and ps["ammo"][RAIL] == prev["ammo"][RAIL] - 1:
                        if rnd != last_rnd:  # QL resets its rail counter each round (verified vs Impressive counter)
                            acc = 0
                            if not CROSS_ROUNDS: close()
                        last_rnd = rnd
                        nh = ps["pers"][PERS_HITS] - prev["pers"][PERS_HITS]
                        di = ps["pers"][PERS_IMP] - prev["pers"][PERS_IMP]
                        summ["shots"] += 1; summ["imp_actual"] += max(di, 0)
                        if nh > 0:
                            summ["hits"] += 1; cur.append((t, rnd))
                            acc += nh
                            while acc >= 2: acc -= 2; summ["imp_model"] += 1
                        else:
                            close(); acc = 0
                prev = ps
        close()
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
