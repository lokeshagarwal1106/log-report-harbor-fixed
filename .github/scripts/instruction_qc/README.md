# instruction_qc — LLM-as-Judge for SciCode task instructions

A standalone LLM-as-judge that QC's SciCode task **instruction packages** (the `instruction.md` + `task.toml` + `data/` + `browsing_sources.md` an agent sees at eval time). Catches prompt defects before they reach the eval harness:

- contradictions between `instruction.md` and `task.toml`
- missing predecessor PDFs, unreachable section references
- ungradable / under-specified deliverables (no path, no schema, qualitative tolerances)
- information leakage (mechanism names baked into required JSON keys)
- formatting-heavy prompts where compliance dominates the science
- figure-vs-image content mismatches (vision-enabled)
- ... and 14 other quality dimensions, scored 1–10 each

## Pipeline

Two LLM calls per task:

1. **Grader** — `gpt-5.5` at `reasoning_effort=high` scores 21 rubrics with ±1 calibration defenses. Self-adjudicates (no separate adjudicator model). Sees the full instruction, task.toml, browsing_sources.md, full PDF text from `data/`, and any images from `data/` or `solution/`.
2. **Feedback synthesizer** — `gpt-5.5` at `reasoning_effort=high` reads the grader output + a slim package (no re-sent PDFs) and produces a 2-4 sentence quality summary + an "Issues:" bullet list, each tagged with rubric ID and pointing at specific files / sections to fix.

## Install

```bash
pip install -r .github/scripts/instruction_qc/requirements.txt
```

## Configure

Set `OPENAI_API_KEY` in your shell or a `.env` at the repo root:

```
OPENAI_API_KEY=sk-...
```

## Run

```bash
# By task name (looks up tasks/<name>/)
python3 .github/scripts/instruction_qc/judge.py spin_mint_algorithm

# By path
python3 .github/scripts/instruction_qc/judge.py tasks/spin_mint_algorithm

# Don't append to the per-run log
python3 .github/scripts/instruction_qc/judge.py spin_mint_algorithm --no-log
```

Output: JSON to stdout (the full grader + verdict structure), plus the human-readable feedback printed to stderr. Per-run logs accumulate in `instruction_qc_runs.jsonl` at the working directory.

## Config knobs (env vars)

| Var | Default | Effect |
|---|---|---|
| `QJ_MODEL` | `gpt-5.5` | OpenAI model slug for both grader and feedback synthesizer |
| `QJ_EFFORT` | `high` | reasoning_effort for the grader (`low` / `medium` / `high`) |
| `QJ_FEEDBACK_EFFORT` | `high` | reasoning_effort for the feedback synthesizer |
| `QJ_PDF_PAGES` | `0` | Max pages per PDF in the grader's view (`0` = all) |
| `QJ_PDF_TEXT_CAP` | `200000` | Per-PDF char cap |
| `QJ_TEXT_CAP` | `50000` | Per-textual-file char cap (md/csv/json/...) |
| `QJ_INVENTORY_CAP` | `600000` | Total inventory char cap |
| `QJ_INSPECT_IMAGES` | `1` | Send images as vision input (`0` to disable) |
| `QJ_IMAGE_DETAIL` | `high` | `low` / `high` / `auto` |
| `QJ_IMAGE_MAX_BYTES` | `10485760` | Skip individual images larger than this |
| `QJ_IMAGE_MAX_COUNT` | `12` | Cap on total images sent per task |

## Outputs

| File | Description |
|---|---|
| `instruction_qc_runs.jsonl` | Append-only per-run log (one JSON line per `judge.py` invocation) |
| stdout | Full JSON result (grader output + verdict) |
| stderr | Progress logs + human-readable feedback summary |

## Rubric catalogue (21 checks, all scored 1–10)

**Critical** — score ≤ 5 triggers REJECT:
- SC1 prompt_data_alignment
- SC2 data_integrity
- SC3 data_completeness
- SC5 scientific_framing
- SC6 input_visibility
- SC7 execution_feasibility
- SC8 deliverable_specifications
- SC10 determinism
- SC13 internal_consistency
- SC14 offline_self_containment
- SC17 source_accessibility
- SC18 deliverable_tolerances
- SC20 figure_vs_image_consistency
- SC21 scope_vs_requirements

**Non-critical** — score ≤ 6 triggers NEEDS_REVISION:
- SC4 task_type_fit
- SC9 prompt_grader_alignment
- SC11 has_scientific_work
- SC12 no_information_leakage
- SC15 scientific_novelty
- SC16 deliverable_completeness
- SC19 science_dominates_compliance

See [rubric.md](rubric.md) for the full anchor definitions and decision rule.

## Verdict ladder

1. Any critical rubric == 1 → **REJECT** (`critical_factual_failure`)
2. Any rubric == 1 → **REJECT** (`severe_quality_failure`)
3. Any critical rubric ≤ 5 → **REJECT** (`critical_borderline`)
4. Any rubric ≤ 6 → **NEEDS_REVISION** (`below_tasker_bar`)
5. Any rubric == 7 → **PASS_TASKER** (`tasker_acceptable`)
6. Else (every rubric ≥ 8) → **PASS_REVIEWER** (`reviewer_quality`)

## Cost notes

OpenAI reasoning models bill heavily on reasoning tokens (output-priced, ~4× input). At `reasoning_effort=high` each call burns up to 32K reasoning tokens. Per-task cost:

- Grader: ~30K-120K input tokens (varies with PDF size) + ~32K reasoning + ~5K visible output
- Feedback: ~10K input (slim package; PDFs not re-sent) + ~32K reasoning + ~1K output

Dial down with `QJ_EFFORT=medium` during prompt iteration.

## File layout

```
instruction_qc/
├── judge.py        — orchestrator: input resolution, grader call, feedback call, verdict
├── rubric.md       — system prompt for the grader (21 rubrics, anchors, decision rule)
├── feedback.md     — system prompt for the feedback synthesizer
├── README.md       — this file
└── requirements.txt
```

No dependencies on other repo infrastructure — drop the folder into any SciCode-template-shaped repo and it works.
