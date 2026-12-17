/- Spec layer: the slot computes IEEE-754 binary16 multiplication (roundTiesToEven, gradual underflow, canonical
   NaN) — Spire's `FpMulSN(5, 10, subnormals=True)` semantics, stated as the executable `Fp16.fp16Mul`. -/
import Interface
import Fp16
open Interface
namespace Fp16Ieee
def Correct (eval : Inputs → Outputs) : Prop := ∀ i : Inputs, (eval i).y = Fp16.fp16Mul i.a i.b
end Fp16Ieee
