"""Line of sight in Quake Live maps, for pixel rails: how much of the player you hit with a rail was in sight.

Maps come from Quake Live's own pak00.pk3 and Steam Workshop map packs (plain zips). A map is read once per process.
Only solid, visible world brushes block sight. Not walls: clip brushes (not solid), translucent brushes (glass,
"surfaceparm trans"), see-through surfaces drawn with alphaFunc (grates, fences), all-invisible brushes, movers such as
doors (not part of the world model) and curved patches (not brushes). When unsure a point counts as in sight, so a rail
is called a pixel rail only when walls really hid most of the player."""
import glob, math, os, re, struct, time, zipfile

CONTENTS_SOLID = 1
CONTENTS_TRANSLUCENT = 0x20000000
SURF_NODRAW = 0x80
EYE_BACK = 14.0                  # the game fires rails from 14 units in front of the eye (CalcMuzzlePoint)
COLS, ROWS = 7, 9                # points across and up the player's box that are tested


class Map:
    """A map's world brushes and BSP tree, with blocked(a, b): whether a wall stands between two points."""

    def __init__(self, data, see_through=frozenset()):
        if data[:4] != b"IBSP" or struct.unpack_from("<i", data, 4)[0] not in (46, 47):
            raise ValueError("not a Quake 3 map")
        lump = lambda i: struct.unpack_from("<ii", data, 8 + 8 * i)
        def rows(i, fmt):
            off, n = lump(i); size = struct.calcsize(fmt)
            return [struct.unpack_from(fmt, data, off + k * size) for k in range(n // size)]
        shaders = [(s[0].split(b"\0")[0].decode("latin-1").lower(), s[1], s[2]) for s in rows(1, "<64sii")]
        self.planes = [(p[0], p[1], p[2], p[3]) for p in rows(2, "<ffff")]
        self.nodes = [(n[0], n[1], n[2]) for n in rows(3, "<iii6i")]
        self.leafs = [(l[10], l[11]) for l in rows(4, "<ii6iiiii")]      # first leaf brush, count
        self.leafbrushes = [x[0] for x in rows(6, "<i")]
        model0 = rows(7, "<6fiiii")[0]
        brushes = rows(8, "<iii")
        sides = rows(9, "<ii")
        def opaque_shader(i):
            if not 0 <= i < len(shaders): return True
            name, surf, cont = shaders[i]
            return not (surf & SURF_NODRAW or cont & CONTENTS_TRANSLUCENT or name in see_through)
        world = range(model0[8], model0[8] + model0[9])
        self.brush = {}
        for b in world:
            first, n, sh = brushes[b]
            if not 0 <= sh < len(shaders): continue
            _, _, cont = shaders[sh]
            if not cont & CONTENTS_SOLID or cont & CONTENTS_TRANSLUCENT or shaders[sh][0] in see_through: continue
            ss = sides[first:first + n]
            if not any(opaque_shader(s[1]) for s in ss): continue      # nothing about it is drawn
            self.brush[b] = [self.planes[s[0]] for s in ss]

    def _hits_brush(self, planes, a, b):
        enter, leave = -1.0, 1.0
        for nx, ny, nz, d in planes:
            d1 = nx * a[0] + ny * a[1] + nz * a[2] - d
            d2 = nx * b[0] + ny * b[1] + nz * b[2] - d
            if d1 > 0 and d2 > 0: return False                        # outside this side the whole way
            if d1 <= 0 and d2 <= 0: continue
            f = d1 / (d1 - d2)
            if d1 > d2: enter = max(enter, f)
            else: leave = min(leave, f)
            if enter >= leave: return False
        return enter < leave and enter < 1.0 - 1e-4 and leave > 1e-4

    def inside(self, p):
        """Whether a point is inside a wall."""
        return self.blocked(p, (p[0] + 0.01, p[1], p[2]))

    def blocked(self, a, b):
        seen = set()
        stack = [(0, a, b)]
        while stack:
            node, p, q = stack.pop()
            if node < 0:
                first, n = self.leafs[-node - 1]
                for k in range(first, first + n):
                    bi = self.leafbrushes[k]
                    if bi in seen: continue
                    seen.add(bi)
                    pl = self.brush.get(bi)
                    if pl and self._hits_brush(pl, a, b): return True
                continue
            pi, front, back = self.nodes[node]
            nx, ny, nz, d = self.planes[pi]
            t1 = nx * p[0] + ny * p[1] + nz * p[2] - d
            t2 = nx * q[0] + ny * q[1] + nz * q[2] - d
            if t1 >= 0 and t2 >= 0: stack.append((front, p, q))
            elif t1 < 0 and t2 < 0: stack.append((back, p, q))
            else:                                       # crosses the plane: each side gets its part (a little overlap)
                f = t1 / (t1 - t2)
                lo, hi = max(0.0, f - 0.01), min(1.0, f + 0.01)
                at = lambda u: (p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u, p[2] + (q[2] - p[2]) * u)
                near, far = (front, back) if t1 >= 0 else (back, front)
                stack.append((near, p, at(hi)))
                stack.append((far, at(lo), q))
        return False


# ---------- finding maps ----------
_PAKS, _INDEX, _MAPS, _SEE, _FOUND, _LOOKED = None, None, {}, {}, {}, {}
_BASE_PAK = re.compile(r"(?i)pak\d+\.pk3")


def paks(demo_folder):
    """Quake Live's pk3s for the demos in this folder: its own (…/Quake Live/baseq3) and its Workshop map packs.
    Looked up once per process and folder: listing 200+ Workshop folders for every rail kill cost more than the rest."""
    if demo_folder in _FOUND: return _FOUND[demo_folder]
    roots = []
    d = demo_folder or ""
    for _ in range(4):
        d = os.path.dirname(d)
        if d and os.path.isfile(os.path.join(d, "baseq3", "pak00.pk3")): roots.append(d); break
    try:
        import setup_tools
        roots += [r for r in setup_tools.quakelive_dirs() if r not in roots]
    except Exception: pass
    out = []
    for r in roots:
        out += sorted(glob.glob(os.path.join(r, "baseq3", "*.pk3")))
        steamapps = os.path.dirname(os.path.dirname(r))
        out += sorted(glob.glob(os.path.join(steamapps, "workshop", "content", "282440", "*", "*.pk3")))
    _FOUND[demo_folder] = list(dict.fromkeys(out)); _LOOKED[demo_folder] = time.time()
    return _FOUND[demo_folder]


def _index(demo_folder):
    """{map name: [pk3 paths holding maps/<name>.bsp]}, Quake Live's own first."""
    global _PAKS, _INDEX
    ps = paks(demo_folder)
    if _INDEX is not None and _PAKS == ps: return _INDEX
    idx = {}
    for p in ps:
        try:
            with zipfile.ZipFile(p) as z:
                for n in z.namelist():
                    m = re.fullmatch(r"maps/([^/]+)\.bsp", n, re.I)
                    if m: idx.setdefault(m.group(1).lower(), []).append((p, n))
        except (OSError, zipfile.BadZipFile): continue
    _PAKS, _INDEX = ps, idx
    return idx


_SHADER = re.compile(r"(?m)^\s*([\w/.-]+)\s*\{")
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)     # both kinds; the leftmost wins, so "// /*" stays a line comment

def _see_through(pak):
    """Shader names in a pk3's scripts whose drawing has see-through holes (alphaFunc: grates, fences, foliage)."""
    if pak in _SEE: return _SEE[pak]
    out = set()
    try:
        with zipfile.ZipFile(pak) as z:
            for n in z.namelist():
                if not n.lower().startswith("scripts/") or not n.lower().endswith(".shader"): continue
                text = _COMMENT.sub(lambda c: "\n" * c.group().count("\n"), z.read(n).decode("latin-1"))
                i, L = 0, len(text)
                while True:
                    m = _SHADER.search(text, i)
                    if not m: break
                    depth, j = 1, m.end()
                    while j < L and depth:
                        depth += {"{": 1, "}": -1}.get(text[j], 0); j += 1
                    if re.search(r"(?i)\balphafunc\b|\bsurfaceparm\s+trans\b", text[m.end():j]): out.add(m.group(1).lower())
                    i = j
    except (OSError, zipfile.BadZipFile): pass
    _SEE[pak] = frozenset(out)
    return _SEE[pak]


def maps_for(name, demo_folder):
    """Every version of a map found on this PC, as Map objects (loaded once per process)."""
    out = []
    idx = _index(demo_folder)
    if (name or "").lower() not in idx and time.time() - _LOOKED.get(demo_folder, 0) > 60:
        _FOUND.pop(demo_folder, None); idx = _index(demo_folder)      # a Workshop map subscribed since: look again
    for pak, member in idx.get((name or "").lower(), []):
        key = (pak, member)
        if key not in _MAPS:
            try:
                with zipfile.ZipFile(pak) as z: data = z.read(member)
                see = _see_through(pak)        # plus Quake Live's own pak00, pak01, …: maps use their base shaders
                for base in (p for p in (_PAKS or []) if _BASE_PAK.fullmatch(os.path.basename(p))
                             and os.path.basename(os.path.dirname(p)).lower() == "baseq3"):
                    see |= _see_through(base)
                _MAPS[key] = Map(data, see)
            except Exception:
                _MAPS[key] = None
        if _MAPS[key] is not None: out.append(_MAPS[key])
    return out


# ---------- one rail ----------
def _norm(v):
    L = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return (v[0] / L, v[1] / L, v[2] / L)


def box_of(hit, origin, solid):
    """The hit player's box (center x, y, foot z offset, top z offset, half width) as the shooter saw it: their origin
    moved the least it takes to hold the hit point, since the server checks rails against where players were on the
    shooter's screen (lag compensation), not where they are by the time the snapshot was sent."""
    half = (solid & 255) if solid else 15
    bottom = -((solid >> 8) & 255) if solid else -24
    top = ((solid >> 16) & 255) - 32 if solid else 32
    if not half or top <= bottom: half, bottom, top = 15, -24, 32
    x = min(max(origin[0], hit[0] - half), hit[0] + half)
    y = min(max(origin[1], hit[1] - half), hit[1] + half)
    z = min(max(origin[2], hit[2] - top), hit[2] - bottom)
    return (x, y, z), bottom, top, half


def in_sight(m, start, end, hit, origin, solid):
    """Share (0..1) of the hit player's outline the shooter could see, or None when this map can't be the one played
    (the shot's own path runs through a wall, or the shooter's eye is inside one)."""
    f = _norm((end[0] - start[0], end[1] - start[1], end[2] - start[2]))
    eye = (start[0] - f[0] * EYE_BACK, start[1] - f[1] * EYE_BACK, start[2] - f[2] * EYE_BACK)
    to_hit = _norm((hit[0] - eye[0], hit[1] - eye[1], hit[2] - eye[2]))
    near_hit = (hit[0] - to_hit[0] * 2, hit[1] - to_hit[1] * 2, hit[2] - to_hit[2] * 2)
    if m.inside(eye) or m.blocked(eye, near_hit): return None
    (cx, cy, cz), bottom, top, half = box_of(hit, origin, solid)
    d = _norm((cx - eye[0], cy - eye[1], 0.0))
    side = (-d[1], d[0])
    w = min(13.0, half - 2.0)                    # the body, not the full box: its edges would sit inside walls beside them
    seen = total = 0
    for i in range(COLS):
        s = -w + 2 * w * i / (COLS - 1)
        for j in range(ROWS):
            z = cz + bottom + 2 + (top - bottom - 4) * j / (ROWS - 1)
            total += 1
            seen += not m.blocked(eye, (cx + side[0] * s, cy + side[1] * s, z))
    return seen / total


def sight(name, demo_folder, start, end, hit, origin, solid):
    """in_sight on the first version of the map that fits this shot; None when no version is here or none fits."""
    for m in maps_for(name, demo_folder):
        r = in_sight(m, start, end, hit, origin, solid)
        if r is not None: return r
    return None
