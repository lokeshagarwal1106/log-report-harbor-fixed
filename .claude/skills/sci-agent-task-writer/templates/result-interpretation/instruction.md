<!-- Agent-facing instruction, authored directly (instruction.md is no longer
generated; you write this file). Keep the Execution mode and File-writing
preamble blockquote intact verbatim. Delete every other HTML comment before
submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no pseudocode that gives away the solution, no leaked answers.
Difficulty must come from the science.
Do NOT ask the agent to build the primary study from raw data: that is
End-to-end Analysis. Do NOT ask for generic "discuss limitations". No
literature search or multi-paper synthesis. -->

# {{TASK_TITLE}}

> **Execution mode:** Run this task end-to-end autonomously. Do not stop to
> ask for confirmation, do not print a draft for the user to run manually,
> and do not propose plans without executing them. Write all final artifacts
> to `/home/agent/results/`. Your turn ends only when every deliverable in
> the Deliverables section is on disk.
>
> **File-writing convention:** Write files directly from Python or via a
> single-step file write. Do not build files with chained `bash echo`
> appends or shell heredocs; quoting and escaping in those patterns is
> fragile and frequently produces broken files.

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
| `report.md` | Study context, Evidence, Effect size, Uncertainty, Interpretation, Limitations, Follow-up |
| `answer.json` | Verdict, key effects, uncertainty checks, alternative explanations, follow-up |
| `code/` | Small scripts for the bounded calculations |
| `{{FIGURE_FILES}}` | 1 to 3 evidence figures: interpreted input figures or new output figures (effect plot, forest plot); do not recreate input-only figures |

`answer.json` must follow this schema:

<!-- Replace effect_name with the concrete effect names from the bounded
calculations. Keep the controlled vocabulary for claim_verdict. -->

```json
{
  "primary_conclusion": "string",
  "claim_verdict": "supported|partially_supported|not_supported|inconclusive",
  "key_effects": { "{{EFFECT_NAME}}": { "estimate": 0.0, "interval_low": 0.0, "interval_high": 0.0,
    "units": "string", "practical_interpretation": "string" } },
  "strongest_evidence": [ { "source_artifact": "string", "computed_value": "string",
    "interpretation": "string" } ],
  "uncertainty_checks": { "statistical_uncertainty": "string", "sensitivity_or_robustness": "string",
    "scope_limit": "string" },
  "alternative_explanations": ["string"],
  "main_limitation": "string",
  "recommended_follow_up": ["string"]
}
```

`report.md` requirements:

- Sections: Study context, Evidence, Effect size, Uncertainty,
  Interpretation, Limitations, Follow-up
- Minimum {{MIN_WORDS}} words <!-- set a floor appropriate to the task -->
- Distinguish practical from statistical significance and state what the
  results do NOT establish.

Self-check before submitting:

- [ ] Every bounded calculation named above was computed from the provided artifacts
- [ ] The verdict uses the controlled vocabulary and is supported by the computed evidence
- [ ] Limitations are tied to specific evidence, not generic caveats
- [ ] `results/answer.json` parses and follows the schema above
- [ ] `results/report.md` covers all required sections; 1 to 3 evidence figures are addressed
