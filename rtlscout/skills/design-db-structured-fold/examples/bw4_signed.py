"""Signed 4×4 (two's complement) multiplier as a Baugh-Wooley compressor tree — the SAME `Fold`/`compress`
step as the unsigned example (so its value-preservation proof is reused verbatim); only the initial heap
differs: the sign-row partial products are complemented and two correction constants are added, so that the
heap's value ≡ a·b (mod 2^8). Signed IO; the golden is `mulSS`."""
from spire.expr import Bool, Const, SInt
from spire.ir import Netlist
from spire.design_db.lean.structured import Fold, IRComposite, append, apply_at, cons, head, tail

W = 4


def schedule(heights):
    h, sched = list(heights), []
    while any(x >= 3 for x in h):
        k = next(i for i, x in enumerate(h) if x >= 3)
        sched.append(k); h[k] -= 2; h[k + 1] += 1
    return sched


def compress(region):                 # identical to the unsigned example
    c0, rest = head(region), tail(region)
    x, c0 = head(c0), tail(c0)
    y, c0 = head(c0), tail(c0)
    z, c0 = head(c0), tail(c0)
    s, carry = x ^ y ^ z, (x & y) | (z & (x ^ y))
    return cons(append(c0, cons(s, [])), cons(append(head(rest), cons(carry, [])), tail(rest)))   # FIFO


def step(H, k):
    return apply_at(H, k, compress)


def build() -> Netlist:
    net = Netlist("bw4", with_clock=False, with_reset=False)
    a, b = net.input(SInt(W), "a"), net.input(SInt(W), "b")
    n = W - 1                                                     # sign position; magnitude bits 0..n-1
    cols = [[] for _ in range(2 * W)]
    # the heap is built in the order BitHeap.bwHeap builds it, so `init0 = bwHeap … ` holds by `rfl`:
    for k in range(2 * n - 1):                                    # magnitude × magnitude (ppHeap: j ascending)
        cols[k] = [a[i] & b[j] for j in range(n) for i in range(n) if i + j == k]
    for i in range(n):
        cols[n + i].append(~(a[i] & b[n]))                        # magnitude × sign: complemented
    for j in range(n):
        cols[n + j].append(~(a[n] & b[j]))                        # sign × magnitude: complemented
    cols[2 * n].append(a[n] & b[n])                               # sign × sign: positive
    cols[W].append(Const(1, Bool()))                              # Baugh-Wooley corrections: +2^W …
    cols[2 * W - 1].append(Const(1, Bool()))                      # … and +2^(2W-1): heap ≡ a·b (mod 2^(2W))
    heap = Fold(step, IRComposite(cols), schedule(len(c) for c in cols))
    p = net.output(SInt(2 * W), "p")
    p <<= heap[:, 0] + heap[:, 1]
    return net
