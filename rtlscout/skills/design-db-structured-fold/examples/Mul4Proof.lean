/- Worked example (the AGENT's job, hand-written): the 4×4 compressor multiplier authored as
   `Fold(compress, init_pps, schedule)` proves `p = mulUU 8 a b`. Imports the generic `Structured` module (via
   the circuit) and the `BitHeap` skill module; everything below is design-specific. -/
import Mul4Circuit
import BitHeap
open SpireSemantics Interface Structured BitHeap Mul4Circuit

-- The traced step is the library's 3:2 compression (`compress` in the skill), so this is definitional.
theorem stepAt0_eq (k : Nat) (H : List (List Bool)) : stepAt0 k H = applyAt k compress32 H := rfl

/-- Any schedule preserves the value; instantiated at the concrete one below. -/
theorem fold_V (s : List Nat) (H : List (List Bool)) :
    V (s.foldl (fun acc k => stepAt0 k acc) H) = V H := by
  induction s generalizing H with
  | nil => rfl
  | cons k ks ih => simp only [List.foldl]; rw [ih, stepAt0_eq, applyAt_V compress32 compress32_V]

theorem fold0_V (i : Inputs) : V (fold0 i) = V (init0 i) := fold_V _ _

/-- Input edge: the partial-product heap is `ppHeap` of the operands' bits (definitional), worth a·b. -/
theorem init_V (i : Inputs) : V (init0 i) = i.a.toNat * i.b.toNat := by
  have h : init0 i = ppHeap ((List.range 4).map i.a.getLsbD) ((List.range 4).map i.b.getLsbD) ++ [[]] := by
    simp only [init0, getLsbD_bitAnd1, getLsbD_extractLsb'_one]; rfl
  rw [h, V_append_nil, ppHeap_V, ← toNat_bits, ← toNat_bits]

/-- The initial column heights are a literal (no bits involved). -/
theorem init0_heights (i : Inputs) : heights (init0 i) = [1, 2, 3, 4, 3, 2, 1, 0] := rfl

/-- Final shape: a computation on the heights along the schedule, never on the bits. -/
theorem fold0_le2 (i : Inputs) : ∀ c ∈ fold0 i, c.length ≤ 2 := by
  simp only [fold0, stepAt0_eq]
  apply le2_of_fold compress32 sc32 compress32_heights
  rw [init0_heights]; decide

/-- Output edge: the port is the two-row sum modulo 2^8 (`rows_out` on the abstract heap, `rfl` at the circuit). -/
theorem eval_p_toNat (i : Inputs) : (eval i).p.toNat = i.a.toNat * i.b.toNat := by
  have h := rows_out (fold0 i) (fold0_le2 i) 8 (eval i).p rfl
  have hV : V (fold0 i) = i.a.toNat * i.b.toNat := by rw [fold0_V]; exact init_V i
  have hab : i.a.toNat * i.b.toNat ≤ 15 * 15 :=
    Nat.mul_le_mul (by have := i.a.isLt; omega) (by have := i.b.isLt; omega)
  rw [h, hV]; exact Nat.mod_eq_of_lt (by omega)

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
