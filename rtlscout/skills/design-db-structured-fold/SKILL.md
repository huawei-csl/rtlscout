---
name: design-db-structured-fold
description: For compressor, Wallace, Dadda and Baugh-Wooley trees and any design that repeats one small step along a schedule — author it as a `Fold` or `Scan` over an `IRComposite` so the gate's Lean model keeps the fold, then prove that one step preserves an invariant and lift it over the schedule. `BitHeap.lean` has generic value lemmas for the unsigned and the signed (Baugh-Wooley) initial heap, so the proof text does not depend on the width; a good choice where whole-design `bv_decide` no longer terminates (multipliers beyond a few bits, for example). Worked 4×4 unsigned and signed multipliers, admitted through the gate.
---

# Structured designs: author as a fold, prove by an invariant

**Consider this for** compressor trees (Wallace, Dadda, Baugh-Wooley, fused dot-product heaps) and any design that
repeats one small step along a schedule, at any width — whole-design `bv_decide` has a width limit that depends on
the operation (a multiplier of about ten bits already takes minutes, for example), while this recipe's proof text
does not depend on the width. Algebraic re-arrangements and adders have their own recipes
(`design-db-algebraic-rewrite`, `design-db-prefix-adder`).

Whole-design `bv_decide` stops terminating at a width that depends on the operation (a single multiplier of a dozen
bits, for example; a dot product of several earlier). If your design is a *fold* — the same small step applied
along a schedule — author it as one, and the gate emits a Lean model that keeps that structure. Your
proof then reasons about **one step** (small, shape-generic) and lifts it over the fold, so it does not
grow with the design. The gate translates; **the proof is yours to write** — nothing generates it.

## Part A — generic (any fold-shaped design)

### Author in Python
```python
from spire.design_db.lean.structured import (IRComposite, Fold, Scan,
                                             head, tail, cons, apply_at, take, drop, append, zip_with)
```
- **`IRComposite(nested lists of 1-bit Exprs)`** — a nested array that stays a node in the graph. Index it
  numpy-style: `arr[k]`, `arr[:, j]`, `arr[a:b]`, `arr[k][j]` give `NDSlice` nodes. An out-of-range `int`
  yields the default (`[]` or a 0 bit) — exactly Lean's `getD … default`, so ragged arrays agree.
  Leaves may also be words of one common width `k` (Lean `List (BitVec k)`, packed with `packW`), and a Spire
  `Array` can be passed directly: `IRComposite(arr)`. In a step, words are combined with `add(x, y, UInt(w))` /
  `sub` / `mul` (the outermost with its result type, `SInt(w)` for signed); Lean gets `addUU w ...` (see Spire
  `docs/README_structured_ir.md`).
- **`step(acc, k)`** — straight-line, composed **only** of the list combinators `head` / `tail` / `cons` /
  `apply_at` / `take` / `drop` / `append` / `zip_with` and the bit ops `^ & | ~`. Any data-dependent branch
  must live inside those combinators, never in your code (that is what makes the step traceable without
  parsing Python). `apply_at(acc, k, f)` addresses position `k` (peels `k` elements) and applies `f` to the rest.
  The index `k` supports `+`, `//` and `%` (Lean `+`, `/`, `%` on `Nat`), so one schedule entry can carry several
  positions when a step addresses more than one place, e.g. `k // 256` and `k % 256`; the proofs evaluate them
  with `Nat.reduceDiv` / `Nat.reduceMod`.
- **`Fold(step, init, over)`** — unrolls at construction (that *is* the hardware) and keeps the recipe.
  Consume the result through slices, e.g. `out <<= fold[:, 0] + fold[:, 1]`.
- **`Scan(step, init, over)`** — every accumulator, `init` first (`scan[k]` = after `k` steps): a carry chain
  (see `design-db-prefix-adder`). For both, `over` is a schedule (`list[int]` → `List Nat`) or an
  `IRComposite` of elements (its own `over<n> i` def).
To hardware (Verilog, simulation, CEC) these nodes are ordinary concatenations; nothing changes there.

### What the gate emits — read your `D<hash>_Circuit.lean`
```lean
import Structured   -- generic: applyAt, pack, bit, bitsToNat, default_* simp; toNat_pack, getLsbD_pack_one, toNat_bits
def stepAt0 (k : Nat) (H : List (List Bool)) : List (List Bool) := applyAt k (fun r0 => …) H  -- traced
def init0 (i : Inputs) : List (List Bool) := [[…], …]                 -- your init, 1-bit leaves as Bool
def fold0 (i : Inputs) : List (List Bool) := ([…] : List Nat).foldl (fun acc k => stepAt0 k acc) (init0 i)
-- eval uses `pack w (…)` wherever a structured value is consumed as a bitvector
```
`Structured` is design-agnostic. Everything about *your* design is in these three defs.

