//! Fast reader for Quake Live (protocol 91) .dm_91 demos, for QL Highlights.
//!
//! A faithful port of qldemo.py (itself ported from UberDemoTools and ioquake3 msg.c): it decodes every message,
//! snapshot and entity exactly as the Python reader does, and returns the same information as compact JSON:
//!
//!   ["g", clientNum, cs661 | null]                       a gamestate (configstring 661 holds CA round info)
//!   ["c", serverTimeOfLastSnapshot, text]                a server command starting with "cs 661 "
//!   ["s", serverTime, clientNum|null, weapon|null, [16 ammo], [16 persistant], [entities]]
//!                                                         a snapshot; entities = rail trails (eType 63) and rail
//!                                                         hits (eType 60) sent new or changed in this snapshot, each
//!                                                         [num, eType, clientNum, weapon, otherEntityNum,
//!                                                          origin2 x3, pos.trBase x3] (null = never set)
//!
//! Snapshots whose player data didn't change and that carry no such entity are left out: every user of the reader
//! only acts on changes between consecutive snapshots. The output ends with {"error": text} where the Python reader
//! would have raised an exception.

mod fields;
mod huff;
use fields::*;
use huff::HUFF;
use std::collections::{BTreeMap, HashMap};
use std::ffi::CStr;
use std::os::raw::c_char;

const SVC_NOP: i64 = 1;
const SVC_GAMESTATE: i64 = 2;
const SVC_CONFIGSTRING: i64 = 3;
const SVC_BASELINE: i64 = 4;
const SVC_SERVERCOMMAND: i64 = 5;
const SVC_SNAPSHOT: i64 = 7;
const SVC_EOF: i64 = 8;
const N_KEEP: usize = 10;

struct Msg<'a> {
    d: &'a [u8],
    pos: usize,
    end: usize,
}

impl<'a> Msg<'a> {
    fn new(d: &'a [u8]) -> Self { Msg { d, pos: 0, end: d.len() * 8 } }
    #[inline]
    fn at(&self, i: usize) -> u32 { if i < self.d.len() { self.d[i] as u32 } else { 0 } }   // past the end reads zeros
    #[inline]
    fn peek(&self, n: u32) -> u32 {
        let i = self.pos >> 3;
        let v = self.at(i) | (self.at(i + 1) << 8) | (self.at(i + 2) << 16);
        (v >> (self.pos & 7)) & ((1u32 << n) - 1)
    }
    #[inline]
    fn bit(&mut self) -> bool { let b = self.peek(1); self.pos += 1; b != 0 }
    fn bits(&mut self, n: i32) -> i64 {
        let neg = n < 0;
        let n = n.unsigned_abs();
        let nb = n & 7;
        let mut val: u64 = 0;
        if nb != 0 { val = self.peek(nb) as u64; self.pos += nb as usize; }
        let mut i = 0;
        while i < n - nb {
            let e = HUFF[self.peek(11) as usize] as u64;
            val |= (e & 0xFF) << (i + nb);
            self.pos += (e >> 8) as usize;
            i += 8;
        }
        let mut v = val as i64;
        if neg && n > 0 && (val & (1u64 << (n - 1))) != 0 { v -= 1i64 << n; }
        v
    }
    fn byte(&mut self) -> i64 { self.bits(8) }
    fn short(&mut self) -> i64 { self.bits(-16) }
    fn long(&mut self) -> i64 { self.bits(-32) }
    fn string(&mut self) -> Vec<u8> {
        let mut out = Vec::new();
        loop {
            let c = self.bits(8);
            if c == 0 || self.pos > self.end + 32 { break; }
            out.push(c as u8);
        }
        out
    }
    fn field(&mut self, n: i32) -> i64 {
        if n == 0 {
            if self.bit() { return self.bits(32); }        // raw float bits
            return self.bits(13) - 4096;
        }
        self.bits(n)
    }
}

#[derive(Clone)]
struct Ent { id: u64, set: u16, v: [i64; N_KEEP] }   // id: a new one for every new state (Python object identity)

#[derive(Clone, PartialEq)]
struct Ps { client: Option<i64>, weapon: Option<i64>, ammo: [i64; 16], pers: [i64; 16] }

struct Reader { next_id: u64, keep_of: [i8; 64] }

impl Reader {
    fn delta_entity(&mut self, m: &mut Msg, frm: Option<&Ent>) -> Result<Option<Ent>, String> {
        if m.bit() { return Ok(None); }                    // removed
        if !m.bit() { return Ok(frm.cloned()); }           // unchanged: the very same state
        let lc = m.byte() as usize;
        let mut to = match frm { Some(e) => e.clone(), None => Ent { id: 0, set: 0, v: [0; N_KEEP] } };
        self.next_id += 1; to.id = self.next_id;
        for i in 0..lc {
            if m.bit() {
                if i >= ENT_BITS.len() { return Err("list index out of range".into()); }
                let val = if !m.bit() { 0 } else { m.field(ENT_BITS[i]) };
                let k = self.keep_of[i];
                if k >= 0 { to.v[k as usize] = val; to.set |= 1 << k; }
            }
        }
        Ok(Some(to))
    }

