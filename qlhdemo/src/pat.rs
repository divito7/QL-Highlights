//! UDT 1.3.1's mid-air and flick-rail pattern searches (UDT_DLL/src/analysis_pattern_mid_air.cpp and
//! analysis_pattern_flick_rail.cpp, GPL), ported rule for rule so QL Highlights finds the same moments without
//! reading each demo again through UDT. Only the protocol-91 (Quake Live) paths are kept, and the demo taker is the
//! tracked player. Float math is single precision in the same order as UDT's, so thresholds compare the same way.

use crate::fields::*;
use crate::{Ent, Ps};

const ENTITYNUM_NONE: i64 = 1023;
const ET_PLAYER: i64 = 1;
const ET_MISSILE: i64 = 3;
const ET_OBITUARY: i64 = 13 + 58;      // ET_EVENTS + EV_OBITUARY
const EV_FIRE_WEAPON: i64 = 20;
const EV_BITS: i64 = 0x300;
const W_RL: i64 = 5;                   // Quake Live weapon numbers
const W_BFG: i64 = 9;
const MOD_GRENADE: i64 = 4;
const MOD_ROCKET: i64 = 6;
const MOD_RAILGUN: i64 = 10;
const MOD_BFG: i64 = 12;
const TELEPORT_BIT: i64 = 1 << 2;
const PI: f32 = 3.14159265358979323846;
const MAX_DISAPPEARANCE_MS: i32 = 100;
const AVG_PLAYER_TO_PROJECTILE: f32 = 32.0;
const MISSILE_PRESTEP_MS: i32 = 50;
const RATIO_FASTER: f32 = 2.0;
const RATIO_SLOWER: f32 = 1.2;

pub struct Args {
    pub midair: bool, pub min_dist: u32, pub min_air: u32,
    pub flick: bool, pub min_speed: f32, pub speed_snaps: u32, pub min_angle: f32, pub angle_snaps: u32,
}

/// A kill event as UDT's IsObituaryEvent reads it (None if it isn't one UDT counts).
pub fn obituary(e: &Ent) -> Option<(i64, i64, i64)> {
    if e.i(E_TYPE) & !EV_BITS != ET_OBITUARY { return None; }
    let target = e.i(E_OTHER);
    if !(0..64).contains(&target) { return None; }
    let a = e.i(E_OTHER2);
    let attacker = if (0..64).contains(&a) { a } else { -1 };
    let m = e.i(E_PARM);
    if !((1..=30).contains(&m) || m == 32) { return None; }   // UDT's protocol-91 cause-of-death table
    Some((attacker, target, m))
}

#[derive(Clone, Copy, Default)]
struct Proj { used: bool, pos: [f32; 3], t: i32, weapon: i64 }

#[derive(Clone, Copy)]
struct MidAirPlayer { last_update: i32, last_ground: i32, last_zchange: i32, zdir: i32, pos: [f32; 3] }
const MP0: MidAirPlayer = MidAirPlayer { last_update: i32::MIN, last_ground: i32::MIN, last_zchange: i32::MIN, zdir: 0, pos: [0.0; 3] };

#[derive(Clone, Copy, Default)]
struct Snap { ang: [f32; 3], t: i32, tele: i64 }

#[derive(Clone, Copy, Default)]
struct FlickPlayer { s: [Snap; 8], idx: usize, read: u32 }
impl FlickPlayer {
    fn recent(&self, off: usize) -> Snap { self.s[(self.idx + 8 - 1 - off) & 7] }
    fn write(&mut self, s: Snap) { self.s[self.idx] = s; self.idx = (self.idx + 1) & 7; self.read += 1; }
    fn valid(&self) -> bool {
        if self.read < 8 { return false; }
        let t: Vec<i32> = (0..8).map(|i| self.recent(i).t).collect();
        let first = t[0].wrapping_sub(t[1]);
        (1..7).all(|i| t[i].wrapping_sub(t[i + 1]) == first)
    }
}

pub struct Pat {
    a: Args,
    gs: i64,
    tracked: i64,
    last_ev_seq: i64,
    rocket_speed: f32,
    bfg_speed: f32,
    proj: [Proj; 64],
    mp: [MidAirPlayer; 64],
    fp: [FlickPlayer; 64],
}

