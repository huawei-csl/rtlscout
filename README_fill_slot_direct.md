# Direct OpenCode slot filling

This document describes:

```bash
python rtlscout_cli.py fill-slot \
    --slot <slot> \
    --model <provider:model> \
    --agent-backend opencode \
    --flow direct
```

The short version is: **the agent proposes in a disposable Design DB; trusted host code promotes
the proposal through the real Spire Design DB gate.** The agent never needs writable access to the
real library.

The high-level proof mechanism is also illustrated in
[the trusted-contracts diagram](metadocuments/trusted_contracts.svg).

## Flow at a glance

```mermaid
sequenceDiagram
    participant R as Real Design DB
    participant H as RTLScout host
    participant S as Agent sandbox
    participant C as Candidate DB
    participant G as Spire insert gate

    H->>R: Read trusted slot
    H->>C: Copy only that slot
    H->>S: Start OpenCode with candidate DB
    S->>C: Inspect trusted context
    S->>C: verify / provisional insert
    H-->>S: Stop and clean up sandbox
    H->>C: Read new design.py + Proof.lean
    H->>G: insert_design(..., db=real DB)
    G->>R: Read trusted spec and earlier proofs
    G->>G: Regenerate circuit and verify proof
    alt verification passes
        G->>R: Atomically admit design + circuit + proof
    else verification fails
        G-->>H: Reject; real DB stays unchanged
    end
```

## What happens where

### 1. Trusted host: prepare the run

RTLScout opens the real DB and checks that the selected slot and its frozen verification exist. It
then creates:

```text
<work-root>/
├── candidate_db/       disposable, slot-only copy given to the agent
└── workspace/          OpenCode workspace
    ├── AGENTS.md
    ├── opencode.json
    ├── remaining_time
    ├── .opencode/skills/
    └── work/            agent-authored files
```

`candidate_db` contains the trusted slot as it existed at the start: the spec, verification
configuration, admitted designs, Lean spec layers, circuits, and proofs. Its manifest is filtered to
the selected slot.

`$SPIREHDL_DB_PATH` points to this candidate DB inside the agent process. The real DB path is not put
in the prompt, environment, or writable sandbox mounts.

### 2. Untrusted sandbox: design and proof work

OpenCode can inspect the candidate DB and author files under `workspace/work/`. Its normal loop is:

1. Write `work/design.py` using Spire HDL.
2. Run `spire db verify` for feedback.
3. For a Lean slot, use the generated workspace and proof goal to write `D<hash>_Proof.lean`.
4. Run `spire db insert` against the candidate DB.

That insertion is **provisional**. It helps the agent use the normal Spire tools and records a stable
submission, but it does not establish trust: the agent controls the candidate DB and could edit or
fabricate files there.

### 3. Sandbox shutdown

RTLScout waits for OpenCode to finish or for the wall-clock limit. Local mode terminates the complete
process group in a `finally` cleanup, including detached tool processes. Docker mode waits until the
container has stopped. Promotion starts only afterward.

### 4. Trusted host: select what may cross

RTLScout compares the candidate DB with the current real DB and considers only new candidate IDs. For
each candidate it accepts only:

- `design.py`;
- one generated-name `D*_Proof.lean` file when the slot uses Lean.

Missing source/proof files and entries containing symbolic links are rejected. Agent-produced
`design.v`, `Circuit.lean`, metrics, provenance, axiom reports, build logs, and index files are not
trusted for promotion.

Before the designs, Lean library modules the agent admitted with `spire db add-lean-module` (a skill's lemma
file such as `BitHeap.lean`) are admitted into the real DB in their admission order, each built again by Spire's
`add_lean_module` (in a judge container in orchestrated mode); names the real DB already has are skipped. Their
verdicts are in the run report's `modules`.

Candidates are submitted in creation order. If admitting one candidate makes its circuit or proof
available to another candidate from the same run, failed submissions are retried until a pass admits
nothing new. This supports chained delta proofs even when timestamps tie.

### 5. Spire gate: authoritative verification and admission

RTLScout calls Spire's `insert_design(...)` with the harvested source and proof, explicitly targeting
the real DB. Spire then performs the actual gate:

1. Execute/elaborate `design.py` and regenerate Verilog.
2. Generate the AIG representation and check the port contract.
3. Compute the structural hash and check for duplicates.
4. Run the slot's frozen verification:
   - CEC against the golden circuit;
   - frozen simulation; or
   - the Lean proof gate.
5. Recompute metrics.
6. Atomically publish the admitted Design DB entry.

For a Lean slot, the gate generates a fresh `Circuit.lean` from the newly elaborated design. It builds
the submitted `Proof.lean` against `Spec.lean`, approved spec lemmas, and earlier admitted
circuits/proofs read from the **real DB**. It also checks the exact theorem statement and permitted
axioms. Therefore edits made to trusted-looking files in the candidate DB cannot influence the real
gate.

