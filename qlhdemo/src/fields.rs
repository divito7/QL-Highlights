// Field bit widths in network order (0 = float), from qldemo.py's ENT_FIELDS / PS_FIELDS.
pub static ENT_BITS: [i32; 58] = [32, 0, 0, 0, 0, 0, 0, 0, 0, 32, 10, 0, 8, 8, 8, 8, 10, 8, 19, 10, 8, 8, 0, 32, 8, 0, 0, 0, 24, 16, 8, 10, 8, 8, 0, 0, 0, 8, 0, 32, 32, 32, 0, 0, 0, 0, 32, 32, 0, 0, 0, 32, 16, 32, 1, 16, 16, 8];
pub static PS_BITS: [i32; 58] = [32, 0, 0, 8, 0, 0, 0, 0, -16, 0, 0, 8, -16, 16, 8, 4, 8, 8, 8, 24, 10, 4, 16, 10, 16, 16, 16, 8, -8, 8, 8, 8, 8, 8, 8, 16, 16, 12, 8, 8, 8, 5, 8, 0, 0, 0, 0, 10, 16, 32, 1, 32, 32, 8, 8, 8, 8, 8];
/// Entity fields kept (in output order): eType, clientNum, weapon, otherEntityNum, origin2_0, origin2_1, origin2_2, pos.trBase0, pos.trBase1, pos.trBase2
pub static ENT_KEEP: [usize; 10] = [12, 21, 20, 19, 35, 36, 34, 1, 2, 5];
pub const PS_CLIENTNUM: usize = 40;
pub const PS_WEAPON: usize = 41;
pub const E_TYPE: usize = 0;   // position of eType within ENT_KEEP
