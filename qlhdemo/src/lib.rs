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
//!                                                          origin2 x3, pos.trBase x3] (null = never set); a rail hit
//!                                                         adds the player hit's pos.trBase x3 and solid (null = unknown)
//!
//! With flag 2 (records), also what UDT's analysis gives the scan, for each game state:
//!   ["G", gs, clientNum, [[index, configstring], ...]]   a gamestate with all its configstrings
//!   ["C", time, gs, text]                                 each new server command (time: the last snapshot's, or
//!                                                         i32::MIN before the first one, as UDT stamps them)
//!   ["K", time, gs, attacker, target, cause]              a kill, by UDT's rules (new event, valid cause of death;
//!                                                         attacker -1 = the world)
//!   ["D", time, gs, viewed, attacker, damage, weapon]     a damage number (the demo holds everyone's; attacker = its clientNum)
//!                                                         (viewed = its clientNum; the server sends these to the attacker)
//! and with flags 8 / 16 (qlh_read_ex), UDT 1.3.1's mid-air and flick-rail searches for the demo taker (pat.rs):
//!   ["M", gs, time] / ["F", gs, time]                     one per qualifying kill
//!
//! Snapshots whose player data didn't change and that carry no such entity are left out: every user of the reader
//! only acts on changes between consecutive snapshots. The output ends with {"error": text} where the Python reader
//! would have raised an exception.

mod fields;
mod huff;
mod pat;
use fields::*;
use huff::HUFF;
use std::collections::BTreeMap;
use std::ffi::CStr;
use std::io::Write;
use std::os::raw::c_char;

const MAX_DEMO_BYTES: u64 = 256 * 1024 * 1024;
const MAX_OUT_BYTES: usize = 256 * 1024 * 1024;

const SVC_NOP: i64 = 1;
const SVC_GAMESTATE: i64 = 2;
const SVC_CONFIGSTRING: i64 = 3;
const SVC_BASELINE: i64 = 4;
const SVC_SERVERCOMMAND: i64 = 5;
const SVC_SNAPSHOT: i64 = 7;
const SVC_EOF: i64 = 8;
pub(crate) const N_KEEP: usize = 28;
pub(crate) const N_PKEEP: usize = 12;
const N_OUT: usize = 10;          // fields sent with rail events (the first ten kept)
// flags for qlh_read
const F_ENTS: i32 = 1;            // rail events in the snapshots
const F_RECORDS: i32 = 2;         // gamestates with all configstrings, every new server command, kill events
const F_NO_SNAPS: i32 = 4;        // no snapshot lines
const F_MIDAIR: i32 = 8;          // UDT's mid-air search ("M" lines)
const F_FLICK: i32 = 16;          // UDT's flick-rail search ("F" lines)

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
    /// A field and whether it came as a full 32-bit float (else a float field holds a small whole number).
    fn field_f(&mut self, n: i32) -> (i64, bool) {
        if n == 0 {
            if self.bit() { return (self.bits(32), true); }
            return (self.bits(13) - 4096, false);
        }
        (self.bits(n), false)
    }
    #[allow(dead_code)]
    fn field(&mut self, n: i32) -> i64 {
        if n == 0 {
            if self.bit() { return self.bits(32); }        // raw float bits
            return self.bits(13) - 4096;
        }
        self.bits(n)
    }
}

#[derive(Clone, Copy)]
pub(crate) struct Ent { pub id: u64, pub set: u32, pub fl: u32, pub v: [i32; N_KEEP] }   // id: new for every new state; fl: full floats
impl Ent {
    #[inline] pub fn i(&self, k: usize) -> i64 { if self.fl & (1 << k) != 0 { self.v[k] as u32 as i64 } else { self.v[k] as i64 } }
    /// A float field's value, as the game (and UDT) sees it.
    #[inline] pub fn f(&self, k: usize) -> f32 { if self.fl & (1 << k) != 0 { f32::from_bits(self.v[k] as u32) } else { self.v[k] as f32 } }
}

