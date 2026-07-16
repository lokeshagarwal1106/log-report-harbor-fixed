# SciCode Adversarial Rubric Addendum

Use this addendum only for the second, adversarial rubric generation phase.

## Goal

Generate exactly 10 additional SciCode rubric items that do not overlap with
the existing 10 standard rubrics and that target concrete failure modes visible
in the supplied GPT-5 trajectory and GPT-5 result artifacts.

The adversarial phase must not rely on `golden_solution.md` or reference
solution artifacts. Use `instruction.md`, `data/`, tests, the existing standard
rubrics, `eval/gpt-5/run/trajectory.json`, and `eval/gpt-5/results/`.

Each adversarial criterion should be expected to FAIL for the supplied GPT-5 run
while remaining fair for an expert-quality solution that satisfies the task.
Do not add arbitrary style preferences, speculative requirements, or hidden
expectations that are not grounded in the prompt, data, tests, or visible GPT-5
failure evidence.

The supplied GPT-5 files are calibration evidence only. Final rubric criteria,
descriptions, and sources must be written for future agent attempts. Do not
mention `GPT-5`, `eval/`, calibration files, or calibration paths in any final
rubric item. Phrase criteria against the future attempt's submitted artifacts
and trajectory, such as `report.md`, submitted code, submitted figures, and the
attempt trajectory.

If `tests/llm_judge.py` is present, inspect what final artifacts and process
logs it actually sends to the judge. Do not create rubric criteria that require
evidence the judge cannot see. Attach every instruction-required artifact in
`judge_config.json`; programmatic checks do not replace rubric coverage of
required shape or scientific meaning.

## Required Output

Return raw JSON only. Do not use markdown, prose, comments, or code fences.

The output must match this shape. The fence below is illustrative only; do not
include a code fence in your response:

```json
{
  "rubrics": [
    {
      "id": 11,
      "category": "Scientific Correctness",
      "weight": 5,
      "criterion": "A self-contained binary criterion targeted at a concrete failure mode.",
      "description": "Concrete verification guidance for the judge."
    }
  ]
}
```

The final JSON must contain exactly 10 rubric objects:

- IDs must be sequential integers `11` through `20`.
- Use exactly 2 rubrics in each category:
  - `Scientific Correctness`
  - `Source Grounding`
  - `Execution & Validation`
  - `Communication`
  - `Completeness`
- `weight` must be an integer from 1 to 5, with varied weights.
- Every item must contain `id`, `category`, `weight`, `criterion`, and
  `description`.
- Use `source` when a Source Grounding item depends on a paper, URL, DOI,
  dataset, source file, or other named source.
- Use `process_evaluation: true` only for criteria that require trajectory
  evidence rather than final artifacts alone.

## Failure-Targeting Rules

Inspect both:

- `eval/gpt-5/run/trajectory.json`
- `eval/gpt-5/results/`

Use the trajectory to identify what GPT-5 actually attempted, skipped, claimed,
validated, failed to validate, or worked around. Use the result artifacts to
identify wrong scientific reasoning, unsupported claims, missing communication,
stale figures, contradictions, fabricated citations, incomplete deliverables,
or weak validation evidence.

Each adversarial item must:

- Target one distinct GPT-5 failure mode.
- Be task-essential or scientifically important, not a nitpick.
- Be binary and objectively gradable.
- Avoid duplicating any of the existing 10 standard rubrics.
- Avoid being a positive/negative rephrasing of an existing standard rubric.
- Avoid exact computable output checks already covered by `check_programmatic.py`
  unless judging scientific interpretation, validation behavior, or communication
  around those values. Keep required artifact/schema coverage in the rubric.
- Avoid requiring the hidden golden implementation strategy.
- Do not include `GPT-5`, `eval/`, calibration artifact paths, or supplied-run
  wording in `criterion`, `description`, or `source`.

Prefer criteria that catch:

- Wrong formulas, assumptions, units, labels, source use, or scientific
  interpretation.
- Missing or fake validation claims.
- Trajectory-visible failure to run, inspect, or validate required work.
- Report/result contradictions.
- Figures or tables that exist but plot the wrong quantity or stale values.
- Missing limitations, edge cases, uncertainty discussion, or task-specific
  deliverable coverage.
- Fabricated citations, fabricated theorem labels, or irrelevant source use.
- Non-reproducible shortcuts, hard-coded outputs, or unsupported final claims.

## Final Self-Check

Before returning JSON, verify internally that:

- The JSON parses.
- There are exactly 10 items.
- IDs are `11` through `20`.
- Each category appears exactly twice.
- No criterion overlaps with the supplied 10 standard rubrics.
- Each item is expected to fail the supplied GPT-5 run.
- Each item remains fair to an expert solution.
- No item depends on access to the hidden golden solution.
