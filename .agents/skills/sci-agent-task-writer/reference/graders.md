# Writing the graders (tests/)

Read `task-writing-policy.md` first. Delete unnecessary grading before adding prompt detail,
answer fields, checker components, or rubric criteria.

## First principle: every scored item must measure scientific value

The reward must distinguish **scientifically better work from scientifically worse
work**. Every programmatic component and every rubric criterion must protect something
that matters to the scientific result: correctness, validity, source fidelity,
uncertainty, robustness, reproducibility, interpretation, or the usability of a required
scientific artifact.

Apply the deletion test to every scored item: **if removing this item would not let a
submission with materially worse science earn more reward, the item should not be
scored.** File byte counts, exact prose, preferred headings, cosmetic layout, an arbitrary
named-library preference when equivalent tools are valid, a particular implementation
idiom, or evidence that a command merely appeared are not scientific value. Move
runtime package-integrity rules to deterministic preflight; delete author preferences;
and grade the scientific evidence carried by an artifact rather than its existence,
declared keys/types, headings, or other packaging shape.

Weights must follow scientific consequence. A central result, invariant, source-grounded
claim, uncertainty analysis, or validation that can change the conclusion deserves more
weight than presentation polish. No collection of formatting or bookkeeping points may
outweigh a wrong scientific conclusion. Before deciding whether a requirement belongs in
the deterministic checker or rubric judge, first establish the scientific value it
protects; the sections below decide only **how** that value is graded.

## The deterministic grader tests computable output correctness

The deterministic contract gate and the two scored halves own different KINDS of question,
and the line is absolute:

- **The deterministic grader tests COMPUTATIONALLY DECIDABLE OUTPUTS** — output values are
  compared to the golden, checked against invariants, or reproduced by running submitted
  APIs. If a claim cannot be settled deterministically from artifacts or executable API
  behavior, it does not belong in `check_programmatic.py`.
- **The deterministic preflight tests the REQUIRED RESULT MANIFEST** — exact required
  runtime files must be real, non-empty regular files within bounded verifier limits;
  required JSON must parse strictly, and required PNG figures must decode. This records
  contract validity but is not a source of rubric points or a global score override.
- **The rubric judge tests BEHAVIOUR, CONCEPTS, and SCIENTIFIC MEANING** — methodology,
  reasoning, process, artifact content, and scientific interpretation. Required runtime
  artifact failures pre-score only criteria whose declared `grader_inputs` require the
  unavailable evidence; independent criteria are still judged against the full rubric
  denominator. See `reference/rubric-writing.md`.

Two consequences, both absolute:

**Deterministic graders never read the trajectory** (see below), and never pattern-match
prose or logs. Behaviour is not theirs to grade, and the attempt always degenerates into
keyword search. The rubric judge may read the trajectory when `judge_config.json` attaches it.

**Graders own the computable correctness of `answer.json` values.** Keep those values to the
difficult final answers; intermediate evidence belongs in reproducible artifacts. The rubric must not
award points for declared keys or types, and a judge shown `"efficiency": 0.87` cannot
tell a computed number from a typed one. Every required scientific value must therefore
be checked HERE against the golden or an invariant; a missing or unusable value naturally
fails that substantive check rather than earning or losing a separate shape component.

### Advisory grader-design heuristics (not requirements)

Use the following as authoring suggestions, not validator rules, audit requirements, or
QC pass conditions. A task may depart from them without being defective; act only when the
departure exposes a concrete coverage, discrimination, or calibration problem.

- **Prefer correspondence around important calculations.** When the deterministic checker
  grades an important computed result, consider rubric criteria that assess the scientific
  reasoning behind that same calculation: its derivation or method, assumptions and validity,
  interpretation, and sensitivity or limitations. This is not a demand for strict one-to-one
  coverage. Deterministic-only plumbing and rubric-only scientific judgment can both be valid.
  The rubric must not re-award the exact value; it should assess what the calculation means.
- **Prefer high-weight reasoning chains for central calculations.** Keep linked method,
  assumptions, evidence, and interpretation together when they establish one scientific
  proposition. Split only conclusions that can be independently right or wrong.
- **Do not manufacture easy, low-value answers.** If a requested answer field is easy,
  scientifically minor, and exists mainly to create a small deterministic point, prefer to
  remove both the request and the grade. Keep a diagnostic only when it supports a
  load-bearing validation, invariant, interpretation, or downstream scientific decision.
