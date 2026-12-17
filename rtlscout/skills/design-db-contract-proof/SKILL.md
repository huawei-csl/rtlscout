---
name: design-db-contract-proof
description: Proofs for contract slots, the Lean-gated slots whose statement is the task itself (`Spec.Correct` from the slot's `Spec.lean`, e.g. with a declared `WORST_CYCLES`), not equality with the golden. Read the contract, reuse `GoldenCircuitProof`, declare the statement's constants in your design file. Two routes - same cycle behaviour as the golden (transfer through a simulation relation, code included) or a new schedule (adapt the golden proof's invariant and progress measure).
---

# Prove a design against a contract slot

A contract slot's `verification.json` has a `statement`. Its `Spec.lean` states the task: for a task-level slot,
a model of the testbench world (the environment's choices, the outstanding requests, the output memory) and the
properties a design must have in **every** environment the model allows. Your design need not behave like the golden
cycle for cycle; another schedule, other buffers or more outstanding requests are all admissible once proved. For
the general Lean workflow (workspace, `lake build`, axiom rules) see `design-db-lean-proof`; this skill covers what
is different.

## The statement and its constants

`statement` is a shape, for example:

- `Spec.Correct <Circuit>.machine`: the task.
- `Spec.Correct <WORST_CYCLES> <Circuit>.machine`: the task plus a bound you declare.
- `Spec.Correct <Circuit>.machine <Circuit>.stateBits <Circuit>.flipBit`: the task plus a clause about register
  upsets; the gate generates `stateBits` and `flipBit` with your circuit, so you cannot choose which bits flip.

`<Circuit>` is your `D<hash>_Circuit`. Every other `<NAME>` is a constant you declare in your design file as a
module-level non-negative integer (`WORST_CYCLES = 1000`). The gate reads it, writes its value into the statement and
records it with the design. A bound is a claim: too small and it cannot be proved; too large and it costs you, since
in a slot ranked by `warp` it is the cycle count of your cost. The same netlist with another bound is another design.
`spire db verify work/<your_design>.py --slot <slot> --workspace work/ws` prints the filled statement and the file
to write.

## Check the design on the testbench before the proof

Without `--proof`, `spire db verify … --workspace work/ws` also runs the slot's testbench on your design, in seconds,
and prints its numbers or its failure. Prove only a design that passes it: a design that fails cannot be admitted,
and a proof attempt on it costs minutes and ends in `bv_decide` counterexamples. Rerun it after every design change,
before `lake build`.

`spire db cost work/<your_design>.py --slot <slot>` goes one step further: the same testbench run, then the design's
area, delay and cycles and the slot's objective computed from them, next to the best admitted design
(`ratio_to_best` below 1: better). No proof, nothing admitted. In a slot ranked by `warp` its cycles are your
declared `WORST_CYCLES`, so the number holds only if you can prove that bound. Use it to choose what to prove: with
one valid design admitted, compare several candidates by cost and prove only one that clearly wins.

## The gate, in order

1. Translates your netlist to `D<hash>_Circuit.lean` (`State`, `init`, `next`, `out`, `machine`; `stateBits`,
   `flipBit` when the slot says `state_addressing`; see "Registers without reset" for designs that have them).
2. Fills the statement, builds your proof, audits the axioms: no `sorry`, no `axiom`; `bv_decide` is fine.
3. Runs the slot's `tb.sv` (its default run and its `testbench_checks`, e.g. an adversarial environment whose cycle
   limit may be `<WORST_CYCLES>`). A proven design that fails it is rejected as `TestbenchDisagrees`: that points to a
   bug in the spec, the translation or the testbench, not in your design. Report it in your summary; do not work
   around it.

## The workspace

- `Spec.lean`: read it first, it is the whole task.
- `GoldenCircuit.lean`, `GoldenCircuitProof.lean`: the starting point and its complete proof of the slot's statement.
  Write `import GoldenCircuitProof` in your proof to use its lemmas.
- `D<hash>_Circuit.lean`: your design, as the gate translated it. Read it; it is what you prove about.
- Admitted designs' `D…_Circuit.lean` / `D…_Proof.lean`: importable, reusable like the golden's.

Never edit the frozen files; only your proof file is yours.

## Registers without reset

With `Register(..., reset=False)` in your design, `D<hash>_Circuit.lean` has `structure Unreset` (one field per such
register), `initFrom (u : Unreset)` and `machineFrom (u : Unreset)` instead of `init` and `machine`. The statement
becomes `∀ u : D<hash>_Circuit.Unreset, …` with `(D<hash>_Circuit.machineFrom u)` in place of `machine`: the design
must be correct whatever those registers hold after reset. Begin with `intro u`. Your invariant must hold at
`initFrom u` for every `u`, so it may describe such a register only once the design has written it (e.g. behind a
valid bit or a counter that is reset).

## Read the golden's proof: it is the template

The starting point's proof is usually built in layers (in the `accel_core` slots: namespaces `AccelCircuit`,
`AccelProof`, `AccelBoundedProof`, `AccelUpsetProof`):

1. **Circuit facts.** One lemma per output and per register update in each controller state, each closed by
   `bv_decide` on the translated circuit (the `circ` macro: `simp only [GoldenCircuit.out, GoldenCircuit.next, …]`,
   `spire_unfold`, `bv_decide`). The only layer that reads the netlist.
2. **Invariant** over the world (`Inv X W w`), one clause per controller state: what the buffers, the request queues,
   the accumulators and the output memory hold. `inv_init`, `inv_step`, `inv_run`; safety follows at the first `done`.
3. **Progress measure** (`phi`): never decreases, rises under a fair environment; gives liveness.
4. **Bound** (bounded-response contracts): a cost per position under the bounded-service assumption, summed and
   checked by `decide` (`S 20 88 = 1000`).
5. **Upset clause**: e.g. a watchdog that reaches its alarm from *any* state within the limit. An argument that works
   from every state never needs `flipBit` unfolded.

Lemmas that do not mention the golden's `State` (the arithmetic and word lemmas, the fairness lemmas) apply to your
design as they are. Those over `GoldenCircuit.State` are templates: copy them with your circuit's names.

**A datapath that `bv_decide` cannot close** (a wide multiplier, a dot product in one cycle) can be authored as a
`Fold`: a compressor tree whose Lean model keeps the fold, also in a design with registers. Its circuit fact, for
example `(out s i).wr_data = dot (xs s) (ws3 s) ++ … ++ dot (xs s) (ws0 s)` over the selected buffer words, is then
proved by an invariant of one step instead of by the solver; see `design-db-structured-fold`, Part C. The other
layers use that fact like any other circuit fact.

## Route 1: same cycle behaviour as the golden (or an admitted design)

A datapath or encoding change that keeps the schedule (sharing, other adders or multipliers, another state encoding)
leaves every output in every cycle unchanged. Then the contract carries over: prove a simulation relation `R` between
your state and the golden's and transfer the golden's theorem. This route improves area and delay, not cycles.

The transfer, for a spec built like `accel_core`'s (`World`, `run`, `DoneAt`, `Safe`, `Live`, `TaskCorrect`;
adapt the names to your slot's `Spec.lean`); paste it into your proof file, its `open` line included (without it Lean
does not find `World`, `run` and the other task names):

