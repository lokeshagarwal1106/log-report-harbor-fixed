# Calibration Plan — Round 5 (fix CI workflow before more calibration)

Working plan for the next push. Reflects findings from CI run [25297248892](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25297248892) (Round 4 push, commit `3210271`). See `CHANGELOG.md` for the full diff history.

## 1. Why Round 4's measurement is unusable

CI run 25297248892 returned both agents at ~14% reward with `llm_score: 0.0`. On the surface this looked like a calibration over-correction. After pulling artifacts:

- Both trial `config.json` files report `"agent.name": "codex", "model_name": "gpt-5"`.
- `.github/workflows/task-qc.yml` lines 340–341 hardcode `-a "codex" -m "gpt-5"` despite computing `AGENT="${{ matrix.agent.name }}"` and `MODEL="${{ matrix.agent.model }}"` on lines 330–331. The `$AGENT`/`$MODEL` variables are unused by the harbor invocation.
- Bug introduced by infra-sync commit `697687b` (2026-05-02 by `code-data-automations[bot]`).
- Both matrix rows ran codex/gpt-5 against the same task; the artifact labelled "Sonnet 4.6" is mis-labelled. **Round 4's effect on real Sonnet 4.6 has not been measured.**

Both codex runs bailed and wrote placeholder `report.md`:
- One run (27m56s, full budget): `"Draft placeholder to be replaced."`
- One run (11m56s, gave up early): `"Placeholder. See chat for full synthesis."`

Trajectory shows codex attempting `web_search` queries against a HuggingFace URL for the V4 PDF before abandoning — likely failed to use `pymupdf` on the locally-mounted PDF, tried network fetches that the sandbox blocks. Round 4's added rigor (≥3 derived calculations from Round 3 instruction.md, plus criterion #3's 28-constant evidence requirement, plus heavier evidence weight 0.45) appears to overrun codex/gpt-5's planner.

## 2. Round 5 plan — workflow fix first, calibration after

### Step 1 — Fix the workflow (one targeted commit)

Edit `.github/workflows/task-qc.yml` lines 340–341:

```yaml
# Before:
harbor run \
  -p "$TASK_DIR" \
  -a "codex" \
  -m "gpt-5" \
  --env docker -y --debug \

# After:
harbor run \
  -p "$TASK_DIR" \
  -a "$AGENT" \
  -m "$MODEL" \
  --env docker -y --debug \
```

`AGENT` and `MODEL` are already computed from the matrix on lines 330–331; just unused today.

**Commit message:** `fix(workflow): use matrix agent/model in harbor run`

Push as a standalone commit. Do **not** bundle other calibration changes — the next CI run should be a clean A/B against the as-shipped Round 4 calibration.

### Step 2 — Re-run CI and verify Sonnet actually ran

After push, pull the run artifacts:

```
gh run download <run-id> -n reward-deepseek_moe_evolution_synthesis-codex
gh run download <run-id> -n reward-deepseek_moe_evolution_synthesis-claude-code
```

Verify the Sonnet artifact's `config.json` shows `"agent.name": "claude-code"`, `"model_name": "claude-sonnet-4-6"`. If still hardcoded codex, the workflow change didn't take effect — check whether the workflow has a separate cached version or whether the runner pulled stale config.

### Step 3 — Decide based on real Sonnet number

Predicted from `calibration_round4_plan.md` §3 (binary-strict + heavy evidence package as shipped):

| Agent | Estimated reward | In band? |
|---|---|---|
| Codex (GPT-5) | ~50–60% (assumes pymupdf + softer rubric soaks bailout) | maybe |
| Sonnet 4.6 | ~68–75% | likely over |

Three branches based on outcome:

#### Branch A — Both in band (35–65%)
Done. Update `CHANGELOG.md` with measured numbers; note Round 4 calibration package shipped successfully. Move on to deferred work (stale verdict comment, judge-scale finalization).

#### Branch B — Sonnet > 65% (most likely)
Apply **Lever G**: drop 50/50 structural averaging.

Files to edit:
- `tasks/deepseek_moe_evolution_synthesis/tests/test.sh` — remove `prog_score = 0.5 × raw + 0.5 × structural` step, set `prog_score = raw_score` directly.
- `.github/scripts/test.sh` — same change at the orchestrator level (verify scope first; this is a shared CI script that may affect other tasks).

Predicted impact: Sonnet drops ~12 pp into band. Codex drops ~3 pp (if codex completes; less if it still bails).

