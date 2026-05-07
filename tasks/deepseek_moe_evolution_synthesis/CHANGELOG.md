# Changelog — `deepseek_moe_evolution_synthesis`

Calibration history for the Task QC gate (`35% < reward < 65%` on both evaluator agents). Each entry records the harness state, the CI run that measured it, and the reward landing.

## 2026-05-04 — Round 4 measured: workflow bug masked Sonnet (commit `3210271`)

**CI Run:** [25297248892](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25297248892)

**Reward landing (per artifacts):**

| Agent (matrix label) | Reward | Programmatic | Judge |
|---|---|---|---|
| Codex (GPT-5) | 13.8% | 0.462 | 0.000 |
| Sonnet 4.6 | 14.4% | 0.478 | 0.000 |

**Verdict: FAIL — both outside the 35–65% band.**

**But the result is not interpretable as calibration data.** Both matrix rows actually ran codex/gpt-5; the trial `config.json` files confirm `"agent.name": "codex", "model_name": "gpt-5"` for both. The CI workflow file `.github/workflows/task-qc.yml` hardcodes `-a "codex" -m "gpt-5"` on lines 340–341 instead of using the matrix-derived `$AGENT`/`$MODEL` variables. Introduced in infra-sync commit `697687b` (2026-05-02 by `code-data-automations[bot]`). Round 4's actual effect on real Sonnet 4.6 remains unmeasured.

Both codex runs bailed before producing real deliverables and wrote single-line placeholder `report.md` files (`"Draft placeholder to be replaced."` and `"Placeholder. See chat for full synthesis."`). The judge correctly returned FAIL on every criterion → `llm_score = 0.0`. The ~46% programmatic comes from `answer.json` fields the agents did populate.

**Likely codex bailout cause:** Round 4 added "≥3 derived calculations in Findings" (Round 3 instruction.md change) plus criterion #3's requirement that 28 specific hard constants appear in `answer.json` evidence records. Combined with the heavier evidence weight (0.45), this exceeds codex/gpt-5's planner under the current Dockerfile (pymupdf 1.24.0 helps but isn't sufficient on its own). Trajectory log shows codex attempting `web_search` queries against a HuggingFace URL for the V4 PDF before abandoning — suggesting it failed to use `pymupdf` on the locally-mounted PDF and tried network fetches that the sandbox blocks.

**Status:** Round 4 push complete; measurement unusable. Round 5 priority is to fix the workflow file (see `calibration_round5_plan.md`) before any further calibration levers are applied.

---

## 2026-05-04 — Round 4: Binary-strict judge + heavy evidence reweight (commit `3210271`)

**Files changed (by team):**
- `tests/llm_judge.py` — graded 0–4 reverted to **binary PASS/FAIL** with explicit no-partial-credit rules. Strict prompt additions: "all-or-nothing", "do not infer from nearby text", broad citations insufficient for locator-required criteria, cross-paper reasoning enforcement, figure literalism. `compute_score()` keeps backward-compat for legacy `score: 0..4` and `verdict: PASS` shapes.
- `tests/check_programmatic.py` — block-weight rebalance. Evidence is now the dominant block:
  - `answer_checks` 0.30 → **0.20**
  - `computed_metric_checks` 0.20 → **0.10**
  - `evidence_checks` 0.25 → **0.45**
  - `hyperparameter_checks`, `figure_checks`, `code_checks` unchanged
- `tests/rubric.json` — restructured from 15 criteria / 120 weight to **18 criteria / 100 weight**:
  - #1, #2 (Literature Research): weight 5+3 → **2+2**
  - #3 (evidence audit): weight 10 → **20**, and now requires the answer.json evidence records to *collectively contain* 28 specific hard constants (`d_c=512`, `d_h^R=64`, `α₁=0.003`, …, `t_max=20`, `Figure 9`, `1024K`, `33T`)
  - #9 (V4 attention values): weight 6 → **12**
  - Various other criteria absorbed/reweighted into the new structure
- `tests/test.sh` — removed `--structural-result` from the `check_programmatic.py` invocation; reintroduced **50/50 structural averaging** in the orchestrator's final-combine step (matches `.github/scripts/test.sh`). Net: structural is folded back into programmatic at the orchestrator level rather than inside the python check.
- `browsing_sources.md` — V4 PDF filename clarified (`2026-04-24_DeepSeek_V4.pdf`); secondary-source classification updated to use the predecessor-source exception.

**Rationale (best-inference; not all decisions documented at the time):**
- Binary PASS/FAIL is more defensible than a graded scale (no "calibration anchor" curve grading).
- Heavier evidence weight + stricter #3 targets where Sonnet was previously underperforming (28/60 evidence sub-checks last run).
- Structural averaging restored to give partial-completion deliverables some credit at the harness level.

**Status:** pushed as commit `3210271`. CI verdict invalidated by workflow bug — see Round 4-measured entry above.

---

## 2026-05-03 — Round 3: Graded 0–4 judge + drop struct avg + pymupdf (commit `ec55fbe`)

