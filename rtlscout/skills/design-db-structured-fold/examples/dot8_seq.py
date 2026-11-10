"""A fold in a design with registers: an 8-element signed dot product (4-bit elements, result mod 2^11) of a selected
X word with a W word, all held in registers, as one fused Baugh-Wooley heap; the sum is registered in `acc`. The
fold's leaves are bits of register-select logic (`x`), and the fold sits in a register's next-state logic."""
from spire import Bool, Component, IORecord, Input, Output, UInt
from spire.expr import Const, Register, mux
from spire.design_db.lean.structured import Fold, IRComposite, append, apply_at, cons, head, tail

N_EL, W_EL = 8, 4


def schedule(heights):
    h, sched = list(heights), []
    while any(x >= 3 for x in h):
        k = next(i for i, x in enumerate(h) if x >= 3)
        sched.append(k); h[k] -= 2
        if k + 1 < len(h):
            h[k + 1] += 1
        else:
            h.append(1)
    return sched


def compress(region):                 # the skill's 3:2 step (BitHeap.compress32)
    c0, rest = head(region), tail(region)
    x, c0 = head(c0), tail(c0)
    y, c0 = head(c0), tail(c0)
    z, c0 = head(c0), tail(c0)
    s, carry = x ^ y ^ z, (x & y) | (z & (x ^ y))
    return cons(append(c0, cons(s, [])), cons(append(head(rest), cons(carry, [])), tail(rest)))   # FIFO


def step(H, k):
    return apply_at(H, k, compress)


def dot(xs, ws):
    """The Baugh-Wooley heaps of the 8 products, fused column by column in the order of BitHeap.bwHeap / hadd, plus
    the correction bits 2^7 and 2^10 (8 * 112 + 128 + 1024 = 2^11)."""
    n = W_EL - 1
    cols = [[] for _ in range(11)]
    for a, b in zip(xs, ws):
        pc = [[] for _ in range(2 * n + 1)]
        for k in range(2 * n - 1):
            pc[k] = [a[i] & b[j] for j in range(n) for i in range(n) if i + j == k]
        for i in range(n):
            pc[n + i].append(~(a[i] & b[n]))
        for j in range(n):
            pc[n + j].append(~(a[n] & b[j]))
        pc[2 * n].append(a[n] & b[n])
        for k in range(2 * n + 1):
            cols[k].extend(pc[k])
    cols[7].append(Const(1, Bool()))
    cols[10].append(Const(1, Bool()))
    heap = Fold(step, IRComposite(cols), schedule(len(c) for c in cols))
    return heap[:, 0] + heap[:, 1]


class Dot8Seq(Component):
    def __init__(self):
        self.io = IORecord(ld_x0=Input(UInt(1)), ld_x1=Input(UInt(1)), ld_w=Input(UInt(1)), pick=Input(UInt(1)),
                           data=Input(UInt(32)), y=Output(UInt(11)))
        self.elaborate()

    def elaborate(self):
        io = self.io
        xb0, xb1, wb = (Register(UInt(32), init=0, name=n) for n in ("xb0", "xb1", "wb"))
        sel = Register(UInt(1), init=0, name="sel")
        acc = Register(UInt(11), init=0, name="acc")
        xb0 <<= mux(io.ld_x0, io.data, xb0)
        xb1 <<= mux(io.ld_x1, io.data, xb1)
        wb <<= mux(io.ld_w, io.data, wb)
        sel <<= io.pick
        x = mux(sel, xb1, xb0)                                     # the selected X word: shared by all leaves
        acc <<= dot([x[4 * l:4 * l + 4] for l in range(N_EL)], [wb[4 * l:4 * l + 4] for l in range(N_EL)])
        io.y <<= acc


def build():
    return Dot8Seq().to_netlist("dot8_seq", with_clock=True, with_reset=True)