- An optional implementation-to-reasoning pairing table can reveal disjoint grading surfaces
  or all-or-nothing rubric cliffs. Treat the table as a design aid, never as a shipped artifact
  or compliance checklist.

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
| check_programmatic.py | Bespoke per task. Computable values, invariants, and API behavior vs baked golden evidence. It supplies the selected task type's complete programmatic component (20%–70% of the final reward). |
| llm_judge.py | Canonical, byte-identical copy of the project judge. Never edit it. Never add a local fallback: the judge fails closed by design. |
| judge_config.json | The only judge file you author: task_context, text deliverables, figures. |
| rubric.json | Authored here (single copy; the judge reads it as a sibling). Write it per reference/rubric-writing.md. |
| test.sh | Canonical, hash-pinned orchestrator. It runs check_programmatic + judge and combines them with the fixed split selected by `SCICODE_TASK_TYPE`. The canonical judge performs shared required-artifact preflight, pre-fails only criteria that declare the unavailable artifact in `grader_inputs`, and judges the rest. Always writes reward.txt so a dead verifier cannot strand harbor without one, and records any crashed grader in `setup_errors`. A crashed grader is never a score: the eval run fails and nothing is stored, because a grader that blew up measured nothing. |

`tests/` is a closed interface: these five files are the complete set for every task type. Do not add
helper modules, fixtures, or legacy graders; inline held-out cases and helper functions in
`check_programmatic.py`.

The pre-flight validator also closes the other authored interfaces: `environment/` contains
only the Dockerfile and declared `data/` (`.dockerignore` is forbidden because it can silently
remove declared inputs from the image build). The Dockerfile is single-stage, directly installs
the `anthropic` Python package in that runtime stage, and uses the exact
`COPY data/ /home/agent/data/` instruction whenever data is non-empty. Golden
`solution/code/` and `solution/figures/` must match `task.toml`; `solution/code/` must contain
at least one recognized readable source, script, or notebook, and may contain only textual
data/config auxiliaries alongside it (never prose, images, or compiled/binary artifacts).
`solution/tests/` contains Python self-tests. Extra top-level golden artifacts must be exact
paths in the instruction's Deliverables section and use the validator's closed, broad set of
generated table/array/database/scientific data suffixes; unknown suffixes, documents, source,
compiled files, and images are rejected (code/images still belong in `code/`/`figures/`).
Generated `eval/` state is intentionally outside this allowlist.

`judge_config.json` is exhaustive, not a sampling list. Attach `report.md`, `answer.json`,
every supplemental file in `artifact_files`, every substantive file in `solution/code/`,
and the task-type-owned result directories (`tests/` for Code Generation, `design.md` for
Hypothesis Validation, `intermediate/` for Tool Orchestration, and `validation/` for Error
Diagnosis). Attach each result exactly once. Only the exact external trajectory path may set
`"optional": true`; shipped result artifacts are required.

Every `code_dir` entry must declare `required_files`. Use duplicate-free exact safe paths
relative to that `code_dir` (never globs); use `[]` only when the instruction intentionally
allows arbitrary filenames. `globs` control any additional files exposed to the judge, while
`max_files` must cover the unique union of `required_files` and all glob-matched golden files
so no authored evidence is silently dropped.

There is no `check_structural.py`. The canonical judge performs a non-scoring deterministic
preflight over the exact required result manifest: required files must be real, non-empty
regular files within bounded verifier limits, required JSON must parse strictly, and required
PNG figures must decode. It records every failure, pre-scores only criteria whose declared
`grader_inputs` depend on failed evidence, and continues judging unaffected criteria. The full
rubric denominator remains fixed. Never spend rubric weight on file existence, byte count,
parseability, image decodability, headings, or other packaging bookkeeping.
Every task type ships `check_programmatic.py` as its complete deterministic component. Its
top-level share is fixed by task type; Literature Synthesis uses the smallest share (0.20)
and restricts it to genuinely computable structured outputs or invariants, leaving semantic
source fidelity and assumption auditing to its 0.80 rubric.

## check_programmatic.py

