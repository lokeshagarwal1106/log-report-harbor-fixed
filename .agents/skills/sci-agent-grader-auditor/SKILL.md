---
name: sci-agent-grader-auditor
description: Audit and repair the grading system of an already-written Sci Agent task. Use after instruction.md, task.toml, the golden solution, and tests/ exist, especially for grader coverage reviews, rubric reviews, false-positive or false-negative investigations, hidden-expectation checks, calibration debugging, and pre-review verifier hardening. Do not use for initial task scaffolding or first-draft authoring; use sci-agent-task-writer for that.
---

# Sci Agent Grader Auditor

Run a separate post-authoring audit across the task contract, golden, deterministic
checkers, rubric, judge configuration, and active QC gates. Treat the graders as one
system: a task is not sound merely because each file looks reasonable in isolation.

## 1. Establish scope and baseline

Locate the completed task directory. It must already contain `instruction.md`,
`task.toml`, `solution/`, and `tests/`. If those are still being drafted, return to
`$sci-agent-task-writer` first.

Honor the requested mode:

- For **audit**, **review**, or **diagnose**, inspect and report without editing.
- For **fix**, **repair**, **harden**, or **update**, implement the findings and validate them.

Inspect `git status` and the existing diff before changing anything. Preserve unrelated
and concurrent work. Run the task validator once before edits so pre-existing failures
remain distinguishable from regressions.

## 2. Load the grading rules

Read `references/audit-checklist.md` in full. Then read these sibling task-writer
references in full before auditing graders:

- `../sci-agent-task-writer/reference/task-writing-policy.md`
- `../sci-agent-task-writer/reference/graders.md`
- `../sci-agent-task-writer/reference/rubric-writing.md`
- `../sci-agent-task-writer/reference/local-testing.md`
- the matching `../sci-agent-task-writer/reference/task-types/<type>.md`

Derive `<type>` from `task.toml [metadata].task_type`, replacing underscores with
hyphens for the reference filename. Project instructions and explicit user policy remain
authoritative. Flag any QC fix that would leak an answer or method, erase a genuine ambiguity,
restore intermediate answer fields, or add scientifically empty criteria.

## 3. Reconstruct the contract

Read `instruction.md`, the four allowed `task.toml [expected_output.schema]` lists
(`answer_json_keys`, `code_files`, `figures`, and `artifact_files`), the completed
golden, and all of `tests/`. Report structure comes only from the agent-visible
instruction; the rubric may mirror it but neither the rubric nor `task.toml` may invent
it. Build the checklist's atomic ask-to-grader
coverage table in working notes. Do not commit intermediate phase JSON or audit
artifacts to the task.

Keep the first pass bounded: inspect the contract, schema, checker source, rubric,
`solution/answer.json`, and golden report before opening large datasets, PDFs, generated
artifacts, or implementation trees. Use targeted search and load deeper evidence only
when a concrete coverage, convention, tolerance, or source-faithfulness question needs
it. Do not exhaustively re-solve the science merely to begin the grader audit.

Classify required runtime file existence and non-emptiness as deterministic preflight, then
resolve every scientifically meaningful row to exactly one substantive owner: programmatic,
rubric, or a justified minor omission. Rubrics own report/figure semantics, reasoning, and
scientific interpretation — never bare artifact presence or packaging shape. For
all tasks, objectively computable values and declared API behavior need programmatic
verification. Literature Synthesis reserves its 0.20 programmatic share for genuinely
decidable structured outputs or invariants; its self-contained rubric owns attribution,
cross-source reasoning, and assumption auditing while shared preflight owns the file manifest.
Every significant scientific ask needs a
load-bearing check.

## 4. Audit both error directions

Review the active grading surfaces together, organized by requirement rather than by
filename:

- **False positives:** empty, malformed, copied-example, hard-coded, fabricated, or
  scientifically wrong work must lose the relevant credit.
- **False negatives:** correct work using a different valid method, type carrier,
  ordering, notation, serialization, seed, or convention must receive the same credit.

Trace every enforced unit, index base, normalization, ordering rule, RNG interpretation,
schema key, enum, and tolerance back to the prompt. Reject path-, cwd-, host-, user-,
environment-, or golden-marker-dependent scoring. Grade conclusions and execution
evidence, not fluent descriptions or internal agreement among fabricated artifacts.

## 5. Repair without changing engine machinery

When authorized to fix, apply the policy's repair order. First delete a requirement whose
removal does not admit materially worse science. Disclose an expectation only when it is both
necessary and mechanically acceptance-bearing. Keep scientific reasoning outcome-level in the
prompt, precise in the rubric, and open to every defensible method or interpretation.

Never hand-edit the canonical `tests/llm_judge.py`, `tests/test.sh`, or
`solution/solve.sh`; they are hash-pinned engine files. Author or repair only the bespoke
checkers, `rubric.json`, `judge_config.json`, and—when the contract itself is defective—
the authored prompt/schema/golden files.

Set both programmatic-component and rubric weights from scientific significance. A normalized
linear programmatic weighting is intentional: give the primary scientific answer/result more
total weight than secondary diagnostics, and let each failure remove only its declared share.
Unequal additive shares are weights, not caps. A cap conditionally limits or overwrites credit
earned by other components after one check fails. Do not use score caps, forced zeroes, early
returns, multiplicative penalties, `critical` groups, clamps, or post-hoc overrides. Require
normalization itself to prove the score remains in `[0, 1]`. Calibration may
reveal a missing discriminator or prompt leakage, but model pass/fail rates must not reprice
existing criteria. Do not run or edit the disabled rubric pipeline, synth, or refinement
automation.

## 6. Validate the completed audit

From the repository root, run the sibling validator:

```bash
python3 .agents/skills/sci-agent-task-writer/scripts/validate_task.py <task-dir>
```

Then run the checklist's adversarial matrix in the task image and the active qceval
layers relevant to the changes. The golden must pass, degenerate and malformed outputs
must fail safely, wrong mutations must lose the owned credit, output paths must not
change scoring, and at least one correct alternative must pass every freedom-bearing
check. If Docker, credentials, or another capability is unavailable, complete all safe
static checks and report the unexecuted gate explicitly.

Finish with `git diff --check` and review the final diff across prompt, schema, golden,
and all graders for new contradictions.

## 7. Hand off

Lead with the verdict. For review-only work, list concrete defects with file and line
references, ordered by severity. For repair work, summarize the corrected coverage and
fairness properties, validation performed, remaining warnings, and any gate that could
not run. Do not present model difficulty as proof that a grader is correct.