#[derive(Clone)]
pub(crate) struct Ps { client: Option<i64>, weapon: Option<i64>, ammo: [i64; 16], pers: [i64; 16], pub x: [i64; N_PKEEP], pub xfl: u32 }
impl PartialEq for Ps {   // the snapshot lines only carry these: compare only them
    fn eq(&self, o: &Ps) -> bool { self.client == o.client && self.weapon == o.weapon && self.ammo == o.ammo && self.pers == o.pers }
}
impl Ps {
    #[inline] pub fn i(&self, k: usize) -> i64 { self.x[k] }
    #[inline] pub fn f(&self, k: usize) -> f32 { if self.xfl & (1 << k) != 0 { f32::from_bits(self.x[k] as u32) } else { self.x[k] as f32 } }
    #[inline] pub fn client_num(&self) -> i64 { self.client.unwrap_or(0) }
    #[inline] pub fn weapon_num(&self) -> i64 { self.weapon.unwrap_or(0) }
}

struct Reader { next_id: u64, keep_of: [i8; 64], pkeep_of: [i8; 64] }

impl Reader {
    fn delta_entity(&mut self, m: &mut Msg, frm: Option<&Ent>) -> Result<Option<Ent>, String> {
        if m.bit() { return Ok(None); }                    // removed
        if !m.bit() { return Ok(frm.cloned()); }           // unchanged: the very same state
        let lc = m.byte() as usize;
        let mut to = match frm { Some(e) => e.clone(), None => Ent { id: 0, set: 0, fl: 0, v: [0; N_KEEP] } };
        self.next_id += 1; to.id = self.next_id;
        for i in 0..lc {
            if m.bit() {
                if i >= ENT_BITS.len() { return Err("list index out of range".into()); }
                let (val, full) = if !m.bit() { (0, false) } else { m.field_f(ENT_BITS[i]) };
                let k = self.keep_of[i];
                if k >= 0 {
                    let k = k as usize; to.v[k] = val as i32; to.set |= 1 << k;
                    if full { to.fl |= 1 << k; } else { to.fl &= !(1 << k); }
                }
            }
        }
        Ok(Some(to))
    }

