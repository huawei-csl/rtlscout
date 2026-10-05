/- Prefix-adder skill module: the ripple-carry recurrence and the sum identity over bit sequences (any width),
   the (g, p) prefix operator and its associativity, and two small list facts. Design-agnostic. -/
import SpireSemantics
import Structured
open SpireSemantics Structured
namespace PrefixAdder

/-- The full adder in generate/propagate form (g = a ∧ b, p = a ⊕ b): sum bit `p ⊕ c`, carry `g ∨ (p ∧ c)`.
    The only solver-like fact — 8 cases. -/
theorem gp_step (a b c : Bool) :
    bit (xor (xor a b) c) + 2 * bit ((a && b) || (xor a b && c)) = bit a + bit b + bit c := by
  cases a <;> cases b <;> cases c <;> decide

/-- Ripple carries of two bit sequences with carry-in `c`: `carry x y c (k+1) = g_k ∨ (p_k ∧ carry k)`. -/
def carry (x y : Nat → Bool) (c : Bool) : Nat → Bool
  | 0 => c
  | k + 1 => (x k && y k) || (xor (x k) (y k) && carry x y c k)

theorem carry_zero (x y : Nat → Bool) (c : Bool) : carry x y c 0 = c := rfl

/-- Dropping bit 0 folds it into the carry-in. -/
theorem carry_shift (x y : Nat → Bool) (c : Bool) (k : Nat) :
    carry x y c (k + 1)
      = carry (fun j => x (j + 1)) (fun j => y (j + 1)) ((x 0 && y 0) || (xor (x 0) (y 0) && c)) k := by
  induction k with
  | zero => rfl
  | succ k ih =>
    show ((x (k + 1) && y (k + 1)) || (xor (x (k + 1)) (y (k + 1)) && carry x y c (k + 1))) = _
    rw [ih]; rfl

/-- The sum bits of an adder: bit `k` is `x_k ⊕ y_k ⊕ carry_k` (position 0 written without its `false` carry-in,
    exactly as an adder circuit has it). -/
def sumBit (x y : Nat → Bool) : Nat → Bool
  | 0 => xor (x 0) (y 0)
  | k + 1 => xor (xor (x (k + 1)) (y (k + 1))) (carry x y false (k + 1))

def sums (x y : Nat → Bool) (n : Nat) : List Bool := (List.range n).map (sumBit x y)

private theorem sums_val_aux (n : Nat) : ∀ (x y : Nat → Bool) (c : Bool),
    bitsToNat (((List.range n).map fun k => xor (xor (x k) (y k)) (carry x y c k)) ++ [carry x y c n])
      = bitsToNat ((List.range n).map x) + bitsToNat ((List.range n).map y) + bit c := by
  induction n with
  | zero => intro x y c; simp [bitsToNat, carry]
  | succ n ih =>
    intro x y c
    have h := ih (fun j => x (j + 1)) (fun j => y (j + 1)) ((x 0 && y 0) || (xor (x 0) (y 0) && c))
    have hs := gp_step (x 0) (y 0) c
    simp only [List.range_succ_eq_map, List.map_cons, List.map_map, Function.comp_def, Nat.succ_eq_add_one,
      List.cons_append, bitsToNat, carry_zero, carry_shift] at h ⊢
    omega

/-- The adder identity for any width `n`: sum bits with the carry-out on top are worth `x + y`. -/
theorem sums_val (x y : Nat → Bool) (n : Nat) :
    bitsToNat (sums x y n ++ [carry x y false n])
      = bitsToNat ((List.range n).map x) + bitsToNat ((List.range n).map y) := by
  have h := sums_val_aux n x y false
  have e : sums x y n = (List.range n).map fun k => xor (xor (x k) (y k)) (carry x y false k) := by
    simp only [sums]; congr 1; funext k; cases k <;> simp [sumBit, carry]
  rw [e]; simpa [bit] using h

/-- The (g, p) prefix operator, exactly as the tracer renders a combine step on two pairs
    `[g, p]` (hi = more significant): `(g, p) ∘ (g', p') = (g ∨ p∧g', p∧p')`. -/
def gpComb (hi lo : List Bool) : List Bool :=
  [hi.headD default || (hi.tail.headD default && lo.headD default), hi.tail.headD default && lo.tail.headD default]

/-- Associativity of ∘ — what lets any prefix tree (Kogge-Stone, Ladner-Fischer, Brent-Kung) be
    re-associated into the serial carry chain. -/
theorem gpComb_assoc (x y z : List Bool) : gpComb (gpComb x y) z = gpComb x (gpComb y z) := by
  simp only [gpComb, List.headD_cons, List.tail_cons]
  generalize x.headD default = gx; generalize x.tail.headD default = px
  generalize y.headD default = gy; generalize y.tail.headD default = py
  generalize z.headD default = gz; generalize z.tail.headD default = pz
  cases gx <;> cases px <;> cases gy <;> cases py <;> cases gz <;> cases pz <;> rfl

-- two list facts the recipe uses
theorem getD_map_range {α : Type _} (f : Nat → α) (d : α) {k n : Nat} (h : k < n) :
    ((List.range n).map f).getD k d = f k := by
  simp [List.getD_eq_getElem?_getD, List.getElem?_map, List.getElem?_range h]

theorem getD_zero {α : Type _} [Inhabited α] (l : List α) : l.getD 0 default = l.headD default := by
  cases l <;> rfl

end PrefixAdder
