---
name: design-db-fp-multiplier
description: IEEE binary16 floating-point multipliers — an executable Lean spec (roundTiesToEven, with or without subnormals), Spire's `FpMul` / `FpMulSN` proved equal to it as admitted spec layers, and the method to admit a compressor-tree significand multiplier as a delta proof. Ships `Fp16.lean`, the datapath views and per-stage lemmas, `SpireCmp.lean` (readback lemmas for Spire's comparison operators) and two admitted candidates.
---

# Floating-point multipliers: spec in `Nat`, circuit by `bv_decide`, one lemma per stage

A floating-point unit is control logic (classify, normalise, round, pack) around one integer multiplier. Whole-design
`bv_decide` cannot see through the 11×11 product, and `omega` cannot see through the barrel shifters. The recipe
splits the proof at the product:

1. **Specification** (`Fp16.lean`): executable integer arithmetic. `roundNE n k` rounds `n / 2^k` to nearest, ties
   to even. `roundMag N D` gives the binary16 fields of `N / 2^D` (log2 for the exponent, `roundNE` at 11 significant
   bits, the subnormal grid `2^-24` below the minimum normal, overflow → infinity). `fp16Mul a b` adds sign, zero,
   infinity, NaN (canonical `0x7E00`): the product of two finite operands is `sig a * sig b * 2^(expEff a + expEff b)
   / 2^50`. `fp16MulFtz` is the DAZ/FTZ variant (`FpMul`): subnormal operands read as zero, results below the minimum
   normal flushed after rounding to 11 bits. **Validate the spec before proving anything**: `examples/spec_vectors.py`
   writes vectors from numpy float16 and from the Spire simulator, `examples/spec_check.lean` `#eval`s both functions
   over them (4625 vectors, both exact; a 10⁶-vector oracle run is in the task record).
2. **Datapath view** (`Fp16Bv.lean`): the same function restated on the 22-bit product `P`, in the hardware's shape and
   in `bv_decide`'s language — `mulBvFtz` / `mulBvSn`, each stage a named def (`Ftz.hi`, `Ftz.mant`, `Ftz.mr`,
   `Ftz.carry`, `Ftz.fracF`, `Ftz.expE`; `Sn.norm`, `Sn.mr`, `Sn.expE`, `Sn.lim`, `Sn.ts`, `Sn.q`, `Sn.fs`, …) with the
   unfold macros `unfold_ftz_view` / `unfold_sn_view`. Keep the exponent arithmetic at the hardware's width so the
   view equals the circuit for **every** `P`, including unreachable ones: then no side conditions are needed.
3. **Circuit = view, by `bv_decide`** (`examples/Fp16FtzProof.lean`, `Fp16IeeeProof.lean`, `golden_bv`):
   ```lean
   simp only [GoldenCircuit.eval]
   generalize mulUU 22 _ _ = P                      -- the product becomes a free 22-bit variable
   simp (disch := omega) only [cmpEq_le, cmpEq_ge, cmpNe_le, …, cmpGe_ge]   -- SpireCmp: comparisons as BitVec predicates
   simp only [mux, bitAnd, bitOr, bitXor, bitNot, addUU, subUU, resizeU, shl, shr]
   unfold_ftz_view
   bv_decide
   ```
   1 s for `FpMul`, 7 s for `FpMulSN` (122-line circuit, two barrel shifters, four 22-way selects). Spire's `cmp*`
   compare through `Int`, which `bv_decide` abstracts as opaque — `SpireCmp.lean` restates each as a comparison of the
   operands zero-extended to the wider width; `mux`/`bitAnd`/`addUU`/`shr` unfold to plain `BitVec` ops.
4. **View = spec, in `Nat`** (`FtzEq.lean`, `SnEq.lean`): one lemma per stage, then the assembly. The generic facts
   live in `Fp16Lemmas.lean` / `SnLemmas.lean`: `roundNE_succ` (rounding at `k+1` positions = truncate + guard ∧
   (sticky ∨ lsb)), `roundNE_mul_pow` (scaling drops positions), `log2_mul_pow`, `roundNE_succ_of_eq_pow` (a rounding
   that carried into `2^(m+1)` carries into `2^m` one position up — the boundary where the 11-bit rounding lands exactly
   on the minimum normal), `lzc_toNat` (the 22-way leading-zero mux as `21 - log2 p`, by a scan induction),
   `toNat_and_mask` (the sticky mask as a modulus), and `toNat` readbacks (`toNat_extractLsb'`, `getLsbD_eq_decide`,
   `bne_eq_decide`, `toNat_bit*`). Per stage: `mr_toNat` (the rounded significand is `roundNE`), `carry_eq`,
   `fracF_toNat` (`mr % 2^10`), `expE_toNat`, and for subnormals `fs_toNat` (generic in the shift), `subE_toNat`,
   `subF_toNat`. The assembly (`ftz_eq`, `sn_eq`) classifies (NaN, ∞, zero, finite), introduces the significand
   product `p`, `L = log2 p` and the range facts the exponent fields imply (`20 ≤ L` for two normals, `10 ≤ L` for
   one), rewrites the spec with `roundMagFtz_normal` / `roundMag_eq`, **generalises every datapath value into a
   variable** (`M := (mr P).toNat`, `F := (fs P).toNat`, `c := carry`), and closes each regime by `omega`; the
   packed output is compared field by field (`eq_ofNat_iff` + `toNat` + `omega`), never by `congr` on the appends.
