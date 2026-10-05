"""Candidate: Spire's `FpMulSN(5, 10, subnormals=True)` with the 11×11 significand product computed by a structured
compressor tree — a `Fold` of 3:2 compressions over the partial-product bit-heap (the `design-db-structured-fold`
recipe). The heap's leaves are the raw fraction bits `a[i]`, `b[j]` and the hidden bits `hA`, `hB` ("exponent field
non-zero"), so every leaf is a function of the input ports alone. Everything else is `FpMulSN.elaborate`.
`build()` returns the Netlist."""
from spire.arithmetic.floating_point.float_mult_sn import FpMulSN
from spire.design_db.lean.structured import Fold, IRComposite, apply_at, cons, head, tail
from spire.expr import cat


def schedule(heights):
    """Greedy: 3:2-compress the first column with ≥ 3 bits until every column has ≤ 2."""
    h, sched = list(heights), []
    while any(x >= 3 for x in h):
        k = next(i for i, x in enumerate(h) if x >= 3)
        sched.append(k); h[k] -= 2; h[k + 1] += 1
    return sched


def compress(region):
    """One 3:2 compression of the region's column 0; the carry goes to column 1."""
    c0, rest = head(region), tail(region)
    x, c0 = head(c0), tail(c0)
    y, c0 = head(c0), tail(c0)
    z, c0 = head(c0), tail(c0)
    s, carry = x ^ y ^ z, (x & y) | (z & (x ^ y))
    return cons(cons(s, c0), cons(cons(carry, head(rest)), tail(rest)))


def step(H, k):
    return apply_at(H, k, compress)


class FpMulSNTree(FpMulSN):
    """`FpMulSN` (gradual underflow) whose significand multiplier is a compressor tree over the operand bits."""

    def __init__(self, EW: int, FW: int) -> None:
        super().__init__(EW, FW, subnormals=True)

    def _hidden_bit(self, x):
        """1 when the exponent field is non-zero (the hidden significand bit), from the raw exponent bits."""
        h = x[self.FW]
        for k in range(1, self.EW):
            h = h | x[self.FW + k]
        return h

    def _tree_product(self, a, b):
        """The significands' product as a bit-heap: column k holds every xa[i] & xb[j] with i + j == k, j ascending
        (= BitHeap.ppHeap); 2(FW+1) columns, the top one empty, so the two remaining rows are exactly the product width."""
        n = self.FW + 1
        xa = [a[i] for i in range(self.FW)] + [self._hidden_bit(a)]
        xb = [b[j] for j in range(self.FW)] + [self._hidden_bit(b)]
        cols = [[xa[i] & xb[j] for j in range(n) for i in range(n) if i + j == k] for k in range(2 * n)]
        heap = Fold(step, IRComposite(cols), schedule(len(c) for c in cols))
        return (heap[:, 0] + heap[:, 1])[0:2 * n]

    def elaborate(self) -> None:
        a, b, y = self.io.a, self.io.b, self.io.y
        sA, sB, eA, eB, fA, fB = self._extract_fields(a, b)
        cls = self._classify_operands(eA, eB, fA, fB)
        sY = sA ^ sB
        _mA, _mB, eA_eff, eB_eff = self._effective_operands(eA, eB, fA, fB, cls["is_eA_zero"], cls["is_eB_zero"])
        prod = self._tree_product(a, b)
        lz = self._leading_zero_count(prod)
        mant_post, frac_norm, carry = self._normalize_and_round(prod, lz)
        exp_field_norm, underflow, overflow, exp_sum = self._exponent_path(eA_eff, eB_eff, carry, lz)
        total_shift = (self.BIAS + self.FW + 1) - exp_sum
        exp_field_sub, frac_field_sub = self._subnormal_rounding_direct(prod, total_shift)
        sign_field, exp_field, frac_field = self._pack_result(
            sY, exp_field_norm, frac_norm, is_nan_in=cls["is_nan_in"], is_inf_in=cls["is_inf_in"],
            is_zero_in=cls["is_zero_in"], underflow=underflow, overflow=overflow, exp_field_sub=exp_field_sub,
            frac_field_sub=frac_field_sub)
        y <<= cat(frac_field, exp_field, sign_field)


def build():
    return FpMulSNTree(5, 10).to_netlist("fp16_sn", with_clock=False, with_reset=False)