Compares the agent's answer.json (and other checkable artifacts) against
golden values within stated tolerances, plus any computable invariant checks
the task needs (conservation, symmetry, witness validity, independence gates).
Every component must be load-bearing: failing it must identify a materially worse
scientific result, invalid computation, or broken scientific API. A required evidence
artifact may be a prerequisite only when the same component substantively computes on its
content; never award a separate programmatic point for presence or shape. Do not spend
programmatic credit on packaging that deterministic preflight owns.
For Code Generation and Error Diagnosis it must also carry held-out
generalization cases, inlined as `HIDDEN_CASES`: inputs that differ from every
example in the prompt, expected outputs baked from solve.py. Prefer behavioral
verification (import and run the agent's code, rerun the patched pipeline)
over brittle proxies (exact line numbers, exact patch text, root-cause prose,
keyword matching).

### Weighted deterministic components are allowed and preferred

Programmatic weights are not reserved for the rubric. Assign every distinct deterministic
component an explicit positive finite relative weight, expose that weight in the component's
result record, and compute one normalized linear score:

`sum(weight for each passed component) / sum(weight for every component)`.

The primary scientific answer, decisive result, central invariant, or required API behavior
must carry more total programmatic weight than secondary summaries, diagnostics, or
cross-consistency checks. Use weights to reflect scientific consequence just as rubric weights
do, while keeping the two surfaces on different properties: the rubric must not re-award exact
computable correctness. Weights need not sum to one in source because division by their total
normalizes them, and they need not be equal. Fix them before calibration; model pass rates must
not change them.

Treat unequal additive shares as weights, not caps. For example, assigning 60% of the
programmatic score to the primary answer and 40% to independently verified execution is a
valid linear weighting when that allocation matches scientific consequence. Failure of the
primary answer then loses its declared 60% share; it does not retroactively erase the 40%
earned elsewhere. A cap instead conditionally limits or overwrites the score after components
have earned credit, such as `score = min(score, 0.5)`, `score = 0`, or `return 0.4` when a
designated check fails. Never use such a cap.

Make normalization itself prove the score is in `[0, 1]`. Never clamp an unnormalized result
with `min` or `max`; that hides invalid weights or arithmetic instead of fixing them.

Linear weighting preserves independent partial credit: when a component fails, the submission
loses exactly that component's declared share. Do not simulate importance with a `critical`
group, whole-score cap, forced zero, early return, multiplicative penalty, or post-hoc override.
Those nonlinear cliffs erase credit earned on unrelated correct work. Packaging and required-file
shape receive no weight because deterministic preflight owns them.

### A correct submission must never fail a check

This is the rule every other grader rule serves, and the one QC now blocks on (verifier
dimension **K**). A check that fails correct work does not just mislabel a task — it moves a
model's reward, and the difficulty gate cannot tell "the model got the science wrong" from
"the grader is broken". Blind review of the shipped corpus found this in **9 of 9** task
graders; in one task it produced **100% of all observed model failures** — every one a
formatting artifact, not a science error — and inverted the overall ranking against the
programmatic score.

Before submitting, take every check and ask: **could a submission that did the science
correctly, but wrote it differently, fail this?** The seven ways it happens, all found in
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
7. **Never hand-roll the import of the agent's module.** Use `load_agent_module()` from the
   `check_programmatic.py` template. A bare
   `spec_from_file_location` / `module_from_spec` / `exec_module` sequence omits
   `sys.modules[spec.name] = mod`, and `dataclasses` resolves string annotations through
   `sys.modules[cls.__module__].__dict__` — so a submission declaring a `@dataclass` under
   `from __future__ import annotations` dies at import with
   `AttributeError: 'NoneType' object has no attribute '__dict__'`, every check records
   "could not load agent code", and the entire programmatic component scores 0.0. It is
   silent: the checker exits 0 and passes `grader_robustness`, so it reads as a real model
   failure and lands straight in the calibration number. Observed in the wild taking a
   frontier model from 0.7648 to 0.2458 on a task whose science it had solved.

### Never grade by keyword search

**No substring, keyword, or regex search may decide a score.** Not over the
report, not over the agent's code, not over logs, not over the trajectory. A
grader either verifies a fact structurally or does not check it at all: parse
the JSON, parse the DIMACS, import the module and call it, run the checker's own
solver against the agent's CNF. `"--quiet" in text` is not verification — it
matches a comment, a docstring, or a README as readily as a real invocation, and
a reward computed from it is noise. This is the same rule qceval's own layers
follow: structural facts (AST, parsed schema) or nothing.
Parsing is only a means to evaluate a substantive invariant or behavior here; successful
parsing, key presence, or declared type by itself is not a scored programmatic fact.

### Grade the RESULT, not the PROCESS. Never read the trajectory.

**The deterministic grader must not open the trajectory.** Not `check_programmatic.py`.
Process — which tools ran, in what order, with which flags —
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
- For each requested numerical final answer, acceptance tolerances match the prompt. Do not
  create intermediate answer fields merely to expose checker tolerances.
- Grade outcomes, not implementation. If several scientifically valid
  approaches exist, any of them must pass: no checks on function names,
  algorithm choice, or intermediate structure unless the prompt fixed them as
  part of the contract.
- Agent-chosen values (solver names, seeds, measured runtimes, free-text
  identifiers) receive no standalone presence/type component and are never compared to the
  golden run's choices. When one is an input to a substantive scientific check, accept every
  prompt-permitted choice and score only the resulting invariant or behavior.
- Stay within the scientific question and requested artifacts. Mechanical acceptance rules must
  be visible, but the prompt need not enumerate the rubric's reasoning decomposition, expected
  inference, or failure modes.
- Weight checks by scientific consequence. For every component, name the worse
  scientific conclusion, invalid result, or unusable evidence that would receive credit
  if the component were removed. Give the primary answer/result the largest total share,
  use a positive finite weight for every component, and normalize the earned weights by the
  total. If there is no scientific consequence, delete the component rather than inventing
  importance for it.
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
