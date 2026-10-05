-- Radix-4 Booth partial-product heap for the fold recipe (skill design-db-booth-heap): `boothHeap` builds the rows in
-- the order a design should build them, `boothHeap_V_int` is their value over Int. Imports the fold skill's BitHeap.
import BitHeap
open SpireSemantics Structured BitHeap

namespace BoothHeap

-- Readback of a 1-bit `bitOr` (the others are in Structured.lean).
theorem getLsbD_bitOr1 (x y : BitVec 1) : (bitOr 1 x y).getLsbD 0 = (x.getLsbD 0 || y.getLsbD 0) := by
  revert x y; decide

-- Booth digit d = b0 + b1 - 2·b2 of the bit triple (b2, b1, b0) = (b_{2j+1}, b_{2j}, b_{2j-1}).
def bd (b2 b1 b0 : Bool) : Int := bit b0 + bit b1 - 2 * bit b2
def bone (b1 b0 : Bool) : Bool := xor b1 b0
def btwo (b2 b1 b0 : Bool) : Bool := ((b2 && !b1) && !b0) || ((!b2 && b1) && b0)

/-- Bits of `(one ? a : 0) | (two ? 2a : 0)`, xor `neg`, walking a's bits LSB first with the previous bit. -/
def mbits (one two neg : Bool) : Bool → List Bool → List Bool
  | _,    []      => []
  | prev, x :: xs => xor ((one && x) || (two && prev)) neg :: mbits one two neg x xs

/-- One partial-product row (W+1 bits): the magnitude/sign bits of a (`la` magnitude, `sa` sign) times the digit,
    two's-complemented by `neg`, with the top (sign) bit complemented for sign-extension elimination. -/
def brow (la : List Bool) (sa one two neg : Bool) : List Bool :=
  mbits one two neg false (la ++ [sa]) ++ [xor ((one && sa) || (two && sa)) (!neg)]

/-- The heap of all digit rows and negate bits, offset by `off`; `prev` is b_{2j-1}. Innermost = highest digit. -/
def boothHeap (la : List Bool) (sa : Bool) : Nat → Bool → List Bool → List (List Bool)
  | off, prev, b1 :: b2 :: rest =>
      addRowAt off (brow la sa (bone b1 prev) (btwo b2 b1 prev) b2) (addRowAt off [b2] (boothHeap la sa (off + 2) b2 rest))
  | _,   _,    _               => []

/-- Booth value of the remaining b bits, given the previous bit. -/
def bval : Bool → List Bool → Int
  | prev, b1 :: b2 :: rest => bd b2 b1 prev + 4 * bval b2 rest
  | _,    _               => 0

/-- Σ_{j<n} 4^j: the sign-extension offset per 2^W for n digits (a Nat, so it evaluates by `rfl` at once). -/
def cntN : Nat → Nat
  | 0     => 0
  | n + 1 => 1 + 4 * cntN n

theorem cntN_succ2 (n : Nat) : cntN ((n + 1 + 1) / 2) = 1 + 4 * cntN (n / 2) := by
  rw [show (n + 1 + 1) / 2 = n / 2 + 1 by omega]; rfl

-- --- bit-list arithmetic ------------------------------------------------------------------------------------

theorem bitsToNat_append (xs ys : List Bool) : bitsToNat (xs ++ ys) = bitsToNat xs + 2 ^ xs.length * bitsToNat ys := by
  induction xs with
  | nil => simp [bitsToNat]
  | cons x xs ih =>
    simp only [List.cons_append, bitsToNat, List.length, ih, Nat.pow_succ, Nat.mul_add, ← Nat.mul_assoc,
               Nat.mul_comm 2 (2 ^ xs.length)]
    omega

theorem bitsToNat_replicate_false (n : Nat) : bitsToNat (List.replicate n false) = 0 := by
  induction n with
  | zero => rfl
  | succ n ih => simp [List.replicate, bitsToNat, bit, ih]

theorem bitsToNat_replicate_true (n : Nat) : bitsToNat (List.replicate n true) = 2 ^ n - 1 := by
  induction n with
  | zero => rfl
  | succ n ih =>
    have h : 1 ≤ 2 ^ n := Nat.one_le_two_pow
    simp only [List.replicate, bitsToNat, bit, ih, Nat.pow_succ, ↓reduceIte]; omega

