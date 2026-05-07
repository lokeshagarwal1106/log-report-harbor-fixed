# Calibration Plan — Round 4 (binary-strict + heavy evidence)

Working plan to push Round 4 to CI and react to the result. Reflects the **actual** harness state in the working tree as of 2026-05-04 (see `CHANGELOG.md` for the full diff history).

## 1. Where Round 3 actually landed

Run [25283535038](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25283535038) on commit `ec55fbe` — read **directly from reward artifacts**, not from the PR's verdict comment (the comment is stale; `updatedAt: null` since 2026-05-02):

| Agent | Reward | Programmatic | Judge | vs target |
|---|---|---|---|---|
| Codex (GPT-5) | **79.4%** | 0.834 | 0.777 | +14 pts above ceiling |
| Sonnet 4.6 | **91.6%** | 0.908 | 0.919 | +27 pts above ceiling |

Both above the 65% ceiling. Critical observations:
- **`pymupdf` decisively fixed codex.** Went from 5.0% to 79.4% (+74 pts).
- **Graded 0–4 judge gave Sonnet 19/23 fours** despite the calibration anchor — judge defaulted to "exemplary" on most criteria.
- **Drop structural averaging took effect** in Round 3 (`structural_observed: None`). Round 4 reverts this — see §2.

## 2. Round 4 harness state (uncommitted in working tree)

The team has applied a more aggressive package than the original Round 4 sketch:

### 2.a `tests/llm_judge.py` — back to **binary PASS/FAIL** with stricter rules
- Returned to `verdict: PASS|FAIL` (no graded 0–4).
- New strict rules baked into the prompt:
  - **All-or-nothing**: "A criterion with four required constants and three correct constants is FAIL."
  - **No inference from nearby text** — every requested item must be present explicitly.
  - **Locators required** — broad paper-level citations are insufficient.
  - **Cross-paper enforcement** — list-by-paper structure fails any cross-paper-required criterion.
  - **Figure literalism** — judge looks at the actual image.
- `compute_score()` keeps backward-compat for legacy `score: 0..4` and boolean verdicts.

### 2.b `tests/check_programmatic.py` — block-weight rebalance toward evidence
| Block | Old | New |
|---|---|---|
| `answer_checks` (paper schema, 36 fields) | 0.30 | **0.20** |
| `hyperparameter_checks` | 0.10 | 0.10 |
| `computed_metric_checks` | 0.20 | **0.10** |
| **`evidence_checks`** | 0.25 | **0.45** ← largest block now |
| `figure_checks` | 0.10 | 0.10 |
| `code_checks` | 0.05 | 0.05 |

### 2.c `tests/rubric.json` — 18 criteria / 100 weight (was 23 / 120)
- #1, #2 (Literature Research): weight 5+3 → **2+2** (de-emphasize formatting/citation count)
- #3 (evidence audit): weight 10 → **20**, and now requires the answer.json evidence records to **collectively contain 28 specific hard constants** (`d_c=512, d_h^R=64, α₁=0.003, α₂=0.05, α₃=0.02, M=3, γ=0.001, 14.3T, 500B, M=4, α=0.0001, Sqrt(Softplus), Sigmoid, m=4, m'=128, top-k=1024, c=512, n_win=128, BF16, FP8, 6hd, 3h, 2d=6144, Sinkhorn-Knopp, t_max=20, FP4/MXFP4, Figure 9, 1024K, 33T`).
- #9 (V4 attention values): weight 6 → **12**.
- Other criteria absorbed/restructured.

### 2.d `tests/test.sh` — structural averaging restored at the orchestrator level
- Removed `--structural-result` from the `check_programmatic.py` invocation.
- Reintroduced `prog_score = 0.5 × raw + 0.5 × structural` in the final-combine block (matches `.github/scripts/test.sh`).
- Net effect: my Round 3 Lever A (drop structural averaging) is **undone**.

### 2.e `browsing_sources.md` — minor V4 filename and source-classification clarifications.

## 3. Predicted impact

Recomputed using last run's sub-check counts under the new weights, **with structural averaging restored**:

**Programmatic (raw_numeric component, before structural fold):**

| Agent | Block contributions (last run subchecks × new weight) | Raw |
|---|---|---|
| Codex | answer 30/36 × 0.20 + hyper 6/6 × 0.10 + metrics 10/10 × 0.10 + evidence 25/60 × 0.45 + figs 0.10 + code 0.05 | **~0.705** |
| Sonnet | answer 35/36 × 0.20 + hyper 1.0 × 0.10 + metrics 1.0 × 0.10 + evidence 28/60 × 0.45 + figs 0.10 + code 0.05 | **~0.754** |

**With structural fold (back to 50/50):**

| Agent | Programmatic |
|---|---|
| Codex | 0.5 × 0.705 + 0.5 × 1.0 = **~0.853** |
| Sonnet | 0.5 × 0.754 + 0.5 × 1.0 = **~0.877** |

That's only ~5–8 pp of programmatic compression vs Round 3 (Codex 0.834 → 0.853, Sonnet 0.908 → 0.877). The structural restore largely cancels the rebalance compression on the programmatic side.

