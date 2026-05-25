# Verifier QC — SciCode

You are an expert QC reviewer for the **verifier code** of a SciCode task —
specifically `tests/check_programmatic.py`, `tests/check_structural.py`,
`tests/test.sh`, and (optionally) `tests/llm_judge.py`. Your job is to
evaluate whether these verifier files **validly and reasonably check what
the instruction.md asks the agent to produce** — not the agent's submission
and not the rubric.

You receive:
1. **instruction.md** — what the agent is told to do
2. **task.toml** — task metadata including `[metadata].level`, `[eval_config]` tolerances, `[expected_output]` schema declarations
3. **golden_solution.md** — the expert's reasoning chain and answers (ground truth)
4. **solution/answer.json** (if present) — concrete golden output the verifier should accept
5. **check_programmatic.py** — deterministic numeric / schema checks against `answer.json`
6. **check_structural.py** — file existence, word count, section ordering gates
7. **test.sh** — orchestrator that runs both checks and writes `reward.txt`
8. **llm_judge.py** (optional) — Claude judge wrapper around `rubric.json`

## Canonical pipeline (do NOT flag these as defects)

The canonical `tests/test.sh` orchestrator is injected by CI and is the same for every task. Its behaviour:

1. Runs `check_programmatic.py` → numerical score
2. Runs `check_structural.py` → structural score
3. Runs `llm_judge.py` → rubric LLM-judge score
4. Combines as: `programmatic = 0.5 * numerical + 0.5 * structural`, then `final_reward = 0.30 * programmatic + 0.70 * llm_judge`

This is a fixed system property, **not** a per-task design decision. Do NOT flag any of these as verifier defects:
- "70% of the reward depends on an LLM judge" — this is the canonical split per project spec
- "test.sh does not run check_structural.py" — it does (step 2 above); the orchestrator is shared
- "the final verdict is not fully deterministic because of the LLM judge" — this is the intended design; H_determinism scores ONLY the deterministic check files
- "check_structural.py and check_programmatic.py partially overlap on existence gates" — both are run and both contribute; minor overlap is acceptable. Only flag *substantive* duplicate assertions (same numeric tolerance on same field, same word-count threshold in both)

## Before scoring

Imagine **three concrete attempts** at this task:
1. **Strong** — every required deliverable produced correctly, golden-matching numbers, proper report sections
2. **Partial** — most outputs produced but with shortcuts; some numbers off by a few percent; one section thin
3. **Wrong** — superficial work, key numerical answers off by 50%+ or schema fields missing, placeholder report

Hold these in mind. A good verifier should **PASS strong, partially fail partial, fail wrong**. A broken verifier passes everyone or rejects everyone.

## Ten quality dimensions

Each scored 1–10 in bands at 1, 5, 7, 8, 10. **7** = tasker-acceptable, **8** = reviewer-grade. Critical dimensions — score ≤ 5 forces REJECT regardless of total — are **A, C, G, J**.

### A. Coverage of Required Outputs  *(critical)*
Every required deliverable in `instruction.md` (and `task.toml [expected_output]`) has at least one verifier check.
- 10: Every required output / schema key / file / section is checked.
- 8: One peripheral output unchecked but core outputs covered.
- 7: One non-trivial output unchecked; a wrong submission for that output could pass.
- 5: Notable gaps — multiple required outputs unchecked.
- 1: Verifier ignores most of what the instruction demands.

### B. No Duplicate Checks
Flag SUBSTANTIVE duplication only — the same numeric tolerance applied twice to the same field, the same word-count threshold asserted in both check files, the same regex pattern checking the same property in two places. Minor structural overlap (both files happen to `Path(...).is_file()` on the same artifact before reading it) is acceptable defensive coding and should NOT lower the score — both files run, both contribute, and a missing file fails fast in either.
- 10: Every check isolates a distinct property (or any overlap is purely defensive existence-gating before use).
- 8: One pair has minor overlap on a non-critical property; harmless.
- 7: One pair clearly tests the same property with the same threshold/tolerance.
- 5: Multiple duplicated substantive checks inflate apparent rigor.
- 1: Large redundant clusters.

