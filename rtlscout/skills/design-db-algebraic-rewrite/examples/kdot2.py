"""Two-term dot product d = a0*b + a1*b with Karatsuba multipliers that SHARE the multiplicand's split:
   bH, bL and the sum bH+bL are computed once and feed both products."""
from spire.expr import UInt
from spire.ir import SpireIR


def build() -> SpireIR:
    ir = SpireIR("kdot2", with_clock=False, with_reset=False)
    a0, a1, b = ir.input(UInt(4), "a0"), ir.input(UInt(4), "a1"), ir.input(UInt(4), "b")
    bH, bL = b[2:4], b[0:2]
    sb = bH + bL                                   # shared across both multipliers

    def kara(a):
        aH, aL = a[2:4], a[0:2]
        z0, z2 = aL * bL, aH * bH
        t = (aH + aL) * sb - z2 - z0
        return (z2 << 4) + (t << 2) + z0

    d = ir.output(UInt(9), "d")
    d <<= kara(a0) + kara(a1)
    return ir