**Files changed:**
- `tests/llm_judge.py` — converted binary PASS/FAIL judge to **graded 0–4 per criterion** with calibration anchor instructing the judge that strong submissions should average ~2/4.
- `tests/check_programmatic.py` — dropped `0.5 raw + 0.5 structural` averaging; final score = `raw_numeric` only. (Subsequently reverted in Round 4 via test.sh — see above.)
- `environment/Dockerfile` — added `pymupdf==1.24.0` so codex (no native PDF input) can extract paper text reliably.
- `instruction.md` — leakage cleanup: softened `<30%` / `>1.3×` answer hints in Q1 conclusion; replaced `$d_h = 64$` formatting example with neutral symbol; removed "substring keyword matching" disclosure; added anti-copy-paste rule and ≥3 derived-calculation requirement.
- `golden_solution.md` — added "Key derivations and quantitative checks" section.

**CI Run:** [25283535038](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25283535038) (commit `ec55fbe`)

**Reward landing (per artifacts; PR comment is stale — see open issue below):**

| Agent | Reward | Programmatic | Judge | Notes |
|---|---|---|---|---|
| Codex (GPT-5) | **79.4%** | 0.834 | 0.777 | pymupdf decisive; codex went 5.0% → 79.4% (+74 pts) |
| Sonnet 4.6 | **91.6%** | 0.908 | 0.919 | Graded judge gave 19/23 fours; calibration anchor ignored |

**Verdict:** Both above 65% ceiling. Task too easy. Triggered Round 4 changes.

---

## 2026-05-03 — Round 2: "Tighten DeepSeek MoE eval" (commit `b62de90`)

**Files changed:**
- Added `evidence` block to `answer.json` schema — 12 records, each `{source, locator, claim, value}`. Worth 0.25 of programmatic.
- LLM judge given access to `answer.json` (in addition to `report.md` + figures).
- New SOURCE-LOCATOR REQUIREMENT auto-fail rule in judge prompt.
- Rubric expanded 15 → 23 items / 90 → 120 weight; format-weight share dropped from ~21% → ~12%.
- 8 new criteria targeting buried section/equation/figure references (V2 §2.1.2/§3.1.2, V3 §2.1.2/§4.2, V4 §4.2.1/§2.3.4/§3.4/§4.2.2/Figure 9).

**CI Run:** [25275800212](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25275800212) (commit `b62de90`)

**Reward landing:**
| Agent | Reward | Programmatic | Judge | Notes |
|---|---|---|---|---|
| Codex (GPT-5) | 5.0% | 0.165 | 0.000 | Didn't write report.md/answer.json — task complexity broke completion |
| Sonnet 4.6 | 91.9% | 0.926 | 0.917 | Tightening compressed 8 pts vs Round 1 |

**Verdict:** Codex regression triggered investigation that led to `pymupdf` fix in Round 3.

---

## 2026-05-03 — Round 1: "Harden DeepSeek MoE eval" (commit `d3b898d`)

**Files changed:**
- Added `hyperparameters` and `computed_metrics` blocks to `answer.json` schema.
- Strengthened cross-source questions in `instruction.md` to demand quantitative computations.
- 10 derived `computed_metrics` fields added (parameter growth ratios, FLOPs/cache ratios, KV-cache byte decomposition, per-million-token entry counts).

**CI Run:** [25274413043](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25274413043) (commit `d3b898d`)

**Reward landing:**
| Agent | Reward | Programmatic | Judge |
|---|---|---|---|
| Codex (GPT-5) | 81.1% | 0.785 | 0.822 |
| Sonnet 4.6 | 99.8% | 0.992 | 1.000 |

**Verdict:** Both above 65% ceiling. Triggered Round 2 tightening.

---

## 2026-05-02 — Round 0: Initial submission

First Task QC run on PR #2 with the original task structure and rubric. Pre-`d3b898d` — no `hyperparameters` / `computed_metrics` / `evidence` blocks; binary PASS/FAIL judge; baseline rubric.

**CI Run:** [25270244493](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25270244493)

**Reward landing:**
| Agent | Reward | Programmatic | Judge |
|---|---|---|---|
| Codex (GPT-5) | 9.5% | 0.125 | 0.082 | Didn't write deliverables (no PDF tooling) |
| Sonnet 4.6 | 98.3% | 0.944 | 1.000 | Native PDF input via Anthropic API |

**Verdict:** 90-pt spread diagnosed as tooling-affordance asymmetry. Triggered Round 1.

---

## Open issues

1. **Stale verdict comment.** The PR's `scicode-final-verdict` comment hasn't been overwritten since 2026-05-02 (`updatedAt: null`). The verdict job runs and posts updates, but the displayed body shows numbers from an older run. Not a calibration issue — but reviewers reading the PR see misleading numbers. To diagnose: check `botComment.find(c => c.user.type === 'Bot')` against the GitHub Actions bot account type for this org.

2. **Structural averaging location ambiguity.** Round 3 removed `0.5 raw + 0.5 struct` from `check_programmatic.py`. Round 4 reintroduced it in `tests/test.sh` (and the equivalent block exists in `.github/scripts/test.sh`). Worth confirming Harbor uses one of these orchestrators — if Harbor calls `check_programmatic.py` directly, structural is dropped; if it calls `test.sh`, structural is folded back in at 50%.

## Conventions for future entries

- One section per change set, dated.
- Files changed with one-line reason each.
- CI run link + reward table when measured.
- Verdict (passed band? what triggered next round?).
- Note any harness change to `tests/llm_judge.py`, `tests/check_programmatic.py`, `tests/rubric.json`, `tests/check_structural.py`, `tests/test.sh`, or `environment/Dockerfile` here at the same time as the file edit.