#### Branch C — Codex < 35% (still bailing on rigor)
Soften the **completion side** only, not the grading side:
- `tests/rubric.json` criterion #3: trim hard-constant list from 28 to ~15 — keep the most critical: `d_c=512`, `d_h^R=64`, `α₁=0.003`, `α₂=0.05`, `α₃=0.02`, `M=3`, `γ=0.001`, `M=4`, `α=0.0001`, `m=4`, `m'=128`, `top-k=1024`, `c=512`, `n_win=128`, `Figure 9`. Drop `14.3T`, `500B`, `Sqrt(Softplus)`, `Sigmoid`, `BF16`, `FP8`, `6hd`, `3h`, `2d=6144`, `Sinkhorn-Knopp`, `t_max=20`, `FP4/MXFP4`, `1024K`, `33T`.
- `instruction.md`: soften "≥3 derived calculations in Findings" → "≥2 derived calculations in Findings". Keep the anti-copy-paste rule and ≥2-papers-per-subsection rule.

Do **not** revert `pymupdf`. Do **not** revert binary judge. Do **not** restore graded 0–4.

Predicted impact: codex bailout rate drops; #3 weight stays at 20 but is now achievable. Sonnet impact: small (Sonnet was already getting ~28/60 of #3's sub-checks; trimming to 15 means she likely PASSes #3 instead of FAILing → +20 pp judge gain → moves Sonnet *up* by ~14 pp net reward).

Branch C alone might land both in band; if it pushes Sonnet too high, follow with Branch B's Lever G.

### Step 4 — Defer until calibration is settled

- Stale `scicode-final-verdict` PR comment (Round 4 open issue #1).
- Going to a finer judge scale (0–9). Not the bottleneck.
- More instruction.md leakage cleanup. Current state is fine.
- Workflow `Node.js 20 deprecation` warnings. Cosmetic; June 2026 deadline.

## 3. Files to edit (in order)

| Step | File | Change |
|---|---|---|
| 1 | `.github/workflows/task-qc.yml` | Lines 340–341: hardcoded `codex`/`gpt-5` → `$AGENT`/`$MODEL` |
| 1 | `tasks/deepseek_moe_evolution_synthesis/CHANGELOG.md` | Add Round 5 entry once measured |
| 3B (cond.) | `tasks/.../tests/test.sh` + `.github/scripts/test.sh` | Drop structural fold |
| 3C (cond.) | `tasks/.../tests/rubric.json` + `instruction.md` | Trim #3 list, soften "≥3 derived" |

## 4. Verification

1. After Step 1 push, the next CI run's artifact `config.json` files must show:
   - Codex matrix row: `"agent.name": "codex"`, `"model_name": "gpt-5"`
   - Sonnet matrix row: `"agent.name": "claude-code"`, `"model_name": "claude-sonnet-4-6"`
2. After Step 3 (whichever branch), both agents' `reward.json` artifacts must show `final_reward` between 0.35 and 0.65.
3. Always read from `reward.json` artifacts, not the PR's `scicode-final-verdict` comment (stale per Round 4 open issue #1).

## 5. Out of scope

- Restructuring rubric.json beyond Branch C's targeted constant-list trim.
- Touching `llm_judge.py`'s strict prompt — its prior measurement was contaminated by the workflow bug; need a real Sonnet number first.
- Changing agent timeout multipliers.
- Reverting any Round 1–4 calibration that hasn't been disproven by a real Sonnet measurement.

## 6. Decision points to confirm

1. **Push the workflow fix as a standalone commit, or bundle anything else?**
   - **Recommendation:** standalone. Clean measurement before further tuning.

2. **Update `CHANGELOG.md` as part of the workflow fix commit, or separately?**
   - **Recommendation:** same commit. The CHANGELOG entry documents the bug being fixed.

3. **If Branch C triggers (codex still bails), trim criterion #3 first or revert "≥3 derived calculations" first?**
   - **Recommendation:** trim #3 first — more localized change, more impact (criterion #3 is weight 20). Only soften instruction.md if codex still bails after trim.

4. **Do we need approval from infra-template owners (`mercor-code-envs/scicode-template`) before patching `.github/workflows/task-qc.yml`?**
   - This file is normally synced from the template repo. Local patch will likely be overwritten on the next infra sync unless the fix is also upstreamed. Worth flagging in the PR description so reviewers can decide whether to upstream.
