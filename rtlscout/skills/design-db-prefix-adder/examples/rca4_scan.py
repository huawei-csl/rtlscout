"""4-bit adder whose carries are a `Scan` — the prefix structure itself: c_{i+1} = g_i ∨ (p_i ∧ c_i) scanned over
the (g_i, p_i) pairs, c_0 = 0. Sum bits s_0 = p_0, s_i = p_i ⊕ c_i, carry-out = c_4."""
from spire.expr import Bool, Const, UInt
from spire.ir import Netlist
from spire.design_db.lean.structured import IRComposite, Scan, head, tail

W = 4


def carry(c, x):                       # x = [g_i, p_i]
    return head(x) | (head(tail(x)) & c)


def build() -> Netlist:
    net = Netlist("rca4", with_clock=False, with_reset=False)
    a, b = net.input(UInt(W), "a"), net.input(UInt(W), "b")
    gp = IRComposite([[a[i] & b[i], a[i] ^ b[i]] for i in range(W)])
    cs = Scan(carry, Const(0, Bool()), gp)                       # [c_0, c_1, ..., c_W]
    s = net.output(UInt(W + 1), "s")
    s <<= IRComposite([a[0] ^ b[0]] + [(a[i] ^ b[i]) ^ cs[i] for i in range(1, W)] + [cs[W]])
    return net
