-- Worked example (hand-written): a fold in a design with registers. examples/dot8_seq.py is an 8-element signed dot
-- product (4-bit elements, mod 2^11) of a selected X register with a W register, one fused Baugh-Wooley heap whose
-- sum is registered in `acc`. Proved here: the datapath fact `(next s i).acc = dot …`, the kind of circuit fact a contract
-- proof's first layer needs (`design-db-contract-proof`). Checked with `lake build` against the gate's translation of
-- the design (module `DotSeq_Circuit`; re-target the name to your `D<hash>_Circuit`).
import DotSeq_Circuit
import BitHeap
open SpireSemantics Interface Structured BitHeap DotSeq_Circuit
namespace Dot8SeqProof

-- ---- generic: a dot product of signed 4-bit elements as one fused heap (no design names below this line) ----
def bw4 (a b : BitVec 4) : List (List Bool) :=
  bwHeap ((List.range 3).map a.getLsbD) (a.getLsbD 3) ((List.range 3).map b.getLsbD) (b.getLsbD 3)

/-- The fused heap: the Baugh-Wooley heaps column by column (`hadd`), then the two correction bits. -/
def dotHeap (xs ws : List (BitVec 4)) : List (List Bool) :=
  addRowAt 10 [true] (addRowAt 7 [true] ((List.zipWith bw4 xs ws).foldr hadd []))

def dotInt : List (BitVec 4) → List (BitVec 4) → Int
  | a :: as, b :: bs => a.toInt * b.toInt + dotInt as bs
  | _, _ => 0

/-- The specification side: the sum of the sign-extended products, mod 2^11. -/
def dot : List (BitVec 4) → List (BitVec 4) → BitVec 11
  | a :: as, b :: bs => mulSS 11 a b + dot as bs
  | _, _ => 0

theorem foldc_V (sch : List Nat) (H : List (List Bool)) :
    V (sch.foldl (fun acc k => applyAt k compress32 acc) H) = V H := by
  induction sch generalizing H with
  | nil => rfl
  | cons k ks ih => simp only [List.foldl]; rw [ih, applyAt_V compress32 compress32_V]

theorem bw4_V (a b : BitVec 4) : (V (bw4 a b) : Int) = a.toInt * b.toInt + 112 := by
  rw [bw4, bwHeap_V_int _ _ _ _ (by simp)]
  simp only [List.length_map, List.length_range]
  rw [← toInt_eq_bits a, ← toInt_eq_bits b]
  simp only [Nat.reducePow]
  omega

/-- Any number of products: by induction on the lists, so nothing here depends on the 8. -/
theorem fuse_V : ∀ (xs ws : List (BitVec 4)), xs.length = ws.length →
    (V ((List.zipWith bw4 xs ws).foldr hadd []) : Int) = dotInt xs ws + 112 * xs.length
  | [], [], _ => rfl
  | [], _ :: _, h => by simp at h
  | _ :: _, [], h => by simp at h
  | a :: as, b :: bs, h => by
    have ih := fuse_V as bs (by simpa using h)
    simp only [List.zipWith, List.foldr, hadd_V, Int.natCast_add, bw4_V, ih, dotInt, List.length_cons]
    omega

theorem dotHeap_V (xs ws : List (BitVec 4)) (hx : xs.length = 8) (hw : ws.length = 8) :
    (V (dotHeap xs ws) : Int) = dotInt xs ws + 2048 := by
  have h := fuse_V xs ws (by omega)
  simp only [dotHeap, addRowAt_V, Int.natCast_add, bitsToNat, bit, ↓reduceIte, Nat.reducePow, Nat.mul_zero,
    Nat.add_zero, Nat.mul_one, h, hx]
  omega

theorem dot_emod : ∀ (xs ws : List (BitVec 4)), (dot xs ws).toInt % 2048 = dotInt xs ws % 2048
  | [], _ => rfl
  | _ :: _, [] => rfl
  | a :: as, b :: bs => by
    have ih := dot_emod as bs
    have h1 : (mulSS 11 a b).toInt % 2048 = (a.toInt * b.toInt) % 2048 := by
      simp only [mulSS, BitVec.toInt_mul, BitVec.toInt_signExtend_of_le (by omega : 4 ≤ 11), Nat.reducePow]
      exact Int.bmod_emod
    have h2 : (mulSS 11 a b + dot as bs).toInt % 2048 = ((mulSS 11 a b).toInt + (dot as bs).toInt) % 2048 := by
      simp only [BitVec.toInt_add, Nat.reducePow]; exact Int.bmod_emod
    simp only [dot, dotInt]
    omega

