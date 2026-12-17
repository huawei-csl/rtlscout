/- Bit-heap (compressor-tree) value semantics — a SKILL module, imported by an agent's proof.
   Not used by the bridge. Weighted value `V` of a heap, the full-adder identity, destructuring lemmas for
   the tracer's totalised `headD default`/`tail` form, and the two generic preservation lemmas a
   fold-of-3:2-compressions proof needs. Everything design-specific (the traced step's own V-preservation,
   the final shape, the output packing) is the agent's proof. -/
import Structured
open Structured
namespace BitHeap

def colVal : List Bool → Nat
  | []      => 0
  | x :: xs => bit x + colVal xs

/-- Weighted value of a bit-heap (column `k` has weight `2^k`), Horner form. -/
def V : List (List Bool) → Nat
  | []      => 0
  | c :: cs => colVal c + 2 * V cs

/-- The full adder — the only solver-style fact, width-independent. -/
theorem fa_ok (a b c : Bool) :
    bit (xor (xor a b) c) + 2 * bit ((a && b) || (c && xor a b)) = bit a + bit b + bit c := by
  cases a <;> cases b <;> cases c <;> decide

/-- Destructuring a column in the totalised form the tracer emits — valid for every shape (a missing
    bit is `false`, worth 0). -/
theorem col_split (c : List Bool) :
    bit (c.headD default) + bit (c.tail.headD default) + bit (c.tail.tail.headD default)
      + colVal c.tail.tail.tail = colVal c := by
  rcases c with _ | ⟨x, _ | ⟨y, _ | ⟨z, t⟩⟩⟩ <;> simp [colVal, bit] <;> omega

/-- Likewise for the first two columns of a heap (a missing column is `[]`, worth 0). -/
theorem heap_split (r : List (List Bool)) :
    V r = colVal (r.headD default) + 2 * colVal (r.tail.headD default) + 4 * V r.tail.tail := by
  rcases r with _ | ⟨c0, _ | ⟨c1, rest⟩⟩ <;> simp [V, colVal] <;> omega

/-- Peeling to column `k` keeps any value-preserving region op value-preserving. -/
theorem applyAt_V (f : List (List Bool) → List (List Bool)) (hf : ∀ r, V (f r) = V r)
    (k : Nat) (H : List (List Bool)) : V (applyAt k f H) = V H := by
  induction k generalizing H with
  | zero => exact hf H
  | succ k ih =>
    cases H with
    | nil => rfl
    | cons c cs => simp [applyAt, V, ih cs]

/-- A heap with ≤ 2 bits per column is the sum of its two rows (`fold[:, 0]` and `fold[:, 1]`). -/
theorem rows_V (H : List (List Bool)) (h : ∀ c ∈ H, c.length ≤ 2) :
    bitsToNat (H.map (fun c => c.getD 0 default)) + bitsToNat (H.map (fun c => c.getD 1 default)) = V H := by
  induction H with
  | nil => rfl
  | cons c cs ih =>
    have hc : c.length ≤ 2 := h c (List.mem_cons_self ..)
    have ih' := ih (fun d hd => h d (List.mem_cons_of_mem _ hd))
    have hcol : bit (c.getD 0 default) + bit (c.getD 1 default) = colVal c := by
      rcases c with _ | ⟨x, _ | ⟨y, _ | ⟨z, t⟩⟩⟩ <;> simp [colVal, bit, List.getD] at hc ⊢ <;> omega
    simp only [List.map, bitsToNat, V]
    omega


-- The initial heap: partial products, worth a·b for any width.
/-- Merge a row into a heap column-wise: bit `k` of the row joins the front of column `k`. -/
def addRow : List Bool → List (List Bool) → List (List Bool)
  | [],      H       => H
  | r :: rs, []      => [r] :: addRow rs []
  | r :: rs, c :: cs => (r :: c) :: addRow rs cs

/-- The partial-product heap of two bit lists: column `k` holds every `x_i && y_j` with `i + j = k`
    (`j` ascending). -/
