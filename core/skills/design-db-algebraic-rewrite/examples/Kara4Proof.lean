-- Worked example (hand-written): Karatsuba 4×4, proved against the gate-generated circuit module of
-- examples/kara4.py. Re-target the D<hash> module names to your own slot's; the recipe is unchanged.
import Dc668476d50_Circuit
import Spec
import SpireNat
import Karatsuba
open SpireSemantics Interface SpireNat Karatsuba Dc668476d50_Circuit

namespace Dc668476d50_Proof

/-- The circuit computes a·b: unfold to Nat, split each input into halves, apply Karatsuba, `omega`. -/
theorem eval_p_toNat (i : Inputs) : (eval i).p.toNat = i.a.toNat * i.b.toNat := by
  have ha := i.a.isLt; have hb := i.b.isLt
  simp (disch := omega) only [eval, toNat_resizeU, toNat_addUU_of_lt, toNat_addUU, toNat_subUU, toNat_mulUU, toNat_shl,
    toNat_extractLsb', BitVec.toNat_ofNat, Nat.reducePow, Nat.reduceMod, Nat.div_one]
  generalize i.a.toNat = A at *
  generalize i.b.toNat = B at *
  have hk : A * B = A / 4 % 4 * (B / 4 % 4) * 16
      + ((A / 4 % 4 + A % 4) * (B / 4 % 4 + B % 4) - A / 4 % 4 * (B / 4 % 4) - A % 4 * (B % 4)) * 4
      + A % 4 * (B % 4) := by
    have hA : A = A / 4 % 4 * 4 + A % 4 := by omega
    have hB : B = B / 4 % 4 * 4 + B % 4 := by omega
    conv => lhs; rw [hA, hB]
    simpa only [Nat.reduceMul] using karatsuba 4 (A / 4 % 4) (A % 4) (B / 4 % 4) (B % 4)
  have hbd := karatsuba_bound (A / 4 % 4) (A % 4) (B / 4 % 4) (B % 4)
  have h2 : A / 4 % 4 * (B / 4 % 4) ≤ 3 * 3 := Nat.mul_le_mul (by omega) (by omega)
  have h0 : A % 4 * (B % 4) ≤ 3 * 3 := Nat.mul_le_mul (by omega) (by omega)
  have h1 : (A / 4 % 4 + A % 4) * (B / 4 % 4 + B % 4) ≤ 6 * 6 := Nat.mul_le_mul (by omega) (by omega)
  rw [hk]
  -- name the three sub-products, so what follows is arithmetic in p, s, c with the bounds above
  generalize A / 4 % 4 * (B / 4 % 4) = p at *
  generalize A % 4 * (B % 4) = s at *
  generalize (A / 4 % 4 + A % 4) * (B / 4 % 4 + B % 4) = c at *
  -- at these widths every modulus is a no-op and both subtractions are exact: one small `omega` each
  rw [Nat.mod_eq_of_lt (show p < 16 by omega), Nat.mod_eq_of_lt (show s < 16 by omega),
      Nat.mod_eq_of_lt (show c < 64 by omega)]
  rw [show (128 - p + c) % 128 = c - p by omega, show (256 - s + (c - p)) % 256 = c - p - s by omega]
  rw [Nat.mod_eq_of_lt (show (c - p - s) * 4 < 1024 by omega), Nat.mod_eq_of_lt (show p * 16 < 256 by omega)]
  exact Nat.mod_eq_of_lt (by omega)

theorem eval_p (i : Inputs) : (eval i).p = mulUU 8 i.a i.b := by
  apply BitVec.eq_of_toNat_eq
  rw [eval_p_toNat, toNat_mulUU 8 i.a i.b (by have := i.a.isLt; omega) (by have := i.b.isLt; omega)]
  have h : i.a.toNat * i.b.toNat ≤ 15 * 15 :=
    Nat.mul_le_mul (by have := i.a.isLt; omega) (by have := i.b.isLt; omega)
  exact (Nat.mod_eq_of_lt (Nat.lt_of_le_of_lt h (by decide))).symm

theorem implements : Spec.Correct Dc668476d50_Circuit.eval := by
  intro i; apply Outputs.ext; simp only [GoldenCircuit.eval]; exact eval_p i

end Dc668476d50_Proof
#print axioms Dc668476d50_Proof.implements
