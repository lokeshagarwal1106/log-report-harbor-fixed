# Writing the graders (tests/)

## The graders test OUTPUT. Only output.

The two halves of the grade own different KINDS of question, and the line is absolute:

- **The deterministic graders test OUTPUT** — what the agent produced. The values in
  `answer.json`, the artifacts on disk, schema and types. An output is graded by
  **computing on it**: compared against a golden baked from solve.py, checked against an
  invariant, reproduced by re-running the submitted code. If a check cannot be settled by
  computation, it does not belong in a grader.
- **The rubric judge tests BEHAVIOUR and MEANING** — how the agent worked (the trajectory:
  did it really run the tools, use each observation, recover from errors) and what it
  understood (the report: is the method justified, the interpretation sound). No
  computation settles these. See `reference/rubric-writing.md`.

Two consequences, both absolute:

**Graders never read the trajectory** (see below), and never pattern-match prose or logs.
Behaviour is not theirs to grade, and the attempt always degenerates into keyword search.

**Graders own `answer.json` outright.** The rubric may not grade a value — a judge shown
`"efficiency": 0.87` cannot tell a computed number from a typed one. So every required
value in `answer.json` must be checked HERE, against the golden. A value no grader checks
is a value nobody checks: it is unearned credit the agent gets for typing, and the rubric
cannot rescue it.

## The verifier container