def ppHeap (xs : List Bool) : List Bool → List (List Bool)
  | []      => []
  | y :: ys => addRow (xs.map (· && y)) ([] :: ppHeap xs ys)

theorem bit_and (x y : Bool) : bit (x && y) = bit x * bit y := by cases x <;> cases y <;> rfl

theorem bitsToNat_map_and (xs : List Bool) (y : Bool) : bitsToNat (xs.map (· && y)) = bitsToNat xs * bit y := by
  induction xs with
  | nil => simp [bitsToNat]
  | cons x xs ih => simp only [List.map, bitsToNat, ih, bit_and, Nat.add_mul, Nat.mul_assoc]

theorem addRow_V (r : List Bool) (H : List (List Bool)) : V (addRow r H) = bitsToNat r + V H := by
  induction r generalizing H with
  | nil => simp [addRow, bitsToNat]
  | cons x xs ih =>
    cases H with
    | nil => simp only [addRow, V, colVal, bitsToNat, ih]; omega
    | cons c cs => simp only [addRow, V, colVal, bitsToNat, ih]; omega

theorem ppHeap_V (xs ys : List Bool) : V (ppHeap xs ys) = bitsToNat xs * bitsToNat ys := by
  induction ys with
  | nil => simp [ppHeap, bitsToNat, V]
  | cons y ys ih =>
    simp only [ppHeap, addRow_V, bitsToNat_map_and, V, colVal, ih, bitsToNat, Nat.mul_add, Nat.mul_left_comm]
    omega

theorem V_append_nil (H : List (List Bool)) : V (H ++ [[]]) = V H := by
  induction H with
  | nil => rfl
  | cons c cs ih => simp [V, ih]

-- Signed (Baugh-Wooley) initial heap: worth the two's-complement product, for any width.
theorem colVal_append_single (c : List Bool) (r : Bool) : colVal (c ++ [r]) = colVal c + bit r := by
  induction c with
  | nil => simp [colVal]
  | cons x xs ih => simp only [List.cons_append, colVal, ih]; omega

theorem bitsToNat_append_single (xs : List Bool) (b : Bool) :
    bitsToNat (xs ++ [b]) = bitsToNat xs + 2 ^ xs.length * bit b := by
  induction xs with
  | nil => simp [bitsToNat]
  | cons x xs ih =>
    simp only [List.cons_append, bitsToNat, List.length, ih]
    rw [Nat.pow_succ, Nat.mul_right_comm]; omega

/-- Add a row column-wise, each bit at the END of its column (rows added later sit below earlier ones). -/
def addRowEnd : List Bool → List (List Bool) → List (List Bool)
  | [],      H       => H
  | r :: rs, []      => [r] :: addRowEnd rs []
  | r :: rs, c :: cs => (c ++ [r]) :: addRowEnd rs cs

theorem addRowEnd_V (r : List Bool) (H : List (List Bool)) : V (addRowEnd r H) = bitsToNat r + V H := by
  induction r generalizing H with
  | nil => simp [addRowEnd, bitsToNat]
  | cons x xs ih =>
    cases H with
    | nil => simp only [addRowEnd, V, colVal, bitsToNat, ih]; omega
    | cons c cs => simp only [addRowEnd, V, colVal_append_single, bitsToNat, ih]; omega

/-- `addRowEnd` starting at column `s` (weight `2^s`). -/
def addRowAt : Nat → List Bool → List (List Bool) → List (List Bool)
  | 0,     r, H       => addRowEnd r H
  | s + 1, r, []      => [] :: addRowAt s r []
  | s + 1, r, c :: cs => c :: addRowAt s r cs

theorem addRowAt_V (s : Nat) (r : List Bool) (H : List (List Bool)) :
    V (addRowAt s r H) = 2 ^ s * bitsToNat r + V H := by
  induction s generalizing H with
  | zero => simp [addRowAt, addRowEnd_V]
  | succ s ih =>
    cases H with
    | nil => simp only [addRowAt, V, colVal, ih]; rw [Nat.pow_succ, Nat.mul_right_comm]; omega
    | cons c cs => simp only [addRowAt, V, ih]; rw [Nat.pow_succ, Nat.mul_right_comm]; omega