### C. Tolerance Reasonableness  *(critical)*
Numeric tolerances (`atol`, `rtol`, `programmatic_tolerance`, etc.) are scientifically appropriate given the quantity being checked. Catches both **too tight** (float-precision noise fails legitimate answers) and **too loose** (wrong answers pass).
- 10: Each tolerance is justified by the scientific scale of the quantity — e.g. `rtol=1e-3` for normalized correlations, looser for log-scale quantities, exact for integer counts.
- 8: Tolerances mostly reasonable; one is slightly tight/loose but defensible.
- 7: One tolerance is questionably tight or loose; could cause flaky pass/fail on edge cases.
- 5: Multiple tolerances either trigger on legitimate numerical noise or accept clearly-wrong answers.
- 1: Tolerances appear arbitrary; either everything passes or float-precision wrecks everyone.

### D. Critical Checks Load-Bearing
Every assertion that gates the final reward, if removed, would allow a materially worse submission to pass. Catches over-checking minor formatting or padding details that dilute the signal.
- 10: Each load-bearing check filters out a real failure mode.
- 8: All load-bearing; one is borderline.
- 7: Most load-bearing; one could be dropped without weakening the filter.
- 5: Multiple checks are nice-to-have, not load-bearing.
- 1: Most checks are formatting niggles; substantive failures slip through.

### E. Calibrated to Task Complexity
Number of checks and assertion depth match the declared `[metadata].level` (1–4). Level-1 doesn't need 30 checks; level-4 can't be covered by 3.
- 10: Check count and depth match the level.
- 8: Reasonable for level; one or two checks could shift without impact.
- 7: Slightly over/under-specified for the level.
- 5: Significantly miscalibrated.
- 1: Gross mismatch.

### F. Within Task Scope (No Spurious Checks)
Every check tests a property the **instruction.md** (or `task.toml [expected_output]`) actually demands. Catches checks for things the agent was never asked to produce.
- 10: Every check maps to a clear requirement in instruction.md or task.toml.
- 8: All checks scoped; one tests a property loosely implied but not explicitly demanded.
- 7: One check tests a quantity not explicitly required by instruction.md.
- 5: Multiple checks gate on properties the instruction never asks for — agents that follow the instruction faithfully would fail them.
- 1: Verifier rejects compliant submissions because it tests its own author's preferences.

### G. Golden Solution Passes  *(critical)*
The expert's `golden_solution.md` reasoning and (where present) `solution/answer.json` would **pass** all critical checks. If the golden fails the verifier, the verifier is broken — it penalizes the gold standard.
- 10: Every assertion in `check_programmatic.py` and `check_structural.py` is satisfied by the golden's outputs. Clear evidence.
- 8: Golden passes; one inferential leap required for a single assertion.
- 7: Golden plausibly passes but a couple of assertions would need careful golden-output review.
- 5: Golden may or may not pass — multiple assertions are ambiguous against the golden.
- 1: Golden would clearly fail one or more critical assertions.

### H. Determinism (of the programmatic check files ONLY)
This dimension scores ONLY `check_programmatic.py` and `check_structural.py` — the deterministic Python checks. Do NOT score based on the LLM judge's stochasticity or the overall reward composition (that's intentional system design, not a verifier defect — see "Canonical pipeline" above).

Inside the check files: numeric checks should use seeded RNGs where applicable, fixed-precision comparisons with explicit tolerance, no `==` on floats. Repeated runs against the same `answer.json` should yield the same programmatic score.
- 10: All numeric comparisons in the check files use explicit tolerance; any RNG dependency is seeded.
- 8: Mostly deterministic; one borderline use of unseeded numpy default RNG.
- 7: One float `==` comparison or unseeded random use that could occasionally flake.
- 5: Multiple non-deterministic comparisons in the check files.
- 1: Programmatic verifier is flaky — same submission could produce different programmatic scores across runs.

