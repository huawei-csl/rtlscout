/- Spire's comparison operators read back as `BitVec` predicates — the form `bv_decide` accepts. Each `cmp*` compares
   the operands' unsigned values through `Int`; these lemmas restate it as a comparison of the operands zero-extended
   to the wider width, with the width side condition for `simp (disch := omega)`. Design-agnostic. -/
import SpireSemantics
open SpireSemantics
namespace SpireCmp

theorem toNat_setWidth_of_le {w : Nat} (n : Nat) (x : BitVec w) (h : w ≤ n) : (x.setWidth n).toNat = x.toNat := by
  rw [BitVec.toNat_setWidth]
  exact Nat.mod_eq_of_lt (Nat.lt_of_lt_of_le x.isLt (Nat.pow_le_pow_right (by decide) h))

theorem cmpEq_le {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wb ≤ wa) :
    cmpEq false false x y = BitVec.ofBool (decide (x = y.setWidth wa)) := by
  have h1 : (toZ false x = toZ false y) ↔ (x = y.setWidth wa) := by
    rw [BitVec.toNat_eq, toNat_setWidth_of_le wa y h]; show ((x.toNat : Int) = y.toNat) ↔ _; omega
  unfold cmpEq; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpEq_ge {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wa ≤ wb) :
    cmpEq false false x y = BitVec.ofBool (decide (x.setWidth wb = y)) := by
  have h1 : (toZ false x = toZ false y) ↔ (x.setWidth wb = y) := by
    rw [BitVec.toNat_eq, toNat_setWidth_of_le wb x h]; show ((x.toNat : Int) = y.toNat) ↔ _; omega
  unfold cmpEq; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpNe_le {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wb ≤ wa) :
    cmpNe false false x y = BitVec.ofBool (decide (x ≠ y.setWidth wa)) := by
  have h1 : (toZ false x ≠ toZ false y) ↔ (x ≠ y.setWidth wa) := by
    rw [ne_eq, ne_eq, BitVec.toNat_eq, toNat_setWidth_of_le wa y h]; show (¬ (x.toNat : Int) = y.toNat) ↔ _; omega
  unfold cmpNe; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpNe_ge {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wa ≤ wb) :
    cmpNe false false x y = BitVec.ofBool (decide (x.setWidth wb ≠ y)) := by
  have h1 : (toZ false x ≠ toZ false y) ↔ (x.setWidth wb ≠ y) := by
    rw [ne_eq, ne_eq, BitVec.toNat_eq, toNat_setWidth_of_le wb x h]; show (¬ (x.toNat : Int) = y.toNat) ↔ _; omega
  unfold cmpNe; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpLt_le {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wb ≤ wa) :
    cmpLt false false x y = BitVec.ofBool (decide (x < y.setWidth wa)) := by
  have h1 : (toZ false x < toZ false y) ↔ (x < y.setWidth wa) := by
    rw [BitVec.lt_def, toNat_setWidth_of_le wa y h]; show ((x.toNat : Int) < y.toNat) ↔ _; omega
  unfold cmpLt; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpLt_ge {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wa ≤ wb) :
    cmpLt false false x y = BitVec.ofBool (decide (x.setWidth wb < y)) := by
  have h1 : (toZ false x < toZ false y) ↔ (x.setWidth wb < y) := by
    rw [BitVec.lt_def, toNat_setWidth_of_le wb x h]; show ((x.toNat : Int) < y.toNat) ↔ _; omega
  unfold cmpLt; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpLe_le {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wb ≤ wa) :
    cmpLe false false x y = BitVec.ofBool (decide (x ≤ y.setWidth wa)) := by
  have h1 : (toZ false x ≤ toZ false y) ↔ (x ≤ y.setWidth wa) := by
    rw [BitVec.le_def, toNat_setWidth_of_le wa y h]; show ((x.toNat : Int) ≤ y.toNat) ↔ _; omega
  unfold cmpLe; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpLe_ge {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wa ≤ wb) :
    cmpLe false false x y = BitVec.ofBool (decide (x.setWidth wb ≤ y)) := by
  have h1 : (toZ false x ≤ toZ false y) ↔ (x.setWidth wb ≤ y) := by
    rw [BitVec.le_def, toNat_setWidth_of_le wb x h]; show ((x.toNat : Int) ≤ y.toNat) ↔ _; omega
  unfold cmpLe; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpGt_le {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wb ≤ wa) :
    cmpGt false false x y = BitVec.ofBool (decide (y.setWidth wa < x)) := by
  have h1 : (toZ false x > toZ false y) ↔ (y.setWidth wa < x) := by
    rw [BitVec.lt_def, toNat_setWidth_of_le wa y h]; show ((y.toNat : Int) < x.toNat) ↔ _; omega
  unfold cmpGt; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpGt_ge {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wa ≤ wb) :
    cmpGt false false x y = BitVec.ofBool (decide (y < x.setWidth wb)) := by
  have h1 : (toZ false x > toZ false y) ↔ (y < x.setWidth wb) := by
    rw [BitVec.lt_def, toNat_setWidth_of_le wb x h]; show ((y.toNat : Int) < x.toNat) ↔ _; omega
  unfold cmpGt; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpGe_le {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wb ≤ wa) :
    cmpGe false false x y = BitVec.ofBool (decide (y.setWidth wa ≤ x)) := by
  have h1 : (toZ false x ≥ toZ false y) ↔ (y.setWidth wa ≤ x) := by
    rw [BitVec.le_def, toNat_setWidth_of_le wa y h]; show ((y.toNat : Int) ≤ x.toNat) ↔ _; omega
  unfold cmpGe; exact congrArg _ (decide_eq_decide.mpr h1)

theorem cmpGe_ge {wa wb : Nat} (x : BitVec wa) (y : BitVec wb) (h : wa ≤ wb) :
    cmpGe false false x y = BitVec.ofBool (decide (y ≤ x.setWidth wb)) := by
  have h1 : (toZ false x ≥ toZ false y) ↔ (y ≤ x.setWidth wb) := by
    rw [BitVec.le_def, toNat_setWidth_of_le wb x h]; show ((y.toNat : Int) ≤ x.toNat) ↔ _; omega
  unfold cmpGe; exact congrArg _ (decide_eq_decide.mpr h1)

end SpireCmp
