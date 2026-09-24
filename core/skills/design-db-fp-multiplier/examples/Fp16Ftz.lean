/- Spec layer: the slot computes IEEE binary16 multiplication with DAZ/FTZ — Spire's `FpMul(5, 10)` semantics,
   stated as the executable `Fp16.fp16MulFtz`. -/
import Interface
import Fp16
open Interface
namespace Fp16Ftz
def Correct (eval : Inputs → Outputs) : Prop := ∀ i : Inputs, (eval i).y = Fp16.fp16MulFtz i.a i.b
end Fp16Ftz
