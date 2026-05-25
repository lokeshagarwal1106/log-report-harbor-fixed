# rubric_pipeline

Rubric refinement + scoring pipeline for scicode-style scientific-agent tasks.

The pipeline takes an expert-authored rubric and runs it through 17 stages
that progressively destack, validate, polish, and finally weight it against
real evaluation trajectories. The end product is `rubric.final.json` — a
weighted, calibrated rubric that survives discrimination against the
agent fleet currently being evaluated.

## Install

```bash
# From the repo root (the dir containing pyproject.toml)
pip install -e .

# Optional extras
pip install -e .[openrouter]   # use the OpenAI SDK against OpenRouter
pip install -e .[pdf]          # pymupdf for artifact_grounding's PDF haystack
```

Set API keys:

```bash
# Anthropic (default)
export ANTHROPIC_API_KEY=sk-ant-...

# OpenRouter (textual stages only — grade_trajectories needs Anthropic
# because it uses prompt cache_control)
export OPENROUTER_API_KEY=sk-or-...
export RUBRIC_SYNTH_PROVIDER=openrouter

# Override the model on either provider:
export RUBRIC_SYNTH_MODEL=claude-sonnet-4.5
```

## Run

```bash
# Full pipeline (17 stages)
python -m rubric_pipeline tasks_0/T481__fast_monte_carlo

# Stop after a specific stage (handy for iterating on a single stage's prompt)
python -m rubric_pipeline tasks_0/T481__fast_monte_carlo --stop-after destack
python -m rubric_pipeline tasks_0/T481__fast_monte_carlo --stop-after grade_trajectories

# Resume from a checkpoint (skips stages 1..<resume-from>)
python -m rubric_pipeline tasks_0/T481__fast_monte_carlo \
    --resume-from golden_prune

# grade_trajectories knobs
python -m rubric_pipeline tasks_0/T481__fast_monte_carlo \
    --batch-size 5 --thinking-budget 2048 --max-parallel 8

# calibrate weight assignment (z_score is default; quota is the rank-based fallback)
python -m rubric_pipeline tasks_0/T481__fast_monte_carlo --weight-method z_score
```

Outputs land in `rubric_pipeline/runs/<task>/` by default (override with `--out`):

```
rubric.after_<stage>.json     # checkpoint after each stage
rubric.graded.json            # per-(item, combo) verdicts from grade_trajectories
rubric.final.json             # weighted + calibrated rubric — the deliverable
calibrate_analysis.json       # per-item composite scores, ranks, drops, mean
golden_prune_verdicts.json    # raw judge output from golden_prune
<stage>_audit.json            # per-stage bulk audit (when the stage produces one)
grade/<combo>.first_pass.json # grade_trajectories per-combo checkpoint
grade/<combo>.recheck.json    # grade_trajectories per-combo recheck checkpoint
run.log
```

## Batch — every task in parallel

```bash
./scripts/run_all.sh                       # default concurrency 6
./scripts/run_all.sh 10                    # concurrency 10
./scripts/run_all.sh 6 --stop-after dedup  # extra args pass through
```

Per-task logs land in `qc-logs/<UTC-timestamp>_rubric/<task>.log`. The script
discovers every `tasks_0/T*__*/tests/rubric.json` and pipelines it.

## Pipeline (17 stages)

