"""Minimal Quake Live (protocol 91) .dm_91 reader: server commands + recorded player's playerState per snapshot.
Packet entities are not decoded (snapshot entity data is skipped; it comes last in each message).
Ported from UberDemoTools (message.cpp / parser.cpp) and ioquake3 msg.c."""
import os, struct
from huff_table import T as HUFF

FLOAT_INT_BITS, FLOAT_INT_BIAS = 13, 1 << 12
SVC_NOP, SVC_GAMESTATE, SVC_CONFIGSTRING, SVC_BASELINE, SVC_SERVERCOMMAND, SVC_DOWNLOAD, SVC_SNAPSHOT, SVC_EOF = 1, 2, 3, 4, 5, 6, 7, 8

# (name, bits) in network order; 0 = float
ENT_FIELDS = [("pos.trTime", 32), ("pos.trBase0", 0), ("pos.trBase1", 0), ("pos.trDelta0", 0), ("pos.trDelta1", 0),
    ("pos.trBase2", 0), ("apos.trBase1", 0), ("pos.trDelta2", 0), ("apos.trBase0", 0), ("pos_gravity", 32), ("event", 10),
    ("angles2_1", 0), ("eType", 8), ("torsoAnim", 8), ("eventParm", 8), ("legsAnim", 8), ("groundEntityNum", 10),
    ("pos.trType", 8), ("eFlags", 19), ("otherEntityNum", 10), ("weapon", 8), ("clientNum", 8), ("angles1", 0),
    ("pos.trDuration", 32), ("apos.trType", 8), ("origin0", 0), ("origin1", 0), ("origin2", 0), ("solid", 24),
    ("powerups", 16), ("modelindex", 8), ("otherEntityNum2", 10), ("loopSound", 8), ("generic1", 8), ("origin2_2", 0),
    ("origin2_0", 0), ("origin2_1", 0), ("modelindex2", 8), ("angles0", 0), ("time", 32), ("apos.trTime", 32),
    ("apos.trDuration", 32), ("apos.trBase2", 0), ("apos.trDelta0", 0), ("apos.trDelta1", 0), ("apos.trDelta2", 0),
    ("apos_gravity", 32), ("time2", 32), ("angles2", 0), ("angles2_0", 0), ("angles2_2", 0), ("constantLight", 32),
    ("frame", 16), ("jumpTime", 32), ("doubleJumped", 1), ("health", 16), ("armor", 16), ("location", 8)]
PS_FIELDS = [("commandTime", 32), ("origin0", 0), ("origin1", 0), ("bobCycle", 8), ("velocity0", 0), ("velocity1", 0),
    ("viewangles1", 0), ("viewangles0", 0), ("weaponTime", -16), ("origin2", 0), ("velocity2", 0), ("legsTimer", 8),
    ("pm_time", -16), ("eventSequence", 16), ("torsoAnim", 8), ("movementDir", 4), ("events0", 8), ("legsAnim", 8),
    ("events1", 8), ("pm_flags", 24), ("groundEntityNum", 10), ("weaponstate", 4), ("eFlags", 16), ("externalEvent", 10),
    ("gravity", 16), ("speed", 16), ("delta_angles1", 16), ("externalEventParm", 8), ("viewheight", -8), ("damageEvent", 8),
    ("damageYaw", 8), ("damagePitch", 8), ("damageCount", 8), ("generic1", 8), ("pm_type", 8), ("delta_angles0", 16),
    ("delta_angles2", 16), ("torsoTimer", 12), ("eventParms0", 8), ("eventParms1", 8), ("clientNum", 8), ("weapon", 5),
    ("weaponPrimary", 8), ("viewangles2", 0), ("grapplePoint0", 0), ("grapplePoint1", 0), ("grapplePoint2", 0),
    ("jumppad_ent", 10), ("loopSound", 16), ("jumpTime", 32), ("doubleJumped", 1), ("crouchTime", 32),
    ("crouchSlideTime", 32), ("location", 8), ("fov", 8), ("forwardmove", 8), ("rightmove", 8), ("upmove", 8)]
N_ENT, N_PS = len(ENT_FIELDS), len(PS_FIELDS)

