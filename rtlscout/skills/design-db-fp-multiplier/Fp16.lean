/- IEEE-754 binary16 multiplication as executable integer arithmetic — the specification Spire's multipliers are
   proved equal to. `roundMag` is roundTiesToEven of a positive dyadic rational `N / 2^D` into the binary16
   magnitude fields (gradual underflow, overflow to infinity); `fp16Mul` adds sign, zero, infinity and NaN.
   `fp16MulFtz` is the same operation with subnormal inputs read as zero and results below the minimum normal
   flushed to zero after rounding to 11 significant bits — the DAZ/FTZ semantics of Spire's `FpMul`. -/
namespace Fp16

/-- Round-to-nearest-even of `n / 2^k` (`k = 0`: `n` itself). -/
def roundNE (n k : Nat) : Nat :=
  let q := n / 2 ^ k
  let r := n % 2 ^ k
  if 2 ^ k < 2 * r ∨ (2 ^ k = 2 * r ∧ q % 2 = 1) then q + 1 else q

/-- Magnitude fields `(e, f)` of the binary16 nearest to `N / 2^D` (ties to even); `(31, 0)` on overflow.
    With `L = log2 N` the value lies in `[2^(L-D), 2^(L-D+1))`, so it is below the minimum normal `2^-14`
    exactly when `L + 14 < D`; there it is rounded on the subnormal grid `2^-24` (rounding up to `2^10` gives the
    minimum normal). Otherwise it is rounded to 11 significant bits `m ∈ [2^10, 2^11]`; `m = 2^11` means the
    rounding carried, which bumps the exponent, and the fraction is `m` without its leading bit. -/
def roundMag (N D : Nat) : Nat × Nat :=
  if N = 0 then (0, 0) else
  let L := Nat.log2 N
  if L + 14 < D then
    let f := roundNE (N * 2 ^ 24) D
    if f < 2 ^ 10 then (0, f) else (1, 0)
  else
    let m := roundNE (N * 2 ^ 10) L
    let e := L + 15 - D + (if m = 2 ^ 11 then 1 else 0)
    if 31 ≤ e then (31, 0) else (e, m % 2 ^ 10)

/-- `roundMag` without subnormals: every result is rounded to 11 significant bits and flushed to zero when it is
    still below the minimum normal (so a product that rounds up to `2^-14` stays that normal). `e` carries the
    offset `D`, so the flush test is `e ≤ D`. -/
def roundMagFtz (N D : Nat) : Nat × Nat :=
  if N = 0 then (0, 0) else
  let L := Nat.log2 N
  let m := roundNE (N * 2 ^ 10) L
  let e := L + 15 + (if m = 2 ^ 11 then 1 else 0)
  if e ≤ D then (0, 0) else if 31 + D ≤ e then (31, 0) else (e - D, m % 2 ^ 10)

-- binary16 fields: sign | 5-bit exponent (bias 15) | 10-bit fraction
def sign (x : BitVec 16) : Bool := x.msb
def expo (x : BitVec 16) : Nat := (x.extractLsb' 10 5).toNat
def frac (x : BitVec 16) : Nat := (x.extractLsb' 0 10).toNat
def isNaN (x : BitVec 16) : Prop := expo x = 31 ∧ frac x ≠ 0
def isInf (x : BitVec 16) : Prop := expo x = 31 ∧ frac x = 0
def isZero (x : BitVec 16) : Prop := expo x = 0 ∧ frac x = 0
instance : DecidablePred isNaN := fun _ => inferInstanceAs (Decidable (_ ∧ _))
instance : DecidablePred isInf := fun _ => inferInstanceAs (Decidable (_ ∧ _))
instance : DecidablePred isZero := fun _ => inferInstanceAs (Decidable (_ ∧ _))

/-- Integer significand and effective exponent of a finite value: `|x| = sig x * 2^(expEff x - 25)`. -/
def sig (x : BitVec 16) : Nat := (if expo x = 0 then 0 else 2 ^ 10) + frac x
def expEff (x : BitVec 16) : Nat := if expo x = 0 then 1 else expo x

def pack (s : Bool) (e f : Nat) : BitVec 16 := BitVec.ofBool s ++ BitVec.ofNat 5 e ++ BitVec.ofNat 10 f
/-- The canonical quiet NaN. -/
def qNaN : BitVec 16 := 0x7E00#16

/-- IEEE-754 binary16 multiplication, roundTiesToEven, canonical NaN. -/
def fp16Mul (a b : BitVec 16) : BitVec 16 :=
  let s := xor (sign a) (sign b)
  if isNaN a ∨ isNaN b ∨ (isInf a ∧ isZero b) ∨ (isZero a ∧ isInf b) then qNaN
  else if isInf a ∨ isInf b then pack s 31 0
  else
    let (e, f) := roundMag (sig a * sig b * 2 ^ (expEff a + expEff b)) 50
    pack s e f

-- DAZ: a subnormal operand is read as zero (`expo x = 0`), so its significand is 0 and it counts as zero.
def sigDaz (x : BitVec 16) : Nat := if expo x = 0 then 0 else 2 ^ 10 + frac x
def isZeroDaz (x : BitVec 16) : Prop := expo x = 0
instance : DecidablePred isZeroDaz := fun _ => inferInstanceAs (Decidable (_ = _))

/-- binary16 multiplication with DAZ/FTZ (Spire's `FpMul`): subnormal operands are zero, results below the
    minimum normal are flushed to zero after rounding. -/
def fp16MulFtz (a b : BitVec 16) : BitVec 16 :=
  let s := xor (sign a) (sign b)
  if isNaN a ∨ isNaN b ∨ (isInf a ∧ isZeroDaz b) ∨ (isZeroDaz a ∧ isInf b) then qNaN
  else if isInf a ∨ isInf b then pack s 31 0
  else
    let (e, f) := roundMagFtz (sigDaz a * sigDaz b * 2 ^ (expo a + expo b)) 50
    pack s e f

end Fp16
