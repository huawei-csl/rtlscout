/- The IEEE datapath view equals the IEEE specification on the actual product: the `Nat`-level half of the golden
   proof for the subnormal-aware multiplier. One lemma per datapath stage, then the assembly. -/
import Fp16Bv
import Fp16Lemmas
import SnLemmas
import FtzEq
namespace Fp16
namespace Sn

/-- The normalised product: `p` shifted so its leading one is bit 21, i.e. `p * 2^(21 - log2 p)`. -/
theorem norm_toNat (p L : Nat) (hp : p < 2 ^ 22) (hp0 : p ≠ 0) (hL : Nat.log2 p = L) :
    (norm (BitVec.ofNat 22 p)).toNat = p * 2 ^ (21 - L) := by
  have hL2 : p < 2 ^ (L + 1) := hL ▸ Nat.lt_log2_self
  have hL21 : L ≤ 21 := by have := (Nat.log2_lt hp0).mpr hp; omega
  rw [norm, lzc_toNat p hp hp0, hL, BitVec.toNat_shiftLeft, BitVec.toNat_ofNat, Nat.mod_eq_of_lt hp, Nat.shiftLeft_eq]
  apply Nat.mod_eq_of_lt
  calc p * 2 ^ (21 - L) < 2 ^ (L + 1) * 2 ^ (21 - L) := Nat.mul_lt_mul_of_pos_right hL2 (Nat.two_pow_pos _)
    _ = 2 ^ 22 := by rw [← Nat.pow_add]; congr 1; omega

theorem norm_bounds (p L : Nat) (hp : p < 2 ^ 22) (hp0 : p ≠ 0) (hL : Nat.log2 p = L) :
    2 ^ 21 ≤ p * 2 ^ (21 - L) ∧ p * 2 ^ (21 - L) < 2 ^ 22 := by
  have hL1 : 2 ^ L ≤ p := hL ▸ Nat.log2_self_le hp0
  have hL2 : p < 2 ^ (L + 1) := hL ▸ Nat.lt_log2_self
  have hL21 : L ≤ 21 := by have := (Nat.log2_lt hp0).mpr hp; omega
  constructor
  · calc 2 ^ 21 = 2 ^ L * 2 ^ (21 - L) := by rw [← Nat.pow_add]; congr 1; omega
      _ ≤ p * 2 ^ (21 - L) := Nat.mul_le_mul_right _ hL1
  · calc p * 2 ^ (21 - L) < 2 ^ (L + 1) * 2 ^ (21 - L) := Nat.mul_lt_mul_of_pos_right hL2 (Nat.two_pow_pos _)
      _ = 2 ^ 22 := by rw [← Nat.pow_add]; congr 1; omega

/-- The rounded significand is `roundNE` of the normalised product at 11 positions. -/
theorem mr_toNat (P : BitVec 22) (N : Nat) (hN : (norm P).toNat = N) (h : N < 2 ^ 22) :
    (mr P).toNat = roundNE N 11 := by
  have hr : roundNE N 11 = N / 2 ^ 11 + (if N / 2 ^ 10 % 2 = 1 ∧ (N % 2 ^ 10 ≠ 0 ∨ N / 2 ^ 11 % 2 = 1) then 1 else 0) :=
    roundNE_succ N 10
  rw [hr]
  simp only [mr, mant, BitVec.toNat_add, BitVec.toNat_setWidth, toNat_bit12, toNat_extractLsb', getLsbD_eq_decide,
    bne_eq_decide, BitVec.toNat_ofNat, hN]
  split <;> split <;> simp only [Bool.and_eq_true, Bool.or_eq_true, decide_eq_true_eq] at * <;> omega

theorem mr_le (P : BitVec 22) (N : Nat) (hN : (norm P).toNat = N) (h : N < 2 ^ 22) : (mr P).toNat ≤ 2 ^ 11 := by
  rw [mr_toNat P N hN h]; simp only [roundNE]; split <;> omega

theorem carry_eq (P : BitVec 22) (hle : (mr P).toNat ≤ 2 ^ 11) : carry P = decide ((mr P).toNat = 2 ^ 11) := by
  rw [carry, BitVec.msb_eq_decide, show (2 : Nat) ^ (12 - 1) = 2 ^ 11 from rfl]
  exact decide_eq_decide.mpr ⟨fun h => by omega, fun h => by omega⟩

