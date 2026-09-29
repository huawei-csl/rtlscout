-- Worked example (hand-written): signed 4×4 multiplier with radix-4 Booth rows as a compressor tree, proved against
-- the gate-generated circuit of examples/booth4_signed.py with `BoothHeap.boothHeap_V_int`. Re-target the D<hash>
-- names to your slot's; the text is the same at every (even) width.
import D6873c5b109_Circuit
import Spec
import BitHeap
import BoothHeap
open SpireSemantics Interface Structured BitHeap BoothHeap D6873c5b109_Circuit
namespace D6873c5b109_Proof

-- The traced step is the fold skill's 3:2 compression, so this is definitional.
theorem stepAt0_eq (k : Nat) (H : List (List Bool)) : stepAt0 k H = applyAt k compress32 H := rfl

theorem fold_V (s : List Nat) (H : List (List Bool)) : V (s.foldl (fun acc k => stepAt0 k acc) H) = V H := by
  induction s generalizing H with
  | nil => rfl
  | cons k ks ih => simp only [List.foldl]; rw [ih, stepAt0_eq, applyAt_V compress32 compress32_V]

theorem fold0_V (i : Inputs) : V (fold0 i) = V (init0 i) := fold_V _ _

/-- The emitted initial heap is the Booth heap of the operands' bits plus the sign-extension constant (176). -/
theorem init_eq (i : Inputs) :
    init0 i = addRowAt 7 [true] (addRowAt 5 [true] (addRowAt 4 [true]
      (boothHeap ((List.range 3).map i.a.getLsbD) (i.a.getLsbD 3) 0 false
        ((List.range 3).map i.b.getLsbD ++ [i.b.getLsbD 3])))) := by
  simp only [init0, getLsbD_bitAnd1, getLsbD_bitOr1, getLsbD_bitXor1, getLsbD_bitNot1, getLsbD_extractLsb'_one,
             getLsbD_ofNat1_one, getLsbD_ofNat1_zero]
  rfl

/-- Its value: the signed product plus 2^8 (the constant turns the Booth offset 2^W·Σ4^j into a full period). -/
theorem init_V (i : Inputs) : (V (init0 i) : Int) = i.a.toInt * i.b.toInt + 2 ^ 8 := by
  have hc : cntN ((3 + 1) / 2) = 5 := rfl
  rw [init_eq, addRowAt_V, addRowAt_V, addRowAt_V, Int.natCast_add, Int.natCast_add, Int.natCast_add,
      boothHeap_V_int _ _ _ _ (by simp)]
  simp only [List.length_map, List.length_range, hc]
  rw [← toInt_eq_bits i.a, ← toInt_eq_bits i.b]
  simp only [bitsToNat, bit, ↓reduceIte, Nat.reducePow, Nat.mul_one, Nat.mul_zero, Nat.add_zero, Int.natCast_mul]
  omega

theorem init0_heights (i : Inputs) : heights (init0 i) = [2, 1, 3, 2, 3, 2, 1, 1] := rfl

theorem fold0_le2 (i : Inputs) : ∀ c ∈ fold0 i, c.length ≤ 2 := by
  simp only [fold0, stepAt0_eq]
  apply le2_of_fold compress32 sc32 compress32_heights
  rw [init0_heights]; decide

theorem eval_p_toNat (i : Inputs) : (eval i).p.toNat = V (fold0 i) % 2 ^ 8 :=
  rows_out (fold0 i) (fold0_le2 i) 8 _ rfl

theorem eval_p (i : Inputs) : (eval i).p = mulSS 8 i.a i.b := by
  apply BitVec.eq_of_toInt_eq
  have hV : (V (fold0 i) : Int) = i.a.toInt * i.b.toInt + 2 ^ 8 := by rw [fold0_V]; exact init_V i
  rw [BitVec.toInt_eq_toNat_bmod, eval_p_toNat, Int.natCast_emod, Int.emod_bmod, hV]
  simp only [mulSS, BitVec.toInt_mul, BitVec.toInt_signExtend_of_le (by omega : 4 ≤ 8)]
  rw [← Int.emod_bmod (i.a.toInt * i.b.toInt), ← Int.emod_bmod (i.a.toInt * i.b.toInt + 2 ^ 8)]
  congr 1
  simp only [Nat.reducePow]
  omega

theorem implements : Spec.Correct D6873c5b109_Circuit.eval := by
  intro i; apply Outputs.ext; simp only [GoldenCircuit.eval]; exact eval_p i

end D6873c5b109_Proof
#print axioms D6873c5b109_Proof.implements