class Msg:
    __slots__ = ("v", "pos", "end")
    def __init__(self, data):
        self.v = int.from_bytes(data + b"\0" * 8, "little"); self.pos = 0; self.end = len(data) * 8
    def bit(self):
        b = (self.v >> self.pos) & 1; self.pos += 1; return b
    def bits(self, n):
        neg = n < 0
        if neg: n = -n
        nb = n & 7; val = 0
        if nb:
            val = (self.v >> self.pos) & ((1 << nb) - 1); self.pos += nb
        i = 0
        while i < n - nb:
            e = HUFF[(self.v >> self.pos) & 0x7FF]
            val |= (e & 0xFF) << (i + nb); self.pos += e >> 8; i += 8
        if neg and val & (1 << (n - 1)): val -= 1 << n
        return val
    def byte(self): return self.bits(8)
    def short(self): return self.bits(-16)
    def long(self): return self.bits(-32)
    def string(self):
        out = bytearray()
        while True:
            c = self.bits(8)
            if c == 0 or self.pos > self.end + 32: break
            out.append(c)
        return out.decode("utf-8", "replace")
    def field(self, n):
        if n == 0:
            if self.bit(): return self.bits(32)  # raw float bits; we don't need float values
            return self.bits(FLOAT_INT_BITS) - FLOAT_INT_BIAS
        return self.bits(n)

def read_delta_entity(m, frm):
    """Returns new state dict, or None for remove. frm may be None."""
    if m.bit(): return None
    if not m.bit(): return frm
    lc = m.byte()
    to = dict(frm) if frm else {}
    for i in range(lc):
        if m.bit():
            to[ENT_FIELDS[i][0]] = 0 if not m.bit() else m.field(ENT_FIELDS[i][1])
    return to

def read_delta_player(m, frm):
    to = {k: v for k, v in frm.items()} if frm else {}
    for k in ("stats", "pers", "ammo", "powerups"):
        to[k] = list(frm[k]) if frm else [0] * 16
    lc = m.byte()
    if lc > N_PS: raise ValueError("bad ps field count %d" % lc)
    for i in range(lc):
        if m.bit(): to[PS_FIELDS[i][0]] = m.field(PS_FIELDS[i][1])
    if m.bit():
        for key, rd in (("stats", m.short), ("pers", m.short), ("ammo", m.short), ("powerups", m.long)):
            if m.bit():
                mask = m.bits(16)
                for i in range(16):
                    if mask & (1 << i): to[key][i] = rd()
    return to

def read_packet_entities(m, old_ents, baselines):
    """Snapshot entity list, delta-coded against the reference snapshot's entities (ioquake3 CL_ParsePacketEntities)."""
    new, old_nums = {}, sorted(old_ents)
    oi = 0
    while True:
        num = m.bits(10)
        if num == 1023 or m.pos > m.end: break
        while oi < len(old_nums) and old_nums[oi] < num:      # unchanged entities carry over
            new[old_nums[oi]] = old_ents[old_nums[oi]]; oi += 1
        if oi < len(old_nums) and old_nums[oi] == num:
            st = read_delta_entity(m, old_ents[num]); oi += 1
        else:
            st = read_delta_entity(m, baselines.get(num))
        if st is not None: new[num] = st
    while oi < len(old_nums):
        new[old_nums[oi]] = old_ents[old_nums[oi]]; oi += 1
    return new

def read_demo(path, entities=False):
    """The fast Rust reader (qlhdemo.dll) when it's there, else the Python one below. Same events either way, except
    that the Rust reader leaves out snapshots in which the player data didn't change and no rail event arrived
    (nothing that uses the reader acts on those)."""
    lib = _rust()
    return _read_rust(lib, path, entities) if lib else read_demo_py(path, entities)


_LIB = None
def _rust():
    global _LIB
    if _LIB is None:
        _LIB = False
        if not os.environ.get("QLH_PYDEMO"):
            import ctypes, sys
            here = os.path.dirname(os.path.abspath(__file__))
            # next to this file first: a code update brings its own, newer reader
            for d in (here, getattr(sys, "_MEIPASS", ""), os.environ.get("QLH_RES", ""), os.path.join(here, "qlhdemo", "target", "release")):
                p = os.path.join(d, "qlhdemo.dll" if os.name == "nt" else "libqlhdemo.so") if d else ""
                if p and os.path.isfile(p):
                    try:
                        lib = ctypes.CDLL(p)
                        lib.qlh_read.restype = ctypes.c_void_p
                        lib.qlh_read.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t)]
                        lib.qlh_free.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
                        _LIB = lib; break
                    except OSError: pass
    return _LIB


# UDT's names for Quake Live's causes of death (protocol 91), by number. UDT leaves out ones it doesn't know (33+).
MODS = ["unknown", "shotgun", "gauntlet", "machine gun", "grenade", "grenade splash", "rocket", "rocket splash", "plasma",
        "plasma splash", "railgun", "lightning", "BFG", "BFG splash", "water", "slime", "lava", "crush", "telefrag", "fall",
        "suicide", "target laser", "trigger hurt", "nailgun", "chaingun", "proximity mine", "kamikaze", "juiced", "grapple",
        "team switch", "thaw", "lightning discharge", "heavy machine gun"]
