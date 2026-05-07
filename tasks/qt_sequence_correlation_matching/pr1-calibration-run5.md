# PR1 Calibration Plan — Run 5 results & Sonnet timeout root cause

## Run 5 result (head SHA `9525385`, run [25319645113](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25319645113))

| Agent | Final | Prog | LLM | In band (0.35–0.65)? |
|---|---|---|---|---|
| codex / GPT-5 (job [74225285312](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25319645113/job/74225285312)) | **0.388** | 0.330 | 0.4128 | ✅ inside |
| claude-code / Sonnet 4.6 (job [74225285338](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25319645113/job/74225285338)) | **0.000** | 0.000 | 0.000 | ❌ under floor (0.350 short) |
| verdict (job [74230348899](https://github.com/mercor-code-envs/agentic-scicode-9GxPx/actions/runs/25319645113/job/74230348899)) | — | — | — | ❌ Sonnet under floor |

GPT-5 dropped from 0.7027 → 0.388 (−0.31) and is **inside band**. Sonnet
fell from 0.165 → 0.000.

## What's working — round 4 calibration was a direct hit on GPT-5

- **F1 (image robustness):** zero `verdict: ERROR` items on either agent.
  Run 4's BadRequestError cascade is gone. The judge ran cleanly.
- **F2 (Lemma/Corollary ≥ 2):** fired exactly as designed. GPT-5's
  `lemma_corollary_details`:
  ```json
  {"passed": false, "matching_labels": [], "min_matches_required": 2,
   "pdf_available": true}
  ```
  GPT-5 cited zero Lemma/Corollary labels this run, failing the gate.
  Programmatic deducts 0.05; LLM gates IDs 4 (8w) and 5 (8w) to NO via
  the existing chain. Net ~−0.30 in final.
- **Quoted-evidence enforcement:** GPT-5's awarded items have substantive
  quote evidence. Auto-flips fired correctly on the items that lacked
  evidence.

## Sonnet's failure is NOT a calibration issue

Per `exception.txt`:
```
harbor.trial.trial.AgentTimeoutError: Agent execution timed out after 1800.0 seconds
```

The Sonnet harbor-eval ran the full 30-minute wall clock and never
finished. The agent produced **no `answer.json`, no `report.md`, no
figure** — `programmatic_details.checks` short-circuits at
`answer_json_present: false`, and every rubric item returns NO with
evidence `"(no passage found)"`.

### Root cause: codex CLI heredoc escapes are mangling Claude's bash

I read both agent session logs (`agent/codex.txt`). Comparison:

| Metric | GPT-5 (succeeded) | Sonnet (timed out) |
|---|---|---|
| Total commands executed | 35 | 36 |
| Turns started | 1 | 1 |
| Turns completed | **1** | **0** ← agent never finished its single turn |
| Exit code 0 (success) | 18 | ~10 |
| Exit code 2 (shell misuse) | 9 | ~14 |
| Heredoc writes attempted | **0** | **~14** |
| Heredoc writes that failed | 0 | ~12 |
| Websocket reconnect events | 0 | 1 (early) |

GPT-5 wrote files with `apply_patch` and small targeted edits, never
touching `<< 'PY'` heredocs. Sonnet's first instinct was to write
`/home/agent/results/code/qt_enumeration.py` via `cat > file << 'PY'`
heredocs — and **every single attempt failed** with exit 2 ("misuse of
shell builtin"). The codex CLI invokes commands as `bash -lc 'bash -lc
"..."'` — double-wrapped — and when Sonnet's reasoning produced a
heredoc with embedded backslashes, escaped quotes, or `\n` sequences,
the double-wrapping mangled it.

Concrete sequence from Sonnet's session:
- Items 13–26: 14 attempts to write the Python module via various
  `cat > ... << 'PY'`, `applypatch`, and `python - << 'PY'` patterns,
  all failing exit 2.
- Item 17 (succeeded): a bare `mkdir -p /home/agent/results/code` — no
  heredoc.
- Items 27–34: switched to `cat >> file << 'PY'` (append mode, simpler
  quoting) and finally got the file written incrementally.
- Items 35–36: ran `count_qt_quadruples(14, (6,4,2,0))` and got `N =
  3192` — the algorithm worked.
- Then the 30-minute wall clock fired before Sonnet could write
  `answer.json`, `report.md`, or the figure.

So Sonnet **had a working solution** at the time it was killed. It was
robbed of the budget to package the deliverables by ~14 wasted
turns of heredoc retries (each turn = one LLM API roundtrip).

This is not Sonnet being slow at math. It's an **agent-harness
escaping bug** that disproportionately affects how Claude writes shell
commands compared to GPT-5. We can't fix the codex CLI from this PR.
We can only widen the budget so Sonnet survives the retry tax.

## Plan for round 5

Two changes, ordered by leverage. G1 is the only one strictly needed
to unblock the verdict; G2 is an optional defensive note.

### G1. Bump `[agent] timeout_sec` from 1800 → 3600

In `tasks/qt_sequence_correlation_matching/task.toml`:

```toml
[agent]
timeout_sec = 3600     # was 1800
```

Also update the matching field under `[constraints]` for consistency
(harbor reads `[agent]` as authoritative; `[constraints]` is QC schema
documentation):

```toml
[constraints]
timeout_sec = 3600     # was 1800
```

Sizing rationale:
- GPT-5 finished in ~10–11 minutes per all four prior runs.
- Sonnet finished in 11m33s on Run 4 (the one time Sonnet ran with a
  working LLM judge). It then hit 30 min on Run 5 with no figure
  produced — purely from heredoc retry tax.
- 60 minutes (3600s) gives Sonnet ~3× the Run-4 runtime budget,
  enough headroom to absorb 20+ retry turns while still completing
  before harbor's outer hard cap (typically 7200s for the trial).

Risk: the verifier runs after the agent within the same trial; doubling
the agent budget does not affect the verifier's 600s budget. Trial
total stays well under any harbor outer limits.

### G2. Document the heredoc failure mode in instruction.md (optional, low priority)

Add a small bullet to `instruction.md` §4 hinting that the `tests/`
self-tests should be small files written incrementally — not a single
large heredoc. This is a **soft hint to the agent**, not a requirement.
The current instruction is already long; adding 2 sentences:

> Tip: write Python files incrementally (small `cat >> file` appends
> or `apply_patch` operations) rather than a single large heredoc with
> embedded backslashes — embedded quotes inside heredocs occasionally
> fail under the harness's nested bash invocation.

Defer this if the user wants to keep instruction.md content-only.
G1 alone is sufficient to unblock the verdict.

### Why not just re-trigger the same commit?

Considered. Sonnet's behavior was deterministic-looking: the heredoc
failures are the codex CLI mangling embedded escapes, not random API
flakiness. A re-run would likely produce the same failure pattern
(though the websocket reconnect at the start was unlucky and may have
contributed to early-turn slowness). The cheapest sane next move is
G1, which **also** protects against future re-occurrences for any
agent that tends to write large heredocs.

### Why not bump agent timeout further (e.g., 7200)?

Diminishing returns. If Sonnet can't finish in 60 minutes, an extra
hour doesn't help — the issue is likely structural (heredoc thrashing,
not slow inference). 60 min is enough margin to confirm the underlying
behavior; if it still fails, escalate to a deeper investigation.

## Predicted Run 6 outcome (after G1 only)

| Agent | Predicted Final | Band |
|---|---|---|
| GPT-5 | 0.388 ± 0.05 (run-to-run judge variance) | ✅ |
| Sonnet 4.6 | **0.45–0.60** (assuming Sonnet finishes deliverables this time and the post-F1 LLM judge runs cleanly) | ✅ if both deliverables and judging complete |

Sonnet's predicted final assumes:
- `n_correct: True` (Run 5 trajectory shows Sonnet computed N=3192 before
  timeout — the algorithm works).
- `code_api_valid: False` (cross-instance cases at n=8/10/12 likely
  fail same as both agents to date).
- `stage_counts_exact: False` (different label form, like Run 3
  Sonnet's `A/B/C/D` keys).
- `figure_file_present: True/False` depending on whether Sonnet's
  matplotlib code passes _figure_valid (≥600×400, std > 5).
- LLM judge picks up real evidence quotes → ~50–60% award rate.

Risks:

1. **Sonnet's heredoc thrashing recurs anyway.** Even with 60 min, if
   Sonnet retries heredocs 30+ times the budget is still tight. If
   Sonnet times out again, escalate: investigate whether the codex CLI
   has a setting to disable double-bash-wrapping, or whether the task
   environment can be modified to make heredoc writes more reliable.
2. **Sonnet finishes but lands above 0.65.** Round-4 calibration was
   tuned to GPT-5's behavior. Sonnet might over-perform if it cites
   broadly (Sonnet historically cites Cor./Lemma more than GPT-5; F2
   could pass for Sonnet, lifting prog by 0.05). If Sonnet final >
   0.65, raise F2 threshold to ≥3 OR convert F2 to a literal-label
   requirement (`Corollary 12 AND Lemma 11`).
3. **GPT-5 regresses.** GPT-5's 0.388 has only ~0.05 headroom below
   0.65 (Run 5 was the first inside-band measurement; LLM variance is
   ±0.05 typical). A bad GPT-5 run could land at 0.45+; still inside
   band. A good GPT-5 run could land at 0.34 (just below floor) —
   unlikely but possible. Re-evaluate after Run 6 with a 2-run sample.

## Files to edit

- **`tasks/qt_sequence_correlation_matching/task.toml`**: change
  `timeout_sec = 1800` to `3600` in both `[agent]` and `[constraints]`
  sections. (3 numeric character changes total.)

That's the entire scope. No verifier code changes, no rubric changes,
no LLM judge prompt changes.

## Verification

1. Apply the timeout bump.
2. Confirm `task.toml` is well-formed:
   ```bash
   python3 -c "import tomllib; print(tomllib.load(open('tasks/qt_sequence_correlation_matching/task.toml','rb'))['agent']['timeout_sec'])"
   # expect: 3600
   ```
3. Push to `agentic-scicode-rec5isjmoutywgzkc`.
4. Watch new Task QC run; expected duration 25–55 minutes (GPT-5 ~10
   min, Sonnet up to ~45 min if heredoc thrashing recurs but still
   completes). Verdict job runs after both harbor-evals.
5. Inspect new `reward_details.json` for both agents:
   - GPT-5: similar shape to Run 5, final 0.35–0.50.
   - Sonnet: `answer_json_present: True`, real `agent_n` and
     `agent_stage_counts`, LLM-judged items with non-empty evidence.
6. If verdict ✅ PASS, mark calibration as done.
7. If Sonnet times out again with 3600s budget, abandon (1) re-tries
   and escalate to root-cause heredoc investigation (a different PR).

## Out of scope this round

- Re-tuning the rubric weights or thresholds. GPT-5 is currently in
  band; tuning would require a 2-run baseline to be confident.
- Switching the agent harness for Claude. Cross-cutting infra change
  beyond this PR.
- Adding a setup script that pre-creates files. Defeats the purpose
  of the eval.
- Updating the `pr1-unblock.md` / earlier plans. They're frozen
  history; this file (`pr1-calibration-run5.md`) is the next step.
