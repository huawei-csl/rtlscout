/- Worked example (the AGENT's job, hand-written): the 4×4 compressor multiplier authored as
   `Fold(compress, init_pps, schedule)` proves `p = mulUU 8 a b`. Imports the generic `Structured` module (via
   the circuit) and the `BitHeap` skill module; everything below is design-specific. -/
import Mul4Circuit
import BitHeap
open SpireSemantics Interface Structured BitHeap Mul4Circuit

-- The traced 3:2 region op as its own def (body verbatim = the lambda inside the emitted stepAt0).
def compress0 (r0 : List (List Bool)) : List (List Bool) :=
  (((xor (xor ((r0.headD default).headD default) (((r0.headD default).tail).headD default)) ((((r0.headD default).tail).tail).headD default)) :: ((((r0.headD default).tail).tail).tail)) :: ((((((r0.headD default).headD default) && (((r0.headD default).tail).headD default)) || (((((r0.headD default).tail).tail).headD default) && (xor ((r0.headD default).headD default) (((r0.headD default).tail).headD default)))) :: ((r0.tail).headD default)) :: ((r0.tail).tail)))

theorem stepAt0_eq (k : Nat) (H : List (List Bool)) : stepAt0 k H = applyAt k compress0 H := rfl

/-- The traced compression preserves the heap's value, on every shape. -/
theorem compress0_V (r : List (List Bool)) : V (compress0 r) = V r := by
  have hc := col_split (r.headD default)
  have hr := heap_split r
  have hf := fa_ok ((r.headD default).headD default) ((r.headD default).tail.headD default)
                   ((r.headD default).tail.tail.headD default)
  simp only [compress0, V, colVal]
  omega

theorem stepAt0_V (k : Nat) (H : List (List Bool)) : V (stepAt0 k H) = V H := by
  rw [stepAt0_eq]; exact applyAt_V compress0 compress0_V k H

/-- Any schedule preserves value; instantiated at the concrete one below. -/
theorem fold_V (s : List Nat) (H : List (List Bool)) :
    V (s.foldl (fun acc k => stepAt0 k acc) H) = V H := by
  induction s generalizing H with
  | nil => rfl
  | cons k ks ih => simp only [List.foldl]; rw [ih, stepAt0_V]

theorem fold0_V (i : Inputs) : V (fold0 i) = V (init0 i) := fold_V _ _

/-- Input edge: the partial-product heap is `ppHeap` of the operands' bits (definitional), worth a·b. -/
theorem init_V (i : Inputs) : V (init0 i) = i.a.toNat * i.b.toNat := by
  have h : init0 i = ppHeap ((List.range 4).map i.a.getLsbD) ((List.range 4).map i.b.getLsbD) ++ [[]] := by
    simp only [init0, getLsbD_bitAnd1, getLsbD_extractLsb'_one]; rfl
  rw [h, V_append_nil, ppHeap_V, ← toNat_bits, ← toNat_bits]

/-- The final heap's shape depends only on the schedule, not the bits: definitional computation. -/
theorem fold0_heights (i : Inputs) : (fold0 i).map List.length = [1, 2, 1, 1, 1, 2, 2, 0] := rfl

theorem fold0_le2 (i : Inputs) : ∀ c ∈ fold0 i, c.length ≤ 2 := by
  intro c hc
  have h : c.length ∈ (fold0 i).map List.length := List.mem_map_of_mem hc
  rw [fold0_heights] at h
  exact (by decide : ∀ n ∈ [1, 2, 1, 1, 1, 2, 2, 0], n ≤ 2) _ h

/-- Output edge + assembly: the product port is a·b. -/
theorem eval_p_toNat (i : Inputs) : (eval i).p.toNat = i.a.toNat * i.b.toNat := by
  have hrows := rows_V (fold0 i) (fold0_le2 i)
  have hV : V (fold0 i) = i.a.toNat * i.b.toNat := by rw [fold0_V]; exact init_V i
  have hab : i.a.toNat * i.b.toNat ≤ 15 * 15 :=
    Nat.mul_le_mul (by have := i.a.isLt; omega) (by have := i.b.isLt; omega)
  generalize i.a.toNat * i.b.toNat = n at hV hab
  simp only [eval, resizeU, addUU, pack, BitVec.toNat_setWidth, BitVec.toNat_add, BitVec.toNat_ofNat]
  omega

/-- The spec-level statement: the structured multiplier equals the reference `mulUU`. -/
theorem eval_p (i : Inputs) : (eval i).p = mulUU 8 i.a i.b := by
  apply BitVec.eq_of_toNat_eq
  rw [eval_p_toNat]
  simp only [mulUU, BitVec.toNat_mul, BitVec.toNat_setWidth]
  have h1 : i.a.toNat % 2 ^ 8 = i.a.toNat := Nat.mod_eq_of_lt (by have := i.a.isLt; omega)
  have h2 : i.b.toNat % 2 ^ 8 = i.b.toNat := Nat.mod_eq_of_lt (by have := i.b.isLt; omega)
  have hab : i.a.toNat * i.b.toNat ≤ 15 * 15 :=
    Nat.mul_le_mul (by have := i.a.isLt; omega) (by have := i.b.isLt; omega)
  rw [h1, h2]
  exact (Nat.mod_eq_of_lt (Nat.lt_of_le_of_lt hab (by decide))).symm

#print axioms eval_p
