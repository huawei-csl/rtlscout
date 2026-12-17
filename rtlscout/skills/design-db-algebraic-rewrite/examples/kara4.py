"""Karatsuba 4x4 unsigned multiplier: three 2x2 sub-products instead of four.
   a = aH*4 + aL, b = bH*4 + bL:  a*b = z2*16 + (z1 - z2 - z0)*4 + z0,
   z0 = aL*bL, z2 = aH*bH, z1 = (aH+aL)*(bH+bL). Widths grow so nothing overflows; the output truncates to 8."""
from spire.expr import UInt
from spire.ir import Netlist


def build() -> Netlist:
    net = Netlist("kara4", with_clock=False, with_reset=False)
    a, b = net.input(UInt(4), "a"), net.input(UInt(4), "b")
    aH, aL, bH, bL = a[2:4], a[0:2], b[2:4], b[0:2]
    z0 = aL * bL                       # 4 bits (≤ 9)
    z2 = aH * bH                       # 4 bits (≤ 9)
    z1 = (aH + aL) * (bH + bL)         # 3+3 → 6 bits (≤ 36)
    t = z1 - z2 - z0                   # exact: z1 ≥ z2 + z0
    p = net.output(UInt(8), "p")
    p <<= (z2 << 4) + (t << 2) + z0
    return net