```lean
open SpireSemantics Interface AccelTask

namespace Transfer
variable {σ τ : Type}

/-- `m` simulates `g`: `R` holds at reset, is kept by every clock edge, and gives equal outputs. -/
structure Sim (m : Machine Inputs Outputs σ) (g : Machine Inputs Outputs τ) (R : σ → τ → Prop) : Prop where
  init : R m.init g.init
  next : ∀ s t i, R s t → R (m.next s i) (g.next t i)
  out : ∀ s t i, R s t → m.out s i = g.out t i

variable {m : Machine Inputs Outputs σ} {g : Machine Inputs Outputs τ} {R : σ → τ → Prop}

theorem inputs_congr (X W : Mat) {w : World σ} {v : World τ} (c : Choice) (hqa : w.qa = v.qa) (hqw : w.qw = v.qw) :
    inputs X W w c = inputs X W v c := by
  simp only [inputs, hqa, hqw]

/-- Cycle by cycle: related states, the same outstanding requests, the same output memory. -/
theorem run_rel (h : Sim m g R) (X W : Mat) (env : Nat → Choice) : ∀ t,
    R (run m X W env t).s (run g X W env t).s ∧ (run m X W env t).qa = (run g X W env t).qa ∧
      (run m X W env t).qw = (run g X W env t).qw ∧ (run m X W env t).y = (run g X W env t).y
  | 0 => ⟨h.init, rfl, rfl, rfl⟩
  | t + 1 => by
    obtain ⟨hs, hqa, hqw, hy⟩ := run_rel h X W env t
    have hi := inputs_congr X W (env t) hqa hqw
    have ho := h.out _ _ (inputs X W (run m X W env t) (env t)) hs
    simp only [run, step]
    rw [ho, hi, hqa, hqw, hy]
    exact ⟨h.next _ _ _ hs, rfl, rfl, rfl⟩

theorem doneAt_iff (h : Sim m g R) (X W : Mat) (env : Nat → Choice) (t : Nat) :
    DoneAt m X W env t ↔ DoneAt g X W env t := by
  obtain ⟨hs, hqa, hqw, _⟩ := run_rel h X W env t
  unfold DoneAt
  rw [h.out _ _ _ hs, inputs_congr X W (env t) hqa hqw]

theorem safe (h : Sim m g R) (hg : Safe g) : Safe m := by
  intro X W env t hd hfirst a ha
  rw [(run_rel h X W env t).2.2.2]
  exact hg X W env t ((doneAt_iff h X W env t).mp hd)
    (fun u hu hdu => hfirst u hu ((doneAt_iff h X W env u).mpr hdu)) a ha

theorem live (h : Sim m g R) (hg : Live g) : Live m := fun X W env hf =>
  (hg X W env hf).imp fun t hd => (doneAt_iff h X W env t).mpr hd

theorem taskCorrect (h : Sim m g R) (hg : TaskCorrect g) : TaskCorrect m := ⟨safe h hg.1, live h hg.2⟩
end Transfer
```

