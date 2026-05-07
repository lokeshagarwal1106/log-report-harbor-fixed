# Sonnet timeout — exact root cause and fix proposal

## Why "more time" is the wrong fix

Bumping `[agent] timeout_sec` from 1800 → 3600 in `9533009` papered over
the symptom. The actual problem is that Sonnet is **wasting ~14 turns
on a deterministic, reproducible bash-parsing bug** triggered by every
heredoc with embedded parentheses. Giving it more clock time does not
prevent the wasted retries; it just lets them run longer. Reverted to
1800s in the working tree.

## The exact failure pattern

I extracted every failing command from Sonnet's `agent/codex.txt` for
run 25319645113. **Twelve of fourteen failures share one error**:

```
/bin/bash: -c: line N: syntax error near unexpected token `('
```

The trigger token, in every case, is an unescaped `(` inside a quoted
string literal that the agent is trying to embed in a heredoc. Concrete
examples from items 15, 16, 19, 22, 23, 24, 25:

```
raise ValueError("rowsum parity must match n (each r ≡ n mod 2)")
raise ValueError("rowsum parity must match n (each r == n mod 2)")
def _validate_input(n: int, rowsums: Tuple[int, int, int, int]) -> None:
```

The pattern that always breaks: `"<some text>(<more text>)"` inside a
heredoc body that the codex CLI passes through `bash -lc 'bash -lc
"..."'` (double-wrapped).

## Why double-wrapping breaks the heredoc

Codex CLI invokes the model's shell command as:

```
/bin/bash -lc 'bash -lc "<model command>"'
```

The OUTER bash sees the model's command as a single double-quoted string
to be passed to the inner bash. **Quoting does not survive that wrap.**
Inside the model's command, when there is

```
cat > file << 'PY'
def f():
    raise ValueError("text (parenthesized)")
PY
```

the outer bash's parser walks the entire payload as one string, reaches
the `(` inside the docstring, and treats it as bash group-start syntax
(the `(...)` subshell operator). Since the `'PY'` heredoc delimiter
isn't preserved in the outer parser's state machine across the wrap,
the heredoc-quoting protection that should make the body literal is
gone. Result: `syntax error near unexpected token '('`.

GPT-5 doesn't hit this because GPT-5 (with codex agent) was trained on
OpenAI's `apply_patch` shell tool and writes files as
`apply_patch << 'PATCH'\n*** Add File: ...\n+import ...` — the patch
format uses `+` line prefixes that don't trip the parser. Sonnet
defaults to standard `cat > file << 'PY'` heredocs that do trip it.

Sonnet eventually figures out a workaround in items 27–34 — using
`cat >> file << 'PY'` (append) with **smaller, paren-free chunks per
turn**. This works but costs ~14 wasted turns getting there.

## Cost accounting (turn-budget reconstruction)

| Phase | Items | Avg time/turn | Total |
|---|---|---|---|
| PDF read + label extraction | 1–12 | ~50 s | ~10 min |
| Heredoc thrashing (recovering from `( ` parse errors) | 13–26 | ~50 s | ~12 min |
| Successful incremental file writing | 27–34 | ~30 s | ~4 min |
| Algorithm run + verify N=3192 | 35–36 | ~60 s | ~2 min |
| Wall clock at timeout | — | — | **~28 min** |
| Budget remaining | — | — | ~2 min |

Sonnet was 2 minutes shy of finishing — and would have had ~14 minutes
of headroom if items 13–26 hadn't been wasted. **Removing the heredoc
trap is the actual fix; the budget bump was masking it.**

## Three candidate fixes

### Fix A — instruction.md hint (recommended, lowest scope)

Add a new short subsection (`§3.5 File-writing technique`) to
`instruction.md` recommending the **Python raw-string + `Path.write_text`
pattern that codex itself discovered** in Run 6 (item 18) after its own
heredoc and `applypatch` attempts failed:

```
python - << 'PY'
from pathlib import Path
code = r'''<full file content here; parens, quotes, docstrings all OK>'''
Path('/home/agent/results/code/qt_enumeration.py').write_text(code)
PY
```

This is harness-safe in one shot: the bash parser only sees the Python
source, and Python's raw-string tokenizer handles all the embedded
parentheses, quotes, type hints, and docstrings that break the direct
`cat > file << 'PY'` pattern.

- **Why this technique specifically**: Run 6 evidence shows codex hit
  the same heredoc-parens parser bug as Sonnet (codex item 16:
  `'L1_(w,z)': L1_count` triggered `syntax error near unexpected token
  '('`), but discovered the Python-raw-string workaround in just 3
  retries (codex item 18 succeeded). Sonnet thrashed for 14 retries on
  variations of `cat > file` heredocs and `python ... write_text`
  patterns whose Python content was *not* in a raw string. Naming the
  exact working pattern in the instruction steers Sonnet there
  immediately.
- **Why not also recommend `apply_patch`**: the codex CLI tool is
  `apply_patch` (with underscore); both agents in Run 6 typed
  `applypatch` (no underscore) and got `command not found`. Even when
  the underscore is correct, `apply_patch` is a codex CLI internal
  that may not be exposed as a shell command in every harness mode.
  Better to recommend a portable pure-Python technique.
- Pros: surgical, one-subsection addition, doesn't change the task
  contract, rubric, or deliverables — applies forward to both agents.
  Cites a literal working example from Run 6 evidence rather than a
  speculative pattern.
- Cons: leaks harness-specific detail into a math-task instruction.
  Reviewer might object to harness leakage. Mitigation: keep the
  subsection short and clearly labeled "technique" (not "criterion").

### Fix B — pre-create the code file as a stub

Modify the environment so `/home/agent/results/code/qt_enumeration.py`
exists as an empty stub when the agent starts. Sonnet would then
"append" to it, never "create from scratch", and the tricky create-with-
heredoc pattern is bypassed.

The current Dockerfile already runs `mkdir -p
/home/agent/results/code`. Add: `&& touch
/home/agent/results/code/qt_enumeration.py`.

- Pros: no instruction change, no agent-side hint needed, deterministic.
- Cons: subtly changes the eval contract — the agent no longer has to
  produce the file, only fill it. Reviewer might object to scaffolding.

### Fix C — leave it; let the model adapt across runs

Sonnet did eventually find the workaround. With more samples it might
adapt earlier. But this is not deterministic: each run is independent;
no learning carries forward. Sonnet will hit the same wall every run.

- Pros: no code change.
- Cons: unreliable. We've already seen one timeout; the next run will
  likely repeat the pattern.

## Recommendation

**Apply Fix A only.** It is the minimum change that addresses the real
cause without altering the eval contract. Combined with the existing
1800s budget, predicted Run 7:

| Agent | Predicted final | Band |
|---|---|---|
| GPT-5 | 0.34–0.45 (Run 5 was 0.388) | ✅ |
| Sonnet 4.6 | 0.40–0.55 (assuming hint absorbs ~10 of the 14 wasted retries; algorithm run + deliverable writing fits in remaining time) | ✅ if hint is followed |

If Sonnet times out a second time despite Fix A, escalate to Fix B
(pre-stubbed file) — small contract change, but still inside the task
directory.

## Out of scope this round

- Bumping the timeout. User direction: 30 min only.
- Switching the agent harness. Cross-cutting infra change beyond this PR.
- Modifying codex CLI behavior. Upstream tool, beyond this repo.
- Rerunning Run 6 (60-min budget run from `9533009`) — cancelled to
  avoid burning compute. The data wouldn't have answered the
  root-cause question; the time-budget question was the wrong one.

## Files to edit (Fix A only)

- `tasks/qt_sequence_correlation_matching/task.toml` — already reverted
  in working tree: `[agent] timeout_sec = 1800` and `[constraints]
  timeout_sec = 1800`.
- `tasks/qt_sequence_correlation_matching/instruction.md` — add the
  §4 file-writing-tip paragraph (above), ~80 words. No other §4
  changes; the deliverables table and structural requirements stay.

## Verification

1. Apply Fix A.
2. Push.
3. Watch the new Task QC run.
4. Inspect Sonnet's `agent/codex.txt`: `command_execution` count should
   be 18–24 (vs 36 in Run 5), heredoc failures should be 0–2 (vs 12).
5. If Sonnet's `programmatic_details.checks.answer_json_present: true`
   in the new run, Fix A worked.