fn len3(v: &[f32; 3]) -> f32 { (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).sqrt() }
fn dist3(a: &[f32; 3], b: &[f32; 3]) -> f32 { len3(&[a[0] - b[0], a[1] - b[1], a[2] - b[2]]) }
fn mad(b: &[f32; 3], d: &[f32; 3], s: f32) -> [f32; 3] { [b[0] + d[0] * s, b[1] + d[1] * s, b[2] + d[2] * s] }
fn round_to_nearest(x: i32, n: i32) -> i32 { ((x + (n / 2)) / n) * n }
fn deg_to_rad(d: f32) -> f32 { (d / 180.0) * PI }

fn quat_from_euler_deg(a: &[f32; 3]) -> [f32; 4] {
    let r = [deg_to_rad(a[0]), deg_to_rad(a[1]), deg_to_rad(a[2])];
    let (c1, s1) = ((r[0] / 2.0).cos(), (r[0] / 2.0).sin());
    let (c2, s2) = ((r[1] / 2.0).cos(), (r[1] / 2.0).sin());
    let (c3, s3) = ((r[2] / 2.0).cos(), (r[2] / 2.0).sin());
    let c1c2 = c1 * c2; let s1s2 = s1 * s2;
    let q = [c1c2 * c3 - s1s2 * s3, c1c2 * s3 + s1s2 * c3, s1 * c2 * c3 + c1 * s2 * s3, c1 * s2 * c3 - s1 * c2 * s3];
    let norm = (q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]).sqrt();
    let n = if norm != 0.0 { norm } else { 1.0 };
    [q[0] / n, q[1] / n, q[2] / n, q[3] / n]
}

fn quat_angle_diff(a: &[f32; 4], b: &[f32; 4]) -> f32 {
    let dp = a[0] * a[0] + a[1] * a[1] + a[2] * a[2] + a[3] * a[3];
    let inv = [a[0] / dp, -a[1] / dp, -a[2] / dp, -a[3] / dp];
    let w = b[0] * inv[0] - b[1] * inv[1] - b[2] * inv[2] - b[3] * inv[3];    // element 0 of b * inverse(a)
    // rounding can leave w a hair outside [-1, 1] when the view barely moved: that's no movement (UDT's compiled
    // math gets 0 there; acos would give NaN, which slips through every threshold test)
    let angle = w.clamp(-1.0, 1.0).acos() * 2.0;
    (if angle > PI { 2.0 * PI - angle } else { angle }).abs()
}

fn udt_max(a: f32, b: f32) -> f32 { if a > b { a } else { b } }

/// UDT's ComputeTrajectoryPosition.
fn trajectory(e: &Ent, at: i32) -> [f32; 3] {
    let base = [e.f(E_BASE), e.f(E_BASE + 1), e.f(E_BASE + 2)];
    let delta = [e.f(E_DELTA[0]), e.f(E_DELTA[1]), e.f(E_DELTA[2])];
    let tr_time = e.i(E_TRTIME) as u32 as i32;
    let dur = e.i(E_TRDUR) as u32 as i32;
    match e.i(E_TRTYPE) {
        2 => mad(&base, &delta, (at.wrapping_sub(tr_time)) as f32 * 0.001),                      // linear
        4 => { let dt = (at.wrapping_sub(tr_time)) as f32 / dur as f32; mad(&base, &delta, (dt * PI * 2.0).sin()) }  // sine
        3 => {                                                                                    // linear stop
            let mut at = at;
            if at > tr_time.wrapping_add(dur) { at = tr_time.wrapping_add(dur); }
            let mut dt = (at.wrapping_sub(tr_time)) as f32 * 0.001;
            if dt < 0.0 { dt = 0.0; }
            mad(&base, &delta, dt)
        }
        5 => {                                                                                    // gravity
            let g = e.i(E_GRAVITY) as u32 as i32;
            let g = (if g > 0 { g } else { 800 }) as f32;
            let dt = (at.wrapping_sub(tr_time)) as f32 * 0.001;
            let mut r = mad(&base, &delta, dt);
            r[2] -= 0.5 * g * dt * dt;
            r
        }
        _ => base,                                                                                // stationary, interpolate
    }
}

/// One entry of UDT's per-snapshot player list: the player state (as an entity) or a changed player entity.
struct PlayerRef { client: i64, pos: [f32; 3], event: i64, weapon: i64, ground: i64 }

impl Pat {
    pub fn new(a: Args) -> Pat {
        Pat { a, gs: -1, tracked: i64::MIN, last_ev_seq: i32::MIN as i64, rocket_speed: -1.0, bfg_speed: -1.0,
              proj: [Proj::default(); 64], mp: [MP0; 64], fp: [FlickPlayer::default(); 64] }
    }