### Proof recipe (one route that works; adapt it, combine it with others, or take your own)
1. **Name the traced step.** If your step is the skill's `compress`, `stepAt0 k H = applyAt k compress32 H` holds
   by `rfl` and the library has its lemmas (`compress32_V`, `compress32_heights`). Otherwise
   `def f (r0 : …) := <the lambda body, verbatim>` and `theorem stepAt0_eq (k H) : stepAt0 k H = applyAt k f H := rfl`.
2. **Pick the invariant `I`** your design preserves and prove `∀ r, I (f r) = I r` **on every shape** —
   the traced form is totalised (`headD default`, `tail`), so a "short" input is a legitimate case, not an
   error. Case-split the first few elements and finish with `simp`/`omega`.
3. **Lift it.** `applyAt` preserves `I` (structural induction on `k`), hence `stepAt0` does, hence the
   `foldl` does (induction on the schedule). The fold theorem is generic over the schedule — your concrete
   one is a free instance.
4. **The two edges** connect `I` to the ports: `I (init0 i)` in terms of the inputs' `toNat`/`toInt`, and the
   output's `toNat` in terms of `I (fold0 i)`. Prove them with **generic lemmas instantiated at the width**, not by
   enumeration: build the initial structure in the order of a library function (`ppHeap`, `bwHeap`, `sums`, …) so
   `init0 i = <that term>` is `rfl`, then its value is the library's lemma (`ppHeap_V`, `bwHeap_V_int`, …) plus
   `omega`; the output edge is `rows_V`/`toNat_pack`/`toNat_bits` plus `omega` on the literal modulus. Widths are
   fixed, but `decide` over all operand pairs or `bv_decide` over one product stop scaling well before the widths of
   interest (fine at 4 bits and not at 10, for example); `decide` is best kept for Bool tables and shape lists.
5. **Shape facts** (the lengths of the final structure) depend only on the schedule, not on the bits, so check them
   on the heights: `heights (init0 i) = [<column lengths>]` is `rfl` (no bits involved), and
   `le2_of_fold compress32 sc32 compress32_heights` (or your step's height lemma) turns "every final column has
   ≤ 2 bits" into a `decide` on a list of `Nat` along the schedule. A `rfl` on the final heap works too but makes
   the kernel evaluate the whole fold, which gets slow for large heaps.
6. Close with `BitVec.eq_of_toNat_eq` to reach the spec's BitVec equality.

## Part B — compressor trees (bit-heaps)

A bit-heap is `List (List Bool)` (column `k` has weight `2^k`); the invariant is the weighted value `V`.
**`BitHeap.lean` (this directory; `import BitHeap`)** provides:
- `colVal`, `V`; `fa_ok` (the full-adder identity, the only solver-like fact, 8 cases); `col_split`/`heap_split`
  (destructuring in the tracer's totalised form); `applyAt_V` (a value-preserving region op stays value-preserving
  under `applyAt`); `rows_V` (a ≤2-bit-per-column heap is the sum of its two rows — the final adder).
- **The step:** `compress32` is the trace of the skill's `compress` (sum and carry appended at the end of their
  columns — FIFO placement keeps the tree shallow), with `compress32_V` and `compress32_heights`; `compress32h`
  is the head-placement variant (`cons(s, c0)`, `cons(carry, head(rest))` in Python — same lemmas, deeper
  hardware since every column becomes a chain), kept for completeness and as the pattern for a step of your own.
- **Shapes:** `heights`, `sc32` (the height image of one compression), `applyAt_heights`, `foldl_heights`,
  `le2_of_heights`, `le2_of_fold` — the final "≤ 2 bits per column" as a computation on `List Nat`.
- **Fusing heaps:** `hadd`/`hadd_V` merge two heaps column-wise (`V (hadd H1 H2) = V H1 + V H2`), e.g. the heaps
  of the four products of a dot product plus an accumulator row via `addRowAt` — one heap, one fold, one adder.