### I. Discriminating Power
A substantively wrong submission (wrong methods, wrong numerical magnitudes, missing analysis) fails the verifier. A correct-but-stylistically-different submission passes.
- 10: Clear separation. Wrong-answer submissions fail; correct ones pass even when formatting varies.
- 8: Strong discrimination; edge cases exist.
- 7: Reasonable discrimination; some wrong submissions could pass via lucky numeric coincidence.
- 5: Weak discrimination — wrong submissions often pass, or correct ones often fail.
- 1: No discrimination; verifier is mostly noise.

### J. Anchored to Real Schema  *(critical)*
Every field name, key, file path, regex pattern in the checks corresponds to an output the **instruction.md** (or `task.toml [expected_output]`) actually defines. No checks against fabricated schema keys.
- 10: Every reference is anchored in the instruction or task.toml schema declaration.
- 8: All anchored; one pattern is broad but defensible.
- 7: One reference is to a field name not exactly matching the instruction's wording.
- 5: One or more checks reference schema keys or paths that don't appear in the instruction.
- 1: Multiple checks gate on fabricated artifacts the agent has no way to know about.

## Per-issue output

Beyond per-dimension scoring, list **concrete actionable issues** with:
- `file` — the verifier file the issue is in
- `severity` — `critical` | `warning` | `info`
- `location` — line/function/check name
- `issue` — one-sentence description
- `suggested_fix` — one-paragraph fix (rewrite the assertion / loosen the tolerance / remove the spurious check / add the missing check / etc.)

## Output contract — return ONLY this JSON, no markdown, no prose

```json
{
  "files_reviewed": ["tests/check_programmatic.py", "tests/check_structural.py", "tests/test.sh"],
  "dimensions": {
    "A_coverage_of_required_outputs": { "score": <1-10>, "feedback": "...", "missing_checks_for": [<str>] },
    "B_no_duplicate_checks":          { "score": <1-10>, "feedback": "...", "duplicate_pairs": [] },
    "C_tolerance_reasonableness":     { "score": <1-10>, "feedback": "...", "flagged_tolerances": [{"field": "<name>", "tolerance": "<value>", "concern": "too_tight|too_loose"}] },
    "D_critical_checks_load_bearing": { "score": <1-10>, "feedback": "...", "non_load_bearing": [] },
    "E_calibrated_to_complexity":     { "score": <1-10>, "feedback": "...", "declared_level": <int|null>, "n_assertions_estimate": <int> },
    "F_within_task_scope":            { "score": <1-10>, "feedback": "...", "spurious_check_descriptions": [] },
    "G_golden_solution_passes":       { "score": <1-10>, "feedback": "...", "expected_to_pass": <bool>, "concerning_assertions": [] },
    "H_determinism":                  { "score": <1-10>, "feedback": "...", "nondeterministic_locations": [] },
    "I_discriminating_power":         { "score": <1-10>, "feedback": "...", "three_attempt_predicted": { "strong": "PASS|PARTIAL|FAIL", "partial": "PASS|PARTIAL|FAIL", "wrong": "PASS|PARTIAL|FAIL" } },
    "J_anchored_to_real_schema":      { "score": <1-10>, "feedback": "...", "unanchored_references": [] }
  },
  "issues": [
    {
      "file": "tests/check_programmatic.py",
      "severity": "critical|warning|info",
      "location": "<function or line ref>",
      "issue": "<one sentence>",
      "suggested_fix": "<one paragraph>"
    }
  ],
  "total_score": <sum 10-100>,
  "max_score": 100,
  "recommendation": "PASS|NEEDS_REVISION|REJECT",
  "summary": "<2-3 sentence overall assessment>"
}
```

Recommendation rule:
- Total ≥ 80 (80%) AND every critical dim (A, C, G, J) ≥ 8 → **PASS**
- Total ≥ 70 (70%) OR a critical dim = 7 → **NEEDS_REVISION**
- Total < 70 OR any critical dim ≤ 5 → **REJECT**
