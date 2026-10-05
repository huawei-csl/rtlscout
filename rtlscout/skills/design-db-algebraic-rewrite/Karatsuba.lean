/- Karatsuba: three sub-products instead of four. `c` is the split weight (`2^h`): 4 for a 4×4 split into
   2-bit halves, 16 for an 8×8 split into nibbles. Pure Nat; a design proof instantiates it after splitting
   each input into halves and finishes with `omega`. -/
namespace Karatsuba

theorem karatsuba (c aH aL bH bL : Nat) :
    (aH * c + aL) * (bH * c + bL)
      = aH * bH * (c * c) + ((aH + aL) * (bH + bL) - aH * bH - aL * bL) * c + aL * bL := by
  have e2 : (aH + aL) * (bH + bL) = aH * bH + aH * bL + aL * bH + aL * bL := by
    simp only [Nat.add_mul, Nat.mul_add]; omega
  have e3 : aH * bH + aH * bL + aL * bH + aL * bL - aH * bH - aL * bL = aH * bL + aL * bH := by omega
  rw [e2, e3, Nat.add_mul (aH * bL) (aL * bH) c]
  simp only [Nat.add_mul, Nat.mul_add]
  ac_rfl

/-- The middle term's subtraction is exact. -/
theorem karatsuba_bound (aH aL bH bL : Nat) : aH * bH + aL * bL ≤ (aH + aL) * (bH + bL) := by
  simp only [Nat.add_mul, Nat.mul_add]; omega

end Karatsuba
