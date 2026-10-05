/- The `toNat` view of SpireSemantics' unsigned ops — the generic toolkit for algebraic-rewrite proofs.
   Each lemma strips the operand width-fits (`setWidth`) under the bounds that hold whenever an operand fits
   the result width, so a circuit `simp (disch := omega) only [eval, …]`s into plain Nat arithmetic with
   literal moduli — exactly what `omega` handles once the nonlinear products are named. Design-agnostic. -/
import SpireSemantics
open SpireSemantics
namespace SpireNat

theorem toNat_extractLsb' {n : Nat} (s l : Nat) (x : BitVec n) :
    (x.extractLsb' s l).toNat = x.toNat / 2 ^ s % 2 ^ l := by
  simp only [BitVec.extractLsb', BitVec.toNat_ofNat, Nat.shiftRight_eq_div_pow]

theorem toNat_resizeU {wa : Nat} (wo : Nat) (x : BitVec wa) : (resizeU wo x).toNat = x.toNat % 2 ^ wo := by
  simp only [resizeU, BitVec.toNat_setWidth]

theorem toNat_addUU {wa wb : Nat} (wo : Nat) (x : BitVec wa) (y : BitVec wb)
    (hx : x.toNat < 2 ^ wo) (hy : y.toNat < 2 ^ wo) :
    (addUU wo x y).toNat = (x.toNat + y.toNat) % 2 ^ wo := by
  simp only [addUU, BitVec.toNat_add, BitVec.toNat_setWidth, Nat.mod_eq_of_lt hx, Nat.mod_eq_of_lt hy]

/-- When the sum fits the result width there is no modulus at all (the common case; `omega` discharges the
    bound from the operands' own widths). -/
theorem toNat_addUU_of_lt {wa wb : Nat} (wo : Nat) (x : BitVec wa) (y : BitVec wb)
    (h : x.toNat + y.toNat < 2 ^ wo) : (addUU wo x y).toNat = x.toNat + y.toNat := by
  have hx : x.toNat < 2 ^ wo := by omega
  have hy : y.toNat < 2 ^ wo := by omega
  simp only [addUU, BitVec.toNat_add, BitVec.toNat_setWidth, Nat.mod_eq_of_lt hx, Nat.mod_eq_of_lt hy,
    Nat.mod_eq_of_lt h]

theorem toNat_subUU {wa wb : Nat} (wo : Nat) (x : BitVec wa) (y : BitVec wb)
    (hx : x.toNat < 2 ^ wo) (hy : y.toNat < 2 ^ wo) :
    (subUU wo x y).toNat = (2 ^ wo - y.toNat + x.toNat) % 2 ^ wo := by
  simp only [subUU, BitVec.toNat_sub, BitVec.toNat_setWidth, Nat.mod_eq_of_lt hx, Nat.mod_eq_of_lt hy]

theorem toNat_mulUU {wa wb : Nat} (wo : Nat) (x : BitVec wa) (y : BitVec wb)
    (hx : x.toNat < 2 ^ wo) (hy : y.toNat < 2 ^ wo) :
    (mulUU wo x y).toNat = x.toNat * y.toNat % 2 ^ wo := by
  simp only [mulUU, BitVec.toNat_mul, BitVec.toNat_setWidth, Nat.mod_eq_of_lt hx, Nat.mod_eq_of_lt hy]

theorem toNat_shl {wa wb : Nat} (wo : Nat) (x : BitVec wa) (k : BitVec wb) (hx : x.toNat < 2 ^ wo) :
    (shl wo x k).toNat = x.toNat * 2 ^ k.toNat % 2 ^ wo := by
  simp only [shl, BitVec.toNat_shiftLeft, BitVec.toNat_setWidth, Nat.shiftLeft_eq, Nat.mod_eq_of_lt hx]

end SpireNat
