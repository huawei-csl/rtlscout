/- Delta proof: the compressor-tree candidate differs from the golden only in the significand product. Its product
   term equals the golden's `mulUU 22` (the structured-fold recipe: the traced 3:2 step preserves the heap's value,
   the initial heap is the partial-product heap of the DAZ significand bits, the two rows sum to it) and the rest of
   the circuit is identical. -/
import D027bd34387_Circuit
import Spec
import BitHeap
import SpireCmp
import Std.Tactic.BVDecide
open SpireSemantics Interface Structured BitHeap SpireCmp D027bd34387_Circuit

namespace D027bd34387_Proof

set_option maxRecDepth 100000

-- The traced 3:2 region op (body verbatim = the lambda inside the emitted stepAt0).
def compress0 (r0 : List (List Bool)) : List (List Bool) :=
  (((xor (xor ((r0.headD default).headD default) (((r0.headD default).tail).headD default)) ((((r0.headD default).tail).tail).headD default)) :: ((((r0.headD default).tail).tail).tail)) :: ((((((r0.headD default).headD default) && (((r0.headD default).tail).headD default)) || (((((r0.headD default).tail).tail).headD default) && (xor ((r0.headD default).headD default) (((r0.headD default).tail).headD default)))) :: ((r0.tail).headD default)) :: ((r0.tail).tail)))

theorem stepAt0_eq (k : Nat) (H : List (List Bool)) : stepAt0 k H = applyAt k compress0 H := rfl

theorem compress0_V (r : List (List Bool)) : V (compress0 r) = V r := by
  have hc := col_split (r.headD default)
  have hr := heap_split r
  have hf := fa_ok ((r.headD default).headD default) ((r.headD default).tail.headD default)
                   ((r.headD default).tail.tail.headD default)
  simp only [compress0, V, colVal]
  omega

theorem stepAt0_V (k : Nat) (H : List (List Bool)) : V (stepAt0 k H) = V H := by
  rw [stepAt0_eq]; exact applyAt_V compress0 compress0_V k H

theorem fold_V (s : List Nat) (H : List (List Bool)) :
    V (s.foldl (fun acc k => stepAt0 k acc) H) = V H := by
  induction s generalizing H with
  | nil => rfl
  | cons k ks ih => simp only [List.foldl]; rw [ih, stepAt0_V]

theorem fold0_V (i : Inputs) : V (fold0 i) = V (init0 i) := fold_V _ _

