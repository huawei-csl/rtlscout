"""4-bit Kogge-Stone adder: a `Fold` over the strides [1, 2] whose step is one parallel-prefix level —
   position i combines with position i−s (positions < s are kept). After log₂ n levels position i holds the
   prefix (G, P) over bits 0..i, so c_{i+1} = G_i. Sum bits s_i = p_i ⊕ c_i, carry-out = G_3."""
from spire.expr import UInt
from spire.ir import Netlist
from spire.design_db.lean.structured import Fold, IRComposite, append, cons, drop, head, tail, take, zip_with

W = 4


def comb(hi, lo):                      # (g, p) ∘ (g', p') = (g ∨ p∧g', p∧p')  — hi is the more significant
    g, p, g2, p2 = head(hi), head(tail(hi)), head(lo), head(tail(lo))
    return cons(g | (p & g2), cons(p & p2, []))


def level(acc, s):                     # one Kogge-Stone level with stride s
    return append(take(s, acc), zip_with(comb, drop(s, acc), acc))


def build() -> Netlist:
    net = Netlist("ks4", with_clock=False, with_reset=False)
    a, b = net.input(UInt(W), "a"), net.input(UInt(W), "b")
    gp = IRComposite([[a[i] & b[i], a[i] ^ b[i]] for i in range(W)])
    G = Fold(level, gp, [1, 2])                                   # prefix (G_i, P_i) for every i
    s = net.output(UInt(W + 1), "s")
    s <<= IRComposite([a[0] ^ b[0]] + [(a[k] ^ b[k]) ^ G[k - 1, 0] for k in range(1, W)] + [G[W - 1, 0]])
    return net