/-- A complemented AND row: `¬(xᵢ ∧ s)` bits are worth `2^m − 1 − s·x` (stated additively). -/
theorem bitsToNat_map_nand (xs : List Bool) (s : Bool) :
    bitsToNat (xs.map fun x => !(x && s)) + bitsToNat xs * bit s = 2 ^ xs.length - 1 := by
  induction xs with
  | nil => simp [bitsToNat]
  | cons x xs ih =>
    have h1 : bit (!(x && s)) + bit x * bit s = 1 := by cases x <;> cases s <;> rfl
    simp only [List.map, bitsToNat, List.length, Nat.pow_succ, Nat.add_mul, Nat.mul_assoc]
    have hp : 1 ≤ 2 ^ xs.length := Nat.one_le_two_pow
    omega

/-- The Baugh-Wooley partial-product heap of two `m+1`-bit two's-complement numbers given as magnitude bits
    (`lx`, `ly`, LSB first, length `m`) and sign bits (`sx`, `sy`): the magnitude products as `ppHeap`, the two
    complemented cross rows at weight `2^m`, and the sign product at weight `2^(2m)`. -/
def bwHeap (lx : List Bool) (sx : Bool) (ly : List Bool) (sy : Bool) : List (List Bool) :=
  addRowAt (2 * lx.length) [sx && sy]
    (addRowAt lx.length (ly.map fun y => !(sx && y))
      (addRowAt lx.length (lx.map fun x => !(x && sy)) (ppHeap lx ly)))

/-- Its value: `lx·ly − 2^m(sy·lx + sx·ly) + 2^(2m)·sx·sy + 2^(2m+1) − 2^(m+1)`, i.e. the signed product plus
    `2^(2m+1) − 2^(m+1)`; stated additively over `Nat`. -/
theorem bwHeap_V (lx ly : List Bool) (sx sy : Bool) (h : ly.length = lx.length) :
    V (bwHeap lx sx ly sy) + 2 ^ lx.length * (bitsToNat lx * bit sy) + 2 ^ lx.length * (bitsToNat ly * bit sx)
      = bitsToNat lx * bitsToNat ly + 2 ^ (2 * lx.length) * (bit sx * bit sy)
        + 2 ^ lx.length * (2 ^ lx.length - 1) + 2 ^ lx.length * (2 ^ lx.length - 1) := by
  have hx := bitsToNat_map_nand lx sy
  have hy : bitsToNat (ly.map fun y => !(sx && y)) + bitsToNat ly * bit sx = 2 ^ lx.length - 1 := by
    have e : (fun y => !(sx && y)) = (fun y => !(y && sx)) := by funext y; rw [Bool.and_comm]
    rw [e, bitsToNat_map_nand, h]
  have hp : 1 ≤ 2 ^ lx.length := Nat.one_le_two_pow
  simp only [bwHeap, addRowAt_V, ppHeap_V, bitsToNat, bit_and, Nat.mul_zero, Nat.add_zero]
  generalize bitsToNat (lx.map fun x => !(x && sy)) = NX at hx ⊢
  generalize bitsToNat (ly.map fun y => !(sx && y)) = NY at hy ⊢
  generalize 2 ^ lx.length = P at hp hx hy ⊢
  generalize bitsToNat lx * bit sy = A at hx ⊢
  generalize bitsToNat ly * bit sx = B at hy ⊢
  generalize bitsToNat lx * bitsToNat ly = D
  generalize bit sx * bit sy = C
  have e1 : P * NX + P * A = P * (P - 1) := by rw [← Nat.mul_add, hx]
  have e2 : P * NY + P * B = P * (P - 1) := by rw [← Nat.mul_add, hy]
  omega

/-- A bitvector's signed value from its magnitude bits and sign bit (the power is a `Nat` cast, so `omega`
    can relate it to `toNat`). -/
