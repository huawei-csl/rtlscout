/- Validation of the executable specification against the Python oracles: `spec_vectors.py` writes `Vectors.lean`
   (`vecsIeee` from numpy float16 with the NaN canonicalised, `vecsFtz` from Spire's `FpMul`); concatenate
   `../Fp16.lean`, `Vectors.lean` and this file and run `lean` on the result. Both counts must be (n, 0). -/
open Fp16
def check (f : BitVec 16 → BitVec 16 → BitVec 16) (vs : List (Nat × Nat × Nat)) : Nat × List (Nat × Nat × Nat × Nat) :=
  vs.foldl (fun (n, bad) (a, b, y) =>
    let got := (f (BitVec.ofNat 16 a) (BitVec.ofNat 16 b)).toNat
    if got = y then (n + 1, bad) else (n, (a, b, y, got) :: bad)) (0, [])
#eval let (n, bad) := check fp16Mul vecsIeee; (n, bad.length, bad.take 5)
#eval let (n, bad) := check fp16MulFtz vecsFtz; (n, bad.length, bad.take 5)
