"""Spec-validation vectors as Lean lists: (a, b, y) with y from numpy float16 (canonical qNaN) for the IEEE spec
and from the FpMul simulator for the DAZ/FTZ spec."""
import numpy as np
from spire.simulator import Simulator
from spire.arithmetic.floating_point.float_mult import FpMul
from spire.arithmetic.floating_point.float_mult_sn import FpMulSN

def np_mul(a, b):
    with np.errstate(all="ignore"):
        fa = np.array([a], dtype=np.uint16).view(np.float16); fb = np.array([b], dtype=np.uint16).view(np.float16)
        return int((fa * fb).view(np.uint16)[0])

def canon(y):
    return 0x7E00 if ((y >> 10) & 31) == 31 and (y & 1023) != 0 else y

vals = [0x0000, 0x8000, 0x0001, 0x8001, 0x03FF, 0x83FF, 0x0400, 0x8400, 0x3C00, 0xBC00, 0x7BFF, 0xFBFF,
        0x7C00, 0xFC00, 0x7C01, 0x7E00, 0xFE00, 0x7FFF, 0x0200, 0x3BFF, 0x4000, 0x0401, 0x3C01, 0x4001, 0x0002]
rng = np.random.default_rng(7)
# bias the random set toward the interesting regions: small exponents (subnormal results) and large (overflow)
def rnd(n, lo, hi):
    s = rng.integers(0, 2, n); e = rng.integers(lo, hi, n); f = rng.integers(0, 1024, n)
    return ((s << 15) | (e << 10) | f).tolist()
pairs = [(a, b) for a in vals for b in vals]
pairs += list(zip(rnd(1500, 0, 32), rnd(1500, 0, 32)))
pairs += list(zip(rnd(1500, 0, 16), rnd(1500, 0, 16)))       # many subnormal results
pairs += list(zip(rnd(600, 14, 31), rnd(600, 14, 31)))       # around overflow
pairs += list(zip(rnd(400, 0, 1), rnd(400, 0, 32)))          # subnormal inputs

def sim_vecs(comp):
    sim = Simulator(comp.to_module("m", with_clock=False, with_reset=False)); out = []
    for a, b in pairs:
        sim.set(comp.io.a, a); sim.set(comp.io.b, b); sim.eval(); out.append(sim.get(comp.io.y))
    return out

y_ftz = sim_vecs(FpMul(5, 10))
y_sn = sim_vecs(FpMulSN(5, 10, subnormals=True))
y_np = [canon(np_mul(a, b)) for a, b in pairs]
assert y_sn == y_np, "SN unit disagrees with numpy on the validation set"

def lean_list(name, ys):
    rows = ",\n".join(f"  ({a}, {b}, {y})" for (a, b), y in zip(pairs, ys))
    return f"def {name} : List (Nat × Nat × Nat) := [\n{rows}]\n"
open("Vectors.lean", "w").write("-- validation vectors (a, b, y): y_ieee from numpy float16 (canonical qNaN), y_ftz from FpMul(5,10)\n"
                                       + lean_list("vecsIeee", y_np) + "\n" + lean_list("vecsFtz", y_ftz))
print(len(pairs), "vectors written")