theorem toInt_eq_bits {m : Nat} (a : BitVec (m + 1)) :
    a.toInt = (bitsToNat ((List.range m).map a.getLsbD) : Int) - ((2 ^ m : Nat) : Int) * bit (a.getLsbD m) := by
  have hn : a.toNat = bitsToNat ((List.range m).map a.getLsbD) + 2 ^ m * bit (a.getLsbD m) := by
    rw [toNat_bits a, List.range_succ, List.map_append, List.map_cons, List.map_nil, bitsToNat_append_single,
        List.length_map, List.length_range]
  have h2 : 2 ^ (m + 1) = 2 * 2 ^ m := by rw [Nat.pow_succ]; omega
  have hmsb : a.msb = a.getLsbD m := by rw [BitVec.msb_eq_getLsbD_last]; rfl
  rw [BitVec.toInt_eq_msb_cond, hmsb]
  generalize a.getLsbD m = b at hn ⊢
  cases b <;> simp only [bit, ↓reduceIte, Bool.false_eq_true, Nat.mul_one, Nat.mul_zero, Nat.add_zero] at hn ⊢ <;> omega

/-- The two's-complement product identity behind Baugh-Wooley, once and for all. -/
theorem bw_expand (X Y S T P : Int) :
    (X - P * S) * (Y - P * T) = X * Y - P * (X * T) - P * (Y * S) + P * P * (S * T) := by
  rw [Int.sub_mul, Int.mul_sub, Int.mul_sub]
  have e1 : X * (P * T) = P * (X * T) := by ac_rfl
  have e2 : P * S * Y = P * (Y * S) := by ac_rfl
  have e3 : P * S * (P * T) = P * P * (S * T) := by ac_rfl
  rw [e1, e2, e3]; omega

/-- `bwHeap_V` over `Int`, in the shape `toInt_eq_bits` produces: the heap is worth the signed product plus
    `2·P² − 2·P` where `P = 2^m` (`m` = the number of magnitude bits). -/
theorem bwHeap_V_int (lx ly : List Bool) (sx sy : Bool) (h : ly.length = lx.length) :
    (V (bwHeap lx sx ly sy) : Int)
      = ((bitsToNat lx : Int) - ((2 ^ lx.length : Nat) : Int) * bit sx)
          * ((bitsToNat ly : Int) - ((2 ^ lx.length : Nat) : Int) * bit sy)
        + 2 * (((2 ^ lx.length : Nat) : Int) * ((2 ^ lx.length : Nat) : Int)) - 2 * ((2 ^ lx.length : Nat) : Int) := by
  have hv := bwHeap_V lx ly sx sy h
  have hp : 1 ≤ 2 ^ lx.length := Nat.one_le_two_pow
  have hpow : 2 ^ (2 * lx.length) = 2 ^ lx.length * 2 ^ lx.length := by rw [Nat.two_mul, Nat.pow_add]
  rw [hpow] at hv
  generalize bitsToNat lx = X at hv ⊢; generalize bitsToNat ly = Y at hv ⊢
  generalize bit sx = S at hv ⊢; generalize bit sy = T at hv ⊢; generalize 2 ^ lx.length = P at hv hp ⊢
  generalize V (bwHeap lx sx ly sy) = VV at hv ⊢
  rw [bw_expand]
  have hz := congrArg (Nat.cast (R := Int)) hv
  simp only [Int.natCast_add, Int.natCast_mul, Int.ofNat_sub hp, Int.mul_sub, Int.mul_one] at hz
  omega

-- ---------------------------------------------------------------------------------------------
-- Fusing heaps: column-wise merge, e.g. the heaps of the four products of a dot product.

theorem colVal_append (c d : List Bool) : colVal (c ++ d) = colVal c + colVal d := by
  induction c with
  | nil => simp [colVal]
  | cons x xs ih => simp only [List.cons_append, colVal, ih]; omega

