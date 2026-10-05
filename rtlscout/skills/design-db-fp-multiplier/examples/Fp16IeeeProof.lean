/- `Fp16Ieee.equiv`: the golden is `fp16Mul`. Two halves: `bv_decide` shows the circuit is the datapath view `mulBvSn`
   of its own product term (the product generalised away first), and `SnEq.sn_eq` shows that view is the
   specification on the actual product. -/
import Fp16Ieee
import Spec
import GoldenCircuit
import SnEq
import SpireCmp
import Std.Tactic.BVDecide
open SpireSemantics Interface SpireCmp
namespace Fp16Ieee

set_option maxRecDepth 100000
set_option maxHeartbeats 0

/-- The circuit is the datapath view of the IEEE spec applied to its own product term. -/
theorem golden_bv (i : Inputs) :
    (GoldenCircuit.eval i).y = Fp16.mulBvSn i.a i.b
      (mulUU 22 ((mux (cmpEq false false (i.a.extractLsb' 10 5) (0#1)) (0#1) (1#1)) ++ (i.a.extractLsb' 0 10))
                ((mux (cmpEq false false (i.b.extractLsb' 10 5) (0#1)) (0#1) (1#1)) ++ (i.b.extractLsb' 0 10))) := by
  simp only [GoldenCircuit.eval]
  generalize mulUU 22 _ _ = P
  simp (disch := omega) only [cmpEq_le, cmpEq_ge, cmpNe_le, cmpNe_ge, cmpLt_le, cmpLt_ge, cmpLe_le, cmpLe_ge,
    cmpGt_le, cmpGt_ge, cmpGe_le, cmpGe_ge]
  simp only [mux, bitAnd, bitOr, bitXor, bitNot, addUU, subUU, resizeU, shl, shr]
  unfold_sn_view
  bv_decide (config := { timeout := 1500 })

/-- The circuit's significand: the hidden bit (exponent field non-zero) and the fraction. -/
theorem sigTerm_eq (x : BitVec 16) :
    ((mux (cmpEq false false (x.extractLsb' 10 5) (0#1)) (0#1) (1#1)) ++ (x.extractLsb' 0 10)).toNat = Fp16.sig x := by
  have h : (mux (cmpEq false false (x.extractLsb' 10 5) (0#1)) (0#1) (1#1)) ++ (x.extractLsb' 0 10)
      = if x.extractLsb' 10 5 = 0#5 then (x.extractLsb' 0 10).setWidth 11 else (x.extractLsb' 0 10).setWidth 11 + 1024#11 := by
    simp (disch := omega) only [cmpEq_le]
    simp only [mux]
    bv_decide
  rw [h]
  unfold Fp16.sig Fp16.expo Fp16.frac
  have := (x.extractLsb' 0 10).isLt
  split
  · rename_i h0; rw [if_pos (by rw [BitVec.toNat_eq] at h0; simpa using h0)]
    simp only [BitVec.toNat_setWidth]; omega
  · rename_i h0; rw [if_neg (by rw [BitVec.toNat_eq] at h0; simpa using h0)]
    simp only [BitVec.toNat_add, BitVec.toNat_setWidth, BitVec.toNat_ofNat]; omega

theorem prodTerm_eq (a b : BitVec 16) :
    mulUU 22 ((mux (cmpEq false false (a.extractLsb' 10 5) (0#1)) (0#1) (1#1)) ++ (a.extractLsb' 0 10))
             ((mux (cmpEq false false (b.extractLsb' 10 5) (0#1)) (0#1) (1#1)) ++ (b.extractLsb' 0 10))
      = BitVec.ofNat 22 (Fp16.sig a * Fp16.sig b) := by
  apply BitVec.eq_of_toNat_eq
  rw [Fp16.toNat_mulUU 22, sigTerm_eq, sigTerm_eq, BitVec.toNat_ofNat]
  all_goals exact Nat.lt_of_lt_of_le (BitVec.isLt _) (by decide)

/-- Spire's `FpMulSN(5, 10, subnormals=True)` is IEEE binary16 multiplication. -/
theorem golden (i : Inputs) : (GoldenCircuit.eval i).y = Fp16.fp16Mul i.a i.b := by
  rw [golden_bv, prodTerm_eq, Fp16.sn_eq]

theorem equiv (e : Inputs → Outputs) : Fp16Ieee.Correct e ↔ Spec.Correct e := by
  constructor
  · intro h i; apply Outputs.ext; rw [h i, golden i]
  · intro h i; rw [h i]; exact golden i

end Fp16Ieee
