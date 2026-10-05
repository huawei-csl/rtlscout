/- The FTZ datapath view equals the FTZ specification on the actual DAZ product: the `Nat`-level half of the
   golden proof (the other half, circuit = datapath view, is one `bv_decide`). One lemma per datapath stage. -/
import Fp16Bv
import Fp16Lemmas
namespace Fp16

theorem expo_lt (x : BitVec 16) : expo x < 2 ^ 5 := (x.extractLsb' 10 5).isLt
theorem frac_lt (x : BitVec 16) : frac x < 2 ^ 10 := (x.extractLsb' 0 10).isLt

theorem e_eq (x : BitVec 16) (n : Nat) (h : n < 2 ^ 5) : (x.extractLsb' 10 5 = BitVec.ofNat 5 n) ↔ expo x = n := by
  rw [eq_ofNat_iff, Nat.mod_eq_of_lt h]; exact Iff.rfl

theorem f_eq (x : BitVec 16) (n : Nat) (h : n < 2 ^ 10) : (x.extractLsb' 0 10 = BitVec.ofNat 10 n) ↔ frac x = n := by
  rw [eq_ofNat_iff, Nat.mod_eq_of_lt h]; exact Iff.rfl

/-- `roundMagFtz` of the product of two normal significands (`p ∈ [2^20, 2^22)`) scaled by `2^E0`, in the
    datapath's terms: `hi` is the leading bit of `p`, `mr` the significand rounded at `10 + hi` positions, `c` its
    carry into bit 11; `E0 + hi + c` is the biased result exponent + 15. -/
theorem roundMagFtz_normal (p E0 hi mr c : Nat) (h1 : 2 ^ 20 ≤ p) (h2 : p < 2 ^ 22)
    (hhi : hi = if 2 ^ 21 ≤ p then 1 else 0) (hmr : mr = roundNE p (10 + hi))
    (hc : c = if mr = 2 ^ 11 then 1 else 0) :
    roundMagFtz (p * 2 ^ E0) 50 =
      if E0 + hi + c ≤ 15 then (0, 0) else if 45 < E0 + hi + c then (31, 0)
      else (E0 + hi + c - 15, mr % 2 ^ 10) := by
  have hp : p ≠ 0 := by omega
  have hL : Nat.log2 p = 20 + hi := by
    rw [Nat.log2_eq_iff hp]; subst hhi; split <;> omega
  have hN : ¬ (p * 2 ^ E0 = 0) := Nat.mul_ne_zero hp (Nat.ne_of_gt (Nat.two_pow_pos E0))
  have hR : roundNE (p * 2 ^ E0 * 2 ^ 10) (20 + hi + E0) = mr := by
    rw [Nat.mul_assoc, ← Nat.pow_add, roundNE_mul_pow p (E0 + 10) (20 + hi + E0) (by omega), hmr]
    congr 1; omega
  unfold roundMagFtz
  simp only [hN, ↓reduceIte, log2_mul_pow p E0 hp, hL, hR, ← hc]
  clear hR hN hL hmr hhi hc hp h1 h2
  repeat' split
  all_goals (try simp only [Prod.mk.injEq, and_true, true_and])
  all_goals omega

namespace Ftz

theorem hi_eq (p : Nat) (hp : p < 2 ^ 22) : hi (BitVec.ofNat 22 p) = decide (2 ^ 21 ≤ p) := by
  rw [hi, BitVec.msb_eq_decide, BitVec.toNat_ofNat, Nat.mod_eq_of_lt hp]

/-- The rounded significand is `roundNE` of the product at `10 + hi` positions. -/
theorem mr_toNat (p : Nat) (hp : p < 2 ^ 22) :
    (mr (BitVec.ofNat 22 p)).toNat = roundNE p (10 + if 2 ^ 21 ≤ p then 1 else 0) := by
  by_cases h : 2 ^ 21 ≤ p
  · rw [show (10 + if 2 ^ 21 ≤ p then 1 else 0) = 10 + 1 by simp [h], roundNE_succ]
    simp only [mr, mant, guard, sticky, hi_eq p hp, decide_eq_true_eq, h, ↓reduceIte, BitVec.toNat_add,
      BitVec.toNat_setWidth, toNat_bit12, toNat_extractLsb', getLsbD_eq_decide, bne_eq_decide, BitVec.toNat_ofNat,
      Nat.mod_eq_of_lt hp]
    split <;> split <;> simp only [Bool.and_eq_true, Bool.or_eq_true, decide_eq_true_eq] at * <;> omega
  · rw [show (10 + if 2 ^ 21 ≤ p then 1 else 0) = 9 + 1 by simp [h], roundNE_succ]
    simp only [mr, mant, guard, sticky, hi_eq p hp, decide_eq_true_eq, h, ↓reduceIte, BitVec.toNat_add,
      BitVec.toNat_setWidth, toNat_bit12, toNat_extractLsb', getLsbD_eq_decide, bne_eq_decide, BitVec.toNat_ofNat,
      Nat.mod_eq_of_lt hp]
    split <;> split <;> simp only [Bool.and_eq_true, Bool.or_eq_true, decide_eq_true_eq] at * <;> omega

theorem mr_le (p : Nat) (hp : p < 2 ^ 22) : (mr (BitVec.ofNat 22 p)).toNat ≤ 2 ^ 11 := by
  rw [mr_toNat p hp]
  by_cases h : 2 ^ 21 ≤ p <;> simp only [h, ↓reduceIte, roundNE] <;> split <;> omega

theorem carry_eq (p : Nat) (hp : p < 2 ^ 22) :
    carry (BitVec.ofNat 22 p) = decide ((mr (BitVec.ofNat 22 p)).toNat = 2 ^ 11) := by
  rw [carry, BitVec.msb_eq_decide, show (2 : Nat) ^ (12 - 1) = 2 ^ 11 from rfl]
  have := mr_le p hp
  exact decide_eq_decide.mpr ⟨fun h => by omega, fun h => by omega⟩

/-- The fraction field is the rounded significand without its leading bit. -/
theorem fracF_toNat (p : Nat) (hp : p < 2 ^ 22) :
    (fracF (BitVec.ofNat 22 p)).toNat = (mr (BitVec.ofNat 22 p)).toNat % 2 ^ 10 := by
  rw [fracF, carry_eq p hp]
  have := mr_le p hp
  split
  · rename_i h; rw [decide_eq_true_eq] at h; rw [toNat_extractLsb', h]
  · rw [toNat_extractLsb']; omega

theorem expE_toNat (p : Nat) (hp : p < 2 ^ 22) (a b : BitVec 16) :
    (expE a b (BitVec.ofNat 22 p)).toNat
      = expo a + expo b + (if 2 ^ 21 ≤ p then 1 else 0)
        + (if (mr (BitVec.ofNat 22 p)).toNat = 2 ^ 11 then 1 else 0) := by
  have ha := expo_lt a; have hb := expo_lt b
  rw [expE, hi_eq p hp, carry_eq p hp]
  simp only [BitVec.toNat_add, BitVec.toNat_setWidth, decide_eq_true_eq, toNat_bit8, BitVec.toNat_ofNat]
  unfold expo at *
  split <;> split <;> omega

end Ftz

/-- The datapath view on the DAZ product is the FTZ specification. -/
theorem ftz_eq (a b : BitVec 16) : mulBvFtz a b (BitVec.ofNat 22 (sigDaz a * sigDaz b)) = fp16MulFtz a b := by
  have ha := expo_lt a; have hb := expo_lt b; have hfa := frac_lt a; have hfb := frac_lt b
  unfold mulBvFtz fp16MulFtz
  simp only [e_eq _ 31 (by decide), e_eq _ 0 (by decide), f_eq _ 0 (by decide), ne_eq, isNaN, isInf, isZeroDaz, sign]
  by_cases hnan : (expo a = 31 ∧ ¬frac a = 0) ∨ (expo b = 31 ∧ ¬frac b = 0) ∨ ((expo a = 31 ∧ frac a = 0) ∧ expo b = 0)
      ∨ (expo a = 0 ∧ (expo b = 31 ∧ frac b = 0))
  · simp only [hnan, ↓reduceIte]
  simp only [hnan, ↓reduceIte]
  by_cases hinf : (expo a = 31 ∧ frac a = 0) ∨ (expo b = 31 ∧ frac b = 0)
  · simp only [hinf, true_or, ↓reduceIte]; rfl
  simp only [hinf, false_or, ↓reduceIte]
  by_cases hz : expo a = 0 ∨ expo b = 0
  · -- a zero operand (DAZ): the product is 0 and so is the result
    have hp0 : sigDaz a * sigDaz b = 0 := by
      unfold sigDaz; rcases hz with h | h <;> simp [h]
    rw [hp0]
    have hr0 : roundMagFtz (0 * 2 ^ (expo a + expo b)) 50 = (0, 0) := by rw [Nat.zero_mul]; rfl
    rw [hr0]
    have hE := Ftz.expE_toNat 0 (by decide) a b
    have h45 : ¬ (45#8 < Ftz.expE a b (BitVec.ofNat 22 0)) := by
      simp only [BitVec.lt_def, hE, BitVec.toNat_ofNat]; split <;> split <;> omega
    rw [if_neg h45, if_pos (by rcases hz with h | h; exact Or.inl h; exact Or.inr (Or.inl h))]
    rfl
  · -- two normal operands: the product is in [2^20, 2^22)
    have hza : ¬ expo a = 0 := fun h => hz (Or.inl h)
    have hzb : ¬ expo b = 0 := fun h => hz (Or.inr h)
    simp only [hza, hzb, false_or]
    have hsa : 2 ^ 10 ≤ sigDaz a ∧ sigDaz a < 2 ^ 11 := by unfold sigDaz; rw [if_neg hza]; omega
    have hsb : 2 ^ 10 ≤ sigDaz b ∧ sigDaz b < 2 ^ 11 := by unfold sigDaz; rw [if_neg hzb]; omega
    generalize sigDaz a = sA at *
    generalize sigDaz b = sB at *
    have hp1 : 2 ^ 20 ≤ sA * sB := by have := Nat.mul_le_mul hsa.1 hsb.1; omega
    have hp2 : sA * sB < 2 ^ 22 := by
      have := Nat.mul_le_mul (show sA ≤ 2047 by omega) (show sB ≤ 2047 by omega); omega
    generalize hp : sA * sB = p at *
    rw [roundMagFtz_normal p (expo a + expo b) _ _ _ hp1 hp2 rfl rfl rfl]
    have hmr := Ftz.mr_toNat p hp2
    have hfr := Ftz.fracF_toNat p hp2
    have hE := Ftz.expE_toNat p hp2 a b
    rw [← hmr]
    generalize hhi : (if 2 ^ 21 ≤ p then 1 else 0) = hi at *
    generalize hc : (if (Ftz.mr (BitVec.ofNat 22 p)).toNat = 2 ^ 11 then 1 else 0) = c at *
    have hhi1 : hi ≤ 1 := by subst hhi; split <;> omega
    have hc1 : c ≤ 1 := by subst hc; split <;> omega
    simp only [BitVec.lt_def, BitVec.le_def, hE, BitVec.toNat_ofNat, Nat.reducePow, Nat.reduceMod]
    by_cases h15 : expo a + expo b + hi + c ≤ 15
    · have h45 : ¬ 45 < expo a + expo b + hi + c := by omega
      simp only [h15, h45, ↓reduceIte]; rfl
    by_cases h45 : 45 < expo a + expo b + hi + c
    · simp only [h15, h45, ↓reduceIte]; rfl
    simp only [h15, h45, ↓reduceIte]
    unfold pack
    congr 1
    · congr 1
      rw [eq_ofNat_iff]
      simp only [toNat_extractLsb', BitVec.toNat_sub, hE, BitVec.toNat_ofNat]
      omega
    · rw [eq_ofNat_iff, hfr]
      omega

end Fp16