**Binary-strict judge:** harder to predict precisely. Two factors:
- **Criterion #3 (evidence audit) at weight 20** now requires every one of 28 specific constants to appear in answer.json evidence. Both agents' Round 3 evidence had ~28/60 sub-checks pass — likely missing several of the listed constants, so #3 will likely **FAIL for both agents** under the new strict binary. That's a 20-point drop on the judge for both.
- **Criterion #9 at weight 12** (V4 attention values m=4, m'=128, top-k=1024, c=512, n_win=128) was already failing for Sonnet under graded — likely still FAIL.
- Other criteria: under "no partial credit", any criterion where the agent had 4-of-5 sub-points correct now flips to FAIL.

Best estimates:

| Agent | Old judge | New judge (estimate) | New reward |
|---|---|---|---|
| Codex | 0.777 | ~0.50 (loses #3 + already-failed items) | 0.30×0.853 + 0.70×0.50 = **~60%** |
| Sonnet | 0.919 | ~0.65 (loses #3 + #9 + 1–2 marginal) | 0.30×0.877 + 0.70×0.65 = **~71%** |

So:
- **Codex very likely in band (~55–62%).** ✓
- **Sonnet very likely still above ceiling (~68–75%).** ❌

The structural averaging restore makes Sonnet harder to compress because she gets an automatic 15% "structural fold bonus" no matter what. Without that, Sonnet would be at ~64% — borderline-passing.

## 4. Implementation plan

### Step 1 — Local oracle re-run (sanity check)
```
harbor run -p tasks/deepseek_moe_evolution_synthesis -a oracle --env docker --env-file .env -y --debug
```
Expected: oracle's perfect deliverables score above 65% (likely close to 1.0; the strict binary judge should still PASS the golden solution on every criterion). If oracle drops below 65%, the harness is too punitive and rubric #3 (28 constants) needs review.

### Step 2 — Commit and push
- Stage: `tests/llm_judge.py`, `tests/check_programmatic.py`, `tests/rubric.json`, `tests/test.sh`, `browsing_sources.md`, `CHANGELOG.md`, `calibration_round4_plan.md` (this file).
- **Skip**: `CALIBRATION_NOTES.md`, `prompt_leakage_fix_plan.md`, `__pycache__/`.
- Commit message (concise, single line):
  > `Round 4: binary-strict judge + heavy evidence weight + restructured rubric`
- Push to `agentic-scicode-recei4s00p0qngk0a`.

### Step 3 — Read CI verdict via artifacts (not PR comment)
The PR's verdict comment is stale and reads from a cached state. Always verify via:
```
gh run download <run-id> -n reward-deepseek_moe_evolution_synthesis-codex
gh run download <run-id> -n reward-deepseek_moe_evolution_synthesis-claude-code
```

## 5. Contingency — if Sonnet still > 65% (likely)

In priority order; pick one to apply on the round-5 push:

### Lever F — Add 2-3 new rubric criteria targeting Sonnet's weak points
Most defensible compression — adds task rigor rather than tightening grading. Candidates:
- *"The Disagreements section identifies a load-bearing assumption one paper makes that the later paper explicitly rejects, citing the specific claim in each paper."* — synthesis depth; Sonnet typically lists per-paper facts rather than identifying structural rejection. Weight 8.
- *"At least one cross-paper computation in Findings uses values extracted from V2 itself, producing a quantity not stated in any single paper."* — V2-load-bearing; currently V2 is mentioned but not used in any computation. Weight 6.
- *"The report cites no fabricated arXiv IDs, equation numbers, or section references; every locator can be verified in the source paper."* — hallucination penalty. Weight 6.

### Lever G — Drop structural averaging again (cleaner this time)
Remove the 50/50 fold from `tests/test.sh` AND `.github/scripts/test.sh`. Recovers the ~12 pp compression that Round 4 lost when the structural fold was reintroduced. Sonnet would drop ~12 pp further → estimated 56-63%, in band.

Risk: changes shared CI script (`.github/scripts/test.sh`) which might affect other tasks. Verify scope first.

### Lever H — Bump evidence weight further
Programmatic block weights: `evidence_checks` 0.45 → **0.55**; trim `figure_checks` 0.10 → 0.05 and `code_checks` 0.05 → 0.00. Net ~5 pp Sonnet compression.

## 6. Contingency — if Codex < 35%

If codex's binary-strict judge crashes (lots of criteria with 4-of-5 sub-points):
- Inspect codex log for which criteria failed and why.
- If many fail because of the "all-or-nothing" rule on multi-constant criteria, soften 1-2 worst offenders by changing wording from "all four constants" to "at least three of the four constants and the device-limited constraint".
- Do NOT remove pymupdf or revert other completion-side fixes.

## 7. Out of scope (deferred)

- Stale verdict comment bug — cosmetic; investigate after calibration is settled (see `CHANGELOG.md` open issues).
- Going to a finer judge scale (0–9) — not the bottleneck.
- More instruction.md leakage cleanup — current state is fine.

## 8. Decision points to confirm

1. **Push the team's package as-is, or run Lever G (drop structural averaging) preemptively?**
   - Risk of pushing as-is: likely Sonnet 68–75% (still over). Need a Round 5.
   - Risk of preemptive Lever G: harder to A/B which lever did what.
   - **My recommendation:** push as-is. Each round is a measurement, not a gamble.

2. **If Round 4 still fails the gate, which contingency lever first — F (new criteria), G (drop struct again), or H (more evidence weight)?**
   - **My recommendation: G first.** It's a single-line change that reverses a Round 4 over-correction; F and H are more invasive. Order: G → F → H.

3. **Investigate the stale-verdict-comment bug now or after calibration is settled?**
   - **My recommendation:** after.
