-- Worked example (hand-written): 4-bit adder with a Scan carry chain, proved against the gate-generated circuit
-- module of examples/rca4_scan.py. Re-target the D<hash> module names to your own slot's; the recipe is unchanged.
import De1faa58dfe_Circuit
import Spec
import PrefixAdder
open SpireSemantics Interface Structured PrefixAdder De1faa58dfe_Circuit
namespace De1faa58dfe_Proof

/-- The k-th (g, p) pair exactly as the bridge emitted it in `over0`. -/
abbrev gp (i : Inputs) (k : Nat) : List Bool :=
  [(bitAnd 1 (BitVec.extractLsb' k 1 i.a) (BitVec.extractLsb' k 1 i.b)).getLsbD 0,
   (bitXor 1 (BitVec.extractLsb' k 1 i.a) (BitVec.extractLsb' k 1 i.b)).getLsbD 0]

/-- The scan, evaluated: its elements are the ripple carries. -/
theorem scan0_eq (i : Inputs) : scan0 i = (List.range 5).map (carry i.a.getLsbD i.b.getLsbD false) := by
  have h0 : (BitVec.ofNat 1 0).getLsbD 0 = false := rfl
  simp only [scan0, over0, init0, stepAt0, List.scanl_cons, List.scanl_nil, h0, List.headD_cons, List.tail_cons,
    getLsbD_bitAnd1, getLsbD_bitXor1, getLsbD_extractLsb'_one, List.range_succ, List.range_zero, List.map_append,
    List.map_cons, List.map_nil, List.nil_append, List.cons_append, carry, Nat.reduceAdd]

/-- The circuit's carries are the ripple carries. -/
theorem cc (i : Inputs) (k : Nat) (hk : k ≤ 4) :
    (scan0 i).getD k default = carry i.a.getLsbD i.b.getLsbD false k := by
  rw [scan0_eq, getD_map_range _ _ (by omega)]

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

theorem implements : Spec.Correct De1faa58dfe_Circuit.eval := by
  intro i; apply Outputs.ext; simp only [GoldenCircuit.eval]; exact eval_s i

end De1faa58dfe_Proof
#print axioms De1faa58dfe_Proof.implements