_NAME = __import__("re").compile(r"(?:^|\\)n\\([^\\]*)")


PAT_MIDAIR, PAT_FLICK = 2, 5                    # UDT's pattern type numbers (engine.PAT_*)

def can_find_patterns():
    """Whether the Rust reader can also do UDT's mid-air and flick-rail searches (reader version 2 and up)."""
    lib = _rust()
    return bool(lib) and getattr(lib, "qlh_read_ex", None) is not None


def _merge_hits(hits, ptype):
    """UDT's cut ranges for pattern hits: each hit padded by 1 s either side, touching ranges joined, then the padding
    taken off again (as engine._patterns does): [(gs, start, end, ptype)]."""
    out = []
    for gs, t in hits:                              # in the order found, which is game state then time
        if out and out[-1][0] == gs and out[-1][2] + 1000 >= t - 1000:
            out[-1][2] = max(out[-1][2], t)
        else: out.append([gs, t, t])
    return [(gs, s, e, ptype) for gs, s, e in out]


def records(path, cfg=None, want_records=True):
    """What the scan needs from a demo, in the form UDT's obituary + raw command + configstring plug-ins give it:
    {"obits": [(gs, t, attacker, target, mod name, attacker name, target name)], "cmds": [(t, gs, text)],
    "cs": [(index, gs, text)], "pats": [(gs, start, end, pattern type)]}. Same values as UDT (checked on 400 demos),
    except that names are whole (UDT keeps the last word). With cfg (the scan's finder settings), "pats" holds UDT's
    mid-air and flick-rail search results from the same read (checked on 600 demos). None when the Rust reader
    isn't there."""
    import ctypes, json, re
    lib = _rust()
    if not lib: return None
    n = ctypes.c_size_t()
    flags = (2 if want_records else 0) | 4
    mid = cfg and cfg.get("midair", {}).get("on") and can_find_patterns()
    flk = cfg and cfg.get("flick", {}).get("on") and can_find_patterns()
    if mid or flk:
        f = lib.qlh_read_ex
        f.restype = ctypes.c_void_p
        f.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_float, ctypes.c_uint32,
                      ctypes.c_float, ctypes.c_uint32, ctypes.POINTER(ctypes.c_size_t)]
        m, fl = cfg.get("midair", {}), cfg.get("flick", {})
        ptr = f(path.encode("utf-8"), flags | (8 if mid else 0) | (16 if flk else 0),
                int(m.get("distance", 0)) if mid else 0, int(m.get("airms", 0)) if mid else 0,
                (fl.get("speed", 0) * 3.14159265 / 180) if flk else 0.0, 2,
                (fl.get("angle", 0) * 3.14159265 / 180) if flk else 0.0, 2, ctypes.byref(n))
    else:
        ptr = lib.qlh_read(path.encode("utf-8"), flags, ctypes.byref(n))
    if not ptr: raise OSError(f"can't read {path}")
    try: evs = json.loads(ctypes.string_at(ptr, n.value))
    finally: lib.qlh_free(ptr, n.value)
    clean = lambda s: re.sub(r"\^.", "", s)
    def name_of(s):
        m = _NAME.search(s); return clean(m.group(1)) if m else ""
    rec = {"obits": [], "cmds": [], "cs": [], "pats": [], "dmg": []}; names = {}; pend = {}; hits = {"F": [], "M": []}
    for e in evs:
        if isinstance(e, dict):
            if "error" in e: raise ValueError(e["error"])
            break
        k = e[0]
        if k == "G":
            names = {}
            for idx, s in e[3]:
                rec["cs"].append((idx, e[1], s))
                if 529 <= idx < 593: names[idx - 529] = name_of(s)
        elif k == "C":
            text = e[3]
            mb = re.match(r'bcs([012]) (\d+) "(.*)"\s*$', text, re.S)
            if mb:                                  # a long configstring in pieces: UDT joins them into one cs
                part, ci, chunk = mb.groups()
                if part == "0": pend[ci] = chunk; continue
                if part == "1": pend[ci] = pend.get(ci, "") + chunk; continue
                text = f'cs {ci} "{pend.pop(ci, "")}{chunk}"'
            rec["cmds"].append((e[1], e[2], text))
            m = re.match(r'cs (\d+) "', text)
            if m and 529 <= int(m.group(1)) < 593: names[int(m.group(1)) - 529] = name_of(text[m.end():])
        elif k == "M" or k == "F":
            hits[k].append((e[1], e[2]))
        elif k == "D":            # a damage number: (gs, t, clientNum the demo shows, attacker, damage, weapon); everyone's are in the demo
            rec["dmg"].append((e[2], e[1], e[3], e[4], e[5], e[6]))
        elif k == "K":
            _, t, gs, a, v, mod = e
            if mod >= len(MODS) or MODS[mod] == "thaw": continue   # freeze tag: thawing a teammate is not a kill
            if a >= 64: a = -1                      # the world
            rec["obits"].append((gs, t, a, v, MODS[mod], names.get(a, "world") if a >= 0 else "world", names.get(v, "")))
    rec["pats"] = _merge_hits(hits["F"], PAT_FLICK) + _merge_hits(hits["M"], PAT_MIDAIR)   # UDT's order: flick search first
    return rec