def hadd : List (List Bool) → List (List Bool) → List (List Bool)
  | [], H => H
  | c :: cs, [] => c :: cs
  | c :: cs, d :: ds => (c ++ d) :: hadd cs ds

theorem hadd_V (H1 H2 : List (List Bool)) : V (hadd H1 H2) = V H1 + V H2 := by
  induction H1 generalizing H2 with
  | nil => simp [hadd, V]
  | cons c cs ih =>
    cases H2 with
    | nil => simp [hadd, V]
    | cons d ds => simp only [hadd, V, colVal_append, ih]; omega

-- ---------------------------------------------------------------------------------------------
-- The 3:2 compression `compress` of the skill (sum and carry appended at the END of their columns, which keeps
-- the tree shallow); the body is its trace, so `stepAt<n> k H = applyAt k compress32 H` holds by `rfl`.

def compress32 (r0 : List (List Bool)) : List (List Bool) :=
    ((((((r0.headD default).tail).tail).tail) ++ ((xor (xor ((r0.headD default).headD default) (((r0.headD default).tail).headD default)) ((((r0.headD default).tail).tail).headD default)) :: [])) :: ((((r0.tail).headD default) ++ (((((r0.headD default).headD default) && (((r0.headD default).tail).headD default)) || (((((r0.headD default).tail).tail).headD default) && (xor ((r0.headD default).headD default) (((r0.headD default).tail).headD default)))) :: [])) :: ((r0.tail).tail)))

theorem compress32_V (r : List (List Bool)) : V (compress32 r) = V r := by
  have hc := col_split (r.headD default)
  have hr := heap_split r
  have hf := fa_ok ((r.headD default).headD default) ((r.headD default).tail.headD default)
                   ((r.headD default).tail.tail.headD default)
  simp only [compress32, V, colVal_append, colVal]
  omega

-- ---------------------------------------------------------------------------------------------
-- Shapes: the column heights of a heap depend only on the schedule, never on the bits, so the final
-- "at most two bits per column" is a computation on `List Nat` — no evaluation of the fold itself.

def heights (H : List (List Bool)) : List Nat := H.map List.length

/-- Height image of one 3:2 compression: three bits leave column 0, the sum returns, the carry enters column 1. -/
def sc32 (m : List Nat) : List Nat := (m.headD 0 - 3 + 1) :: (m.tail.headD 0 + 1) :: m.tail.tail

theorem compress32_heights (r : List (List Bool)) : heights (compress32 r) = sc32 (heights r) := by
  rcases r with _ | ⟨c, _ | ⟨d, rest⟩⟩ <;> simp [compress32, sc32, heights] <;> omega

-- The same compression with the sum and carry put at the HEAD of their columns (`cons(s, c0)` in Python): the
-- value and height lemmas are identical; the hardware is deeper (each column becomes a chain). Kept for designs
-- that want it, and as the pattern for a step of your own.
def compress32h (r0 : List (List Bool)) : List (List Bool) :=
  (((xor (xor ((r0.headD default).headD default) (((r0.headD default).tail).headD default)) ((((r0.headD default).tail).tail).headD default)) :: ((((r0.headD default).tail).tail).tail)) :: ((((((r0.headD default).headD default) && (((r0.headD default).tail).headD default)) || (((((r0.headD default).tail).tail).headD default) && (xor ((r0.headD default).headD default) (((r0.headD default).tail).headD default)))) :: ((r0.tail).headD default)) :: ((r0.tail).tail)))

theorem compress32h_V (r : List (List Bool)) : V (compress32h r) = V r := by
  have hc := col_split (r.headD default)
  have hr := heap_split r
  have hf := fa_ok ((r.headD default).headD default) ((r.headD default).tail.headD default)
                   ((r.headD default).tail.tail.headD default)
  simp only [compress32h, V, colVal]
  omega

theorem compress32h_heights (r : List (List Bool)) : heights (compress32h r) = sc32 (heights r) := by
  rcases r with _ | ⟨c, _ | ⟨d, rest⟩⟩ <;> simp [compress32h, sc32, heights] <;> omega