/-- The normal fraction field is the rounded significand without its leading bit. -/
theorem fracN_toNat (P : BitVec 22) (hle : (mr P).toNat ≤ 2 ^ 11) : (fracN P).toNat = (mr P).toNat % 2 ^ 10 := by
  rw [fracN, carry_eq P hle]
  split
  · rename_i h; rw [decide_eq_true_eq] at h; rw [toNat_extractLsb', h]
  · rw [toNat_extractLsb']; omega

theorem eEff_toNat (x : BitVec 16) : (eEff x).toNat = expEff x := by
  have := expo_lt x
  unfold eEff expEff
  simp only [e_eq x 0 (by decide)]
  split
  · rfl
  · rw [BitVec.toNat_setWidth]; unfold expo at *; exact Nat.mod_eq_of_lt (by omega)

theorem expEff_lt (x : BitVec 16) : expEff x < 2 ^ 5 := by
  have := expo_lt x; unfold expEff; split <;> omega

/-- `eA' + eB' + 1 + carry`: no wrap in 8 bits. -/
theorem expE_toNat (a b : BitVec 16) (P : BitVec 22) (hle : (mr P).toNat ≤ 2 ^ 11) :
    (expE a b P).toNat = expEff a + expEff b + 1 + (if (mr P).toNat = 2 ^ 11 then 1 else 0) := by
  have hea := expEff_lt a; have heb := expEff_lt b
  rw [expE, carry_eq P hle]
  simp only [BitVec.toNat_add, eEff_toNat, toNat_bit8, decide_eq_true_eq, BitVec.toNat_ofNat]
  split <;> omega

theorem lim_toNat (p L : Nat) (hp : p < 2 ^ 22) (hp0 : p ≠ 0) (hL : Nat.log2 p = L) :
    (lim (BitVec.ofNat 22 p)).toNat = 15 + (21 - L) := by
  have hL21 : L ≤ 21 := by have := (Nat.log2_lt hp0).mpr hp; omega
  rw [lim, BitVec.toNat_add, BitVec.toNat_setWidth, lzc_toNat p hp hp0, hL, BitVec.toNat_ofNat]
  omega

/-- The subnormal shift `26 - (eA' + eB')`, when it does not wrap. -/
theorem ts_toNat (a b : BitVec 16) (h : expEff a + expEff b ≤ 26) : (ts a b).toNat = 26 - (expEff a + expEff b) := by
  have hea := expEff_lt a; have heb := expEff_lt b
  rw [ts, BitVec.toNat_sub, BitVec.toNat_add, eEff_toNat, eEff_toNat, BitVec.toNat_ofNat]
  omega

/-- The subnormal rounding: `fs` is `roundNE p t` for the shift `t = t' + 1`, when the truncated fraction fits. -/
theorem fs_toNat (a b : BitVec 16) (p t' : Nat) (hp : p < 2 ^ 22) (hts : (ts a b).toNat = t' + 1) (ht : t' + 1 < 2 ^ 8)
    (hq : p / 2 ^ (t' + 1) < 2 ^ 10) :
    (fs a b (BitVec.ofNat 22 p)).toNat = roundNE p (t' + 1) := by
  rw [roundNE_succ p t']
  have hts1 : (ts a b - 1#8).toNat = t' := by rw [BitVec.toNat_sub, hts, BitVec.toNat_ofNat]; omega
  have hq' : (q a b (BitVec.ofNat 22 p)).toNat = p / 2 ^ (t' + 1) := by
    rw [q, toNat_extractLsb', BitVec.toNat_ushiftRight, BitVec.toNat_ofNat, Nat.mod_eq_of_lt hp, hts,
      Nat.shiftRight_eq_div_pow, Nat.pow_zero, Nat.div_one]
    exact Nat.mod_eq_of_lt hq
  have hg : guardS a b (BitVec.ofNat 22 p) = decide (p / 2 ^ t' % 2 = 1) := by
    have h1 : (1#8 ≤ ts a b) = True := eq_true (by rw [BitVec.le_def, hts]; simp)
    rw [guardS, hts1, getLsbD_eq_decide, BitVec.toNat_ushiftRight, BitVec.toNat_ofNat, Nat.mod_eq_of_lt hp,
      Nat.shiftRight_eq_div_pow, Nat.pow_zero, Nat.div_one]
    simp only [h1, decide_true, Bool.true_and]
  have hs : stickyS a b (BitVec.ofNat 22 p) = decide (p % 2 ^ t' ≠ 0) := by
    rw [stickyS, hts1, bne_eq_decide, toNat_and_mask, BitVec.toNat_ofNat, Nat.mod_eq_of_lt hp]
    by_cases ht0 : t' = 0
    · subst ht0
      have h2 : (2#8 ≤ ts a b) = False := eq_false (by rw [BitVec.le_def, hts]; simp)
      simp [h2, Nat.mod_one]
    · have h2 : (2#8 ≤ ts a b) = True := eq_true (by rw [BitVec.le_def, hts]; simp; omega)
      simp [h2]
  rw [fs, hg, hs, BitVec.toNat_add, BitVec.toNat_setWidth, hq', toNat_bit11]
  simp only [Bool.and_eq_true, Bool.or_eq_true, decide_eq_true_eq, getLsbD_eq_decide, hq', Nat.pow_zero, Nat.div_one]
  generalize p / 2 ^ (t' + 1) = Q at *
  generalize p / 2 ^ t' % 2 = G at *
  generalize p % 2 ^ t' = Sk at *
  split <;> omega

theorem fs_le (a b : BitVec 16) (P : BitVec 22) : (fs a b P).toNat ≤ 2 ^ 10 := by
  have := (q a b P).isLt
  rw [fs, BitVec.toNat_add, BitVec.toNat_setWidth, toNat_bit11]
  split <;> omega

theorem subE_toNat (a b : BitVec 16) (P : BitVec 22) :
    (subE a b P).toNat = if (fs a b P).toNat = 2 ^ 10 then 1 else 0 := by
  have h1 := fs_le a b P
  rw [subE, getLsbD_eq_decide, toNat_bit5]
  simp only [decide_eq_true_eq]
  split <;> split <;> omega

theorem subF_toNat (a b : BitVec 16) (P : BitVec 22) : (subF a b P).toNat = (fs a b P).toNat % 2 ^ 10 := by
  rw [subF, toNat_extractLsb', Nat.pow_zero, Nat.div_one]

end Sn

/-- `roundMag` of `p * 2^E`, in terms of `L = log2 p`, under the two range facts the operands guarantee. -/
theorem roundMag_eq (p E L : Nat) (hp0 : p ≠ 0) (hL : Nat.log2 p = L)
    (hsub : L + E + 14 < 50 → E ≤ 26) (hnorm : ¬ L + E + 14 < 50 → 10 ≤ L) :
    roundMag (p * 2 ^ E) 50 =
      if L + E + 14 < 50 then (if roundNE p (26 - E) < 2 ^ 10 then (0, roundNE p (26 - E)) else (1, 0))
      else (if 31 ≤ L + E + 15 - 50 + (if roundNE p (L - 10) = 2 ^ 11 then 1 else 0) then (31, 0)
            else (L + E + 15 - 50 + (if roundNE p (L - 10) = 2 ^ 11 then 1 else 0), roundNE p (L - 10) % 2 ^ 10)) := by
  have hN : ¬ (p * 2 ^ E = 0) := Nat.mul_ne_zero hp0 (Nat.ne_of_gt (Nat.two_pow_pos E))
  unfold roundMag
  simp only [hN, ↓reduceIte, log2_mul_pow p E hp0, hL]
  split
  · rename_i h
    have hE := hsub h
    rw [Nat.mul_assoc, ← Nat.pow_add, roundNE_mul_pow p (E + 24) 50 (by omega), show 50 - (E + 24) = 26 - E by omega]
  · rename_i h
    have hL10 := hnorm h
    rw [Nat.mul_assoc, ← Nat.pow_add, roundNE_mul_pow p (E + 10) (L + E) (by omega),
      show L + E - (E + 10) = L - 10 by omega]

set_option maxHeartbeats 4000000 in
/-- The datapath view on the significand product is the IEEE specification. -/
theorem sn_eq (a b : BitVec 16) : mulBvSn a b (BitVec.ofNat 22 (sig a * sig b)) = fp16Mul a b := by
  have ha := expo_lt a; have hb := expo_lt b; have hfa := frac_lt a; have hfb := frac_lt b
  unfold mulBvSn fp16Mul
  simp only [e_eq _ 31 (by decide), e_eq _ 0 (by decide), f_eq _ 0 (by decide), ne_eq, isNaN, isInf, isZero, sign]
  by_cases hnan : (expo a = 31 ∧ ¬frac a = 0) ∨ (expo b = 31 ∧ ¬frac b = 0)
      ∨ ((expo a = 31 ∧ frac a = 0) ∧ (expo b = 0 ∧ frac b = 0)) ∨ ((expo a = 0 ∧ frac a = 0) ∧ (expo b = 31 ∧ frac b = 0))
  · simp only [hnan, ↓reduceIte]
  simp only [hnan, ↓reduceIte]
  by_cases hinf : (expo a = 31 ∧ frac a = 0) ∨ (expo b = 31 ∧ frac b = 0)
  · simp only [hinf, true_or, ↓reduceIte]; rfl
  simp only [hinf, false_or, ↓reduceIte]
  by_cases hz : (expo a = 0 ∧ frac a = 0) ∨ (expo b = 0 ∧ frac b = 0)
  · -- a zero operand: the product is 0 and so is the result
    have hp0 : sig a * sig b = 0 := by
      unfold sig; rcases hz with ⟨h1, h2⟩ | ⟨h1, h2⟩ <;> simp [h1, h2]
    rw [hp0]
    have hr0 : roundMag (0 * 2 ^ (expEff a + expEff b)) 50 = (0, 0) := by rw [Nat.zero_mul]; rfl
    rw [hr0]
    rw [if_neg (by intro h; exact h.2 hz), if_pos (by exact hz.elim (fun h => Or.inl h) (fun h => Or.inr (Or.inl h)))]
    rfl
  · -- a nonzero finite product
    have hza : ¬(expo a = 0 ∧ frac a = 0) := fun h => hz (Or.inl h)
    have hzb : ¬(expo b = 0 ∧ frac b = 0) := fun h => hz (Or.inr h)
    simp only [hza, hzb, false_or, not_false_eq_true, and_true]
    have hsa : 1 ≤ sig a ∧ sig a < 2 ^ 11 ∧ (¬ expo a = 0 → 2 ^ 10 ≤ sig a) := by unfold sig; split <;> omega
    have hsb : 1 ≤ sig b ∧ sig b < 2 ^ 11 ∧ (¬ expo b = 0 → 2 ^ 10 ≤ sig b) := by unfold sig; split <;> omega
    have hEA : 1 ≤ expEff a ∧ expEff a < 32 ∧ (expo a = 0 → expEff a = 1) ∧ (¬ expo a = 0 → expEff a = expo a) := by
      unfold expEff; split <;> omega
    have hEB : 1 ≤ expEff b ∧ expEff b < 32 ∧ (expo b = 0 → expEff b = 1) ∧ (¬ expo b = 0 → expEff b = expo b) := by
      unfold expEff; split <;> omega
    generalize sig a = sA at *
    generalize sig b = sB at *
    have hp0 : sA * sB ≠ 0 := Nat.mul_ne_zero (by omega) (by omega)
    have hp : sA * sB < 2 ^ 22 := by
      have := Nat.mul_le_mul (show sA ≤ 2047 by omega) (show sB ≤ 2047 by omega); omega
    have hR1 : ¬ expo a = 0 → ¬ expo b = 0 → 2 ^ 20 ≤ sA * sB := fun h1 h2 => by
      have := Nat.mul_le_mul (hsa.2.2 h1) (hsb.2.2 h2); omega
    have hR2 : ¬ expo a = 0 → 2 ^ 10 ≤ sA * sB := fun h1 => by
      have := Nat.mul_le_mul (hsa.2.2 h1) (show 1 ≤ sB by omega); omega
    have hR3 : ¬ expo b = 0 → 2 ^ 10 ≤ sA * sB := fun h2 => by
      have := Nat.mul_le_mul (show 1 ≤ sA by omega) (hsb.2.2 h2); omega
    generalize hp' : sA * sB = p at *
    obtain ⟨L, hL⟩ : ∃ L, Nat.log2 p = L := ⟨_, rfl⟩
    have hL1 : 2 ^ L ≤ p := hL ▸ Nat.log2_self_le hp0
    have hL2 : p < 2 ^ (L + 1) := hL ▸ Nat.lt_log2_self
    have hL21 : L ≤ 21 := by have := (Nat.log2_lt hp0).mpr hp; omega
    have hL20 : ¬ expo a = 0 → ¬ expo b = 0 → 20 ≤ L := fun h1 h2 => by
      rw [← hL, Nat.le_log2 hp0]; exact hR1 h1 h2
    have hL10a : ¬ expo a = 0 → 10 ≤ L := fun h1 => by rw [← hL, Nat.le_log2 hp0]; exact hR2 h1
    have hL10b : ¬ expo b = 0 → 10 ≤ L := fun h2 => by rw [← hL, Nat.le_log2 hp0]; exact hR3 h2
    -- the spec in terms of L
    have hsub : L + (expEff a + expEff b) + 14 < 50 → expEff a + expEff b ≤ 26 := by omega
    have hnorm : ¬ L + (expEff a + expEff b) + 14 < 50 → 10 ≤ L := by omega
    rw [roundMag_eq p (expEff a + expEff b) L hp0 hL hsub hnorm]
    -- the datapath stages in Nat, then the datapath values as plain variables
    have hN := Sn.norm_toNat p L hp hp0 hL
    have hNb := Sn.norm_bounds p L hp hp0 hL
    have hmr := Sn.mr_toNat _ _ hN hNb.2
    have hle := Sn.mr_le _ _ hN hNb.2
    have hE := Sn.expE_toNat a b (BitVec.ofNat 22 p) hle
    have hlim := Sn.lim_toNat p L hp hp0 hL
    have hov : (Sn.lim (BitVec.ofNat 22 p) + 30#8).toNat = 66 - L := by
      rw [BitVec.toNat_add, hlim, BitVec.toNat_ofNat]; omega
    have hfr := Sn.fracN_toNat _ hle
    have hfs_le := Sn.fs_le a b (BitVec.ofNat 22 p)
    have hsubE := Sn.subE_toNat a b (BitVec.ofNat 22 p)
    have hsubF := Sn.subF_toNat a b (BitVec.ofNat 22 p)
    clear hN hNb
    generalize hEa : expEff a = EA at *
    generalize hEb : expEff b = EB at *
    generalize hM : (Sn.mr (BitVec.ofNat 22 p)).toNat = M at *
    generalize hF : (Sn.fs a b (BitVec.ofNat 22 p)).toNat = F at *
    generalize hc : (if M = 2 ^ 11 then 1 else 0) = c at *
    have hc1 : c ≤ 1 := by rw [← hc]; split <;> omega
    have hsE : (Sn.subE a b (BitVec.ofNat 22 p) = 0#5) ↔ ¬ F = 2 ^ 10 := by
      rw [BitVec.toNat_eq, hsubE, BitVec.toNat_ofNat]; split <;> simp_all
    have hsF : (Sn.subF a b (BitVec.ofNat 22 p) = 0#10) ↔ F % 2 ^ 10 = 0 := by
      simp only [BitVec.toNat_eq, hsubF, BitVec.toNat_ofNat, Nat.zero_mod]
    simp only [BitVec.lt_def, BitVec.le_def, hov, hlim, hE, hsE, hsF]
    by_cases hS : EA + EB + 1 + c ≤ 15 + (21 - L)
    · -- the result is below the minimum normal: both sides round on the subnormal grid
      have hS' : L + (EA + EB) + 14 < 50 := by omega
      have ht : (Sn.ts a b).toNat = 26 - (EA + EB) := by
        have := Sn.ts_toNat a b (by rw [hEa, hEb]; omega); rwa [hEa, hEb] at this
      have hq : p / 2 ^ (25 - (EA + EB) + 1) < 2 ^ 10 := by
        apply Nat.div_lt_of_lt_mul
        calc p < 2 ^ (L + 1) := hL2
          _ ≤ 2 ^ (25 - (EA + EB) + 1 + 10) := Nat.pow_le_pow_right (by decide) (by omega)
          _ = 2 ^ (25 - (EA + EB) + 1) * 2 ^ 10 := Nat.pow_add 2 _ _
      have hfs := Sn.fs_toNat a b p (25 - (EA + EB)) hp (by rw [ht]; omega) (by omega) hq
      rw [hF, show 25 - (EA + EB) + 1 = 26 - (EA + EB) by omega] at hfs
      have hno : ¬ (66 - L < EA + EB + 1 + c) := by omega
      simp only [hS', hS, hno, ↓reduceIte, true_and]
      rw [← hfs]
      have e1 : Sn.subE a b (BitVec.ofNat 22 p) = BitVec.ofNat 5 (if F = 2 ^ 10 then 1 else 0) := by
        rw [eq_ofNat_iff, hsubE]; split <;> omega
      have e2 : Sn.subF a b (BitVec.ofNat 22 p) = BitVec.ofNat 10 (F % 2 ^ 10) := by
        rw [eq_ofNat_iff, hsubF]; omega
      by_cases hf0 : F = 0
      · subst hf0
        rw [if_pos (by omega), if_pos (by omega)]; rfl
      rw [if_neg (by omega), e1, e2]
      by_cases hf1 : F < 2 ^ 10
      · rw [if_pos hf1, if_neg (by omega), Nat.mod_eq_of_lt hf1]; rfl
      · rw [if_neg hf1, if_pos (by omega), show F % 2 ^ 10 = 0 by omega]; rfl
    · -- the normal path: the rounded significand is `roundNE p (L - 10)`
      have hL10 : 10 ≤ L := by omega
      have hmr' : M = roundNE p (L - 10) := by
        rw [hmr, roundNE_mul_pow p (21 - L) 11 (by omega), show 11 - (21 - L) = L - 10 by omega]
      simp only [← hmr', hc]
      have hnz : ¬ (EA + EB + 1 + c ≤ 15 + (21 - L) ∧ ¬ F = 2 ^ 10 ∧ F % 2 ^ 10 = 0) := fun h => hS h.1
      by_cases hS' : L + (EA + EB) + 14 < 50
      · -- the boundary: the 11-bit rounding carried up to the minimum normal
        have hcar : M = 2 ^ 11 := by
          by_cases h : M = 2 ^ 11
          · exact h
          · rw [if_neg h] at hc; omega
        have hf : roundNE p (26 - (EA + EB)) = 2 ^ 10 := by
          have := roundNE_succ_of_eq_pow p (L - 10) 10 (by rw [← hmr']; exact hcar)
          rwa [show L - 10 + 1 = 26 - (EA + EB) by omega] at this
        have hno : ¬ (66 - L < EA + EB + 1 + c) := by omega
        simp only [hS', hS, hno, hnz, hf, ↓reduceIte, Nat.lt_irrefl]
        have e1 : (Sn.expE a b (BitVec.ofNat 22 p) - Sn.lim (BitVec.ofNat 22 p)).extractLsb' 0 5 = BitVec.ofNat 5 1 := by
          rw [eq_ofNat_iff]; simp only [toNat_extractLsb', BitVec.toNat_sub, hE, hlim]; omega
        have e2 : Sn.fracN (BitVec.ofNat 22 p) = BitVec.ofNat 10 0 := by rw [eq_ofNat_iff, hfr, hcar]
        rw [e1, e2]; rfl
      · simp only [hS', hS, hnz, ↓reduceIte]
        by_cases hovf : 31 ≤ L + (EA + EB) + 15 - 50 + c
        · have h1 : 66 - L < EA + EB + 1 + c := by omega
          simp only [hovf, h1, ↓reduceIte]; rfl
        · have h1 : ¬ (66 - L < EA + EB + 1 + c) := by omega
          simp only [hovf, h1, ↓reduceIte]
          have e1 : (Sn.expE a b (BitVec.ofNat 22 p) - Sn.lim (BitVec.ofNat 22 p)).extractLsb' 0 5
              = BitVec.ofNat 5 (L + (EA + EB) + 15 - 50 + c) := by
            rw [eq_ofNat_iff]; simp only [toNat_extractLsb', BitVec.toNat_sub, hE, hlim]; omega
          have e2 : Sn.fracN (BitVec.ofNat 22 p) = BitVec.ofNat 10 (M % 2 ^ 10) := by
            rw [eq_ofNat_iff, hfr]; omega
          rw [e1, e2]; rfl

end Fp16