| #  | Stage | Action |
|---:|------|--------|
|  1 | `destack`              | Split bundled criteria into atomic items (deletion-only). Iterates up to 3x. |
|  2 | `destack_fixup`        | Regenerate each split atom's description (parent description references content now scattered across siblings). |
|  3 | `destack_collapse`     | Detect over-decomposition (Jaccard pre-screen + LLM judgment); merge near-clone siblings. |
|  4 | `validity`             | Drop items the task spec or expert solution contradicts; repair fixable ones. |
|  5 | `golden_recheck`       | Second-chance pass on items `validity` dropped — restore items whose evidence is actually in `golden_solution.md`. |
|  6 | `graderability`        | Drop or rewrite items that aren't deterministically graderable. |
|  7 | `dedup`                | Prune strict duplicates (logical implication, not surface similarity). |
|  8 | `overfit_check`        | LLM-judge each item for overfitting to a specific implementation choice; generalize or drop. |
|  9 | `artifact_grounding`   | Regex-detect specific artifacts (paths, URLs, ALL_CAPS constants, magic numbers); flag ungrounded references. *Currently detect-only — see TODO below.* |
| 10 | `golden_prune`         | Run `tests/llm_judge.py` against `solution/`. Drop items the expert solution fails (`golden_pass_rate < 0.5`). Inconclusive verdicts (judge couldn't see the code, etc.) are treated as pass — keep the item. |
| 11 | `alignment_polish`     | Per-item polish of title + check_prompt; detect 4 brittleness patterns; inline-split residual stacks. |
| 12 | `contradiction_check`  | Detect-only. Find pairs of items with conflicting pass conditions on the same artifact. |
| 13 | `contradiction_resolve`| Act on `contradiction_audit.json`: rewrite one side, rewrite the other, merge, or skip per LLM verdict. |
| 14 | `post_resolve_cleanup` | Re-run `dedup` + `destack_collapse` to absorb duplicates and over-decomposition the resolve stage might introduce. |
| 15 | `grade_trajectories`   | For every combo's latest attempt under `evals/<task>/<combo>/<attempt>/run/trajectory.json`, run first_pass → recheck → reconcile. Writes `rubric.graded.json`. |
| 16 | `calibrate`            | Per-item criticality scoring (3 axes); assign weights 1-5 by composite; if `rubric.graded.json` is available, drop items to land mean in [0.35, 0.55] and count in [10, 25]. |

## Layout

```
rubric_pipeline/                 — repo root (pyproject lives here)
├── README.md
├── pyproject.toml
├── setup.py                     — shim for pip <21.3
├── scripts/
│   ├── run_all.sh               — parallel batch runner
│   ├── rerun_golden_prune.sh    — focused re-execute of golden_prune-onwards
│   ├── health_check.py          — pre-flight task validator
│   └── score_summary.py         — post-pipeline aggregate report
└── rubric_pipeline/             — the Python package
    ├── __init__.py
    ├── __main__.py              — `python -m rubric_pipeline`
    ├── orchestrator.py          — the runner; iterates STAGES with run_stage()
    ├── models.py                — RubricItem, LLMResponse, StageResult
    ├── rubric.py                — load / save / renumber / normalize_weights
    ├── infra/                   — cross-cutting plumbing
    │   ├── llm.py               — anthropic / openrouter wrapper w/ retry + timeout
    │   ├── adapter.py           — repo-layout path discovery, golden_context()
    │   └── docker_eval.py       — oracle solve.sh runner (used by golden_prune)
    ├── grading/                 — the 3-pass grading flow
    │   ├── grader.py            — batched first_pass with cache warming
    │   ├── recheck.py           — per-failed-criterion blind recheck
    │   ├── reconcile.py         — merge first_pass + recheck verdicts
    │   └── trajectory.py        — render trajectory.json → linear text
    ├── stages/                  — one module per pipeline stage
    │   └── ALL_STAGES = [...]   — ordered list used by the orchestrator
    └── prompts/                 — markdown templates loaded at import time
```

## Robustness

- **180s per-request timeout** + exponential backoff (30s → 60s → 120s → 240s
  → 480s) on 429/529/overload/timeout. Centralized in `infra/llm.py`'s
  `_with_retry` helper.
- **Prompt caching** in `grade_trajectories`: the system prompt + per-task
  trajectory text are cached via `cache_control: ephemeral`; only the
  per-batch criteria text varies. The first batch warms the cache
  sequentially; subsequent batches fire in parallel.
- **`--thinking-budget 2048`** on `grade_trajectories` is the escape hatch
  for Anthropic safety-filter refusals on borderline content.
- **Per-stage checkpoints** (`rubric.after_<stage>.json`) make every stage
  resumable via `--resume-from`.

## Audit trail

Each item carries `origin_id` (the expert's original item id) and a
`transformations` list. Every stage that touches an item appends one entry:

```json
{
  "id": 4,
  "origin_id": 9,
  "weight": 5,
  "transformations": [
    "destack:split_2_of_5@iter1",
    "dedup:merged_from=[6]@iter1",
    "golden_prune:rate=1.00",
    "calibrate:criticality=9 subdomain_fit=7 task_type_fit=8 composite=0.504 z=1.42 rank=2/24 weight_3->5"
  ]
}
```

`rubric.graded.json` carries per-(item, combo) cells with verbatim evidence
strings and a `first_pass`/`recheck` audit trail per verdict — useful for
debugging refusing-grader or overfit scenarios.

## Known TODOs

- **`artifact_grounding` is detect-only.** The regex finds ungrounded
  artifacts (file paths, magic numbers, identifiers) and writes an audit JSON,
  but no downstream stage filters on it. The design for an LLM-adjudicator
  pass that turns the audit into drop verdicts is sketched but not
  implemented.
- **`overfit_check` `pending_fix_*` entries are unused.** The stage records
  recommended instruction/environment fixes when it sees `hidden_requirement`
  verdicts, but the recommendations are written to the audit JSON and
  consumed only by humans.
