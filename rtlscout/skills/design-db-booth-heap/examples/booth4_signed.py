"""Signed 4×4 multiplier with radix-4 Booth partial products as a compressor tree: the same `Fold`/`compress`
step as the structured-fold examples, only the initial heap differs. Rows are built in the order
`BoothHeap.boothHeap` builds them (highest digit innermost; per digit the negate bit, then the row; every bit
appended at the end of its column), then the sign-extension constant, so `init0 = <library term>` is `rfl`."""
from spire.expr import Bool, Const, SInt
from spire.ir import Netlist
from spire.design_db.lean.structured import Fold, IRComposite, append, apply_at, cons, head, tail

W = 4                                  # b's width must be even (radix-4 digits)


def schedule(heights):
    h, sched = list(heights), []
    while any(x >= 3 for x in h):
        k = next(i for i, x in enumerate(h) if x >= 3)
        sched.append(k); h[k] -= 2; h[k + 1] += 1
    return sched


def compress(region):                 # the skill's 3:2 step (= BitHeap.compress32)
    c0, rest = head(region), tail(region)
    x, c0 = head(c0), tail(c0)
    y, c0 = head(c0), tail(c0)
    z, c0 = head(c0), tail(c0)
    s, carry = x ^ y ^ z, (x & y) | (z & (x ^ y))
    return cons(append(c0, cons(s, [])), cons(append(head(rest), cons(carry, [])), tail(rest)))


def step(H, k):
    return apply_at(H, k, compress)


def mbits(one, two, neg, prev, bits):
    """`BoothHeap.mbits`: ((one & x) | (two & prev)) ^ neg along a's bits, LSB first."""
    out = []
    for x in bits:
        out.append(((one & x) | (two & prev)) ^ neg); prev = x
    return out


def build() -> Netlist:
    net = Netlist("booth4", with_clock=False, with_reset=False)
    a, b = net.input(SInt(W), "a"), net.input(SInt(W), "b")
    la, sa = [a[i] for i in range(W - 1)], a[W - 1]              # magnitude bits and sign of a
    lb = [b[j] for j in range(W)]                                  # all bits of b, LSB first
    zero = Const(0, Bool())
    cols = [[] for _ in range(2 * W)]
    digits = [(lb[2 * j + 1], lb[2 * j], lb[2 * j - 1] if j > 0 else zero) for j in range(W // 2)]   # (b2, b1, b0)
    for j in reversed(range(W // 2)):                              # highest digit first (innermost addRowAt)
        b2, b1, b0 = digits[j]
        one = b1 ^ b0
        two = ((b2 & ~b1) & ~b0) | ((~b2 & b1) & b0)
        neg = b2
        cols[2 * j].append(neg)                                    # addRowAt off [neg]
        row = mbits(one, two, neg, zero, la + [sa]) + [((one & sa) | (two & sa)) ^ ~neg]   # brow
        for i, bit in enumerate(row):
            cols[2 * j + i].append(bit)                            # addRowAt off row
    cnt = sum(4 ** j for j in range(W // 2))                       # Σ 4^j
    K = (2 ** (2 * W) - 2 ** W * cnt) % 2 ** (2 * W)               # makes the heap ≡ a·b + 2^(2W)
    for k in range(2 * W):
        if K >> k & 1:
            cols[k].append(Const(1, Bool()))
    heap = Fold(step, IRComposite(cols), schedule(len(c) for c in cols))
    p = net.output(SInt(2 * W), "p")
    p <<= heap[:, 0] + heap[:, 1]
    return net
