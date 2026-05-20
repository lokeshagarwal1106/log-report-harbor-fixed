# rubric_synth_v2

Local-runnable rework of `rubric-synth.yml`. Transforms an expert-authored
`tasks/<task>/tests/rubric.json` through four textual stages, one empirical
golden-prune pass, and a discriminative calibration stage.

## Pipeline

| # | Stage           | Action |
|---|-----------------|--------|
| 1 | `destack`       | Split bundled criteria into atomic items (deletion-only). Iterates up to 3x. |
| 2 | `validity`      | Drop MAJOR-invalid items, few-word-fix FIXABLE ones. Reads task spec + `golden_solution.md`. |
| 3 | `graderability` | Each item declares minimum grader inputs, drop or rewrite vague items. |
| 4 | `dedup`         | Prune strict duplicates. Tiebreaker: specificity, then weight, then earlier id. 30% per-pass cap. |
| 5 | `golden_prune`  | Shell out to the task's `tests/llm_judge.py` against the expert's `solution/`. Tags surviving items with `golden_pass_rate` and **drops items the expert fails** (`golden_pass_rate < 0.5`) as broken criteria. If the judge schema can't be parsed, falls back to keeping everything and dumps the raw verdict to `golden_prune_unrecognized_schema.json`. |
| 6 | `calibrate`     | Score the rubric against each `eval/<model>/results/` submission. Rescale weights to 1-5 anchored at a **stable global expert-weight max** (`EXPERT_WEIGHT_ANCHOR_MAX`), with a **soft discrimination nudge** (≤15%) from agent pass-rate. Iteratively drop low-importance items to land in count [10, 25] and mean-score band [0.35, 0.55]. With `< 5` scored submissions, falls back to importance-only mode (no pass_rate nudge, no score-band drop — only the count cap applies). Telemetry: `calibrate_analysis.json` with per-item factor breakdown, per-category aggregates, and a drop log. |

## Setup

```bash
# Anthropic (default)
pip install anthropic
export ANTHROPIC_API_KEY=sk-ant-...

# OpenRouter
pip install openai
export OPENROUTER_API_KEY=sk-or-...
export RUBRIC_SYNTH_PROVIDER=openrouter

# Override model on either provider:
# export RUBRIC_SYNTH_MODEL=anthropic/claude-sonnet-4.5
```

## Run

From the repo root:

```bash
# Full pipeline, all 6 stages
python .github/scripts/rubric_synth_v2/run.py tasks/<task>

# Stop after a specific stage (handy for iterating on prompts)
python .github/scripts/rubric_synth_v2/run.py tasks/<task> --stop-after destack
python .github/scripts/rubric_synth_v2/run.py tasks/<task> --stop-after dedup
```

Outputs land in `.github/scripts/rubric_synth_v2/runs/<task>/` by default
(override with `--out DIR`):

```
rubric.after_step1.json    # destack
rubric.after_step2.json    # validity
rubric.after_step3.json    # graderability
rubric.after_step4.json    # dedup
rubric.after_step5.json    # golden_prune
rubric.final.json          # calibrate
golden_prune_verdicts.json # raw judge output from stage 5
calibrate_analysis.json    # per-item pass rates + mean score (stage 6)
run.log
```

## Layout

```
.github/scripts/rubric_synth_v2/
├── run.py              orchestrator
├── llm.py              anthropic / openrouter wrapper
├── rubric.py           data model, load/save, normalization
├── steps/
│   ├── destack.py
│   ├── validity.py
│   ├── graderability.py
│   ├── dedup.py
│   ├── golden_prune.py
│   └── calibrate.py
└── prompts/
    ├── destack.md
    ├── validity.md
    ├── graderability.md
    └── dedup.md
```

## Audit trail

Each output item carries `origin_id` (the expert's original item id) and a
`transformations` list. Every stage that touches an item appends an entry.
Example after destack + dedup + calibrate:

```json
{
  "id": 4,
  "origin_id": 9,
  "weight": 5,
  "transformations": [
    "destack:split_2_of_5@iter1",
    "dedup:merged_from=[6]@iter1",
    "calibrate:pass_rate=0.50_weight_3->5"
  ]
}
```

Stage 3 additionally writes `grader_inputs` (e.g. `["answer.json"]`,
`["src/"]`), used by the original expert verifier to load the right files.
