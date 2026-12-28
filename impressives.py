"""Per-round Impressive counts for one player across CA demos, from the periodic scores_ca scoreboard.
Usage: python impressives.py [limit]   (env FILTER=<substr>, STEAMID=<id>)
Writes patterns/impressives_rounds.csv: one row per round (or per merged block of rounds when the demo
has no scoreboard update between them; 'rounds' then reads e.g. "3-4")."""
import csv, os, re, sys, time
from udt_patterns import DEMOS, HERE
from udt_rawcmds import parse

STEAMID = os.environ.get("STEAMID", "")
CS_PLAYERS, CS_ROUND_STATUS, CS_ROUND_TIME = 529, 661, 662
F = 16  # scores_ca per-player fields: cn team score ping time kills deaths acc bestW bestAcc dmg impressive excellent gauntlet perfect alive

def scoreboard(text):
    n = text.split()[1:]
    cnt = int(n[0]); rows = {}
    for i in range(cnt):
        r = n[3 + i * F: 3 + (i + 1) * F]
        if len(r) < F: break
        rows[int(r[0])] = {"team": int(r[1]), "kills": int(r[5]), "dmg": int(r[10]), "imp": int(r[11])}
    return rows

def analyse(rec):
    """Yields round dicts for each gamestate."""
    by_gs = {}
    for idx, gs, s in rec["cs"]:
        by_gs.setdefault(gs, []).append((-1, f'cs {idx} "{s}"'))
    for t, gs, s in rec["cmds"]:
        by_gs.setdefault(gs, []).append((t, s.strip()))
    for gs, events in by_gs.items():
        me = None; snaps = []; rounds = []; cur = None
        for t, s in events:
            if s.startswith("cs "):
                m = re.match(r'cs (\d+) "(.*)"?', s, re.S)
                if not m: continue
                idx, val = int(m.group(1)), m.group(2).rstrip('"')
                if CS_PLAYERS <= idx < CS_PLAYERS + 64 and f"\\st\\{STEAMID}" in val:
                    me = idx - CS_PLAYERS
                elif idx == CS_ROUND_STATUS:
                    rm = re.search(r"\\round\\(\d+)", val)
                    if rm and "\\time\\" not in val and t >= 0:
                        cur = {"round": int(rm.group(1)), "start": t}
                elif idx == CS_ROUND_TIME and val == "-1" and cur and t >= 0:
                    cur["end"] = t; rounds.append(cur); cur = None
            elif s.startswith("scores_ca ") and me is not None:
                try: sb = scoreboard(s)
                except (ValueError, IndexError): continue
                if me in sb and sb[me]["team"] in (1, 2):
                    snaps.append((t, sb[me]))
        if not rounds or not snaps: continue
        # group rounds into blocks bounded by scoreboard snapshots before start / after end
        block = []
        for r in rounds:
            block.append(r)
            before = [s for s in snaps if s[0] <= block[0]["start"]]
            after = [s for s in snaps if s[0] >= r["end"]]
            if not after: break
            nxt = rounds[rounds.index(r) + 1] if rounds.index(r) + 1 < len(rounds) else None
            a = after[0]
            if nxt and a[0] > nxt["start"]:
                continue  # no snapshot in this intermission: merge with next round
            b = before[-1] if before else None
            if b is None or a[1]["imp"] < b[1]["imp"]:
                block = []; continue  # unknown baseline or stats reset
            rn = block[0]["round"] if len(block) == 1 else f'{block[0]["round"]}-{r["round"]}'
            yield {"gameState": gs, "rounds": rn, "startMs": block[0]["start"], "endMs": r["end"],
                   "impressives": a[1]["imp"] - b[1]["imp"], "kills": a[1]["kills"] - b[1]["kills"],
                   "damage": a[1]["dmg"] - b[1]["dmg"]}
            block = []

def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    files = sorted(f for f in os.listdir(DEMOS) if f.endswith(".dm_91") and "_CUT_" not in f and f.startswith("CA-"))
    if os.environ.get("FILTER"): files = [f for f in files if os.environ["FILTER"] in f]
    if limit: files = files[:limit]
    rows, fails, t0, B = [], 0, time.time(), 100
    for i in range(0, len(files), B):
        chunk = files[i:i + B]
        rc, errs, out = parse([os.path.join(DEMOS, f) for f in chunk])
        fails += sum(1 for e in errs if e)
        for k, rec in out.items():
            for r in analyse(rec):
                rows.append(dict(demo=chunk[k], **r))
        print(f"{i + len(chunk)}/{len(files)} rc={rc} rounds={len(rows)} fails={fails} {time.time() - t0:.0f}s", flush=True)
    out = os.path.join(HERE, "patterns", os.environ.get("OUTNAME", "impressives_rounds") + ".csv")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["demo", "gameState", "rounds", "startMs", "endMs", "impressives", "kills", "damage"])
        w.writeheader(); w.writerows(rows)
    print("wrote", out, len(rows))

if __name__ == "__main__":
    main()