    fn delta_player(&mut self, m: &mut Msg, frm: Option<&Ps>) -> Result<Ps, String> {
        let mut to = match frm { Some(p) => p.clone(), None => Ps { client: None, weapon: None, ammo: [0; 16], pers: [0; 16] } };
        let lc = m.byte() as usize;
        if lc > PS_BITS.len() { return Err(format!("bad ps field count {}", lc)); }
        for i in 0..lc {
            if m.bit() {
                let v = m.field(PS_BITS[i]);
                if i == PS_CLIENTNUM { to.client = Some(v); } else if i == PS_WEAPON { to.weapon = Some(v); }
            }
        }
        if m.bit() {
            for key in 0..4 {                               // stats, persistant, ammo, powerups
                if m.bit() {
                    let mask = m.bits(16);
                    for i in 0..16 {
                        if mask & (1 << i) != 0 {
                            let v = if key == 3 { m.long() } else { m.short() };
                            if key == 1 { to.pers[i] = v; } else if key == 2 { to.ammo[i] = v; }
                        }
                    }
                }
            }
        }
        Ok(to)
    }

    fn packet_entities(&mut self, m: &mut Msg, old: &BTreeMap<u32, Ent>, base: &HashMap<u32, Option<Ent>>)
        -> Result<BTreeMap<u32, Ent>, String> {
        let mut new = BTreeMap::new();
        let olds: Vec<(&u32, &Ent)> = old.iter().collect();
        let mut oi = 0;
        loop {
            let num = m.bits(10) as u32;
            if num == 1023 || m.pos > m.end { break; }
            while oi < olds.len() && *olds[oi].0 < num { new.insert(*olds[oi].0, olds[oi].1.clone()); oi += 1; }
            let st = if oi < olds.len() && *olds[oi].0 == num {
                let s = self.delta_entity(m, Some(olds[oi].1))?; oi += 1; s
            } else {
                let b = base.get(&num).and_then(|x| x.as_ref());
                self.delta_entity(m, b)?
            };
            if let Some(s) = st { new.insert(num, s); }
        }
        while oi < olds.len() { new.insert(*olds[oi].0, olds[oi].1.clone()); oi += 1; }
        Ok(new)
    }
}

fn opt(out: &mut Vec<u8>, v: Option<i64>) { match v { Some(x) => out.extend_from_slice(x.to_string().as_bytes()), None => out.extend_from_slice(b"null") } }

fn jstr(out: &mut Vec<u8>, s: &[u8]) {
    let s = String::from_utf8_lossy(s);
    out.push(b'"');
    for ch in s.chars() {
        match ch {
            '"' => out.extend_from_slice(b"\\\""),
            '\\' => out.extend_from_slice(b"\\\\"),
            c if (c as u32) < 0x20 => out.extend_from_slice(format!("\\u{:04x}", c as u32).as_bytes()),
            c => { let mut b = [0u8; 4]; out.extend_from_slice(c.encode_utf8(&mut b).as_bytes()); }
        }
    }
    out.push(b'"');
}

fn read(data: &[u8], entities: bool, out: &mut Vec<u8>) -> Result<(), String> {
    let mut r = Reader { next_id: 0, keep_of: [-1; 64] };
    for (k, &i) in ENT_KEEP.iter().enumerate() { r.keep_of[i] = k as i8; }
    let mut off = 0usize;
    let mut snaps: BTreeMap<i64, (Ps, BTreeMap<u32, Ent>)> = BTreeMap::new();
    let mut base: HashMap<u32, Option<Ent>> = HashMap::new();
    let mut last_t: i64 = 0;
    let mut prev_ps: Option<Ps> = None;                    // last snapshot written
    let mut prev_ids: HashMap<u32, u64> = HashMap::new();   // entity states of the previous snapshot
    let empty = BTreeMap::new();
    while off + 8 <= data.len() {
        let seq = i32::from_le_bytes(data[off..off + 4].try_into().unwrap()) as i64;
        let ln = i32::from_le_bytes(data[off + 4..off + 8].try_into().unwrap());
        off += 8;
        if ln < 0 || off + ln as usize > data.len() { break; }
        let mut m = Msg::new(&data[off..off + ln as usize]);
        off += ln as usize;
        m.long();
        while m.pos < m.end {
            let cmd = m.byte();
            if cmd == SVC_EOF { break; }
            if cmd == SVC_NOP { continue; }
            if cmd == SVC_SERVERCOMMAND {
                m.long();
                let s = m.string();
                if s.starts_with(b"cs 661 ") {
                    out.extend_from_slice(format!("[\"c\",{},", last_t).as_bytes()); jstr(out, &s); out.extend_from_slice(b"],\n");
                }
            } else if cmd == SVC_GAMESTATE {
                m.long();
                let mut cs661: Option<Vec<u8>> = None;
                base.clear();
                loop {
                    let c = m.byte();
                    if c == SVC_EOF { break; }
                    if c == SVC_CONFIGSTRING {
                        let idx = m.short(); let s = m.string();
                        if idx == 661 { cs661 = Some(s); }
                    } else if c == SVC_BASELINE {
                        let n = m.bits(10) as u32;
                        let b = r.delta_entity(&mut m, None)?;
                        base.insert(n, b);
                    } else { return Err(format!("bad gamestate cmd {}", c)); }
                }
                let cn = m.long(); m.long();
                snaps.clear(); prev_ps = None; prev_ids.clear();
                out.extend_from_slice(format!("[\"g\",{},", cn).as_bytes());
                match &cs661 { Some(s) => jstr(out, s), None => out.extend_from_slice(b"null") }
                out.extend_from_slice(b"],\n");
            } else if cmd == SVC_SNAPSHOT {
                let t = m.long(); let dn = m.byte(); m.byte();
                let am = m.byte();
                for _ in 0..am { m.byte(); }
                let old = if dn != 0 { snaps.get(&(seq - dn)) } else { None };
                if dn != 0 && old.is_none() { break; }                  // can't delta: skip the message
                let ps = r.delta_player(&mut m, old.map(|o| &o.0))?;
                let ents = if entities { r.packet_entities(&mut m, old.map(|o| &o.1).unwrap_or(&empty), &base)? } else { BTreeMap::new() };
                // rail trails / hits that are new in this snapshot compared with the previous one
                let mut fresh = Vec::new();
                if entities {
                    for (num, e) in ents.iter() {
                        if *num >= 64 && prev_ids.get(num) != Some(&e.id) && e.set & 1 != 0 && (e.v[E_TYPE] == 60 || e.v[E_TYPE] == 63) {
                            fresh.push((*num, e.clone()));
                        }
                    }
                    prev_ids = ents.iter().map(|(k, e)| (*k, e.id)).collect();
                }
                if prev_ps.as_ref() != Some(&ps) || !fresh.is_empty() {
                    out.extend_from_slice(format!("[\"s\",{},", t).as_bytes());
                    opt(out, ps.client); out.push(b','); opt(out, ps.weapon);
                    out.extend_from_slice(format!(",{:?},{:?},[", ps.ammo, ps.pers).replace(' ', "").as_bytes());
                    for (j, (num, e)) in fresh.iter().enumerate() {
                        if j > 0 { out.push(b','); }
                        out.extend_from_slice(format!("[{}", num).as_bytes());
                        for k in 0..N_KEEP { out.push(b','); opt(out, if e.set & (1 << k) != 0 { Some(e.v[k]) } else { None }); }
                        out.push(b']');
                    }
                    out.extend_from_slice(b"]],\n");
                    prev_ps = Some(ps.clone());
                }
                snaps.insert(seq, (ps, ents));
                if snaps.len() > 64 { let k = *snaps.keys().next().unwrap(); snaps.remove(&k); }
                last_t = t;
                break;
            } else { break; }                                         // download / unknown: skip the rest
        }
    }
    Ok(())
}

/// Reads a demo. Returns a malloc'd UTF-8 JSON array (free it with qlh_free) and its length in *len; NULL if the
/// file can't be read. The array's last element is {"error": text} if decoding failed partway, else {"ok": 1}.
#[no_mangle]
pub extern "C" fn qlh_read(path: *const c_char, entities: i32, len: *mut usize) -> *mut u8 {
    let res = std::panic::catch_unwind(|| {
        let p = unsafe { CStr::from_ptr(path) }.to_string_lossy().into_owned();
        let data = std::fs::read(&p).ok()?;
        let mut out = Vec::with_capacity(data.len() / 4);
        out.extend_from_slice(b"[\n");
        match read(&data, entities != 0, &mut out) {
            Ok(()) => out.extend_from_slice(b"{\"ok\":1}]"),
            Err(e) => { out.extend_from_slice(b"{\"error\":"); jstr(&mut out, e.as_bytes()); out.extend_from_slice(b"}]"); }
        }
        Some(out)
    });
    match res {
        Ok(Some(mut v)) => {
            v.shrink_to_fit();
            unsafe { *len = v.len(); }
            let p = v.as_mut_ptr(); std::mem::forget(v); p
        }
        _ => std::ptr::null_mut(),
    }
}

#[no_mangle]
pub extern "C" fn qlh_free(p: *mut u8, len: usize) {
    if !p.is_null() { unsafe { drop(Vec::from_raw_parts(p, len, len)); } }
}

#[no_mangle]
pub extern "C" fn qlh_version() -> i32 { 1 }