    pub fn gamestate(&mut self, client_num: i64) {
        self.gs += 1;
        self.tracked = client_num;
        self.mp = [MP0; 64];
        self.fp = [FlickPlayer::default(); 64];
    }

    /// `changed`: entities sent changed in this snapshot (number order), each with UDT's "new event" flag.
    pub fn snapshot(&mut self, t: i32, ps: &Ps, changed: &[(&Ent, bool)], out: &mut Vec<u8>) {
        if self.a.midair { self.midair(t, ps, changed, out); }
        if self.a.flick { self.flick(t, ps, changed, out); }
    }

    fn speed_of(speed: &mut f32, weapon: i64, changed: &[(&Ent, bool)]) {
        if *speed > 0.0 { return; }
        for (e, _) in changed {
            if e.i(E_TYPE) == ET_MISSILE && e.i(E_WEAPON) == weapon {
                let d = [e.f(E_DELTA[0]), e.f(E_DELTA[1]), e.f(E_DELTA[2])];
                *speed = round_to_nearest(len3(&d) as i32, 25) as f32;
                return;
            }
        }
    }

    fn add_projectile(&mut self, weapon: i64, pos: [f32; 3], t: i32) {
        let mut slot = self.proj.iter().position(|p| !p.used);
        if slot.is_none() {
            let mut oldest = i32::MAX; let mut k = 0;
            for (i, p) in self.proj.iter().enumerate() { if p.t < oldest { oldest = p.t; k = i; } }
            slot = Some(k);
        }
        self.proj[slot.unwrap()] = Proj { used: true, pos, t, weapon };
    }

    fn best_projectile(&self, weapon: i64, target: &[f32; 3], t: i32) -> Option<usize> {
        let travel = if weapon == W_BFG { if self.bfg_speed == -1.0 { 2000.0 } else { self.bfg_speed } }
                     else if self.rocket_speed == -1.0 { 1000.0 } else { self.rocket_speed };
        let mut smallest = 9999.0f32; let mut best: Option<usize> = None;
        for (i, p) in self.proj.iter().enumerate() {
            if !p.used || p.weapon != weapon { continue; }
            if t == p.t { return Some(i); }
            let d = udt_max(0.0, dist3(target, &p.pos) - AVG_PLAYER_TO_PROJECTILE);
            let dur = (t.wrapping_sub(p.t).wrapping_add(MISSILE_PRESTEP_MS)) as f32 * 0.001;
            let speed = d / dur;
            let scale = if speed >= travel { speed / travel } else { travel / speed };
            let ok = (speed > travel && scale < RATIO_FASTER) || (speed <= travel && scale < RATIO_SLOWER);
            if scale < smallest && ok { smallest = scale; best = Some(i); }
        }
        best
    }

