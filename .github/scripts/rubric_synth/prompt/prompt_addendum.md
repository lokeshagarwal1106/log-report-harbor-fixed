# SciCode Standard Rubric Addendum

Use this addendum for the first, non-adversarial rubric generation phase.

## Goal

Generate exactly 10 useful SciCode rubric items for `tests/rubric.json`.
The rubrics must complement `tests/check_programmatic.py`: do not duplicate
computable output values, invariants, or executable API behavior already checked
there. The rubric itself owns required-file presence, declared schema/sections,
figures, conceptual and methodological correctness, scientific interpretation,
validation behavior, and communication.

Use the supplied `instruction.md`, `golden_solution.md`, available reference
solution artifacts, `data/`, and tests as grounding. Do not overfit to one
implementation detail from the golden solution when multiple scientifically
valid approaches could satisfy the task.

If `tests/llm_judge.py` is present, inspect what final artifacts and process
logs it actually sends to the judge. Do not create rubric criteria that require
evidence the judge cannot see. Attach every instruction-required artifact in
`judge_config.json`; deterministic output checks cannot substitute for rubric
coverage of required shape or scientific meaning.

## Required Output

Return raw JSON only. Do not use markdown, prose, comments, or code fences.

The output must match this shape. The fence below is illustrative only; do not
include a code fence in your response:

```json
{
  "rubrics": [
    {
      "id": 1,
      "category": "Scientific Correctness",
      "weight": 5,
      "criterion": "A self-contained binary criterion.",
      "description": "Concrete verification guidance for the judge."
    }
  ]
}
```

The final JSON must contain exactly 10 rubric objects:

- IDs must be sequential integers `1` through `10`.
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

## Drafting Rules

Draft more candidates internally than you need, then keep only the best 10.
Do not output discarded candidates or reasoning notes.

Each final criterion must be:

- Binary: clearly pass/fail, with no partial credit.
- Self-contained: names the relevant artifact, method, source, figure, section,
  equation, unit, or accepted alternative.
- Task-specific: grounded in this task's prompt, data, reference materials, and
  expected scientific workflow.
- Non-stacked: does not bundle unrelated checks that could fail independently.
- Observable: gradable from final artifacts and, where marked, trajectory logs.
- Non-redundant: covers a distinct requirement or failure mode.
- Fair: does not require a hidden implementation strategy when another
  scientifically valid strategy would work.

Include negative criteria when useful. A negative criterion should start with
`Must NOT` or `Should NOT` and should pass when the prohibited behavior is
absent.

## Category Targets

Scientific Correctness items should cover load-bearing concepts, derivations,
equations, assumptions, algorithms, experimental design, or interpretation.

Source Grounding items should verify real, relevant, accurately attributed, and
load-bearing source use. At least one Source Grounding item should guard against
fabricated citations or fabricated source claims when citations are relevant to
the task.

Execution & Validation items should check workflow execution, tool choice,
parameter use, error recovery, reproducibility, validation evidence, or the
separation between exploratory checks and final proof. Use `process_evaluation`
when the trajectory is necessary evidence.

Communication items should check report structure, figures, tables, notation,
units, cross-artifact consistency, and absence of placeholders. Do not score
generic style or aesthetics.

Completeness items should cover all scientifically important deliverables,
limitations, assumptions, edge cases, robustness discussion, validation
discussion, or follow-up directions. Do not use Completeness for bare file
existence.

## Final Self-Check

Before returning JSON, verify internally that:

- The JSON parses.
- There are exactly 10 items.
- IDs are `1` through `10`.
- Each category appears exactly twice.
- No criterion duplicates deterministic checks.
- No criterion is vague, subjective, or impossible to judge.
- The golden/reference solution should pass all 10 items.
- A shallow or fabricated attempt would fail meaningful items.
