"""Raw server commands + gamestate config strings from demos via UDT's RawCommands/RawConfigStrings plug-ins.
CLI: python udt_rawcmds.py <demo>...   (dumps commands)"""
import ctypes as C, sys
from udt_patterns import DLL, ParseArg, MultiParseArg

class Range(C.Structure):
    _pack_ = 1
    _fields_ = [("FirstIndex", C.c_uint32), ("Count", C.c_uint32)]
class Item(C.Structure):  # same layout for RawCommand (offset,len,timeMs,gs) and RawConfigString (offset,len,csIndex,gs)
    _pack_ = 1
    _fields_ = [("Str", C.c_uint32), ("Len", C.c_uint32), ("Val", C.c_int32), ("GameStateIndex", C.c_int32)]
class Buffers(C.Structure):
    _pack_ = 1
    _fields_ = [("Items", C.POINTER(Item)), ("Ranges", C.POINTER(Range)), ("StringBuffer", C.POINTER(C.c_uint8)),
                ("Reserved1", C.c_void_p), ("ItemCount", C.c_uint32), ("StringBufferSize", C.c_uint32)]
RAWCOMMANDS, RAWCONFIGSTRINGS = 4, 5

_udt = None
def udt():
    global _udt
    if _udt is None:
        _udt = C.CDLL(DLL); _udt.udtInitLibrary()
    return _udt

def parse(paths):
    """Returns (rc, errs, {input_index: {"cmds": [(timeMs, gs, text)], "cs": [(csIndex, gs, text)]}})."""
    u = udt()
    plugins = (C.c_uint32 * 2)(RAWCOMMANDS, RAWCONFIGSTRINGS)
    arr = (C.c_char_p * len(paths))(*[p.encode("utf-8") for p in paths])
    errs = (C.c_int32 * len(paths))()
    pa = ParseArg(PlugIns=C.cast(plugins, C.c_void_p), PlugInCount=2)
    ma = MultiParseArg(arr, errs, len(paths), 1)
    grp = C.c_void_p()
    rc = u.udtParseDemoFiles(C.byref(grp), C.byref(pa), C.byref(ma))
    out = {}
    if rc == 0:
        n = C.c_uint32(); u.udtGetContextCountFromGroup(grp, C.byref(n))
        for ci in range(n.value):
            ctx = C.c_void_p(); u.udtGetContextFromGroup(grp, ci, C.byref(ctx))
            dn = C.c_uint32(); u.udtGetDemoCountFromContext(ctx, C.byref(dn))
            bufs = {}
            for pid in (RAWCOMMANDS, RAWCONFIGSTRINGS):
                b = Buffers(); u.udtGetContextPlugInBuffers(ctx, pid, C.byref(b))
                bufs[pid] = (b, C.string_at(b.StringBuffer, b.StringBufferSize) if b.StringBufferSize else b"")
            for di in range(dn.value):
                inp = C.c_uint32(); u.udtGetDemoInputIndex(ctx, di, C.byref(inp))
                rec = {}
                for pid, key in ((RAWCOMMANDS, "cmds"), (RAWCONFIGSTRINGS, "cs")):
                    b, sb = bufs[pid]; r = b.Ranges[di]; items = []
                    for k in range(r.FirstIndex, r.FirstIndex + r.Count):
                        it = b.Items[k]
                        items.append((it.Val, it.GameStateIndex, sb[it.Str:it.Str + it.Len].decode("utf-8", "replace")))
                    rec[key] = items
                out[inp.value] = rec
        u.udtDestroyContextGroup(grp)
    return rc, list(errs), out

if __name__ == "__main__":
    rc, errs, out = parse(sys.argv[1:])
    print("rc", rc, errs)
    for i, rec in out.items():
        for t, g, s in rec["cmds"]: print(t, g, s)
