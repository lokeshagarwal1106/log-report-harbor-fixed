<!-- Agent-facing instruction, authored directly (instruction.md is no longer
generated; you write this file). Keep the Execution mode and File-writing
preamble blockquote intact verbatim. Delete every other HTML comment before
submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no pseudocode that gives away the solution, no leaked answers.
The hypothesis is PROVIDED here; the agent must never invent it. Leave
bounded design freedom: state the claim and the constraints, do NOT write
the full analysis recipe (every threshold, every figure panel). Require at
least one stress test, baseline, or sensitivity check beyond plain
reproduction. -->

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

## Background

<!-- The scientific context for the claim: what system or phenomenon it
concerns and why the claim matters. If literature retrieval is part of the
difficulty, point at the literature without naming the paper. -->

## Hypothesis under test

<!-- State the exact claim the agent must validate. Provided, not invented.
Make it precise enough to be measurable but leave the operationalization to
the agent. If there are separable subclaims, label them (H1, H2, ...) so a
partially_supported verdict is possible. -->

> {{HYPOTHESIS_STATEMENT}}

## Input files

The data required to test this hypothesis is provided at `/home/agent/data/`.

- `data/{{FILE_1}}`: <!-- role: what it contains, units, columns/format -->
- `data/{{FILE_2}}`: <!-- role -->

<!-- One bullet per file with its role in the test. State formats and units
exactly; do not describe how to analyze them. -->

## Pre-registration requirement

Before treating any results as evidence, write `results/design.md`
pre-registering the validation plan. It must specify:

- The hypothesis as operationalized, including any subclaims
- Variables and controls (what varies, what is held fixed, what baseline or
  control comparison will be used)
- The validation method
- The primary metric and an explicit decision rule stating, in advance, what
  outcome counts as supported, not supported, or inconclusive
- The uncertainty and sensitivity plan (how uncertainty will be quantified
  and which analysis choices will be varied)

## Execution requirement

Run the validation, do not just propose it. Produce reproducible analysis
code under `results/code/` and 1 to 3 evidence figures. Direct reproduction
of the claimed result alone is not sufficient: include at least one
<!-- pick and name the required class: stress test, baseline comparison, or
sensitivity check; leave the specific construction to the agent -->
{{STRESS_TEST_OR_BASELINE_OR_SENSITIVITY_REQUIREMENT}}.

<!-- Add task-specific constraints here (allowed libraries, compute budget,
fixed random seed) but not the analysis steps. -->

## Verdict

Report a verdict using exactly one of: `supported`, `partially_supported`,
`not_supported`, `inconclusive`. The verdict must follow from the
pre-registered decision rule applied to the computed evidence. Use
`partially_supported` only when separable subclaims receive different
verdicts, and distinguish `inconclusive` (evidence insufficient to decide)
from `not_supported` (evidence contradicts the claim).

## Deliverables

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `design.md` | Pre-registration: hypothesis, variables and controls, method, metric, decision rule, uncertainty plan |
| `code/` | Reproducible analysis or simulation that produces the evidence |
| `report.md` | Hypothesis, Design, Results, Verdict, Limitations, Follow-up |
| `answer.json` | Metrics, verdict, uncertainty, controls and baselines |
| `{{FIGURE_FILES}}` | 1 to 3 evidence figures (effect with uncertainty, baseline comparison, sensitivity curve) |

`answer.json` must follow this schema:

<!-- Keep the controlled vocabularies for verdicts, interval_type, and
verdict_impact exactly as written. -->

```json
{
  "task_hypothesis": "string",
  "hypothesis_verdict": "supported|partially_supported|not_supported|inconclusive",
  "decision_rule": "string",
  "primary_metric": { "name": "string", "value": 0.0,
    "threshold_or_reference": 0.0,
    "units": "string", "passes_decision_rule": true },
  "subclaim_verdicts": [ { "subclaim_id": "H1",
    "verdict": "supported|partially_supported|not_supported|inconclusive",
    "key_value": 0.0, "evidence_summary": "string" } ],
  "uncertainty": { "interval_type": "ci|bootstrap_ci|credible_interval|decision_margin|sensitivity_range|not_applicable",
    "lower": 0.0, "upper": 0.0, "interpretation": "string" },
  "controls_or_baselines": [ { "name": "string", "result": 0.0,
    "comparison_to_primary": "string" } ],
  "sensitivity_checks": [ { "check": "string", "result": "string",
    "verdict_impact": "unchanged|weakened|reversed|inconclusive" } ],
  "main_limitation": "string",
  "recommended_follow_up": ["string"]
}
```

`report.md` requirements:

- Sections: Hypothesis, Design, Results, Verdict, Limitations, Follow-up
- Minimum {{MIN_WORDS}} words <!-- set a floor appropriate to the task -->
- Tie the verdict explicitly to the pre-registered decision rule and the
  computed evidence.

Self-check before submitting:

- [ ] `results/design.md` was written before results were treated as evidence
- [ ] The analysis in `results/code/` runs and reproduces the reported evidence
- [ ] The required stress test, baseline, or sensitivity check was executed, not just proposed
- [ ] The verdict uses the controlled vocabulary and follows the decision rule
- [ ] `results/answer.json` parses and follows the schema; 1 to 3 figures exist on disk
