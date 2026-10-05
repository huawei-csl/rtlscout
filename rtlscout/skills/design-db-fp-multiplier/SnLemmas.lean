/- Facts for the subnormal-aware datapath: the leading-zero count as a scan, a rounding that carried into a power of
   two carries the same way one position further up, and the low-bit sticky mask read back as a modulus. -/
import Fp16Bv
import Fp16Lemmas
namespace Fp16

/-- `lzc` as a scan over the bit index: `clzFrom P k` inspects bits `k-1 … 0`. -/
def clzFrom (P : BitVec 22) : Nat → BitVec 5
  | 0 => 0#5
  | k + 1 => if P.getLsbD k then BitVec.ofNat 5 (21 - k) else clzFrom P k

theorem lzc_eq_clzFrom (P : BitVec 22) : lzc P = clzFrom P 22 := rfl

/-- Below `2^k` (and nonzero) the scan from bit `k-1` finds the leading one: `21 - log2 p`. -/
theorem clzFrom_toNat (p : Nat) (hp : p < 2 ^ 22) (hp0 : p ≠ 0) :
    ∀ k, p < 2 ^ k → (clzFrom (BitVec.ofNat 22 p) k).toNat = 21 - Nat.log2 p := by
  intro k
  induction k with
  | zero => intro h; omega
  | succ k ih =>
    intro h
    have hk : 0 < 2 ^ k := Nat.two_pow_pos k
    have hq : p / 2 ^ k < 2 := (Nat.div_lt_iff_lt_mul hk).mpr (by rw [Nat.mul_comm, ← Nat.pow_succ]; exact h)
    simp only [clzFrom, getLsbD_eq_decide, BitVec.toNat_ofNat, Nat.mod_eq_of_lt hp, decide_eq_true_eq]
    split
    · rename_i hb
      have hL : Nat.log2 p = k := by
        rw [Nat.log2_eq_iff hp0]
        refine ⟨?_, h⟩
        have h1 : 1 ≤ p / 2 ^ k := by generalize p / 2 ^ k = q at hb; omega
        calc 2 ^ k = 1 * 2 ^ k := (Nat.one_mul _).symm
          _ ≤ p / 2 ^ k * 2 ^ k := Nat.mul_le_mul_right _ h1
          _ ≤ p := Nat.div_mul_le_self p (2 ^ k)
      rw [hL]; exact Nat.mod_eq_of_lt (by omega)
    · rename_i hb
      have h0 : p / 2 ^ k = 0 := by generalize p / 2 ^ k = q at hb hq; omega
      exact ih (Nat.lt_of_div_eq_zero hk h0)

theorem lzc_toNat (p : Nat) (hp : p < 2 ^ 22) (hp0 : p ≠ 0) : (lzc (BitVec.ofNat 22 p)).toNat = 21 - Nat.log2 p := by
  rw [lzc_eq_clzFrom]; exact clzFrom_toNat p hp hp0 22 hp

/-- A rounding that carried into `2^(m+1)` carries into `2^m` one position further up (no tie is possible). -/
theorem roundNE_succ_of_eq_pow (n k m : Nat) (h : roundNE n k = 2 ^ (m + 1)) : roundNE n (k + 1) = 2 ^ m := by
  obtain ⟨M, hM⟩ : ∃ M, M = 2 ^ k := ⟨_, rfl⟩
  have hpos : 0 < M := hM ▸ Nat.two_pow_pos k
  have h2 : 2 ^ (k + 1) = M * 2 := by rw [Nat.pow_succ, hM]
  have hd : n / (M * 2) = n / M / 2 := (Nat.div_div_eq_div_mul n M 2).symm
  have hr : n % (M * 2) = n % M + M * (n / M % 2) := Nat.mod_mul
  have hs : n % M < M := Nat.mod_lt _ hpos
  have hT : 2 ^ (m + 1) = 2 ^ m * 2 := by rw [Nat.pow_succ]
  simp only [roundNE, h2, ← hM, hd, hr] at h ⊢
  rw [hT] at h
  generalize 2 ^ m = T at *
  clear hM h2 hd hr hT
  rcases Nat.mod_two_eq_zero_or_one (n / M) with ht | ht
  · rw [ht] at h ⊢; simp only [Nat.mul_zero, Nat.add_zero] at h ⊢
    split at h <;> split <;> omega
  · rw [ht] at h ⊢; simp only [Nat.mul_one] at h ⊢
    split at h <;> split <;> omega

/-- The hardware's sticky mask `(1 <<< k) - 1` on a 22-bit value: `2^k - 1`, or all ones once `k ≥ 22`. -/
theorem toNat_mask (k : Nat) : ((1#22 <<< k) - 1#22).toNat = if k < 22 then 2 ^ k - 1 else 2 ^ 22 - 1 := by
  simp only [BitVec.toNat_sub, BitVec.toNat_shiftLeft, BitVec.toNat_ofNat, Nat.shiftLeft_eq, Nat.reducePow,
    Nat.reduceMod, Nat.one_mul]
  split
  · rename_i hk
    have h1 : 2 ^ k < 2 ^ 22 := Nat.pow_lt_pow_right (by decide) hk
    have h2 := Nat.two_pow_pos k
    omega
  · rename_i hk
    have h1 : 2 ^ k % 2 ^ 22 = 0 := Nat.mod_eq_zero_of_dvd (Nat.pow_dvd_pow 2 (by omega))
    omega

/-- Masking with it reads back `p % 2^k` (for `k ≥ 22` the whole value, which is already below `2^k`). -/
theorem toNat_and_mask (P : BitVec 22) (k : Nat) : (P &&& ((1#22 <<< k) - 1#22)).toNat = P.toNat % 2 ^ k := by
  rw [BitVec.toNat_and, toNat_mask]
  split
  · rw [Nat.and_two_pow_sub_one_eq_mod]
  · rename_i hk
    rw [Nat.and_two_pow_sub_one_eq_mod]
    have := P.isLt
    rw [Nat.mod_eq_of_lt this,
        Nat.mod_eq_of_lt (Nat.lt_of_lt_of_le this (Nat.pow_le_pow_right (by decide) (by omega)))]

end Fp16
