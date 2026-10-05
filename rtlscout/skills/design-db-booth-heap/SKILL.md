---
name: design-db-booth-heap
description: Radix-4 Booth partial products for the fold recipe of design-db-structured-fold — halve the rows of a signed multiplier or of a fused dot-product heap and keep the same one-step proof. `BoothHeap.lean` builds the digit rows in a fixed order (`boothHeap`) and gives their value over Int (`boothHeap_V_int`), so the initial-heap edge is one `rfl` plus one lemma at any even width; the fold, step and shape lemmas come from the fold skill unchanged. Worked 4×4 signed multiplier, admitted through the gate.
---

# Booth-recoded rows for the compressor-tree recipe

A compressor tree does not care where its bits come from; only the initial heap's value does. Radix-4 Booth
recoding replaces the W rows of a signed W×W product by W/2 rows (each a digit in {−2, …, 2} times the multiplicand),
which is where most of the area of a multiplier-heavy design goes. This skill adds that initial heap to the fold
recipe of `design-db-structured-fold`: everything else — authoring the tree as a `Fold`, the step lemma, the shape
check, the output edge — is that skill's, unchanged. One route among several: extend it (a different digit set,
fused rows of several products, a different compressor), combine it, or take your own; the gate checks the final
theorem only.

## The rows, as `BoothHeap.lean` defines them

For an even-width signed b (bits `b_0 … b_{W-1}`, sign last) and a signed a (magnitude `la = a_0 … a_{W-2}`, sign
`sa`), digit `j` looks at the triple `(b2, b1, b0) = (b_{2j+1}, b_{2j}, b_{2j-1})` with `b_{-1} = 0`:
- `one = b1 ^ b0`, `two = ((b2 & ~b1) & ~b0) | ((~b2 & b1) & b0)`, `neg = b2` (`bone`, `btwo`, and the digit
  `bd = b0 + b1 − 2·b2`);
- the row (`brow`): walking `la ++ [sa]` LSB first with the previous bit, `((one & x) | (two & prev)) ^ neg`
  (`mbits`), then one top bit `((one & sa) | (two & sa)) ^ ~neg` — the complemented sign that removes the sign
  extension;
- the negate bit `neg` at the row's own column.

`boothHeap la sa 0 false (lb ++ [sb])` places digit `j`'s negate bit and row at column `2j`, highest digit
innermost. Its value (`boothHeap_V_int`): `a · b + 2^W · Σ_j 4^j`. A design adds the constant
`2^(2W) − 2^W·Σ 4^j` as `1` bits on top (`addRowAt k [true]`), so the heap is worth `a·b + 2^(2W)` and the truncated
two-row sum is `mulSS`. `cnt` is `Σ 4^j` over the digit list, `bval_eq` the Booth identity behind it, and
`getLsbD_bitOr1` the readback lemma for `|` that `Structured.lean` lacks.

## Build the heap in the library's order, then the edge is `rfl` + the lemma

In Python (see `examples/booth4_signed.py`): for `j` from the highest digit down, append `neg` to column `2j`, then
the row's bits to columns `2j, 2j+1, …`; then the constant's `1` bits, ascending. Every bit goes to the end of its
column. With that order `init0 i = addRowAt … (boothHeap …)` closes by `simp only [init0, <readback lemmas>]; rfl`,
and `init_V` is `addRowAt_V`, `boothHeap_V_int`, `toInt_eq_bits` and `omega` — the same text at every even width
(`examples/Booth4Proof.lean`; the scaling study runs it up to 24 bits). Admit both modules once per slot:
```
spire db add-lean-module .opencode/skills/design-db-structured-fold/BitHeap.lean --slot <slot> --author skill:design-db-structured-fold
spire db add-lean-module .opencode/skills/design-db-booth-heap/BoothHeap.lean --slot <slot> --author skill:design-db-booth-heap
```

## Where it tends to pay, and what to watch

Booth rows cost the recoding logic and a wider row (W+1 bits plus the negate bit), so at very small widths a plain
Baugh-Wooley heap can be smaller (the 4×4 example is); from a few bits up the halved row count wins, and more so
in a fused dot-product heap where several products share one tree. Odd widths: sign-extend b by one bit first (the
digit count must be integral). Radix-8 needs a `3a` row and its own value lemma — a natural extension of
`brow_val`.