    fn midair(&mut self, t: i32, ps: &Ps, changed: &[(&Ent, bool)], out: &mut Vec<u8>) {
        Pat::speed_of(&mut self.rocket_speed, W_RL, changed);
        Pat::speed_of(&mut self.bfg_speed, W_BFG, changed);

        // the player state as an entity (UDT's PlayerStateToEntityState), then the changed player entities
        let seq = ps.i(P_EVSEQ);
        let event = if seq != self.last_ev_seq {
            self.last_ev_seq = seq;
            ps.i(P_EVENTS[((seq & 1) ^ 1) as usize])
        } else { 0 };
        let mut players = vec![PlayerRef { client: ps.client_num(), pos: [ps.f(P_ORIGIN[0]), ps.f(P_ORIGIN[1]), ps.f(P_ORIGIN[2])],
                                           event, weapon: ps.weapon_num(), ground: ps.i(P_GROUND) }];
        for (e, _) in changed {
            let c = e.i(E_CLIENT);
            if e.i(E_TYPE) == ET_PLAYER && (0..64).contains(&c) {
                players.push(PlayerRef { client: c, pos: trajectory(e, t), event: e.i(E_EVENT), weapon: e.i(E_WEAPON), ground: e.i(E_GROUND) });
            }
        }
        for p in &players {
            if p.client == self.tracked && (p.event & !EV_BITS) == EV_FIRE_WEAPON && (p.weapon == W_RL || p.weapon == W_BFG) {
                self.add_projectile(p.weapon, p.pos, t);
            }
            if !(0..64).contains(&p.client) { continue; }
            let pl = &mut self.mp[p.client as usize];
            let old = pl.zdir;
            let dz = p.pos[2] - pl.pos[2];
            pl.pos = p.pos;
            let z = if dz > 1.0 { 1 } else if dz < -1.0 { -1 } else { 0 };
            let any = z != old;
            let allowed = (old == 1 && z == 0) || (old == 1 && z == -1) || (old == 0 && z == -1);
            pl.zdir = z;
            if z == 0 || (any && !allowed) { pl.last_zchange = t; }
            if p.ground != ENTITYNUM_NONE { pl.last_ground = t; }
            pl.last_update = t;
        }

        for (e, new_event) in changed {
            if !*new_event { continue; }
            let Some((attacker, target, m)) = obituary(e) else { continue };
            if target == self.tracked || attacker == -1 || attacker != self.tracked { continue; }
            // UDT 1.3.1 (the DLL QL Highlights shipped with) counts direct rocket and BFG hits; later UDT source adds grenades
            if !(m == MOD_ROCKET || m == MOD_BFG) { continue; }
            let v = self.mp[target as usize];
            if v.last_ground == t || t.wrapping_sub(v.last_update) > MAX_DISAPPEARANCE_MS { continue; }
            if m != MOD_GRENADE && self.a.min_dist > 0 {
                let w = if m == MOD_BFG { W_BFG } else { W_RL };
                let Some(i) = self.best_projectile(w, &v.pos, t) else { continue };
                self.proj[i].used = false;
                if (dist3(&self.proj[i].pos, &v.pos) as u32) < self.a.min_dist { continue; }
            }
            let air = (v.last_update.wrapping_sub(v.last_zchange)).max(0) as u32;
            if self.a.min_air > 0 && air < self.a.min_air { continue; }
            out.extend_from_slice(format!("[\"M\",{},{}],\n", self.gs, t).as_bytes());
        }
    }

    fn flick(&mut self, t: i32, ps: &Ps, changed: &[(&Ent, bool)], out: &mut Vec<u8>) {
        let mut found = false;
        let cn = ps.client_num();
        if cn == self.tracked {
            found = true;
            if (0..64).contains(&cn) {
                let pl = &mut self.fp[cn as usize];
                if t > pl.recent(0).t {
                    pl.write(Snap { t, tele: ps.i(P_EFLAGS) & TELEPORT_BIT, ang: [ps.f(P_VIEW[0]), ps.f(P_VIEW[1]), ps.f(P_VIEW[2])] });
                }
            }
        } else {
            for (e, _) in changed {
                if e.i(E_TYPE) != ET_PLAYER || e.i(E_CLIENT) != self.tracked { continue; }
                found = true;
                let c = e.i(E_CLIENT);
                if (0..64).contains(&c) {
                    let pl = &mut self.fp[c as usize];
                    if t > pl.recent(0).t {
                        pl.write(Snap { t, tele: e.i(E_EFLAGS) & TELEPORT_BIT, ang: [e.f(E_APOS[0]), e.f(E_APOS[1]), e.f(E_APOS[2])] });
                    }
                }
                break;
            }
        }
        if !found { return; }
        for (e, new_event) in changed {
            if !*new_event { continue; }
            let Some((attacker, target, m)) = obituary(e) else { continue };
            if attacker < 0 || attacker != self.tracked || target == self.tracked || m != MOD_RAILGUN { continue; }
            let pl = self.fp[attacker as usize];
            if !pl.valid() { return; }
            let new = pl.recent(0);
            let qn = quat_from_euler_deg(&new.ang);
            let mut fastest = 0.0f32;
            for j in 0..self.a.speed_snaps as usize {
                let old = pl.recent(1 + j);
                if old.tele != new.tele { break; }
                let td = new.t.wrapping_sub(old.t);
                let speed = quat_angle_diff(&qn, &quat_from_euler_deg(&old.ang)) / (td as f32 / 1000.0);
                fastest = udt_max(fastest, speed);
            }
            if fastest < self.a.min_speed { return; }
            if self.a.min_angle > 0.0 {
                let old = pl.recent(self.a.angle_snaps as usize);
                if old.tele != new.tele { return; }
                if quat_angle_diff(&qn, &quat_from_euler_deg(&old.ang)) < self.a.min_angle { return; }
            }
            out.extend_from_slice(format!("[\"F\",{},{}],\n", self.gs, t).as_bytes());
        }
    }
}
