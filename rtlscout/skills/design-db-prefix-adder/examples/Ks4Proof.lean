-- Worked example (hand-written): 4-bit Kogge-Stone adder (Fold over the strides [1, 2]), proved against the
-- gate-generated circuit module of examples/ks4.py. Re-target the D<hash> module names to your own slot's.
import Dac03958050_Circuit
import Spec
import PrefixAdder
open SpireSemantics Interface Structured PrefixAdder Dac03958050_Circuit
namespace Dac03958050_Proof

/-- The k-th (g, p) pair exactly as the bridge emitted it in `init0`. -/
abbrev gp (i : Inputs) (k : Nat) : List Bool :=
  [(bitAnd 1 (BitVec.extractLsb' k 1 i.a) (BitVec.extractLsb' k 1 i.b)).getLsbD 0,
   (bitXor 1 (BitVec.extractLsb' k 1 i.a) (BitVec.extractLsb' k 1 i.b)).getLsbD 0]

/-- The right-associated prefixes: pre k = x_k ∘ (x_{k-1} ∘ (… ∘ x_0)). -/
def pre (i : Inputs) : Nat → List Bool
  | 0 => gp i 0
  | k + 1 => gpComb (gp i (k + 1)) (pre i k)

/-- The generate component of prefix k is the carry into position k+1 — by induction, for any width. -/
theorem pre_head (i : Inputs) (k : Nat) : (pre i k).headD default = carry i.a.getLsbD i.b.getLsbD false (k + 1) := by
  induction k with
  | zero => simp only [pre, carry, gp, List.headD_cons, getLsbD_bitAnd1, getLsbD_extractLsb'_one, Bool.and_false,
      Bool.or_false]
  | succ k ih => simp only [pre, gpComb, gp, List.headD_cons, List.tail_cons, getLsbD_bitAnd1, getLsbD_bitXor1,
      getLsbD_extractLsb'_one, ih, carry]

theorem stepAt0_eq (k : Nat) (H : List (List Bool)) : stepAt0 k H = H.take k ++ List.zipWith gpComb (H.drop k) H := rfl

/-- The Kogge-Stone network, evaluated level by level and re-associated into the serial chains. -/
theorem fold0_eq (i : Inputs) : fold0 i = (List.range 4).map (pre i) := by
  simp only [fold0, init0, stepAt0_eq, List.foldl_cons, List.foldl_nil, List.take_succ_cons, List.take_zero,
    List.drop_succ_cons, List.drop_zero, List.zipWith_cons_cons, List.zipWith_nil_left, List.zipWith_nil_right,
    List.cons_append, List.nil_append, List.range_succ, List.range_zero, List.map_append, List.map_cons, List.map_nil,
    pre, gp, Nat.reduceAdd, gpComb_assoc]

/-- The circuit's carries are the ripple carries. -/
theorem cc (i : Inputs) (k : Nat) (hk : k < 4) :
    ((fold0 i).getD k default).getD 0 default = carry i.a.getLsbD i.b.getLsbD false (k + 1) := by
  rw [fold0_eq, getD_map_range _ _ hk, getD_zero]; exact pre_head i k

theorem eval_s_toNat (i : Inputs) : (eval i).s.toNat = i.a.toNat + i.b.toNat := by
  have ha := i.a.isLt; have hb := i.b.isLt
  simp only [eval, toNat_pack, getLsbD_bitXor1, getLsbD_extractLsb'_one, getLsbD_pack_one, Nat.reducePow]
  simp (disch := omega) only [cc]
  change bitsToNat (sums i.a.getLsbD i.b.getLsbD 4 ++ [carry i.a.getLsbD i.b.getLsbD false 4]) % _ = _
  rw [sums_val, ← toNat_bits, ← toNat_bits]
  exact Nat.mod_eq_of_lt (by omega)

theorem eval_s (i : Inputs) : (eval i).s = addUU 5 i.a i.b := by
  apply BitVec.eq_of_toNat_eq
  rw [eval_s_toNat]
  simp only [addUU, BitVec.toNat_add, BitVec.toNat_setWidth]
  have ha := i.a.isLt; have hb := i.b.isLt
  omega

theorem implements : Spec.Correct Dac03958050_Circuit.eval := by
  intro i; apply Outputs.ext; simp only [GoldenCircuit.eval]; exact eval_s i

end Dac03958050_Proof
#print axioms Dac03958050_Proof.implements
