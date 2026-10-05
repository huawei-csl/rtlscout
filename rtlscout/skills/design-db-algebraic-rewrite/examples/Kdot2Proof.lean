-- Worked example (hand-written): d = a0·b + a1·b with two Karatsuba multipliers sharing b's split, proved
-- against the gate-generated circuit module of examples/kdot2.py. Re-target the D<hash> names to your slot's.
import Ddac864ba1f_Circuit
import Spec
import SpireNat
import Karatsuba
open SpireSemantics Interface SpireNat Karatsuba Ddac864ba1f_Circuit

namespace Ddac864ba1f_Proof

/-- Each product is Karatsuba (the multiplicand's split and `bH+bL` are shared by both); same recipe twice. -/
theorem eval_d_toNat (i : Inputs) :
    (eval i).d.toNat = i.a0.toNat * i.b.toNat + i.a1.toNat * i.b.toNat := by
  have h0 := i.a0.isLt; have h1 := i.a1.isLt; have hb := i.b.isLt
  simp (disch := omega) only [eval, toNat_resizeU, toNat_addUU_of_lt, toNat_addUU, toNat_subUU, toNat_mulUU,
    toNat_shl, toNat_extractLsb', BitVec.toNat_ofNat, Nat.reducePow, Nat.reduceMod, Nat.div_one]
  generalize i.a0.toNat = A0 at *
  generalize i.a1.toNat = A1 at *
  generalize i.b.toNat = B at *
  have hB : B = B / 4 % 4 * 4 + B % 4 := by omega
  have hk0 : A0 * B = A0 / 4 % 4 * (B / 4 % 4) * 16
      + ((A0 / 4 % 4 + A0 % 4) * (B / 4 % 4 + B % 4) - A0 / 4 % 4 * (B / 4 % 4) - A0 % 4 * (B % 4)) * 4
      + A0 % 4 * (B % 4) := by
    have hA : A0 = A0 / 4 % 4 * 4 + A0 % 4 := by omega
    conv => lhs; rw [hA, hB]
    simpa only [Nat.reduceMul] using karatsuba 4 (A0 / 4 % 4) (A0 % 4) (B / 4 % 4) (B % 4)
  have hk1 : A1 * B = A1 / 4 % 4 * (B / 4 % 4) * 16
      + ((A1 / 4 % 4 + A1 % 4) * (B / 4 % 4 + B % 4) - A1 / 4 % 4 * (B / 4 % 4) - A1 % 4 * (B % 4)) * 4
      + A1 % 4 * (B % 4) := by
    have hA : A1 = A1 / 4 % 4 * 4 + A1 % 4 := by omega
    conv => lhs; rw [hA, hB]
    simpa only [Nat.reduceMul] using karatsuba 4 (A1 / 4 % 4) (A1 % 4) (B / 4 % 4) (B % 4)
  have hbd0 := karatsuba_bound (A0 / 4 % 4) (A0 % 4) (B / 4 % 4) (B % 4)
  have hbd1 := karatsuba_bound (A1 / 4 % 4) (A1 % 4) (B / 4 % 4) (B % 4)
  have p2a : A0 / 4 % 4 * (B / 4 % 4) ≤ 3 * 3 := Nat.mul_le_mul (by omega) (by omega)
  have p0a : A0 % 4 * (B % 4) ≤ 3 * 3 := Nat.mul_le_mul (by omega) (by omega)
  have p1a : (A0 / 4 % 4 + A0 % 4) * (B / 4 % 4 + B % 4) ≤ 6 * 6 := Nat.mul_le_mul (by omega) (by omega)
  have p2b : A1 / 4 % 4 * (B / 4 % 4) ≤ 3 * 3 := Nat.mul_le_mul (by omega) (by omega)
  have p0b : A1 % 4 * (B % 4) ≤ 3 * 3 := Nat.mul_le_mul (by omega) (by omega)
  have p1b : (A1 / 4 % 4 + A1 % 4) * (B / 4 % 4 + B % 4) ≤ 6 * 6 := Nat.mul_le_mul (by omega) (by omega)
  rw [hk0, hk1]
  -- name the six sub-products; then everything is arithmetic in them with the bounds above
  generalize A0 / 4 % 4 * (B / 4 % 4) = p0 at *
  generalize A0 % 4 * (B % 4) = s0 at *
  generalize (A0 / 4 % 4 + A0 % 4) * (B / 4 % 4 + B % 4) = c0 at *
  generalize A1 / 4 % 4 * (B / 4 % 4) = p1 at *
  generalize A1 % 4 * (B % 4) = s1 at *
  generalize (A1 / 4 % 4 + A1 % 4) * (B / 4 % 4 + B % 4) = c1 at *
  -- at these widths every modulus is a no-op and the subtractions are exact: one small `omega` each
  rw [Nat.mod_eq_of_lt (show p0 < 16 by omega), Nat.mod_eq_of_lt (show s0 < 16 by omega),
      Nat.mod_eq_of_lt (show c0 < 64 by omega)]
  rw [show (128 - p0 + c0) % 128 = c0 - p0 by omega, show (256 - s0 + (c0 - p0)) % 256 = c0 - p0 - s0 by omega]
  rw [Nat.mod_eq_of_lt (show (c0 - p0 - s0) * 4 < 1024 by omega), Nat.mod_eq_of_lt (show p0 * 16 < 256 by omega)]
  rw [Nat.mod_eq_of_lt (show p1 < 16 by omega), Nat.mod_eq_of_lt (show s1 < 16 by omega),
      Nat.mod_eq_of_lt (show c1 < 64 by omega)]
  rw [show (128 - p1 + c1) % 128 = c1 - p1 by omega, show (256 - s1 + (c1 - p1)) % 256 = c1 - p1 - s1 by omega]
  rw [Nat.mod_eq_of_lt (show (c1 - p1 - s1) * 4 < 1024 by omega), Nat.mod_eq_of_lt (show p1 * 16 < 256 by omega)]
  exact Nat.mod_eq_of_lt (by omega)

theorem eval_d (i : Inputs) : (eval i).d = addUU 9 (mulUU 8 i.a0 i.b) (mulUU 8 i.a1 i.b) := by
  apply BitVec.eq_of_toNat_eq
  have h0 := i.a0.isLt; have h1 := i.a1.isLt; have hb := i.b.isLt
  rw [eval_d_toNat, toNat_addUU 9 _ _ (by omega) (by omega), toNat_mulUU 8 _ _ (by omega) (by omega),
      toNat_mulUU 8 _ _ (by omega) (by omega)]
  have m0 : i.a0.toNat * i.b.toNat ≤ 15 * 15 := Nat.mul_le_mul (by omega) (by omega)
  have m1 : i.a1.toNat * i.b.toNat ≤ 15 * 15 := Nat.mul_le_mul (by omega) (by omega)
  omega

theorem implements : Spec.Correct Ddac864ba1f_Circuit.eval := by
  intro i; apply Outputs.ext; simp only [GoldenCircuit.eval]; exact eval_d i

end Ddac864ba1f_Proof
#print axioms Ddac864ba1f_Proof.implements