5. **Spec layer and candidate**: `Fp16Ftz.Correct eval := ∀ i, (eval i).y = Fp16.fp16MulFtz i.a i.b` (likewise
   `Fp16Ieee` with `fp16Mul`); `equiv` follows from `golden`. The candidate (`examples/fp16_tree.py`,
   `fp16_sn_tree.py`) is the unit's own `elaborate` with the significand product computed by a structured compressor
   tree (`design-db-structured-fold`: `Fold` of 3:2 steps over `ppHeap`). Its proof (`examples/D…_Proof.lean`) is a
   **delta**: `prod_eq` shows the tree's product term equals the golden's `mulUU 22` (`fold_V`, `init_V` via
   `ppHeap_V` with the significand bits read back by eleven `bv_decide`s, `rows_V`), then `simp only [eval,
   GoldenCircuit.eval]; rw [prod_eq]` — the rest of the two circuits is syntactically identical.

## Commands (append-only per slot; the driver `fp16_gate.py` in the task record runs all of it)

```
spire db set-verification --lean --slot <slot>
for m in SpireCmp Fp16 Fp16Bv Fp16Lemmas FtzEq SnLemmas SnEq; do spire db add-lean-module <skill>/$m.lean --slot <slot> --author skill:design-db-fp-multiplier; done
spire db add-lean-module <structured-fold skill>/BitHeap.lean --slot <slot> --author skill:design-db-structured-fold
spire db add-spec Fp16Ftz <skill>/examples/Fp16Ftz.lean <skill>/examples/Fp16FtzProof.lean --slot <slot> --budget 1800
spire db verify <skill>/examples/fp16_tree.py --slot <slot> --workspace work/ws      # exit 2, writes D<hash>_Circuit.lean
spire db insert <skill>/examples/fp16_tree.py --slot <slot> --proof work/ws/D<hash>_Proof.lean --source agent:fp-multiplier
```
Axioms: the layers use `bv_decide` (`Lean.ofReduceBool` via the `…_native.bv_decide.ax…` certificates) plus
`propext`, `Classical.choice`, `Quot.sound`; the candidates' delta proofs use `bv_decide` only for the eleven
significand-bit readbacks.

## Lessons (proof engineering)

- `bv_decide` does not read `toNat`, `Int` casts or bit access at a variable index: rewrite `cmp*` with `SpireCmp`,
  and write a variable-index bit as `(P >>> k).getLsbD 0`.
- `omega` handles `2^k` only for literal `k`; for a symbolic exponent `generalize 2 ^ k = m` first (and
  `p / 2^k`, `p % 2^k` likewise), then case-split the one nonlinear digit. It also drops `∧ True` goals: strip with
  `and_true`. Keep its context light — a `(Sn.mr P).toNat` atom makes it unfold the datapath; generalise first.
- `if decide c = true then …`: `decide_eq_true_eq` before `↓reduceIte`, or the branch never reduces. Rewriting a
  condition inside `ite` needs `simp only`, not `rw` (the `Decidable` instance). `rw [if_neg (by …)]` must use a `by`
  block so the condition is known when the proof elaborates.
- A structured node's leaves are inlined inside `init0` (the bridge renders the structured defs before `eval`'s `let`
  prelude), so leaves may reach shared subexpressions such as the unit's own significands; the two candidates use
  fresh single-bit slices of the ports instead (hidden bit = OR of the exponent bits), which keeps `init0` small.
- Zeta-expanding a 100-line circuit twice (`simp only [eval, GoldenCircuit.eval]`) needs `maxHeartbeats` raised in the
  proof file; the `FpMulSN` candidate proof sets 4 000 000 and takes 8 s.

## Files

`Fp16.lean` (spec) · `Fp16Bv.lean` (views, `lzc`, unfold macros) · `Fp16Lemmas.lean`, `SnLemmas.lean` (generic facts) ·
`SpireCmp.lean` (comparison readbacks, design-agnostic) · `FtzEq.lean`, `SnEq.lean` (view = spec) ·
`examples/`: `Fp16Ftz.lean` + `Fp16FtzProof.lean`, `Fp16Ieee.lean` + `Fp16IeeeProof.lean` (layers), `fp16_tree.py` +
`D027bd34387_Proof.lean`, `fp16_sn_tree.py` + `Ddca12fcc1f_Proof.lean` (candidates), `spec_vectors.py` +
`spec_check.lean` (spec validation).
