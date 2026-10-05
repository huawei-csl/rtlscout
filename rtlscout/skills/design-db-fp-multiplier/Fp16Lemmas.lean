/- Generic facts for proving a floating-point datapath equal to the `Fp16` specification: round-to-nearest-even
   under scaling, `log2` of a scaled value, the guard/sticky/lsb form of rounding, and `toNat` readbacks of the
   `BitVec` operations the datapath views use. Design-agnostic. -/
import Fp16
import SpireSemantics
namespace Fp16

theorem roundNE_zero (n : Nat) : roundNE n 0 = n := by
  simp [roundNE, Nat.mod_one]

/-- Scaling the argument by `2^a` drops `a` rounding positions. -/
theorem roundNE_mul_pow (n a k : Nat) (h : a ≤ k) : roundNE (n * 2 ^ a) k = roundNE n (k - a) := by
  have hk : 2 ^ k = 2 ^ a * 2 ^ (k - a) := by rw [← Nat.pow_add, Nat.add_sub_cancel' h]
  have ha : 0 < 2 ^ a := Nat.two_pow_pos a
  simp only [roundNE, hk, Nat.mul_comm n (2 ^ a), Nat.mul_div_mul_left _ _ ha, Nat.mul_mod_mul_left]
  have e1 : 2 ^ a * 2 ^ (k - a) < 2 * (2 ^ a * (n % 2 ^ (k - a))) ↔ 2 ^ (k - a) < 2 * (n % 2 ^ (k - a)) := by
    rw [Nat.mul_left_comm 2 (2 ^ a)]; exact Nat.mul_lt_mul_left ha
  have e2 : 2 ^ a * 2 ^ (k - a) = 2 * (2 ^ a * (n % 2 ^ (k - a))) ↔ 2 ^ (k - a) = 2 * (n % 2 ^ (k - a)) := by
    rw [Nat.mul_left_comm 2 (2 ^ a)]; exact Nat.mul_left_cancel_iff ha
  simp only [e1, e2]

theorem log2_mul_pow (n k : Nat) (h : n ≠ 0) : Nat.log2 (n * 2 ^ k) = Nat.log2 n + k := by
  have hn : n * 2 ^ k ≠ 0 := Nat.mul_ne_zero h (Nat.ne_of_gt (Nat.two_pow_pos k))
  rw [Nat.log2_eq_iff hn]
  have h1 := Nat.log2_self_le h
  have h2 := @Nat.lt_log2_self n
  constructor
  · rw [Nat.pow_add]; exact Nat.mul_le_mul_right _ h1
  · rw [Nat.add_right_comm, Nat.pow_add]; exact Nat.mul_lt_mul_of_pos_right h2 (Nat.two_pow_pos k)

/-- Rounding at `k + 1` positions in the hardware's terms: truncate, then round up when the guard bit is set
    and either a lower bit is set (sticky) or the kept lsb is 1 (tie to even). -/
theorem roundNE_succ (n k : Nat) :
    roundNE n (k + 1) = n / 2 ^ (k + 1)
      + (if n / 2 ^ k % 2 = 1 ∧ (n % 2 ^ k ≠ 0 ∨ n / 2 ^ (k + 1) % 2 = 1) then 1 else 0) := by
  obtain ⟨m, hm⟩ : ∃ m, m = 2 ^ k := ⟨_, rfl⟩
  have hpos : 0 < m := hm ▸ Nat.two_pow_pos k
  have h2 : 2 ^ (k + 1) = m * 2 := by rw [Nat.pow_succ, hm]
  have hd : n / (m * 2) = n / m / 2 := (Nat.div_div_eq_div_mul n m 2).symm
  have hr : n % (m * 2) = n % m + m * (n / m % 2) := Nat.mod_mul
  have hs : n % m < m := Nat.mod_lt _ hpos
  simp only [roundNE, h2, ← hm, hd, hr]
  clear hm h2 hd hr
  rcases Nat.mod_two_eq_zero_or_one (n / m) with ht | ht
  · rw [ht, Nat.mul_zero, Nat.add_zero, if_neg (by omega), if_neg (by omega), Nat.add_zero]
  · rw [ht, Nat.mul_one]
    by_cases hs0 : n % m = 0
    · rw [hs0, Nat.zero_add]
      by_cases hq : n / m / 2 % 2 = 1
      · rw [if_pos (by omega), if_pos (by omega)]
      · rw [if_neg (by omega), if_neg (by omega), Nat.add_zero]
    · rw [if_pos (by omega), if_pos (by omega)]

-- `toNat` readbacks of the BitVec operations in the datapath views
theorem toNat_extractLsb' {n : Nat} (s l : Nat) (x : BitVec n) :
    (x.extractLsb' s l).toNat = x.toNat / 2 ^ s % 2 ^ l := by
  simp only [BitVec.extractLsb', BitVec.toNat_ofNat, Nat.shiftRight_eq_div_pow]

theorem getLsbD_eq_decide {n : Nat} (x : BitVec n) (i : Nat) : x.getLsbD i = decide (x.toNat / 2 ^ i % 2 = 1) := by
  rw [BitVec.getLsbD, Nat.testBit_eq_decide_div_mod_eq]

theorem extractLsb'_eq_zero_iff {n : Nat} (s l : Nat) (x : BitVec n) :
    x.extractLsb' s l = 0#l ↔ x.toNat / 2 ^ s % 2 ^ l = 0 := by
  rw [BitVec.toNat_eq, toNat_extractLsb', BitVec.toNat_ofNat, Nat.zero_mod]

theorem bne_eq_decide {n : Nat} (x y : BitVec n) : (x != y) = decide (x.toNat ≠ y.toNat) := by
  rw [Bool.eq_iff_iff, bne_iff_ne, decide_eq_true_eq, ne_eq, ne_eq, BitVec.toNat_eq]

theorem toNat_bit5 (c : Prop) [Decidable c] : (if c then 1#5 else 0#5).toNat = if c then 1 else 0 := by
  split <;> rfl
theorem toNat_bit8 (c : Prop) [Decidable c] : (if c then 1#8 else 0#8).toNat = if c then 1 else 0 := by
  split <;> rfl
theorem toNat_bit11 (c : Prop) [Decidable c] : (if c then 1#11 else 0#11).toNat = if c then 1 else 0 := by
  split <;> rfl
theorem toNat_bit12 (c : Prop) [Decidable c] : (if c then 1#12 else 0#12).toNat = if c then 1 else 0 := by
  split <;> rfl

theorem toNat_mulUU {wa wb : Nat} (wo : Nat) (x : BitVec wa) (y : BitVec wb)
    (hx : x.toNat < 2 ^ wo) (hy : y.toNat < 2 ^ wo) :
    (SpireSemantics.mulUU wo x y).toNat = x.toNat * y.toNat % 2 ^ wo := by
  simp only [SpireSemantics.mulUU, BitVec.toNat_mul, BitVec.toNat_setWidth, Nat.mod_eq_of_lt hx, Nat.mod_eq_of_lt hy]

theorem eq_ofNat_iff {n : Nat} (x : BitVec n) (k : Nat) : x = BitVec.ofNat n k ↔ x.toNat = k % 2 ^ n := by
  rw [BitVec.toNat_eq, BitVec.toNat_ofNat]

end Fp16