/-- The output edge: a word whose value is the heap value mod 2^11 is the dot product. -/
theorem y_of (y d : BitVec 11) (Vn : Nat) (D : Int) (hy : y.toNat = Vn % 2 ^ 11) (hV : (Vn : Int) = D + 2048)
    (hd : d.toInt % 2048 = D % 2048) : y = d := by
  apply BitVec.eq_of_toNat_eq
  have h1 : d.toInt % 2048 = (d.toNat : Int) % 2048 := by
    rw [BitVec.toInt_eq_toNat_bmod]; simp only [Nat.reducePow]; exact Int.bmod_emod
  have h3 := d.isLt
  simp only [Nat.reducePow] at hy h3
  omega

-- ---- this design ----
-- Name the words the fold's leaves are cut from. The model has their logic inlined in `init0` (once per leaf), so
-- copy each term from `D<hash>_Circuit.lean` once; a wrong copy shows as a failing `rfl` in `init0_eq`.
def x (s : State) : BitVec 32 := mux (s.sel) (s.xb1) (s.xb0)

def xs (s : State) : List (BitVec 4) := (List.range 8).map fun l => BitVec.extractLsb' (4 * l) 4 (x s)
def ws (s : State) : List (BitVec 4) := (List.range 8).map fun l => BitVec.extractLsb' (4 * l) 4 s.wb

theorem stepAt0_eq (k : Nat) (H : List (List Bool)) : stepAt0 k H = applyAt k compress32 H := rfl

-- every fold def takes the state and the inputs: `init0 s i`, `fold0 s i`
theorem fold0_V (s : State) (i : Inputs) : V (fold0 s i) = V (init0 s i) := foldc_V _ _

/-- The emitted initial heap is the fused heap of the elements of the selected word and of `wb`. -/
theorem init0_eq (s : State) (i : Inputs) : init0 s i = dotHeap (xs s) (ws s) := by
  simp only [init0, getLsbD_bitAnd1, getLsbD_bitNot1, getLsbD_extractLsb'_one, getLsbD_ofNat1_one]; rfl

theorem init0_heights (s : State) (i : Inputs) : heights (init0 s i) = [8, 16, 24, 32, 24, 16, 8, 1, 0, 0, 1] := by
  rw [init0_eq]; rfl

theorem fold0_le2 (s : State) (i : Inputs) : ∀ c ∈ fold0 s i, c.length ≤ 2 := by
  simp only [fold0, stepAt0_eq]
  apply le2_of_fold compress32 sc32 compress32_heights
  rw [init0_heights]; decide

/-- The fold's consumer, copied from the model: here the driver of `acc` in `next`. -/
def y0 (s : State) (i : Inputs) : BitVec 11 :=
  resizeU 11 (addUU 12 (pack 11 ((fold0 s i).map (fun c => c.getD 0 default)))
    (pack 11 ((fold0 s i).map (fun c => c.getD 1 default))))

theorem y0_eq (s : State) (i : Inputs) : y0 s i = dot (xs s) (ws s) :=
  y_of _ _ _ _ (rows_out (fold0 s i) (fold0_le2 s i) 11 _ rfl)
    (by rw [fold0_V, init0_eq]; exact dotHeap_V _ _ rfl rfl) (dot_emod _ _)

/-- The circuit fact: after a clock edge `acc` holds the dot product of the selected X word and W.
    `rfl` reads the register's driver out of `next` without unfolding the fold. -/
theorem next_acc (s : State) (i : Inputs) : (next s i).acc = dot (xs s) (ws s) := by
  have h : (next s i).acc = y0 s i := rfl
  rw [h, y0_eq]

end Dot8SeqProof
#print axioms Dot8SeqProof.next_acc