    fn delta_player(&mut self, m: &mut Msg, frm: Option<&Ps>) -> Result<Ps, String> {
        let mut to = match frm { Some(p) => p.clone(), None => Ps { client: None, weapon: None, ammo: [0; 16], pers: [0; 16], x: [0; N_PKEEP], xfl: 0 } };
        let lc = m.byte() as usize;
        if lc > PS_BITS.len() { return Err(format!("bad ps field count {}", lc)); }
        for i in 0..lc {
            if m.bit() {
                let (v, full) = m.field_f(PS_BITS[i]);
                if i == PS_CLIENTNUM { to.client = Some(v); } else if i == PS_WEAPON { to.weapon = Some(v); }
                let k = self.pkeep_of[i];
                if k >= 0 {
                    let k = k as usize; to.x[k] = v;
                    if full { to.xfl |= 1 << k; } else { to.xfl &= !(1 << k); }
                }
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

    // entity lists are kept sorted by number in flat vectors: copying the unchanged runs is a plain memcpy
    fn packet_entities(&mut self, m: &mut Msg, olds: &[(u32, Ent)], base: &[Option<Ent>]) -> Result<Vec<(u32, Ent)>, String> {
        let mut new: Vec<(u32, Ent)> = Vec::with_capacity(olds.len() + 8);
        let mut oi = 0;
        loop {
            let num = m.bits(10) as u32;
            if num == 1023 || m.pos > m.end { break; }
            let run = oi + olds[oi..].iter().take_while(|e| e.0 < num).count();
            new.extend_from_slice(&olds[oi..run]); oi = run;
            let st = if oi < olds.len() && olds[oi].0 == num {
                let s = self.delta_entity(m, Some(&olds[oi].1))?; oi += 1; s
            } else {
                let b = base.get(num as usize).and_then(|x| x.as_ref());
                self.delta_entity(m, b)?
            };
            if let Some(s) = st { new.push((num, s)); }
        }
        new.extend_from_slice(&olds[oi..]);
        Ok(new)
    }
}

fn opt(out: &mut Vec<u8>, v: Option<i64>) {
    match v {
        Some(x) => { let _ = write!(out, "{}", x); }
        None => out.extend_from_slice(b"null"),
    }
}

fn jstr(out: &mut Vec<u8>, s: &[u8]) {
    let s = String::from_utf8_lossy(s);
    out.push(b'"');
    for ch in s.chars() {
        match ch {
            '"' => out.extend_from_slice(b"\\\""),
            '\\' => out.extend_from_slice(b"\\\\"),
            c if (c as u32) < 0x20 => { let _ = write!(out, "\\u{:04x}", c as u32); }
            c => { let mut b = [0u8; 4]; out.extend_from_slice(c.encode_utf8(&mut b).as_bytes()); }
        }
    }
    out.push(b'"');
}

fn read(data: &[u8], flags: i32, args: pat::Args, out: &mut Vec<u8>) -> Result<(), String> {
    let rails = flags & F_ENTS != 0;
    let records = flags & F_RECORDS != 0;
    let patterns = args.midair || args.flick;
    let mut pt = pat::Pat::new(args);
    let entities = rails || records || patterns;       // entity states must be decoded for any of these
    let mut event_times: Vec<i32> = vec![i32::MIN; 1024];  // UDT: last time each entity number fired a new event
    let snap_lines = flags & F_NO_SNAPS == 0;
    let mut gs: i64 = -1;                              // game state number (0-based)
    let mut last_seq: i64 = i64::MIN;
    let mut rec_t: i64 = i32::MIN as i64;              // time of the last snapshot in this game state (UDT: INT_MIN before one)
    let mut r = Reader { next_id: 0, keep_of: [-1; 64], pkeep_of: [-1; 64] };
    for (k, &i) in ENT_KEEP.iter().enumerate() { r.keep_of[i] = k as i8; }
    for (k, &i) in PS_KEEP.iter().enumerate() { r.pkeep_of[i] = k as i8; }
    let mut off = 0usize;
    let mut snaps: BTreeMap<i64, (Ps, Vec<(u32, Ent)>)> = BTreeMap::new();
    let mut base: Vec<Option<Ent>> = vec![None; 1024];
    let mut last_t: i64 = 0;
    let mut prev_ps: Option<Ps> = None;                    // last snapshot written
    let mut prev_ids: Vec<u64> = vec![0; 1024];                // entity state ids of the previous snapshot (0 = none)
    let mut prev_nums: Vec<u32> = Vec::new();
    while off + 8 <= data.len() {
        if out.len() > MAX_OUT_BYTES { return Err("demo output exceeded size limit".into()); }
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
                let seq_c = m.long();
                let s = m.string();
                if records && seq_c > last_seq {
                    last_seq = seq_c;
                    let _ = write!(out, "[\"C\",{},{},", rec_t, gs); jstr(out, &s); out.extend_from_slice(b"],\n");
                }
                if s.starts_with(b"cs 661 ") {
                    let _ = write!(out, "[\"c\",{},", last_t); jstr(out, &s); out.extend_from_slice(b"],\n");
                }
            } else if cmd == SVC_GAMESTATE {
                last_seq = m.long();
                gs += 1; rec_t = i32::MIN as i64;
                let mut cs661: Option<Vec<u8>> = None;
                let mut all_cs: Vec<(i64, Vec<u8>)> = Vec::new();
                base.iter_mut().for_each(|b| *b = None);
                loop {
                    let c = m.byte();
                    if c == SVC_EOF { break; }
                    if c == SVC_CONFIGSTRING {
                        let idx = m.short(); let s = m.string();
                        if records { all_cs.push((idx, s.clone())); }
                        if idx == 661 { cs661 = Some(s); }
                    } else if c == SVC_BASELINE {
                        let n = m.bits(10) as u32;
                        let b = r.delta_entity(&mut m, None)?;
                        base[n as usize] = b;
                    } else { return Err(format!("bad gamestate cmd {}", c)); }
                }
                let cn = m.long(); m.long();
                if patterns { pt.gamestate(cn); }
                snaps.clear(); prev_ps = None; for n in prev_nums.drain(..) { prev_ids[n as usize] = 0; }
                if records {
                    let _ = write!(out, "[\"G\",{},{},[", gs, cn);
                    for (j, (idx, s)) in all_cs.iter().enumerate() {
                        if j > 0 { out.push(b','); }
                        let _ = write!(out, "[{},", idx); jstr(out, s); out.push(b']');
                    }
                    out.extend_from_slice(b"]],\n");
                }
                let _ = write!(out, "[\"g\",{},", cn);
                match &cs661 { Some(s) => jstr(out, s), None => out.extend_from_slice(b"null") }
                out.extend_from_slice(b"],\n");
            } else if cmd == SVC_SNAPSHOT {
                let t = m.long(); let dn = m.byte(); m.byte();
                let am = m.byte();
                for _ in 0..am { m.byte(); }
                let old = if dn != 0 { snaps.get(&(seq - dn)) } else { None };
                if dn != 0 && old.is_none() { break; }                  // can't delta: skip the message
                let ps = r.delta_player(&mut m, old.map(|o| &o.0))?;
                let id_mark = r.next_id;                          // states with a higher id were sent changed in this snapshot
                let ents = if entities { r.packet_entities(&mut m, old.map(|o| o.1.as_slice()).unwrap_or(&[]), &base)? } else { Vec::new() };
                // rail trails / hits that are new in this snapshot compared with the previous one
                let mut fresh = Vec::new();
                if entities {
                    // changed entities and UDT's "new event" test (event type, and not fired in the last 300 ms)
                    let mut changed: Vec<(&Ent, bool)> = Vec::new();
                    for (num, e) in ents.iter() {
                        if e.id <= id_mark { continue; }
                        let n = *num as usize;
                        let new_event = e.i(E_TYPE) >= 13 && (t as i32) > event_times[n].wrapping_add(300);
                        if new_event { event_times[n] = t as i32; }
                        changed.push((e, new_event));
                        if records && new_event {
                            if let Some((a, v, md)) = pat::obituary(e) {
                                let _ = write!(out, "[\"K\",{},{},{},{},{}],\n", t, gs, a, v, md);
                            } else if e.i(E_TYPE) == ET_DAMAGEPLUM {
                                let _ = write!(out, "[\"D\",{},{},{},{},{},{}],\n", t, gs, ps.client_num(), e.i(E_CLIENT),
                                               e.i(E_TIME), e.i(E_GEN1));
                            }
                        }
                    }
                    if patterns { pt.snapshot(t as i32, &ps, &changed, out); }
                    for (num, e) in ents.iter() {
                        if *num < 64 || e.set & 1 == 0 { continue; }
                        if rails && prev_ids[*num as usize] != e.id && (e.i(E_TYPE) == 60 || e.i(E_TYPE) == 63) { fresh.push((*num, *e)); }
                    }
                    for n in prev_nums.drain(..) { prev_ids[n as usize] = 0; }
                    for (num, e) in ents.iter() { prev_ids[*num as usize] = e.id; prev_nums.push(*num); }
                }
                if snap_lines && (prev_ps.as_ref() != Some(&ps) || !fresh.is_empty()) {
                    let _ = write!(out, "[\"s\",{},", t);
                    opt(out, ps.client); out.push(b','); opt(out, ps.weapon);
                    out.extend_from_slice(b",[");
                    for (j, x) in ps.ammo.iter().enumerate() { if j > 0 { out.push(b','); } let _ = write!(out, "{}", x); }
                    out.extend_from_slice(b"],[");
                    for (j, x) in ps.pers.iter().enumerate() { if j > 0 { out.push(b','); } let _ = write!(out, "{}", x); }
                    out.extend_from_slice(b"],[");
                    for (j, (num, e)) in fresh.iter().enumerate() {
                        if j > 0 { out.push(b','); }
                        let _ = write!(out, "[{}", num);
                        for k in 0..N_OUT { out.push(b','); opt(out, if e.set & (1 << k) != 0 { Some(e.i(k)) } else { None }); }
                        if e.i(E_TYPE) == 60 {          // a rail hit: also where the player hit stands, and their box
                            let tn = e.i(E_OTHER);
                            let te = ents.iter().find(|(n, _)| *n as i64 == tn && tn < 64).map(|(_, x)| x);
                            for k in [E_BASE, E_BASE + 1, E_BASE + 2, E_SOLID] {
                                out.push(b','); opt(out, te.filter(|x| x.set & (1 << k) != 0).map(|x| x.i(k)));
                            }
                        }
                        out.push(b']');
                    }
                    out.extend_from_slice(b"]],\n");
                    prev_ps = Some(ps.clone());
                }
                snaps.insert(seq, (ps, ents));
                if snaps.len() > 64 { let k = *snaps.keys().next().unwrap(); snaps.remove(&k); }
                last_t = t; rec_t = t;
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
    qlh_read_ex(path, entities, 0, 0, 0.0, 0, 0.0, 0, len)
}

/// qlh_read with UDT's mid-air (flag 8: min distance, min air time ms) and flick-rail (flag 16: min speed and min
/// angle in radians, with their snapshot counts) searches; their hits come as ["M", gs, t] and ["F", gs, t].
#[no_mangle]
pub extern "C" fn qlh_read_ex(path: *const c_char, flags: i32, min_dist: u32, min_air: u32, min_speed: f32, speed_snaps: u32,
                              min_angle: f32, angle_snaps: u32, len: *mut usize) -> *mut u8 {
    if path.is_null() || len.is_null() { return std::ptr::null_mut(); }
    let res = std::panic::catch_unwind(|| {
        let args = pat::Args { midair: flags & F_MIDAIR != 0, min_dist, min_air, flick: flags & F_FLICK != 0,
                               min_speed, speed_snaps, min_angle, angle_snaps };
        let p = unsafe { CStr::from_ptr(path) }.to_string_lossy().into_owned();
        if std::fs::metadata(&p).ok()?.len() > MAX_DEMO_BYTES { return None; }
        let data = std::fs::read(&p).ok()?;
        let mut out = Vec::with_capacity(data.len() / 4);
        out.extend_from_slice(b"[\n");
        match read(&data, flags, args, &mut out) {
            Ok(()) => out.extend_from_slice(b"{\"ok\":1}]"),
            Err(e) => { out.extend_from_slice(b"{\"error\":"); jstr(&mut out, e.as_bytes()); out.extend_from_slice(b"}]"); }
        }
        Some(out.into_boxed_slice())
    });
    match res {
        Ok(Some(b)) => {
            let n = b.len();
            unsafe { *len = n; }
            Box::into_raw(b) as *mut u8
        }
        _ => std::ptr::null_mut(),
    }
}

#[no_mangle]
pub extern "C" fn qlh_free(p: *mut u8, len: usize) {
    if !p.is_null() {
        unsafe { drop(Box::from_raw(std::slice::from_raw_parts_mut(p, len))); }
    }
}

#[no_mangle]
pub extern "C" fn qlh_version() -> i32 { 4 }   // 3: damage lines ("D"); 4: rail hits carry the target's origin + solid