- **Input edges, for any width:** `ppHeap lx ly` / `ppHeap_V` — the unsigned partial-product heap of two bit lists
  is worth their product; `bwHeap lx sx ly sy` / `bwHeap_V_int` — the signed Baugh-Wooley heap (magnitude products,
  the two complemented cross rows at weight `2^m`, the sign product at `2^(2m)`) is worth
  `(lx − 2^m·sx)(ly − 2^m·sy) + 2·2^(2m) − 2·2^m` over `Int`, exactly the shape `toInt_eq_bits` gives for a
  bitvector's signed value; `addRowAt`/`addRowAt_V`, `addRowEnd`, `bitsToNat_map_nand`, `bitsToNat_append_single`
  as the building blocks.

Admit it into the slot once, then every proof (and every re-gate) can `import BitHeap`:
```
spire db add-lean-module .opencode/skills/design-db-structured-fold/BitHeap.lean --slot <slot> --author skill:design-db-structured-fold
```
(`add-lean-module` builds the module against the frozen context; it is append-only, and the final theorem's axiom
audit still covers anything it contributes.)

**Build the initial heap in the library's order, then its value is one `rfl` + one lemma.** `ppHeap` lists each
column's `a[i] & b[j]` with `j` ascending; `bwHeap` adds, in this order and each bit at the *end* of its column, the
row `~(a[i] & b[n])` (i ascending) at offset `n`, the row `~(a[n] & b[j])` at offset `n`, the corner `a[n] & b[n]` at
`2n`; correction constants go on top with `addRowAt`. Write the Python design in that order (see the examples) and
`init0 i = <that Lean term>` closes by `simp only [init0, <readback lemmas>]; rfl`, after which
`V (init0 i)` is `ppHeap_V` / `bwHeap_V_int` plus `omega`. Nothing in this is per-width.

**What scales and what tends not to.** Everything above is a theorem instantiated at the width: `fold_V`, `ppHeap_V`,
`bwHeap_V_int`, `rows_V` are proved once; the per-design lines (`compress0_V`, the shape, the edge, the packing) are
the same text at every width, and with the shape checked on the heights (step 5) nothing evaluates the fold
itself. Finite enumeration tends not to scale — `decide` over all operand
pairs, `bv_decide` over a whole product, `decide` over a large constant heap — it works at small widths and soon
stops (fine at 4 bits, not at 10, for example). `decide` is fine for Bool tables (`fa_ok`) and the final shape list;
`omega` for the linear arithmetic; nothing else needs a solver.

**Signed (two's complement) is the same fold.** Baugh-Wooley changes only the initial heap (complemented sign rows,
kept sign product, `+2^W` and `+2^(2W-1)`); the value is `a.toInt·b.toInt + 2^(2W)`, so the truncated row sum is
`mulSS`. The proof: `init_V : (V (init0 i) : Int) = i.a.toInt * i.b.toInt + 2^(2W)` from `bwHeap_V_int` and
`toInt_eq_bits`; then `eval_p` via `BitVec.eq_of_toInt_eq`, `toInt_eq_toNat_bmod`, `Int.emod_bmod`, `toInt_mul`,
`toInt_signExtend_of_le` and one `omega` on the literal modulus.

The examples are starting points, not templates to follow literally: a different compressor (4:2, half adders),
a different placement, Booth-recoded rows, or a fused heap over several products all fit the same fold and only
need their own step or initial-heap lemma; the gate checks the final theorem, nothing else.

Worked examples (proved and admitted through the gate; axioms `[propext, Quot.sound]`, the signed one also
`Classical.choice` from core's `Int`/`BitVec` lemmas):
- `examples/mul4_compressor.py` — the design: `init` = partial products by column (2W columns, top one empty so
  carries never create a column), `over` = a greedy column schedule, `step` = one 3:2 compression via `apply_at`,
  output = `heap[:, 0] + heap[:, 1]`.
- `examples/Mul4Proof.lean` — `stepAt0_eq` by `rfl` against `compress32`, `fold_V`, `init_V` via `ppHeap_V`,
  the shape via `init0_heights` (`rfl`) and `le2_of_fold` (`decide`), `eval_p_toNat`, `eval_p`.
- `examples/bw4_signed.py` + `examples/Bw4Proof.lean` — the signed variant: same fold lemmas, `init_eq` by `rfl`,
  `init_V` via `bwHeap_V_int`, `eval_p : (eval i).p = mulSS 8 i.a i.b`. The same text checks at every width we
  tried (the scaling study in `metadocuments/scaling_study` runs it up to 24 bits signed and 48 unsigned).