If any step fails, `insert_design` raises an error and no admitted directory is created in the real
DB. The verdict is recorded in `<work-root>/slot_run_report.json`.

## Is this a second gate?

There are two boundaries, but only one authoritative verification mechanism:

| Boundary | Purpose | Trusted? |
|---|---|---|
| Candidate `spire db insert` | Agent feedback and submission recording | No |
| RTLScout promotion boundary | Restricts what crosses from candidate state to the real gate | Yes |
| Real `insert_design` call | Regenerates, verifies, measures, and atomically admits | Yes |

RTLScout does **not** implement another Lean checker or another equivalence checker. Its added boundary
is deliberately small: select `design.py` and `Proof.lean`, reject malformed entries, and invoke the
same Spire gate against trusted real-DB state. The second invocation of the Spire gate is the one that
counts.

## Sandbox modes

### `--mode single-container` (default)

OpenCode runs as a local subprocess. It receives only the candidate DB through its configuration, but
it shares the host filesystem and user permissions. This is convenient for development, not a strong
security boundary against a deliberately hostile agent.

### `--mode orchestrated`

OpenCode runs in a fresh Docker container:

- `<work-root>` is writable and contains the candidate DB;
- the RTLScout repository is mounted read-only;
- an external real DB is not mounted into the container;
- provider network access is enabled for the agent container;
- CPU, memory, timeout, and cleanup policies come from `ContainerSandbox`.

The work root and real DB are forbidden from containing one another, preventing a writable work-root
mount from accidentally exposing the real DB.

Example:

```bash
python rtlscout_cli.py fill-slot \
    --slot mmac \
    --db /data/design_db \
    --model openrouter:z-ai/glm-5.2 \
    --agent-backend opencode \
    --flow direct \
    --mode orchestrated \
    --wall-clock-min 20 \
    --work-root runs/mmac_direct
```

The Docker image must contain the matching Spire version and, for Lean slots, the configured Lean
toolchain.

## Current skill alignment

The direct flow provisions the Design DB skill pack. These skills match the candidate/proposal loop:

- `design-db-inspect`;
- `design-db-eval`;
- `design-db-insert`;
- `design-db-lean-proof`.

Some broader skills do not currently produce promotable state in this flow:

- `design-db-lean-spec` adds a spec layer only to the candidate DB; trusted promotion does not admit
  new spec layers.
- `design-db-dv-prep` changes candidate verification state, while the real gate retains its frozen
  verification.
- `design-db-score` can provide candidate-side feedback, but trusted insertion recomputes metrics.
- `design-db-dispatch` describes subagents that the direct runner does not currently register.

Consequently, a direct-run proof should depend only on spec layers already present in the real DB at the start
of promotion, on Lean library modules (promoted first, see step 4) and on prior designs.

## Known assurance gap: executing `design.py`

This gap is **not yet fixed**. The orchestrated mode contains the agent shell and keeps the real DB
out of that container, but trusted submission subsequently calls Spire in the host process.
`insert_design()` imports and executes the candidate's `design.py` there to obtain its netlist. A
malicious or broken source file can therefore hang, exhaust memory, call `os._exit()`, affect the
host filesystem, or interfere with the in-process gate. The submission loop also has no
per-candidate process boundary, so ordinary exception handling cannot contain all such failures.

Running the whole gate in a container with the real DB mounted writable is not a sufficient fix:
candidate Python could modify that DB directly or interfere with the gate running beside it.

The intended solution is to split Python elaboration from trusted verification:

```text
candidate design.py + source closure
              |
              v
isolated Spire elaborator
  - no network
  - no Design DB mount
  - read-only source, bounded CPU/memory/time
              |
              v
serialized Spire netlist IR
              |
              v
trusted Spire gate
  IR -> Circuit.lean -> check Proof.lean -> atomic DB admission
```

`design.py` remains the submitted, first-class design source: the isolated worker executes it and
returns the resulting circuit IR. Trusted Spire code validates that representation, generates
`Circuit.lean` itself, and checks `Proof.lean` against `Spec.lean`. The worker never supplies
`Circuit.lean` and never sees a writable real DB.

A clean implementation belongs in Spire and would split the current insertion path conceptually
into `materialize_design(...)` and `insert_materialized_design(...)`. RTLScout should continue to
submit `design.py`; it should not copy an agent-generated `Circuit.lean` or treat `design.py` merely
as unrelated provenance. Until that boundary exists, `single-container` and `orchestrated` both
require trusted candidate Python, although orchestrated mode still protects the real DB during the
agent run itself.

## Implementation map

- Candidate DB, agent launch, singular `submit_candidate()` boundary, and batch submission:
  `rtlscout/design_db_slot_run.py`
- Unified `fill_slot` report: `rtlscout/design_db_fill.py`
- Local and Docker sandboxes: `rtlscout/sandbox.py`
- CLI selection: `rtlscout_cli.py`
- Boundary tests: `tests/test_design_db_slot_run.py`, `tests/test_local_sandbox.py`
