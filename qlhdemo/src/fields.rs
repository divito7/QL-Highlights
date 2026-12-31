// Field bit widths in network order (0 = float), from qldemo.py's ENT_FIELDS / PS_FIELDS.
pub static ENT_BITS: [i32; 58] = [32, 0, 0, 0, 0, 0, 0, 0, 0, 32, 10, 0, 8, 8, 8, 8, 10, 8, 19, 10, 8, 8, 0, 32, 8, 0, 0, 0, 24, 16, 8, 10, 8, 8, 0, 0, 0, 8, 0, 32, 32, 32, 0, 0, 0, 0, 32, 32, 0, 0, 0, 32, 16, 32, 1, 16, 16, 8];
pub static PS_BITS: [i32; 58] = [32, 0, 0, 8, 0, 0, 0, 0, -16, 0, 0, 8, -16, 16, 8, 4, 8, 8, 8, 24, 10, 4, 16, 10, 16, 16, 16, 8, -8, 8, 8, 8, 8, 8, 8, 16, 16, 12, 8, 8, 8, 5, 8, 0, 0, 0, 0, 10, 16, 32, 1, 32, 32, 8, 8, 8, 8, 8];
/// Entity fields kept (in output order): eType, clientNum, weapon, otherEntityNum, origin2_0, origin2_1, origin2_2, pos.trBase0, pos.trBase1, pos.trBase2
pub static ENT_KEEP: [usize; 28] = [12, 21, 20, 19, 35, 36, 34, 1, 2, 5, 31, 14,   // + otherEntityNum2, eventParm (kill events)
    0, 3, 4, 7, 9, 10, 16, 17, 18, 23, 8, 6, 42,    // + what UDT's mid-air and flick searches use (see pat.rs)
    39, 33,                                         // + time, generic1 (damage events: amount, weapon)
    28];                                            // + solid (a player's box: how tall, for pixel rails)
// positions within ENT_KEEP
pub const E_CLIENT: usize = 1;
pub const E_WEAPON: usize = 2;
pub const E_BASE: usize = 7;          // pos.trBase x, y, z at 7, 8, 9
pub const E_TRTIME: usize = 12;
pub const E_DELTA: [usize; 3] = [13, 14, 15];
pub const E_GRAVITY: usize = 16;
pub const E_EVENT: usize = 17;
pub const E_GROUND: usize = 18;
pub const E_TRTYPE: usize = 19;
pub const E_EFLAGS: usize = 20;
pub const E_TRDUR: usize = 21;
pub const E_APOS: [usize; 3] = [22, 23, 24];
// player state fields the searches use, and where they're kept
pub static PS_KEEP: [usize; 12] = [1, 2, 9, 7, 6, 43, 13, 16, 18, 20, 22, 40];
pub const P_ORIGIN: [usize; 3] = [0, 1, 2];
pub const P_VIEW: [usize; 3] = [3, 4, 5];
pub const P_EVSEQ: usize = 6;
pub const P_EVENTS: [usize; 2] = [7, 8];
pub const P_GROUND: usize = 9;
pub const P_EFLAGS: usize = 10;
#[allow(dead_code)]
pub const P_CLIENT: usize = 11;
pub const E_OTHER: usize = 3;
pub const E_OTHER2: usize = 10;
pub const E_PARM: usize = 11;
pub const PS_CLIENTNUM: usize = 40;
pub const PS_WEAPON: usize = 41;
pub const E_TYPE: usize = 0;   // position of eType within ENT_KEEP
pub const E_TIME: usize = 25;  // time: a damage event's amount
pub const E_GEN1: usize = 26;  // generic1: a damage event's weapon
pub const E_SOLID: usize = 27; // solid: a player entity's packed box (top = (solid >> 16) - 32)
pub const ET_DAMAGEPLUM: i64 = 13 + 96;   // ET_EVENTS + EV_DAMAGEPLUM: the damage numbers over a player you hit