theorem bitsToNat_map_not (xs : List Bool) : bitsToNat (xs.map not) + bitsToNat xs = 2 ^ xs.length - 1 := by
  induction xs with
  | nil => simp [bitsToNat]
  | cons x xs ih =>
    have h : 1 ≤ 2 ^ xs.length := Nat.one_le_two_pow
    cases x <;> simp only [List.map, bitsToNat, bit, List.length, Nat.pow_succ, Bool.not_true, Bool.not_false,
                           Bool.false_eq_true, ↓reduceIte] at * <;> omega

theorem mbits_zero (neg prev : Bool) (l : List Bool) : mbits false false neg prev l = List.replicate l.length neg := by
  induction l generalizing prev with
  | nil => rfl
  | cons x xs ih => simp [mbits, List.replicate, ih]

theorem mbits_one (neg prev : Bool) (l : List Bool) : mbits true false neg prev l = l.map (fun x => xor x neg) := by
  induction l generalizing prev with
  | nil => rfl
  | cons x xs ih => simp [mbits, ih]

theorem mbits_two (neg prev : Bool) (l : List Bool) :
    mbits false true neg prev l = ((prev :: l).take l.length).map (fun x => xor x neg) := by
  induction l generalizing prev with
  | nil => rfl
  | cons x xs ih => simp [mbits, ih]

theorem take_cons_append (la : List Bool) (x sa : Bool) : (x :: (la ++ [sa])).take (la.length + 1) = x :: la := by
  simp [List.take_succ_cons, List.take_left]

-- --- one row -----------------------------------------------------------------------------------------------

/-- A digit row plus its negate bit is worth d·a + 2^W (W = la.length + 1), for every digit. -/
theorem brow_val (la : List Bool) (sa b2 b1 b0 : Bool) :
    (bitsToNat (brow la sa (bone b1 b0) (btwo b2 b1 b0) b2) : Int) + bit b2
      = bd b2 b1 b0 * ((bitsToNat la : Int) - ((2 ^ la.length : Nat) : Int) * bit sa)
        + 2 * ((2 ^ la.length : Nat) : Int) := by
  have hnot : bitsToNat (la.map (fun x => !x)) + bitsToNat la = 2 ^ la.length - 1 := bitsToNat_map_not la
  have hp : 1 ≤ 2 ^ la.length := Nat.one_le_two_pow
  cases b2 <;> cases b1 <;> cases b0 <;>
    simp only [brow, bone, btwo, mbits_zero, mbits_one, mbits_two, take_cons_append, Bool.xor_false, Bool.xor_true,
               Bool.and_true, Bool.and_false, Bool.true_and, Bool.false_and, Bool.or_false, Bool.false_or,
               Bool.not_true, Bool.not_false, Bool.true_or, Bool.or_true, Bool.not_not, List.map_id', List.map_map,
               List.length_append, List.length_singleton, List.length_cons, List.length_nil, List.length_replicate,
               List.map_cons, List.map_nil, List.map_append, Nat.zero_add, Nat.add_zero, Function.comp] <;>
    cases sa <;>
    simp only [bitsToNat_append_single, bitsToNat_replicate_false, bitsToNat_replicate_true, bitsToNat, bit, bd,
               List.length_map, List.length_append, List.length_singleton, List.length_cons, List.length_nil,
               List.length_replicate, Bool.not_true, Bool.not_false, Bool.false_eq_true, ↓reduceIte, Nat.mul_one,
               Nat.mul_zero, Nat.add_zero, Nat.zero_add, Nat.pow_succ, Int.natCast_add, Int.natCast_mul,
               Int.natCast_sub, Int.natCast_one, Int.natCast_zero] at * <;>
    omega

-- --- the heap ----------------------------------------------------------------------------------------------

theorem key (P Q X Y C D R : Int) (h : R = D * X + Q) :
    P * R + P * 4 * (Y * X + Q * C) = P * ((D + 4 * Y) * X + Q * (1 + 4 * C)) := by
  subst h
  simp only [Int.mul_add, Int.add_mul, Int.mul_one, Int.mul_assoc]
  ac_rfl

