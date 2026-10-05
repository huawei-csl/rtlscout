---
name: design-db-prefix-adder
description: Ripple, Kogge-Stone, Ladner-Fischer, Brent-Kung adders — author the carry structure as a `Scan` (carry chain) or a `Fold` over prefix levels so the gate's Lean model keeps the recurrence, then prove `s = a + b` from the generic carry and sum lemmas in `PrefixAdder.lean`, no `bv_decide`; the proof text is constant in the width (a 128-bit Kogge-Stone checks in seconds, for example). Two admitted examples (scan-carry adder, 4-bit Kogge-Stone).
---

# Prefix adders: keep the carry recurrence, prove it by re-association

An adder is correct for a reason that does not depend on its width: every position obeys the full-adder
identity, and the carries obey `c_{k+1} = g_k ∨ (p_k ∧ c_k)` with `g = a ∧ b`, `p = a ⊕ b`. A prefix tree
computes the *same* carries by re-associating the `(g, p)` operator. Author the design so the gate's Lean model
keeps that structure (`Scan` → `scanl`, `Fold` over levels → `foldl`), and the proof is those two facts plus
`omega`. The gate translates; **the proof is yours to write** — nothing generates it.

One route among several: adapt it, combine it with the other recipe skills, or prove the design another way —
the gate checks the final theorem, not the method.

## Author in Python

```python
from spire.design_db.lean.structured import IRComposite, Scan, Fold, head, tail, cons, take, drop, append, zip_with
gp = IRComposite([[a[i] & b[i], a[i] ^ b[i]] for i in range(W)])          # (g_i, p_i) pairs, LSB first
```
- **Carry chain** — `Scan(carry, Const(0, Bool()), gp)` with `carry(c, x) = head(x) | (head(tail(x)) & c)`
  (`x = [g, p]`). `cs[k]` is the carry *into* position `k`, `cs[W]` the carry-out (`examples/rca4_scan.py`).
- **Prefix tree** — `Fold(level, gp, strides)`. One Kogge-Stone level with stride `s` combines position `i`
  with `i − s` and keeps positions `< s`:
  `level(acc, s) = append(take(s, acc), zip_with(comb, drop(s, acc), acc))`, where
  `comb(hi, lo) = cons(g | (p & g2), cons(p & p2, []))` is `(g, p) ∘ (g', p') = (g ∨ p∧g', p∧p')`. After the
  levels `G[k, 0]` is the carry into `k+1` (`examples/ks4.py`). Other trees are other `level`s over the same
  `comb` (Brent-Kung / Ladner-Fischer: `apply_at` on a sparse set, then a fan-out level).
- **Sum bits** — `(a[k] ^ b[k]) ^ carry_k`, assembled with `IRComposite([...])`.
- Steps use only the list combinators (`head tail cons apply_at take drop append zip_with`) and `^ & | ~`; see
  Part A of `design-db-structured-fold` for the node/vocabulary reference. Simulate exhaustively first.

## What the gate emits — read your `D<hash>_Circuit.lean`

```lean
-- carry chain (`Scan`)
def stepAt0 (k : List Bool) (H : Bool) : Bool := (k.headD default || (k.tail.headD default && H))   -- traced
def init0 (i : Inputs) : Bool := …
def over0 (i : Inputs) : List (List Bool) := [[g₀, p₀], [g₁, p₁], …]        -- 1-bit leaves as Bool
def scan0 (i : Inputs) : List Bool := (over0 i).scanl (fun acc k => stepAt0 k acc) (init0 i)
-- prefix tree (`Fold` over strides)
def stepAt0 (k : Nat) (H : List (List Bool)) : List (List Bool) :=
  (H.take k) ++ (List.zipWith (fun x y => [x.headD default || …, …]) (H.drop k) H)
def init0 (i : Inputs) : List (List Bool) := [[g₀, p₀], [g₁, p₁], …]
def fold0 (i : Inputs) : List (List Bool) := ([1, 2] : List Nat).foldl (fun acc k => stepAt0 k acc) (init0 i)
-- either way: s := pack 5 [(bitXor 1 … (pack 1 [(scan0 i).getD 0 default])).getLsbD 0, …, (scan0 i).getD 4 default]
```
Bits are `Bool` (`(… : BitVec 1).getLsbD 0`); a structured value consumed as a bitvector is `pack w …`.

## Proof recipe (write it yourself; the examples follow it line by line)

0. Once per slot: `spire db add-lean-module .opencode/skills/design-db-prefix-adder/PrefixAdder.lean --slot <slot>
   --author skill:design-db-prefix-adder`.
1. **Name the emitted pair.** `abbrev gp (i : Inputs) (k : Nat) : List Bool := [(bitAnd 1 …).getLsbD 0,
   (bitXor 1 …).getLsbD 0]`, copied verbatim from `over0` / `init0` with the position as `k`.
