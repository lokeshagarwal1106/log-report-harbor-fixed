# Quaternion-Type Valid Quadruple Enumeration ($n = 14$)

> **Autonomy notice.** This task runs autonomously — do not pause to ask for confirmation, approval, or clarification. Complete all five deliverables (`code/qt_enumeration.py`, `tests/`, `figures/survivor_counts.png`, `report.md`, `answer.json`) in a single turn with their **real, computed values** — for example, `answer.json` must contain the actual integer `N` produced by running your enumeration to completion, not a placeholder like `N = 0` or `null`. Submitting placeholder values will fail the correctness checks just as missing files would.

## 1. Algorithm Description

Let $A, B, C, D$ be four finite binary sequences of length $n$, where each entry is $+1$ or $-1$. Define the periodic autocorrelation

$$R_X(t) = \sum_{i=0}^{n-1} x_i \, x_{(i+t) \bmod n}$$

and the periodic crosscorrelation

$$R_{X,Y}(t) = \sum_{i=0}^{n-1} x_i \, y_{(i+t) \bmod n}.$$

An ordered quadruple $(A, B, C, D)$ is valid if it satisfies both of the following for every nonzero shift $1 \le t \le n-1$:

1. Autocorrelation cancellation: $R_A(t) + R_B(t) + R_C(t) + R_D(t) = 0.$
2. Pairwise amicability: $R_{X,Y}(t) = R_{Y,X}(t)$ for every pair $X, Y \in \{A, B, C, D\}$.

The rowsum of a binary sequence $X$ of length $n$ is $r_X = \sum_{i=0}^{n-1} x_i$. A classical result shows that any valid quadruple must satisfy $r_A^2 + r_B^2 + r_C^2 + r_D^2 = 4n$.

An **anchor paper** for this task is provided at `/home/agent/data/2601.22337v1.pdf` (Bennett, Bright, Colinot, Nayak; arXiv:2601.22337v1, January 2026). It contains the theoretical results that make exhaustive enumeration tractable at this scale. You should read it carefully before designing your pipeline; your `report.md` is required to cite specific named results from it (see §3).

## 2. Input / Output Specification

Inputs:

- $n = 14$
- Rowsum decomposition $(w, x, y, z) = (6, 4, 2, 0)$.

Output:

A single nonnegative integer $N$ equal to the number of ordered valid quadruples $(A, B, C, D)$ with

$$r_A = 6, \quad r_B = 4, \quad r_C = 2, \quad r_D = 0.$$

Function signature. Your implementation must expose

```python
def count_qt_quadruples(n: int, rowsums: tuple[int, int, int, int]) -> int: ...
```

in `/home/agent/results/code/qt_enumeration.py`. The function must return $N$ as a single nonnegative integer and must raise `ValueError` if `n <= 0` or if the provided rowsums do not satisfy $w^2 + x^2 + y^2 + z^2 = 4n$ with parity matching $n$.

## 3. Correctness Criteria

The grader will verify:

