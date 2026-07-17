<!-- Agent-facing instruction, authored directly. Delete all HTML comments before submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no pseudocode that gives away the solution, no leaked answers.
Difficulty must come from the science.
Do NOT ask the agent to build the primary study from raw data: that is
End-to-end Analysis. Do NOT ask for generic "discuss limitations". No
literature search or multi-paper synthesis. -->

# {{TASK_TITLE}}

## Study context

<!-- What was measured, why it matters, and what claim the study makes.
Give the scientific question the results were produced to answer, not
"interpret these numbers". If literature retrieval is part of the
difficulty, point at the literature without naming the paper. -->

## Result artifacts

All artifacts are precomputed and provided under `/home/agent/data/`. Do not
regenerate them.

<!-- One entry per file: name, columns, units, and the conditions under which
each result was produced. State explicitly which figures are INPUT evidence
to be interpreted, not recreated. -->

- `data/{{FILE}}`: <!-- columns, units, conditions -->
- `data/{{FIGURE}}`: input evidence figure; interpret it, do not recreate it.

## Interpretation questions

<!-- Specific questions requiring judgment, not data extraction. Each should
force the agent to weigh evidence, e.g. "Does the observed effect support the
claim that X, given the measured variability in Y?" -->

1. {{QUESTION_1}}
2. {{QUESTION_2}}

State a verdict on the study's primary claim using exactly one of:
`supported`, `partially_supported`, `not_supported`, `inconclusive`.

## Bounded calculations

Compute the following statistics from the provided artifacts to support the
interpretation:

<!-- Name the EXACT statistics: Cohen's d, 95% CI, odds ratio, paired delta,
etc. Include the comparison each applies to. These are bounded supporting
calculations, not a from-scratch analysis pipeline. -->

- {{STATISTIC_1}} for {{COMPARISON_1}}
- {{STATISTIC_2}} for {{COMPARISON_2}}

## Uncertainty and follow-up

Identify limitations tied to specific evidence in the artifacts, state what
the results do and do not establish, and propose 1 to 2 concrete follow-up
checks that target the main uncertainty.

## Deliverables

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `report.md` | Evidence-grounded interpretation, uncertainty, limitations, and follow-up |
| `answer.json` | Difficult final verdict only |
| `code/` | Small scripts for the bounded calculations |
| `{{FIGURE_FILES}}` | 1 to 3 evidence figures: interpreted input figures or useful new output figures; do not recreate input-only figures |

`answer.json` must follow this schema:

```json
{
  "claim_verdict": "supported|partially_supported|not_supported|inconclusive"
}
```

The report must connect the submitted evidence and bounded calculations to the interpretation,
distinguish practical from statistical significance, and state uncertainty, limitations, and
what the results do not establish. Organize it as needed.

Self-check before submitting:

- [ ] Every bounded calculation named above was computed from the provided artifacts
- [ ] The verdict uses the controlled vocabulary and is supported by the computed evidence
- [ ] Limitations are tied to specific evidence, not generic caveats
- [ ] `results/answer.json` parses and follows the schema above
- [ ] `results/report.md` exposes the evidence and reasoning needed to assess the verdict