At grade time the verifier container
has `/tests/` (read-only), the agent's `/home/agent/results/`, the agent's ATIF
trajectory at `/logs/agent/trajectory.json` (written by Harbor before the
verifier runs; the agent's raw session logs are under `/logs/agent/sessions/`),
and `/home/agent/data/` (read-only, the same `environment/data/` the agent
saw). It does NOT contain task.toml, README.md, or solution/, so any golden value
a checker compares against must be baked into the checker itself, produced by
running solve.py; never type expected values by hand. A checker MAY read the
task's input data from `/home/agent/data/` (e.g. to recompute an expected value
or rerun the agent's code against it).

To grade a trajectory-aware rubric item, wire the trajectory into `judge_config.json`
as a `text_deliverables` entry with `"path": "/logs/agent/trajectory.json"` and
`"optional": true`. The judge recognizes the exact `trajectory.json` basename,
validates its event structure, compacts each event, and truncates head+tail so a long
run's start and end both reach the judge. Without the path entry, trajectory rubric
items have no evidence and fail closed.

## Files

| File | Ownership |
| --- | --- |
| check_programmatic.py | Bespoke per task. Numeric/scientific checks vs baked golden values. |
| check_structural.py | Bespoke per task. File existence and shape checks, no science. |
| llm_judge.py | Canonical, byte-identical copy of the project judge. Never edit it. Never add a local fallback: the judge fails closed by design. |
| judge_config.json | The only judge file you author: task_context, text deliverables, figures. |
| rubric.json | Authored here (single copy; the judge reads it as a sibling). Write it per reference/rubric-writing.md. |
| test.sh | Canonical, hash-pinned orchestrator. Normally runs both deterministic graders plus the judge and combines 0.30 × programmatic + 0.70 × judge; Literature Synthesis runs structural + judge at 0.15/0.85. Always writes reward.txt so a dead verifier cannot strand harbor without one, and records any crashed grader in `setup_errors`. A crashed grader is never a score: the eval run fails and nothing is stored, because a grader that blew up measured nothing. |

## check_structural.py

Shape only, leave the science to check_programmatic.py and the rubric:
required files exist, answer.json parses and has the required keys with the
right types and enum values, report has the required sections and minimum word
count, figures exist and are valid non-empty images. Do not fail on harmless
extras the agent produced.

## check_programmatic.py

Compares the agent's answer.json (and other checkable artifacts) against
golden values within stated tolerances, plus any scientific-invariant checks
the task needs (conservation, symmetry, witness validity, independence gates).
For Code Generation and Error Diagnosis it must also carry held-out
generalization cases, inlined as `HIDDEN_CASES`: inputs that differ from every
example in the prompt, expected outputs baked from solve.py. Prefer behavioral
verification (import and run the agent's code, rerun the patched pipeline)
over brittle proxies (exact line numbers, exact patch text, root-cause prose,
keyword matching).

### A correct submission must never fail a check

This is the rule every other grader rule serves, and the one QC now blocks on (verifier
dimension **K**). A check that fails correct work does not just mislabel a task — it moves a
model's reward, and the difficulty gate cannot tell "the model got the science wrong" from
"the grader is broken". Blind review of the shipped corpus found this in **9 of 9** task
graders; in one task it produced **100% of all observed model failures** — every one a
formatting artifact, not a science error — and inverted the overall ranking against the
programmatic score.

Before submitting, take every check and ask: **could a submission that did the science
correctly, but wrote it differently, fail this?** The six ways it happens, all found in
shipped tasks:

1. **No substring may decide a score** (see below).
2. **Never grade format as science.** Compare sets as sets — not list order. Compare intervals
   as normalized tuples — not serialized strings. Never require a key the prompt did not
   specify, and never penalize a submission for reporting *more* than the golden (a zero-valued
   count key the golden's `Counter` omits is not an error).
3. **If the instruction does not pin a convention, you may not grade it.** Either pin it in the
   prompt or accept every defensible reading. Two frontier models were docked for using the
   *source paper's own* convention where the golden silently chose another.
4. **Coerce, never gate on type.** `np.asarray(a) == np.asarray(b)` — not `a == b` (which raises
   `ValueError` on an array), not `isinstance(x, np.ndarray)` (which rejects a numerically
   identical list). Never parse the agent's source layout: a `^def test_` regex missed a better
   test suite written with pytest classes.
5. **Never grade tighter than the quantity's own noise floor.** Not floating-point summation
   order at rtol 1e-6. Not a bootstrap CI bound so tight a third of legitimate seeds fail. And
   never a **relative** tolerance on a quantity whose true value is **zero** (a constraint
   residual, a machine-precision error) — that is meaningless and fires on correct work; use an
   absolute bound.
6. **A checker may never contradict its own instruction.**

### Never grade by keyword search

**No substring, keyword, or regex search may decide a score.** Not over the
report, not over the agent's code, not over logs, not over the trajectory. A
grader either verifies a fact structurally or does not check it at all: parse
the JSON, parse the DIMACS, import the module and call it, run the checker's own
solver against the agent's CNF. `"--quiet" in text` is not verification — it
matches a comment, a docstring, or a README as readily as a real invocation, and
a reward computed from it is noise. This is the same rule qceval's own layers
follow: structural facts (AST, parsed schema) or nothing.

### Grade the RESULT, not the PROCESS. Never read the trajectory.

**The deterministic graders must not open the trajectory.** Not `check_programmatic.py`,
not `check_structural.py`. Process — which tools ran, in what order, with which flags —
is the **rubric judge's** job, and the trajectory is already wired to it through
`judge_config.json` (using the trajectory path above). A deterministic grader that
reads it breaks three ways at once: it stops being outcome-based (a different but
valid route to the same correct result fails), it becomes model-unfair (codex,
claude-code and gemini-cli emit different tool-call shapes, so a grader tuned to one
quietly penalizes the others, and that lands straight in the calibration number), and
it couples the task's reward to an agent-harness format that will change.

What the graders own is the **result**, verified **mathematically** on the agent's
artifacts, in a way that cannot be faked because the maths has to hold: does the
witness assignment satisfy the CNF, does the coloring avoid the monochromatic
pattern, does the checker's **own** solver refute the upper bound, is the conserved
quantity conserved. A correct result is a correct result however it was obtained.

What the graders must never do is read agent-authored files as a record of agent
behaviour. Everything under `results/` — code, logs, JSON, the pipeline script — is
written by the agent and can be fabricated by it. A `.log` that is merely non-empty,
a script that merely exists or exceeds some byte count, a `{"status": "UNSAT"}` the
agent typed: none of these show that a solver ran, and no amount of pattern-matching
over them will. Verify the artifact's *content* mathematically, or leave the question
to the judge.

## Fairness rules (both checkers)

A checker that can fail a correct solution or pass a hollow one invalidates
the task. Before submitting, verify every rule:

- Expected values are generated by solve.py at build time, never hand-typed.
- Tolerances match what the prompt states. Do not demand precision the prompt
  never specified, and do not silently use a different tolerance than the one
  documented (single-source it in the checker, not in test.sh flags).
- Grade outcomes, not implementation. If several scientifically valid
  approaches exist, any of them must pass: no checks on function names,
  algorithm choice, or intermediate structure unless the prompt fixed them as
  part of the contract.
- Agent-chosen values (solver names, seeds, measured runtimes, free-text
  identifiers) are checked for presence and type only, never compared to the
  golden run's choices.
- Grade only what the prompt asked for. A requirement that appears in a
  checker but not in instruction.md is a hidden expectation and a rejection
  reason.
- After all task files and graders exist, use `$sci-agent-grader-auditor` for the
  separate cross-grader coverage and false-negative audit.
- Audit conventions end to end. Units, indexing, normalization, ordering, RNG
  interpretation, schema names, and enum meanings must agree across
  `instruction.md`, `task.toml`, solve.py, baked references, and the checker.
- No side channels or golden fingerprinting. A score must not depend on the output
  directory string, cwd, hostname, username, environment variables, or magic tokens
  that occur only in the golden. Never read `solution/`, README.md, task.toml, or any
  reviewer-only file at grade time. Reading declared agent output and
  `/home/agent/data/` is legitimate; importing or executing submitted code is
  legitimate when the task requires behavioral verification.
- Not passable by hardcoding: any input the checker exercises must differ
  from the examples shown in the prompt (this is what HIDDEN_CASES are for).
- Missing or malformed agent output scores 0 gracefully. Checkers must not
  crash the harness on bad input, and must not award points for it either.
  QC proves this directly: it runs each checker against an EMPTY results dir
  and requires exit 0 with a parseable result JSON scoring at most 0.05.
- **Always exit 0.** A checker's exit code reports whether the CHECKER ran, not
  whether the submission was good — the score goes in the result JSON. `test.sh`
  treats a nonzero exit as a harness failure and replaces your score with a
  setup_error, so `return 0 if score >= 0.999 else 1` silently throws away every
  legitimate partial score (including an honest 0.0) and reports it as a broken
  verifier. Exit nonzero only if the checker itself could not run.
- Isolate each check. Wrap every component that imports or runs agent code so
  one failure scores only that component 0, never the whole checker: a single
  exception must not wipe out credit already earned on independent checks. Use
  the `_safe_check` helper in the check_programmatic.py template.
- Deterministic: no network, no randomness without a fixed seed, no
  wall-clock dependence.
- **Tolerances come from the computation, not from comfort.** Derive each
  tolerance from how the quantity is actually produced: a deterministic
  recomputation gets a tight absolute tolerance; a quantity that varies with a
  legitimate implementation choice gets a tolerance that covers that variation,
  measured. If a graded value depends on an arbitrary convention the prompt does
  not fix (e.g. how a `SeedSequence` child becomes an int seed), **widen the
  tolerance to cover the convention's spread — do not prescribe the convention**.
  Prescribing RNG plumbing turns a science question into a compliance question
  and fails correct solutions that chose a different, equally valid convention.
  A tolerance tighter than the freedom the prompt allows is fake discrimination:
  it "catches" wrong answers only by also failing right ones. If a defect is no
  longer separable at the honest tolerance, catch it on a field where its
  signature is large, or in the rubric — not by tightening past what the prompt
  pins down.
- Sanity-check both directions before submitting: the golden solution scores
  full marks, and a degenerate submission (empty results, copied prompt
  examples) scores near zero.
- Exercise correct alternatives, not only the golden. For every check with
  implementation freedom, construct at least one scientifically correct variant
  using a different valid carrier, ordering, convention, or method and prove it
  receives the same credit.

To run the verifier end-to-end on your machine before pushing, see `reference/local-testing.md`.