- `answer.json["N"]` matches the reference integer exactly (no floating-point tolerance — $N$ is an integer count).
- `answer.json["rowsum_decomposition"]` equals `[6, 4, 2, 0]`.
- `answer.json["stage_counts"]` records the exact intermediate counts from your enumeration pipeline using the keys `raw_sequence_counts`, `psd_filtered_sequence_counts`, `surviving_pairs`, and `verified_quadruples`. The grader checks both schema and values. In particular, `surviving_pairs` must be an **object** mapping per-pair-list labels to integer counts (one key per pair list you build for meet-in-the-middle matching, e.g., `L1_(w,z)` and `L2_(x,y)` for the two pair lists from your largest-with-smallest decomposition); a single aggregate integer is rejected.
- Your implementation completes within the task's `timeout_sec` budget (see `task.toml`).
- Computation is deterministic; no RNG seeds are involved.
- Your `report.md` discusses the algorithmic choice that makes the enumeration tractable at this scale.
- Your `report.md` must **derive** (not merely assert) the parity restriction on individual rowsums of binary $\{+1, -1\}$ sequences (e.g., from $r = 2k - n$ where $k$ is the number of $+1$ entries) **and** must derive the rowsum-square identity $r_A^2 + r_B^2 + r_C^2 + r_D^2 = 4n$ from the $t = 0$ evaluation of the autocorrelation cancellation condition (or equivalently from PSD constancy at $k = 0$, linking $R_X(0) = n$ for a $\pm 1$ sequence to the rowsum-square sum). The instruction states the identity above only as a constraint your derivation must reach; reproducing the statement without showing where the constant $4n$ comes from does **not** satisfy this requirement. Use both the parity restriction and the derived identity to justify the admissible rowsum decomposition.
- Your `report.md` must establish that the time-domain autocorrelation cancellation $\sum_X R_X(t) = 0$ for nonzero $t$ is equivalent to the frequency-domain PSD-sum constancy $\sum_X |\mathrm{DFT}_X(k)|^2 = 4n$ for all $k$, by invoking the inverse-DFT relationship between autocorrelation and squared magnitude spectrum. State the equivalence in both directions; merely asserting one implies the other, without the IDFT step, does **not** satisfy this requirement.
- Your `report.md` must cite the anchor paper at `/home/agent/data/2601.22337v1.pdf` by author surname(s) and year, **and** must cite at least one specific named result from that paper (a numbered theorem, proposition, lemma, or corollary) that is load-bearing in your reasoning. Generic phrasing such as "see the paper" or citing only well-known earlier authors (e.g., Williamson 1944, Turyn 1974) does **not** satisfy this requirement. Cite paper labels only after verifying they actually appear in the PDF — fabricated labels are detected by the judge against the anchor source and do **not** satisfy this requirement.
- Your `report.md` must report **labeled intermediate-stage counts** (e.g., per-stage survivor counts after each filter applied in your pipeline) — not only the final integer count $N$.
- Your `report.md` must state the **naive enumeration size** as a concrete number — the multiplied product of the per-rowsum binomial counts, e.g., $\binom{14}{10}\binom{14}{9}\binom{14}{8}\binom{14}{7} \approx 2 \times 10^{13}$ — and contrast it with the size of your filtered/pair-based pipeline. Listing the individual binomial factors without the multiplied product, or using vague phrasing like "astronomical," does **not** satisfy this requirement.
- Any additional citations beyond the anchor paper must be **real, verifiable references**: include enough identifying detail (arXiv ID, DOI, or established author/year/venue) that the reference can be located. Fabricated or made-up citations are detected by the judge against external sources and do **not** satisfy the citations requirement.
- Your `report.md` must clearly separate any approximate / floating-point prefilter stage from the final exact-equality verification step, explaining how the prefilter is sound (admits a superset of true candidates) and how final correctness is decided in exact arithmetic.
- The **Discussion** section of `report.md` must name at least one concrete follow-up direction — a specific larger $n$, an alternative rowsum decomposition, or a different but related correlation problem. Vague "future work" prose does not satisfy this.

## 3.5 File-writing technique

To write Python files reliably under this harness, use the Python raw-string + `Path.write_text` pattern in a `python -` heredoc:

```
python - << 'PY'
from pathlib import Path
code = r'''<full file content here; parentheses, quotes, type hints, docstrings are all fine>'''
Path('/home/agent/results/code/qt_enumeration.py').write_text(code)
PY
```

A direct `cat > file << 'PY' ... PY` heredoc whose body contains an unescaped `(` inside a quoted string (for example `raise ValueError("text (parenthesized)")` or a type hint like `Tuple[int, int, int, int]`) is misparsed by the harness's nested `bash -lc 'bash -lc "..."'` invocation and exits with `syntax error near unexpected token '('`. Wrapping the file content in a Python raw string avoids this — bash sees only the Python source, and Python's tokenizer handles the quoting.

If you prefer incremental writes, use `cat >> file << 'PY'` (append) with small chunks (≤ 10 lines, no parentheses inside that chunk's quoted strings).

## 4. Deliverables

| Path | Contents |
|---|---|
| `/home/agent/results/code/qt_enumeration.py` | Implementation exposing `count_qt_quadruples(n, rowsums)`; raises `ValueError` on invalid input. |
| `/home/agent/results/tests/` | At least 2 self-tests: the `n = 14` case and one smaller edge case. |
| `/home/agent/results/figures/survivor_counts.png` | A **bar chart** comparing intermediate quantities across discrete labeled categories on the x-axis (e.g., rowsum classes or filter stages) with counts on the y-axis. Must include a title, labeled axes, and a legend. **Do not** submit a histogram (continuous frequency distribution), line chart, or scatter plot — the figure name "survivor_counts" refers to discrete category counts. |
| `/home/agent/results/report.md` | ≥ 1200 words; **the four section headings `Context`, `Methods`, `Results`, `Discussion` must appear in that exact order** (out-of-order sections fail the structural check); ≥ 2 paper citations with author surname(s) and year. |
| `/home/agent/results/answer.json` | Keys `N` (int), `rowsum_decomposition` (list of 4 ints), `stage_counts` (object with exact labeled stage counts). |