theorem boothHeap_V (la : List Bool) (sa : Bool) :
    ∀ (off : Nat) (prev : Bool) (lb : List Bool),
      (V (boothHeap la sa off prev lb) : Int)
        = ((2 ^ off : Nat) : Int) * (bval prev lb * ((bitsToNat la : Int) - ((2 ^ la.length : Nat) : Int) * bit sa)
            + 2 * ((2 ^ la.length : Nat) : Int) * cntN (lb.length / 2))
  | off, prev, b1 :: b2 :: rest => by
      have ih := boothHeap_V la sa (off + 2) b2 rest
      have hr := brow_val la sa b2 b1 prev
      simp only [boothHeap, bval, List.length_cons, cntN_succ2, addRowAt_V, bitsToNat, Nat.mul_zero, Nat.add_zero,
                 Nat.pow_add, Nat.reducePow, Int.natCast_add, Int.natCast_mul] at ih ⊢
      rw [ih, ← Int.add_assoc, ← Int.mul_add]
      exact key _ _ _ _ _ _ _ hr
  | _, _, [] => by simp [boothHeap, V, bval, cntN]
  | _, _, [_] => by simp [boothHeap, V, bval, cntN]

-- --- the Booth identity: the digit sum is b's two's-complement value ----------------------------------------

/-- Even-length b (LSB first, sign last): Σ 4^j d_j = b_{-1} + bits − 2^|b|·sign (for the empty list the
    "sign" defaults to b_{-1}, which makes the identity hold there too). -/
theorem bval_eq : ∀ (prev : Bool) (lb : List Bool), lb.length % 2 = 0 →
    bval prev lb = bit prev + ((bitsToNat lb : Int) - ((2 ^ lb.length : Nat) : Int) * bit (lb.getLastD prev))
  | prev, [], _ => by
      simp only [bval, bitsToNat, List.length, Nat.pow_zero, List.getLastD_nil, Int.natCast_one, Int.natCast_zero]
      omega
  | prev, [_], h => by simp at h
  | prev, b1 :: b2 :: rest, h => by
      have ih := bval_eq b2 rest (by simp [List.length] at h; omega)
      simp only [bval, bd, ih, bitsToNat, List.length, List.getLastD_cons, Nat.pow_succ, Int.natCast_add,
                 Int.natCast_mul]
      generalize rest.getLastD b2 = s
      cases s <;> simp only [bit, ↓reduceIte, Bool.false_eq_true, Int.natCast_one, Int.natCast_zero, Int.mul_one,
                             Int.mul_zero] <;> omega

/-- The heap for a signed a (magnitude `la`, sign `sa`) and a signed b of even width (magnitude `lb`, sign `sb`),
    built from the digit rows of `lb ++ [sb]` at offset 0, is worth a·b + 2^W·(Σ 4^j), W = la.length + 1. -/
theorem boothHeap_V_int (la lb : List Bool) (sa sb : Bool) (h : (lb.length + 1) % 2 = 0) :
    (V (boothHeap la sa 0 false (lb ++ [sb])) : Int)
      = ((bitsToNat la : Int) - ((2 ^ la.length : Nat) : Int) * bit sa)
          * ((bitsToNat lb : Int) - ((2 ^ lb.length : Nat) : Int) * bit sb)
        + 2 * ((2 ^ la.length : Nat) : Int) * cntN ((lb.length + 1) / 2) := by
  have hv : bval false (lb ++ [sb]) = (bitsToNat lb : Int) - ((2 ^ lb.length : Nat) : Int) * bit sb := by
    rw [bval_eq false (lb ++ [sb]) (by simpa using h)]
    simp only [List.getLastD_concat, bitsToNat_append_single, List.length_append, List.length_singleton,
               Nat.pow_succ, Int.natCast_add, Int.natCast_mul]
    cases sb <;> simp only [bit, ↓reduceIte, Bool.false_eq_true, Nat.mul_one, Nat.mul_zero, Nat.add_zero,
                            Int.natCast_add, Int.natCast_mul, Int.natCast_zero, Int.natCast_one] <;> omega
  rw [boothHeap_V, hv]
  simp only [Nat.pow_zero, Int.natCast_one, Int.one_mul, List.length_append, List.length_singleton]
  ac_rfl

end BoothHeap