_EKEYS = ("eType", "clientNum", "weapon", "otherEntityNum", "origin2_0", "origin2_1", "origin2_2",
          "pos.trBase0", "pos.trBase1", "pos.trBase2",
          "t_pos0", "t_pos1", "t_pos2", "t_solid")     # rail hits (reader 4+): the player hit's origin and box

def _read_rust(lib, path, entities):
    import ctypes, json
    n = ctypes.c_size_t()
    ptr = lib.qlh_read(path.encode("utf-8"), 1 if entities else 0, ctypes.byref(n))
    if not ptr: raise OSError(f"can't read {path}")
    try: evs = json.loads(ctypes.string_at(ptr, n.value))
    finally: lib.qlh_free(ptr, n.value)
    for e in evs:
        if isinstance(e, dict):
            if "error" in e: raise ValueError(e["error"])
            return
        k = e[0]
        if k == "s":
            ps = {"ammo": e[4], "pers": e[5]}
            if e[2] is not None: ps["clientNum"] = e[2]
            if e[3] is not None: ps["weapon"] = e[3]
            if entities:
                ents = {x[0]: {key: v for key, v in zip(_EKEYS, x[1:]) if v is not None} for x in e[6]}
                yield ("snap", e[1], ps, ents)
            else:
                yield ("snap", e[1], ps)
        elif k == "c": yield ("cmd", e[1], e[2])
        else: yield ("gamestate", {"clientNum": e[1], "cs": {661: e[2]} if e[2] is not None else {}})


def read_demo_py(path, entities=False):
    """Yields ("gamestate", {"clientNum", "cs": {idx: str}}), ("cmd", serverTime_of_last_snap, text),
    ("snap", serverTime, playerState) - or ("snap", serverTime, playerState, {entityNum: state}) with entities=True."""
    with open(path, "rb") as fh:
        data = fh.read()
    off, snaps, last_t, baselines = 0, {}, 0, {}
    while off + 8 <= len(data):
        seq, ln = struct.unpack_from("<ii", data, off); off += 8
        if ln < 0 or off + ln > len(data): break
        m = Msg(data[off:off + ln]); off += ln
        m.long()  # reliable ack
        while m.pos < m.end:
            cmd = m.byte()
            if cmd == SVC_EOF: break
            if cmd == SVC_NOP: continue
            if cmd == SVC_SERVERCOMMAND:
                m.long(); yield ("cmd", last_t, m.string())
            elif cmd == SVC_GAMESTATE:
                m.long(); cs = {}; baselines = {}
                while True:
                    c = m.byte()
                    if c == SVC_EOF: break
                    if c == SVC_CONFIGSTRING:
                        idx = m.short(); cs[idx] = m.string()
                    elif c == SVC_BASELINE:
                        n = m.bits(10); baselines[n] = read_delta_entity(m, None)
                    else: raise ValueError("bad gamestate cmd %d" % c)
                cn = m.long(); m.long()
                snaps = {}
                yield ("gamestate", {"clientNum": cn, "cs": cs})
            elif cmd == SVC_SNAPSHOT:
                t = m.long(); dn = m.byte(); m.byte()
                amlen = m.byte()
                for _ in range(amlen): m.byte()
                old = snaps.get(seq - dn) if dn else None
                if dn and old is None:
                    break  # can't delta; skip message
                ps = read_delta_player(m, old[0] if old else None)
                ents = read_packet_entities(m, old[1] if old else {}, baselines) if entities else {}
                snaps[seq] = (ps, ents)
                if len(snaps) > 64: snaps.pop(min(snaps))
                last_t = t
                yield ("snap", t, ps, ents) if entities else ("snap", t, ps)
                break
            else:
                break  # download/unknown: skip rest of message
