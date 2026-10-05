-- Worked example (hand-written): signed 4×4 Baugh-Wooley compressor tree, proved against the gate-generated
-- circuit module of examples/bw4_signed.py with the generic `bwHeap_V_int`. Re-target the D<hash> names to your slot's;
-- the text is the same at every width.
import D65c69ae100_Circuit
import Spec
import BitHeap
open SpireSemantics Interface Structured BitHeap D65c69ae100_Circuit
namespace D65c69ae100_Proof

-- The traced step is the library's 3:2 compression (`compress` in the skill), so this is definitional.
theorem stepAt0_eq (k : Nat) (H : List (List Bool)) : stepAt0 k H = applyAt k compress32 H := rfl

theorem fold_V (s : List Nat) (H : List (List Bool)) : V (s.foldl (fun acc k => stepAt0 k acc) H) = V H := by
  induction s generalizing H with
  | nil => rfl
  | cons k ks ih => simp only [List.foldl]; rw [ih, stepAt0_eq, applyAt_V compress32 compress32_V]

theorem fold0_V (i : Inputs) : V (fold0 i) = V (init0 i) := fold_V _ _

/-- The emitted initial heap is the Baugh-Wooley heap of the operands' bits plus the two correction bits. -/
theorem init_eq (i : Inputs) :
    init0 i = addRowAt 7 [true] (addRowAt 4 [true]
      (bwHeap ((List.range 3).map i.a.getLsbD) (i.a.getLsbD 3) ((List.range 3).map i.b.getLsbD) (i.b.getLsbD 3))) := by
  simp only [init0, getLsbD_bitAnd1, getLsbD_bitNot1, getLsbD_extractLsb'_one, getLsbD_ofNat1_one]; rfl

/-- Its value: the signed product plus 2^8 (the corrections turn the Baugh-Wooley offset into a full period). -/
theorem init_V (i : Inputs) : (V (init0 i) : Int) = i.a.toInt * i.b.toInt + 2 ^ 8 := by
  rw [init_eq, addRowAt_V, addRowAt_V, Int.natCast_add, Int.natCast_add, bwHeap_V_int _ _ _ _ (by simp)]
  simp only [List.length_map, List.length_range]
  rw [← toInt_eq_bits i.a, ← toInt_eq_bits i.b]
  simp only [bitsToNat, bit, ↓reduceIte, Nat.reducePow, Nat.mul_one, Nat.mul_zero, Nat.add_zero]
  omega

theorem init0_heights (i : Inputs) : heights (init0 i) = [1, 2, 3, 4, 4, 2, 1, 1] := rfl

theorem fold0_le2 (i : Inputs) : ∀ c ∈ fold0 i, c.length ≤ 2 := by
  simp only [fold0, stepAt0_eq]
  apply le2_of_fold compress32 sc32 compress32_heights
  rw [init0_heights]; decide

/-- The output port is the heap value modulo 2^8 (`rows_out` on the abstract heap, `rfl` at the circuit). -/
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

theorem implements : Spec.Correct D65c69ae100_Circuit.eval := by
  intro i; apply Outputs.ext; simp only [GoldenCircuit.eval]; exact eval_p i

end D65c69ae100_Proof
#print axioms D65c69ae100_Proof.implements
