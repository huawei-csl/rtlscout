---
name: design-db-algebraic-rewrite
description: Karatsuba, Toom-Cook, operand splitting, sharing across a dot product, CSA fusion, constant shift-add — prove the arithmetic identity once at the integer level (`SpireNat` unfolds `D<hash>_Circuit.lean` to Nat, `omega` closes) instead of `bv_decide` on the design; the proof does not depend on the width. Ships `SpireNat.lean`, `Karatsuba.lean` and two admitted examples (4×4 Karatsuba, dot product sharing the multiplicand's split).
---

# Algebraic rewrites: prove the identity, not the bits

If your design is an **algebraic re-arrangement** of the golden's arithmetic — fewer multiplies, shared
sub-expressions across several products, a different addition tree — you do not need structured nodes and
you do not need SAT. Both the golden and your design are `Nat` functions of the inputs' `toNat`; the gate's
translation of your Spire IR unfolds to that `Nat` expression, and the rewrite is an identity you prove
**once**, generically, and instantiate. The gate translates; **the proof is yours** — nothing generates it.

One route among several: adapt it, combine it with the other recipe skills, or prove the design another way —
the gate checks the final theorem, not the method.

## Recipe (yours to write; the examples follow it line by line)

1. **Author with ordinary Spire arithmetic** (`*`, `+`, `-`, constant `<<`, slices). Let widths grow so no
   intermediate wraps (`+` gives `max+1`, `*` gives `wa+wb`, constant `<<` widens); truncate only at the output.
   Simulate exhaustively first — a wrong design has no proof.
2. `spire db verify work/<your_design>.py --slot <slot> --workspace work/ws` (exit 2 on purpose) and **read**
   `D<hash>_Circuit.lean`: `mulUU`/`addUU`/`subUU`/`shl`/`resizeU`/`extractLsb'` at concrete widths.
3. **Unfold to Nat in one step** with the `SpireNat` toolkit — its lemmas strip the operand width-fits under
   bounds `omega` discharges from the operands' own widths:
   ```lean
   simp (disch := omega) only [eval, toNat_resizeU, toNat_addUU_of_lt, toNat_addUU, toNat_subUU, toNat_mulUU,
     toNat_shl, toNat_extractLsb', BitVec.toNat_ofNat, Nat.reducePow, Nat.reduceMod, Nat.div_one]
   generalize i.a.toNat = A at *        -- one per input
   ```
   You now have plain `Nat` with literal moduli and a few **product atoms** (`A / 4 % 4 * (B / 4 % 4)`, …).
4. **Rewrite the golden's product with the identity.** Split each input into its digits
   (`have hA : A = A / 4 % 4 * 4 + A % 4 := by omega`), then
   `have hk : A * B = <identity RHS, with 16 not 4*4> := by … conv => lhs; rw [hA, hB]; simpa only [Nat.reduceMul] using karatsuba 4 …`.
   Write the RHS with the *same* atoms the circuit produced — that is what lets the two sides meet.
5. **Bound every sub-product** (`Nat.mul_le_mul (by omega) (by omega)` — state bounds as products, `≤ 3 * 3`,
   so the lemma's arguments unify) and add the identity's exactness bound (`karatsuba_bound`).
6. **Name the sub-products** — `generalize A / 4 % 4 * (B / 4 % 4) = p at *` etc. `omega` must see plain
   variables: it pushes casts differently under a modulus than in the open, so the *same* product can become
   two unrelated atoms if left as a term.
7. **Discharge each modulus and subtraction explicitly**, one small `omega` each — at these widths every
   modulus is a no-op and the subtractions are exact:
   `rw [Nat.mod_eq_of_lt (show p < 16 by omega), …]`, `rw [show (128 - p + c) % 128 = c - p by omega, …]`,
   then `exact Nat.mod_eq_of_lt (by omega)`. One big `omega` over everything at once tends to fail or blow
   up on nested truncated subtractions; the small steps are instant and readable.
8. `BitVec.eq_of_toNat_eq` for the BitVec statement, and `implements` via `Outputs.ext` +
   `simp only [GoldenCircuit.eval]`.

Admit the modules into the slot once (append-only; every workspace and re-gate then has them; the final
axiom audit covers anything they contribute):
```
spire db add-lean-module .opencode/skills/design-db-algebraic-rewrite/SpireNat.lean  --slot <slot> --author skill:design-db-algebraic-rewrite
spire db add-lean-module .opencode/skills/design-db-algebraic-rewrite/Karatsuba.lean --slot <slot> --author skill:design-db-algebraic-rewrite
```

## Modules

- **`SpireNat.lean`** (generic, any unsigned design): `toNat_extractLsb'`, `toNat_resizeU`, `toNat_addUU_of_lt`
  (no modulus when the sum fits), `toNat_addUU`, `toNat_subUU`, `toNat_mulUU`, `toNat_shl`.
- **`Karatsuba.lean`**: `karatsuba c aH aL bH bL` — `(aH·c + aL)(bH·c + bL) = aH·bH·c² + ((aH+aL)(bH+bL) −
  aH·bH − aL·bL)·c + aL·bL` for any split weight `c` (4 for 2-bit halves, 16 for nibbles), and
  `karatsuba_bound` (the subtraction is exact).

## Worked examples (both admitted through the gate; axioms `[propext, Quot.sound]`)

- `examples/kara4.py` + `examples/Kara4Proof.lean` — 4×4 with three 2×2 sub-products.
- `examples/kdot2.py` + `examples/Kdot2Proof.lean` — `d = a0·b + a1·b` where **`bH`, `bL` and `bH+bL` are
  computed once and shared** by both Karatsuba multipliers (visible as shared `let`s in the emitted Lean); the
  proof is the recipe applied twice plus one `omega`.

## Other rewrites, same recipe

The common denominator: state the identity in `Nat`, prove it once (`Nat.add_mul`/`Nat.mul_add` + `omega`, or
`ac_rfl`), unfold the circuit with `SpireNat`, instantiate, `omega`. That covers, e.g.:
- **Toom-Cook 3** / any k-way split — the identity is polynomial evaluation/interpolation over `Nat`.
- **Schoolbook k-way split** and **distributive sharing** `Σ aᵢ·b` — pure `Nat.mul_add`.
- **Constant multipliers** as shift-add / CSD — identities over `2^k`.
- **CSA / 3:2 fusion of adder chains** — a *value-preservation* argument; for whole compressor trees see the
  `design-db-structured-fold` skill (it keeps the fold in the Lean model so the proof is one step lifted).
- **Booth (radix-4) recoding** is the same shape but *signed*: the identity lives over `Int` (`toInt`), so it
  needs a signed toolkit (`toInt_*` for `mulSS`/`addSS`/`signExtend`) — planned, not yet shipped here.
