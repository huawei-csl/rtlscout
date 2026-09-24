/- Datapath views of the binary16 specifications: the same functions restated on the 22-bit significand product
   `P`, stage by stage in the hardware's shape (normalise on the leading one, guard/sticky rounding, exponent
   adjust) and in `bv_decide`'s language. A proof shows `fp16Mul* a b = mulBv* a b (ofNat 22 (sig a * sig b))`
   once in `Nat`, one small lemma per stage; `bv_decide` then compares a circuit with `mulBv*` after generalising
   the circuit's product term (`unfold_ftz_view` / `unfold_sn_view` expose the stages). -/
import Fp16
namespace Fp16

/-! ### DAZ/FTZ datapath (`FpMul`): normalise on the leading bit of `P ∈ [2^20, 2^22)` -/
namespace Ftz

/-- Leading bit: the product is in `[2, 4)` and the significand window moves up one bit. -/
def hi (P : BitVec 22) : Bool := P.msb
/-- The 11-bit significand window (bits 11..21 or 10..20). -/
def mant (P : BitVec 22) : BitVec 11 := if hi P then P.extractLsb' 11 11 else P.extractLsb' 10 11
/-- The bit just below the window. -/
def guard (P : BitVec 22) : Bool := if hi P then P.getLsbD 10 else P.getLsbD 9
/-- Any bit below the guard bit. -/
def sticky (P : BitVec 22) : Bool := if hi P then P.extractLsb' 0 10 != 0#10 else P.extractLsb' 0 9 != 0#9
/-- Round to nearest, ties to even: the window plus the round-up bit; bit 11 is the carry out. -/
def mr (P : BitVec 22) : BitVec 12 :=
  (mant P).setWidth 12 + (if guard P && (sticky P || (mant P).getLsbD 0) then 1#12 else 0#12)
def carry (P : BitVec 22) : Bool := (mr P).msb
/-- The fraction field: the rounded significand without its leading bit (renormalised after a carry). -/
def fracF (P : BitVec 22) : BitVec 10 := if carry P then (mr P).extractLsb' 1 10 else (mr P).extractLsb' 0 10
/-- Biased result exponent + 15: `eA + eB + hi + carry`. -/
def expE (a b : BitVec 16) (P : BitVec 22) : BitVec 8 :=
  (a.extractLsb' 10 5).setWidth 8 + (b.extractLsb' 10 5).setWidth 8 + (if hi P then 1#8 else 0#8)
    + (if carry P then 1#8 else 0#8)

end Ftz

/-- `fp16MulFtz` on the DAZ product `P = sigDaz a * sigDaz b`. -/
def mulBvFtz (a b : BitVec 16) (P : BitVec 22) : BitVec 16 :=
  let eA := a.extractLsb' 10 5
  let eB := b.extractLsb' 10 5
  let fA := a.extractLsb' 0 10
  let fB := b.extractLsb' 0 10
  let nan := (eA = 31#5 ∧ fA ≠ 0#10) ∨ (eB = 31#5 ∧ fB ≠ 0#10) ∨ ((eA = 31#5 ∧ fA = 0#10) ∧ eB = 0#5)
             ∨ (eA = 0#5 ∧ (eB = 31#5 ∧ fB = 0#10))
  let inf := (eA = 31#5 ∧ fA = 0#10) ∨ (eB = 31#5 ∧ fB = 0#10)
  let s := xor a.msb b.msb
  if nan then qNaN
  else if inf ∨ 45#8 < Ftz.expE a b P then BitVec.ofBool s ++ 31#5 ++ 0#10
  else if eA = 0#5 ∨ eB = 0#5 ∨ Ftz.expE a b P ≤ 15#8 then BitVec.ofBool s ++ 0#5 ++ 0#10
  else BitVec.ofBool s ++ (Ftz.expE a b P - 15#8).extractLsb' 0 5 ++ Ftz.fracF P

/-- Expose every stage of `mulBvFtz` for `bv_decide`. -/
macro "unfold_ftz_view" : tactic =>
  `(tactic| simp only [Fp16.mulBvFtz, Fp16.qNaN, Fp16.Ftz.expE, Fp16.Ftz.fracF, Fp16.Ftz.carry, Fp16.Ftz.mr,
      Fp16.Ftz.sticky, Fp16.Ftz.guard, Fp16.Ftz.mant, Fp16.Ftz.hi])

/-! ### IEEE datapath (`FpMulSN`): normalise by the leading-zero count, separate subnormal rounding -/

/-- Leading-zero count of a 22-bit value: `P ∈ [2^(21-lz), 2^(22-lz))`; 0 for `P = 0`, as the hardware. -/
def lzc (P : BitVec 22) : BitVec 5 :=
  if P.getLsbD 21 then 0#5 else if P.getLsbD 20 then 1#5 else if P.getLsbD 19 then 2#5 else
  if P.getLsbD 18 then 3#5 else if P.getLsbD 17 then 4#5 else if P.getLsbD 16 then 5#5 else
  if P.getLsbD 15 then 6#5 else if P.getLsbD 14 then 7#5 else if P.getLsbD 13 then 8#5 else
  if P.getLsbD 12 then 9#5 else if P.getLsbD 11 then 10#5 else if P.getLsbD 10 then 11#5 else
  if P.getLsbD 9 then 12#5 else if P.getLsbD 8 then 13#5 else if P.getLsbD 7 then 14#5 else
  if P.getLsbD 6 then 15#5 else if P.getLsbD 5 then 16#5 else if P.getLsbD 4 then 17#5 else
  if P.getLsbD 3 then 18#5 else if P.getLsbD 2 then 19#5 else if P.getLsbD 1 then 20#5 else
  if P.getLsbD 0 then 21#5 else 0#5

namespace Sn

/-- `P` shifted so its leading one is bit 21. -/
def norm (P : BitVec 22) : BitVec 22 := P <<< (lzc P).toNat
/-- The 11-bit significand window; below it the guard bit and the sticky bits. -/
def mant (P : BitVec 22) : BitVec 11 := (norm P).extractLsb' 11 11
/-- Round to nearest, ties to even; bit 11 is the carry out. -/
def mr (P : BitVec 22) : BitVec 12 :=
  (mant P).setWidth 12
    + (if (norm P).getLsbD 10 && ((norm P).extractLsb' 0 10 != 0#10 || (mant P).getLsbD 0) then 1#12 else 0#12)
def carry (P : BitVec 22) : Bool := (mr P).msb
/-- The normal fraction field: the rounded significand without its leading bit. -/
def fracN (P : BitVec 22) : BitVec 10 := if carry P then (mr P).extractLsb' 1 10 else (mr P).extractLsb' 0 10
/-- Effective operand exponent: 1 for a subnormal operand. -/
def eEff (x : BitVec 16) : BitVec 8 := if x.extractLsb' 10 5 = 0#5 then 1#8 else (x.extractLsb' 10 5).setWidth 8
/-- `eA' + eB' + 1 + carry`: the biased result exponent + 15 + lz. -/
def expE (a b : BitVec 16) (P : BitVec 22) : BitVec 8 := eEff a + eEff b + 1#8 + (if carry P then 1#8 else 0#8)
/-- The result is below the minimum normal iff `expE ≤ lim`, overflows iff `lim + 30 < expE`. -/
def lim (P : BitVec 22) : BitVec 8 := 15#8 + (lzc P).setWidth 8
/-- Right shift that puts `P` on the subnormal grid `2^-24`: `26 - (eA' + eB')`. -/
def ts (a b : BitVec 16) : BitVec 8 := 26#8 - (eEff a + eEff b)
/-- The truncated subnormal fraction, its guard bit and sticky bits. -/
def q (a b : BitVec 16) (P : BitVec 22) : BitVec 10 := (P >>> (ts a b).toNat).extractLsb' 0 10
def guardS (a b : BitVec 16) (P : BitVec 22) : Bool := 1#8 ≤ ts a b && (P >>> (ts a b - 1#8).toNat).getLsbD 0
def stickyS (a b : BitVec 16) (P : BitVec 22) : Bool :=
  2#8 ≤ ts a b && (P &&& ((1#22 <<< (ts a b - 1#8).toNat) - 1#22)) != 0#22
/-- The rounded subnormal fraction; bit 10 set means it rounded up to the minimum normal. -/
def fs (a b : BitVec 16) (P : BitVec 22) : BitVec 11 :=
  (q a b P).setWidth 11 + (if guardS a b P && (stickyS a b P || (q a b P).getLsbD 0) then 1#11 else 0#11)
def subE (a b : BitVec 16) (P : BitVec 22) : BitVec 5 := if (fs a b P).getLsbD 10 then 1#5 else 0#5
def subF (a b : BitVec 16) (P : BitVec 22) : BitVec 10 := (fs a b P).extractLsb' 0 10

end Sn

/-- `fp16Mul` on the product `P = sig a * sig b` of the integer significands, with the hardware's 8-bit exponent
    arithmetic. -/
def mulBvSn (a b : BitVec 16) (P : BitVec 22) : BitVec 16 :=
  let eA := a.extractLsb' 10 5
  let eB := b.extractLsb' 10 5
  let fA := a.extractLsb' 0 10
  let fB := b.extractLsb' 0 10
  let zA := eA = 0#5 ∧ fA = 0#10
  let zB := eB = 0#5 ∧ fB = 0#10
  let nan := (eA = 31#5 ∧ fA ≠ 0#10) ∨ (eB = 31#5 ∧ fB ≠ 0#10) ∨ ((eA = 31#5 ∧ fA = 0#10) ∧ zB)
             ∨ (zA ∧ (eB = 31#5 ∧ fB = 0#10))
  let inf := (eA = 31#5 ∧ fA = 0#10) ∨ (eB = 31#5 ∧ fB = 0#10)
  let s := xor a.msb b.msb
  if nan then qNaN
  else if inf ∨ (Sn.lim P + 30#8 < Sn.expE a b P ∧ ¬(zA ∨ zB)) then BitVec.ofBool s ++ 31#5 ++ 0#10
  else if zA ∨ zB ∨ (Sn.expE a b P ≤ Sn.lim P ∧ Sn.subE a b P = 0#5 ∧ Sn.subF a b P = 0#10) then
    BitVec.ofBool s ++ 0#5 ++ 0#10
  else if Sn.expE a b P ≤ Sn.lim P then BitVec.ofBool s ++ Sn.subE a b P ++ Sn.subF a b P
  else BitVec.ofBool s ++ (Sn.expE a b P - Sn.lim P).extractLsb' 0 5 ++ Sn.fracN P

/-- Expose every stage of `mulBvSn` for `bv_decide`. -/
macro "unfold_sn_view" : tactic =>
  `(tactic| simp only [Fp16.mulBvSn, Fp16.qNaN, Fp16.Sn.subF, Fp16.Sn.subE, Fp16.Sn.fs, Fp16.Sn.stickyS,
      Fp16.Sn.guardS, Fp16.Sn.q, Fp16.Sn.ts, Fp16.Sn.lim, Fp16.Sn.expE, Fp16.Sn.eEff, Fp16.Sn.fracN, Fp16.Sn.carry,
      Fp16.Sn.mr, Fp16.Sn.mant, Fp16.Sn.norm, Fp16.lzc])

end Fp16