/-- The hidden bits (exponent field non-zero) and the golden's DAZ significands, as the circuits spell them. -/
abbrev hA (i : Inputs) : BitVec 1 := bitOr 1 (bitOr 1 (bitOr 1 (bitOr 1 (BitVec.extractLsb' 10 1 (i.a)) (BitVec.extractLsb' 11 1 (i.a))) (BitVec.extractLsb' 12 1 (i.a))) (BitVec.extractLsb' 13 1 (i.a))) (BitVec.extractLsb' 14 1 (i.a))
abbrev hB (i : Inputs) : BitVec 1 := bitOr 1 (bitOr 1 (bitOr 1 (bitOr 1 (BitVec.extractLsb' 10 1 (i.b)) (BitVec.extractLsb' 11 1 (i.b))) (BitVec.extractLsb' 12 1 (i.b))) (BitVec.extractLsb' 13 1 (i.b))) (BitVec.extractLsb' 14 1 (i.b))
abbrev mA (i : Inputs) : BitVec 11 := bitAnd 11 ((BitVec.ofNat 1 1) ++ (BitVec.extractLsb' 0 10 (i.a))) (mux (cmpEq false false (BitVec.extractLsb' 10 5 (i.a)) (BitVec.ofNat 1 0)) (resizeU 11 (BitVec.ofNat 1 0)) (BitVec.ofNat 11 2047))
abbrev mB (i : Inputs) : BitVec 11 := bitAnd 11 ((BitVec.ofNat 1 1) ++ (BitVec.extractLsb' 0 10 (i.b))) (mux (cmpEq false false (BitVec.extractLsb' 10 5 (i.b)) (BitVec.ofNat 1 0)) (resizeU 11 (BitVec.ofNat 1 0)) (BitVec.ofNat 11 2047))

/-- The DAZ significand bits as the heap's leaves see them: `hA && a[k]`, then the hidden bit. -/
def xa (i : Inputs) : List Bool := [((hA i).getLsbD 0 && i.a.getLsbD 0), ((hA i).getLsbD 0 && i.a.getLsbD 1), ((hA i).getLsbD 0 && i.a.getLsbD 2), ((hA i).getLsbD 0 && i.a.getLsbD 3), ((hA i).getLsbD 0 && i.a.getLsbD 4), ((hA i).getLsbD 0 && i.a.getLsbD 5), ((hA i).getLsbD 0 && i.a.getLsbD 6), ((hA i).getLsbD 0 && i.a.getLsbD 7), ((hA i).getLsbD 0 && i.a.getLsbD 8), ((hA i).getLsbD 0 && i.a.getLsbD 9), (hA i).getLsbD 0]
def xb (i : Inputs) : List Bool := [((hB i).getLsbD 0 && i.b.getLsbD 0), ((hB i).getLsbD 0 && i.b.getLsbD 1), ((hB i).getLsbD 0 && i.b.getLsbD 2), ((hB i).getLsbD 0 && i.b.getLsbD 3), ((hB i).getLsbD 0 && i.b.getLsbD 4), ((hB i).getLsbD 0 && i.b.getLsbD 5), ((hB i).getLsbD 0 && i.b.getLsbD 6), ((hB i).getLsbD 0 && i.b.getLsbD 7), ((hB i).getLsbD 0 && i.b.getLsbD 8), ((hB i).getLsbD 0 && i.b.getLsbD 9), (hB i).getLsbD 0]

theorem init_eq (i : Inputs) : init0 i = ppHeap (xa i) (xb i) ++ [[]] := by
  simp only [init0, getLsbD_bitAnd1, getLsbD_extractLsb'_one]; rfl

/-- Bit by bit, the leaves' significand is the golden's operand. -/
theorem xa_bits (i : Inputs) : (List.range 11).map (mA i).getLsbD = xa i := by
  rw [show List.range 11 = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10] from rfl]
  simp only [List.map_cons, List.map_nil, xa, List.cons.injEq, and_true, mA, hA]
  simp (disch := omega) only [cmpEq_le]
  simp only [bitAnd, bitOr, mux, resizeU]
  refine ⟨?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_⟩ <;> bv_decide

theorem xb_bits (i : Inputs) : (List.range 11).map (mB i).getLsbD = xb i := by
  rw [show List.range 11 = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10] from rfl]
  simp only [List.map_cons, List.map_nil, xb, List.cons.injEq, and_true, mB, hB]
  simp (disch := omega) only [cmpEq_le]
  simp only [bitAnd, bitOr, mux, resizeU]
  refine ⟨?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_⟩ <;> bv_decide

/-- Input edge: the heap is worth the product of the two significands. -/
theorem init_V (i : Inputs) : V (init0 i) = (mA i).toNat * (mB i).toNat := by
  rw [init_eq, V_append_nil, ppHeap_V, ← xa_bits, ← xb_bits, ← toNat_bits, ← toNat_bits]

theorem fold0_heights (i : Inputs) : (fold0 i).map List.length = [1, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 0] := rfl

theorem fold0_le2 (i : Inputs) : ∀ c ∈ fold0 i, c.length ≤ 2 := by
  intro c hc
  have h : c.length ∈ (fold0 i).map List.length := List.mem_map_of_mem hc
  rw [fold0_heights] at h
  exact (by decide : ∀ n ∈ [1, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 0], n ≤ 2) _ h

/-- The candidate's product term is the golden's `mulUU 22`. -/
theorem prod_eq (i : Inputs) :
    BitVec.extractLsb' 0 22 (addUU 23 (pack 22 (((fold0 i).map (fun x0 => (x0.getD 0 default)))))
                                       (pack 22 (((fold0 i).map (fun x1 => (x1.getD 1 default))))))
      = mulUU 22 (mA i) (mB i) := by
  apply BitVec.eq_of_toNat_eq
  have hrows := rows_V (fold0 i) (fold0_le2 i)
  have hV : V (fold0 i) = (mA i).toNat * (mB i).toNat := by rw [fold0_V]; exact init_V i
  have hab : (mA i).toNat * (mB i).toNat ≤ 2047 * 2047 :=
    Nat.mul_le_mul (by have := (mA i).isLt; omega) (by have := (mB i).isLt; omega)
  have h1 : (mA i).toNat < 2 ^ 22 := by have := (mA i).isLt; omega
  have h2 : (mB i).toNat < 2 ^ 22 := by have := (mB i).isLt; omega
  simp only [mulUU, BitVec.toNat_mul, BitVec.toNat_setWidth, Nat.mod_eq_of_lt h1, Nat.mod_eq_of_lt h2, addUU,
    BitVec.extractLsb', BitVec.toNat_ofNat, BitVec.toNat_add, Nat.shiftRight_eq_div_pow, toNat_pack]
  generalize (mA i).toNat * (mB i).toNat = n at hV hab ⊢
  omega

theorem implements : Spec.Correct D027bd34387_Circuit.eval := by
  intro i; apply Outputs.ext
  simp only [D027bd34387_Circuit.eval, GoldenCircuit.eval]
  rw [prod_eq]

end D027bd34387_Proof