A bound is about outputs only, so it transfers too. In a bounded-response slot add, before `end Transfer`:

```lean
theorem doneWithin (h : Sim m g R) {d B : Nat} (hg : AccelBounded.DoneWithin d B g) : AccelBounded.DoneWithin d B m :=
  fun X W env hb => (hg X W env hb).imp fun t ⟨hle, hd⟩ => ⟨hle, (doneAt_iff h X W env t).mpr hd⟩
```

Then `theorem implements : Spec.Correct D<hash>_Circuit.machine := Transfer.taskCorrect sim
GoldenCircuitProof.implements` (with a bound: `⟨Transfer.taskCorrect sim h.1, Transfer.doneWithin sim h.2⟩` from
`h := GoldenCircuitProof.implements`, and declare the golden's bound, e.g. `WORST_CYCLES = 1000`). Put it directly in
`namespace D<hash>_Proof`, not in a further namespace: the gate checks `D<hash>_Proof.implements`. Prove `sim` field by
field: `init` by `rfl` (not `decide`: the circuits' `State` records have no decidable equality); `next` and `out` like
the golden's circuit facts, one lemma per register or output, `simp only [D<hash>_Circuit.next, GoldenCircuit.next]`,
`spire_unfold`, `bv_decide`. A large datapath (dozens of multipliers) may need splitting per controller state. `R` is
field equality when your registers are the golden's, otherwise it says how yours encode the golden's. A clause about
your own state (an upset clause over `flipBit`) does not transfer; prove it for your circuit, often with the golden's
argument.

## Route 2: a new schedule

Fewer cycles (prefetching, more outstanding requests, overlapping load, multiply and write, more processing
elements) change the controller, so the transfer does not apply. Adapt the golden's proof layer by layer:

1. circuit facts for your controller states;
2. the invariant: per state, what the buffers, the queues (requests are answered **in order**), the accumulators and
   the output memory hold;
3. the progress measure;
4. for a bounded contract, the cost of each position under the bounded-service assumption; their sum is your
   `WORST_CYCLES`. Keep the schedule regular enough that the sum is a `decide`.

Plan the proof with the design: a design whose invariant you cannot state will not be admitted. Grow from a small
change (one more outstanding request, one more stage) and keep each step proved. While iterating locally, `sorry` in a
later layer lets you check the earlier ones; the gate rejects any `sorry`, so remove them before `spire db insert`.