theorem applyAt_heights (f : List (List Bool) → List (List Bool)) (g : List Nat → List Nat)
    (hf : ∀ r, heights (f r) = g (heights r)) (k : Nat) (H : List (List Bool)) :
    heights (applyAt k f H) = applyAt k g (heights H) := by
  induction k generalizing H with
  | zero => exact hf H
  | succ k ih =>
    cases H with
    | nil => rfl
    | cons c cs => simp only [applyAt, heights, List.map] at ih ⊢; rw [ih]

theorem foldl_heights (f : List (List Bool) → List (List Bool)) (g : List Nat → List Nat)
    (hf : ∀ r, heights (f r) = g (heights r)) (s : List Nat) (H : List (List Bool)) :
    heights (s.foldl (fun acc k => applyAt k f acc) H) = s.foldl (fun acc k => applyAt k g acc) (heights H) := by
  induction s generalizing H with
  | nil => rfl
  | cons k ks ih => simp only [List.foldl]; rw [ih, applyAt_heights f g hf]

theorem le2_of_heights (H : List (List Bool)) (h : (heights H).all (fun n => decide (n ≤ 2)) = true) :
    ∀ c ∈ H, c.length ≤ 2 := by
  intro c hc
  have := List.all_eq_true.mp h c.length (List.mem_map_of_mem hc)
  simpa using this

/-- Final shape of a fold: check it on the heights (`rw [<init heights>]; decide`), never on the bits. -/
theorem le2_of_fold (f : List (List Bool) → List (List Bool)) (g : List Nat → List Nat)
    (hf : ∀ r, heights (f r) = g (heights r)) (s : List Nat) (H : List (List Bool))
    (h : (s.foldl (fun acc k => applyAt k g acc) (heights H)).all (fun n => decide (n ≤ 2)) = true) :
    ∀ c ∈ s.foldl (fun acc k => applyAt k f acc) H, c.length ≤ 2 :=
  le2_of_heights _ (by rw [foldl_heights f g hf]; exact h)

-- ---------------------------------------------------------------------------------------------
-- The standard output `heap[:, 0] + heap[:, 1]`: two rows packed at width w, added at w+1, resized to w. State it
-- on an abstract heap and instantiate `hy` with `rfl`, so the kernel never touches the circuit's fold term.

theorem rows_out (H : List (List Bool)) (hle : ∀ c ∈ H, c.length ≤ 2) (w : Nat) (y : BitVec w)
    (hy : y = SpireSemantics.resizeU w (SpireSemantics.addUU (w + 1) (pack w (H.map (fun x0 => x0.getD 0 default)))
                                         (pack w (H.map (fun x1 => x1.getD 1 default))))) :
    y.toNat = V H % 2 ^ w := by
  have hrows := rows_V H hle
  subst hy
  have hP : 2 ^ w ∣ 2 ^ (w + 1) := Nat.pow_dvd_pow 2 (Nat.le_succ w)
  have h0 : bitsToNat (H.map (fun x0 => x0.getD 0 default)) % 2 ^ w < 2 ^ (w + 1) :=
    Nat.lt_of_lt_of_le (Nat.mod_lt _ (Nat.two_pow_pos w)) (Nat.pow_le_pow_right (by decide) (Nat.le_succ w))
  have h1 : bitsToNat (H.map (fun x1 => x1.getD 1 default)) % 2 ^ w < 2 ^ (w + 1) :=
    Nat.lt_of_lt_of_le (Nat.mod_lt _ (Nat.two_pow_pos w)) (Nat.pow_le_pow_right (by decide) (Nat.le_succ w))
  simp only [SpireSemantics.resizeU, SpireSemantics.addUU, BitVec.toNat_setWidth, BitVec.toNat_add, toNat_pack,
             Nat.mod_eq_of_lt h0,
             Nat.mod_eq_of_lt h1, Nat.mod_mod_of_dvd _ hP, ← Nat.add_mod, hrows]

end BitHeap
