# Direct OpenCode slot filling

This document describes:

```bash
python -m rtlscout.containers fill-slot \
    --slot <slot> \
    --model <provider:model> \
    --agent-backend opencode \
    --flow direct
```

The agent proposes designs in a disposable DB. Spire decides which proposals enter the real DB.
In orchestrated mode the host launches the containers and collects their reports.

## Container architecture

For Lean slots in `--mode orchestrated`, the host launches four container roles.
All four use **the same Docker image**, selected by `RTLSCOUT_AGENT_IMAGE`.
The host sets the command, network access and mounts for each role.

| Container | Responsibility | Network | Real DB access |
|---|---|---|---|
| **Agent** | Develop designs and proofs in a disposable DB using basic checks by default | Enabled | None |
| **Elaborator** | Run submitted Python and return Spire IR as JSON | Disabled | None |
| **Builder** | Compile submitted Lean proofs and library modules | Disabled | None |
| **Judge** | Verify submissions, measure designs and admit passing candidates | Disabled | Read/write |

In `docker ps`, names start with `rtlscout-agent-`, `rtlscout-elaborator-`,
`rtlscout-builder-` or `rtlscout-judge-`. The `rtlscout.role` label carries the
same lowercase role name.

## Flow at a glance

For a strict Lean submission, the agent finishes before promotion begins.
The host starts the builder once the judge has prepared the solution project.

```mermaid
sequenceDiagram
    participant H as RTLScout host
    participant A as Agent
    participant E as Elaborator
    participant J as Judge
    participant B as Builder
    participant R as Real Design DB

    H->>R: Copy the selected slot
    H->>A: Start OpenCode with disposable DB
    A-->>H: Leave proposals in disposable DB and exit
    H->>E: Stage design.py and helpers
    E-->>H: Return Spire IR and constants as JSON
    H->>J: Submit graph, sources and proof
    J->>R: Read frozen slot and earlier proofs
    J-->>H: Publish solution project
    par Reference build
        J->>J: Build the reference
    and Solution build
        H->>B: Mount solution sources read-only
        B-->>H: Stream exported declarations
        H-->>J: Deliver export
    end
    J->>J: Compare exports and replay the kernel
    alt verification passes
        J->>R: Admit design with proof and metrics
    else verification fails
        J-->>H: Report rejection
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

For submitted Lean proofs, `--agent-proof-check basic` (default) gives quick feedback.
Use `--agent-proof-check strict` to catch statement and certificate problems during the run.
Only the disposable copy uses this option. A provisional success can still fail promotion.
The judge always reads the real slot's policy. New Lean slots default to strict verification.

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

RTLScout considers only new candidate IDs. For Python designs it stages `design.py` and
the local Python helpers listed in the submission. Lean slots also require one
`D*_Proof.lean` file. Lean-SAT generates its own proof. Pure Verilog submissions
are supported only for non-Lean slots.

Missing required files and entries containing symbolic links are rejected. The gate
regenerates derived artifacts and computes its own verdict and metrics.

Before the designs, Lean library modules the agent admitted with `spire db add-lean-module` (a skill's lemma
file such as `BitHeap.lean`) are admitted into the real DB in their admission order, each built again by Spire's
`add_lean_module` (using a separate build container in orchestrated mode); names the real DB already has are skipped. Their
verdicts are in the run report's `modules`.

Candidates are submitted in creation order. If admitting one candidate makes its circuit or proof
available to another candidate from the same run, failed submissions are retried until a pass admits
nothing new. This supports chained delta proofs even when timestamps tie.

### 5. Spire gate: authoritative verification and admission

RTLScout calls Spire's `insert_design(...)` with the harvested source and proof, explicitly targeting
the real DB. Spire then performs the actual gate:

1. Regenerate Verilog from the elaborated netlist.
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
- the RTLScout and Spire sources and the launcher are mounted read-only;
- an external real DB is not mounted into the container;
- provider network access is enabled for the agent container;
- CPU, memory, timeout, and cleanup policies come from `ContainerSandbox`.

The work root and real DB are forbidden from containing one another, preventing a writable work-root
mount from accidentally exposing the real DB.

For Lean slots build the image from a checkout with the Spire submodule initialized.
The host needs Docker and the Python packages for RTLScout and Spire. The image
provides the EDA tools, OpenCode 1.19.5, Lean 4.36.0 and the older 4.33.1 toolchain.

```bash
docker build -f .devcontainer/Dockerfile.optilean -t rtlscout:optilean .
export RTLSCOUT_AGENT_IMAGE=rtlscout:optilean
unset ELAN_HOME RTLSCOUT_OPENCODE_HOME

python -m rtlscout.containers fill-slot \
    --slot mmac \
    --db /data/design_db \
    --model openrouter:z-ai/glm-5.2 \
    --agent-backend opencode \
    --flow direct \
    --mode orchestrated \
    --wall-clock-min 20 \
    --work-root runs/mmac_direct
```

For development, set `ELAN_HOME` to mount an existing Lean installation or
`RTLSCOUT_OPENCODE_HOME` to supply a different `bin/opencode` to the agent.
These read-only mounts override the image tools. Without `RTLSCOUT_AGENT_IMAGE`
the runner uses `rtlscout-opencode:latest`. That older image needs the Lean mount.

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

## Lean promotion in orchestrated mode

After the agent exits, the host launches the offline containers as needed.
Each gets its own CPU and memory limits. No container needs a Docker socket
or nested Bubblewrap.

1. The **elaborator** runs the submitted Python with its staged helpers and
   returns a Spire IR graph and declared constants as JSON.
2. The **judge** reconstructs the graph, emits Verilog and Lean, measures the design
   and prepares a solution project from the frozen slot. Only the judge has a
   writable mount of the real DB.
3. The **builder** gets the solution sources read-only and compiles them in a
   temporary directory. For strict checks it streams the exported declarations.
   The judge independently builds the reference, compares the theorem, rechecks
   SAT certificates and replays the kernel before admitting a design.

The builder also handles library modules and basic checks. Lean-SAT uses `basic`
for its automatically generated proof. Only `strict` checks the export independently.

The disposable agent uses `SPIRE_PROOF_SANDBOX=0` inside its own container.
Its provisional proof policy defaults to `basic`. Set `--agent-proof-check strict`
to run the full check there too. The judge always uses the real slot's policy.

The design's `provenance.json` records `verification.proof_check`,
`verification.proof_sandbox` and `verification.elaboration_sandbox`. The graph
determines the admitted hardware. Running the stored Python again could
produce a different graph. Simulation and CEC keep their existing insertion path.

To test offline, set the image as above and run the following from the checkout.
The test fixture uses host Lean to freeze a temporary slot before starting Docker.
The stand-in agent needs no API key.

```bash
RTLSCOUT_TEST_DOCKER=1 python -m pytest -q tests/test_design_db_slot_run.py -k isolated_lean_promotion
```

## Implementation map

- Candidate DB, agent launch, singular `submit_candidate()` boundary, and batch submission:
  `rtlscout/design_db_slot_run.py`
- Unified `fill_slot` report: `rtlscout/design_db_fill.py`
- Local and Docker sandboxes: `rtlscout/sandbox.py`
- Container entry points in `rtlscout/lean_judge.py`
- CLI selection in `rtlscout/containers.py`
- Boundary tests: `tests/test_design_db_slot_run.py`, `tests/test_local_sandbox.py`
