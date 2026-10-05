"""Worked example: a 4×4 unsigned multiplier as a compressor tree — a `Fold` of 3:2 compressions over an
`IRComposite` bit-heap. `build()` returns the Netlist (the design-DB `design.py` convention).

One `step` yields both the hardware (unrolled at `Fold` construction) and the Lean model `stepAt0` (traced).
The proof is `Mul4Proof.lean` next to this file — written by hand, on top of the `BitHeap` skill module.
"""
from spire.expr import UInt
from spire.ir import Netlist
from spire.design_db.lean.structured import Fold, IRComposite, append, apply_at, cons, head, tail

W = 4


def schedule(heights):
    """Greedy: 3:2-compress the first column with ≥ 3 bits until every column has ≤ 2."""
    h, sched = list(heights), []
    while any(x >= 3 for x in h):
        k = next(i for i, x in enumerate(h) if x >= 3)
        sched.append(k); h[k] -= 2; h[k + 1] += 1
    return sched


def compress(region):
    """One 3:2 compression of the region's column 0; the sum and the carry go to the END of their columns
    (FIFO keeps the tree shallow). Straight-line, generic combinators + bit ops only, so it traces to Lean and
    matches `BitHeap.compress32`."""
    c0, rest = head(region), tail(region)
    x, c0 = head(c0), tail(c0)
    y, c0 = head(c0), tail(c0)
    z, c0 = head(c0), tail(c0)
    s, carry = x ^ y ^ z, (x & y) | (z & (x ^ y))
    return cons(append(c0, cons(s, [])), cons(append(head(rest), cons(carry, [])), tail(rest)))   # FIFO


def step(H, k):
    return apply_at(H, k, compress)


def build() -> Netlist:
    net = Netlist("mul4", with_clock=False, with_reset=False)
    a, b = net.input(UInt(W), "a"), net.input(UInt(W), "b")
    # column k holds every partial product a[i]&b[j] with i+j == k, j ascending (= BitHeap.ppHeap); 2W columns (top one empty) so carries
    # never create a column and the two rows have exactly 2W bits — the product width.
    cols = [[a[i] & b[j] for j in range(W) for i in range(W) if i + j == k] for k in range(2 * W)]
    heap = Fold(step, IRComposite(cols), schedule(len(c) for c in cols))
    p = net.output(UInt(2 * W), "p")
    p <<= heap[:, 0] + heap[:, 1]          # final adder over the two rows
    return net