2. **The circuit's carries are the ripple carries** `carry i.a.getLsbD i.b.getLsbD false k` (the module's
   generic recurrence), stated **once for every position**:
   - Tree: define the right-associated prefixes `pre i (k+1) = gpComb (gp i (k+1)) (pre i k)`; `pre_head :
     (pre i k).headD default = carry … (k+1)` is a four-line induction. `stepAt0_eq : stepAt0 k H = H.take k ++
     List.zipWith gpComb (H.drop k) H := rfl` names the traced level. Then `fold0_eq : fold0 i = (List.range W).map
     (pre i)` by one `simp only [fold0, init0, stepAt0_eq, List.foldl_cons, List.foldl_nil, List.take_succ_cons,
     List.take_zero, List.drop_succ_cons, List.drop_zero, List.zipWith_cons_cons, List.zipWith_nil_left,
     List.zipWith_nil_right, List.cons_append, List.nil_append, List.range_succ, List.range_zero, List.map_append,
     List.map_cons, List.map_nil, pre, gp, Nat.reduceAdd, gpComb_assoc]` — `simp` evaluates the network level by
     level and `gpComb_assoc` re-associates it into the chains: that *is* the "parallel prefix = carry chain"
     argument, and nothing in it is written per position. Finally
     `cc (k) (hk : k < W) : ((fold0 i).getD k default).getD 0 default = carry … (k+1)` by
     `rw [fold0_eq, getD_map_range _ _ hk, getD_zero]; exact pre_head i k`.
   - Chain (`Scan`): the same shape — `scan0_eq : scan0 i = (List.range (W+1)).map (carry …)` by evaluating the
     `scanl` with `simp only [scan0, over0, init0, stepAt0, List.scanl_cons, List.scanl_nil, …, carry]` (the two
     equations, not `List.scanl` itself), then `cc` via `getD_map_range`.
3. **The sum** is the module's generic identity `sums_val`:
   ```lean
   theorem eval_s_toNat (i : Inputs) : (eval i).s.toNat = i.a.toNat + i.b.toNat := by
     have ha := i.a.isLt; have hb := i.b.isLt
     simp only [eval, toNat_pack, getLsbD_bitXor1, getLsbD_extractLsb'_one, getLsbD_pack_one, Nat.reducePow]
     simp (disch := omega) only [cc]                  -- circuit carries → ripple carries
     change bitsToNat (sums i.a.getLsbD i.b.getLsbD W ++ [carry i.a.getLsbD i.b.getLsbD false W]) % _ = _
     rw [sums_val, ← toNat_bits, ← toNat_bits]      -- Σ 2^k s_k + 2^W c_W = a + b, for any width
     exact Nat.mod_eq_of_lt (by omega)
   ```
   `change` works because the output list `[a₀ ⊕ b₀, (a₁ ⊕ b₁) ⊕ c₁, …, c_W]` *is* `sums … W ++ [carry … W]` by
   evaluation. The proof text is the same at every width; only `W` changes.
4. `eval_s` by `BitVec.eq_of_toNat_eq`, `simp only [addUU, BitVec.toNat_add, BitVec.toNat_setWidth]`, `omega`;
   `implements` via `Outputs.ext` + `simp only [GoldenCircuit.eval]`.

## Module `PrefixAdder.lean` (generic, imports `Structured`)

- `gp_step a b c` — the full-adder identity, the only solver-like fact (8 cases).
- `carry x y c k` — the ripple carries of two bit sequences with carry-in `c`; `carry_zero`, `carry_shift`.
- `sums x y n` and **`sums_val`**: `bitsToNat (sums x y n ++ [carry x y false n]) = bitsToNat (bits x) +
  bitsToNat (bits y)` — the adder identity for any width, by induction.
- `gpComb hi lo` — the `(g, p)` operator exactly as the tracer renders a combine step on two `[g, p]` pairs, and
  `gpComb_assoc` — what every prefix tree relies on.
- `getD_map_range`, `getD_zero` — the two list facts the identification step uses.
- From `Structured` (frozen with the slot): `toNat_pack`, `getLsbD_pack_one`, `toNat_bits`, `getLsbD_bitAnd1`,
  `getLsbD_bitXor1`, `getLsbD_extractLsb'_one`.

## Worked examples (both admitted through the gate; axioms `[propext, Quot.sound]`)

- `examples/rca4_scan.py` + `examples/Rca4Proof.lean` — carry chain as a `Scan`; five `rfl` carries.
- `examples/ks4.py` + `examples/Ks4Proof.lean` — Kogge-Stone as a `Fold` over `[1, 2]`; the recipe above,
  60 lines, the same text at 128 bits.

## Other adders, same recipe

- **Brent-Kung, Ladner-Fischer, Han-Carlson, sparse trees** — same `comb`, a different `level`; only the
  bracketing in `fold0_eq` changes, `gpComb_assoc` re-associates whatever it is. Nothing else moves.
- **Wider adders** — the proof text does not change; checking time grows only with the size of the emitted
  network that `fold0_eq` evaluates.
- **Subtractor / incrementer** — the same recurrence with `p = a ⊕ ¬b`, `g = a ∧ ¬b`, `c₀ = 1` (`init`);
  the proof changes only in the position-0 identity.
- **Carry-select / conditional-sum** — two chains and a mux: show the selected carry equals `carry i k` by
  cases on the selecting bit, then the sum step is unchanged.
- **Carry-save front-ends** (compressor trees feeding the adder) — the `design-db-structured-fold` skill.
