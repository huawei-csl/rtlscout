---
name: design-db-eval
description: Advisory correctness check of a candidate design against a slot's verification oracle — PASS/FAIL, admits nothing, writes nothing. The iteration step before design-db-insert.
---

# Check a candidate against a slot (advisory)

Runs exactly the check the insert gate applies — the slot's set oracle (CEC for combinational
slots, the frozen trace testbench for sim tiers) — but **admits and writes nothing**. Iterate
here until PASS, then submit through the gate (design-db-insert skill).

```
spire db verify cand.py --slot <name|key>     # spire design: elaborated exactly as insert would
spire db verify cand.v  --slot <name|key>     # Verilog candidate
```

Output: `{"verdict": "PASS"|"FAIL", …}` (exit 2 on FAIL, with the reason). A "no verification
set" error means the slot's oracle isn't configured — for sequential slots see the
design-db-dv-prep skill.

## What would it cost?

```
spire db cost cand.py --slot <name|key> [--objective area|delay|adp|arp|warp] [--metric transistors|aig]
```

Prints the area and delay the gate would stamp, the objective (default: the slot's own, else `adp`) and the best
admitted design with `ratio_to_best`; admits and writes nothing. It is not a correctness check: only a contract
slot's testbench is run (a design that fails it has no cost, exit 2), no CEC and no proof (`not_checked` lists what
was left out).

## Notes

- Advisory means advisory: a PASS here does not admit the design. `spire db insert` re-runs the
  same verification authoritatively and is the only path into the DB.
- Port mismatches fail fast with the expected port list — fix the interface, not the oracle.
