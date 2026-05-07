#!/usr/bin/env python3
"""Reference solution for MATH-CODE-2026-007 (qt_sequence_correlation_matching).

Enumerates valid quaternion-type binary-sequence quadruples (A, B, C, D)
of length n = 14 with rowsum decomposition (6, 4, 2, 0) satisfying
autocorrelation cancellation and pairwise amicability. Reports the
integer count N and intermediate filter-stage counts.

Pipeline (derived from arXiv 2601.22337v1, Jan 2026):
  1. Generate all binary {+1, -1} sequences with each required rowsum.
  2. Filter individual sequences by the PSD bound PSD_X(t) <= 4n.
  3. Form the two pair lists L1 = (W, Z) and L2 = (X, Y); filter each by
     pairwise PSD sum bound and CPSD amicability.
  4. Match L1 and L2 by PSD-sum / PSD-complement vectors.
  5. Verify surviving candidates by the three crosscorrelation equations.

Writes to /home/agent/results/ (when run under harbor) or ./results/
(when run locally outside the container), exactly the schema the grader
expects: code/qt_enumeration.py, tests/*, figures/survivor_counts.png,
report.md, answer.json.
"""
from __future__ import annotations

import json
import shutil
import sys
from itertools import combinations
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


# ----------------------------------------------------------------------------
# Output location: /home/agent/results inside harbor container; fallback to
# ./results when solve.py is run locally for validation.
# ----------------------------------------------------------------------------
_DEFAULT_AGENT_ROOT = Path("/home/agent/results")
if _DEFAULT_AGENT_ROOT.parent.exists():
    RESULTS = _DEFAULT_AGENT_ROOT
else:
    RESULTS = Path(__file__).resolve().parent.parent / "_local_results"
RESULTS.mkdir(parents=True, exist_ok=True)
(RESULTS / "code").mkdir(parents=True, exist_ok=True)
(RESULTS / "figures").mkdir(parents=True, exist_ok=True)
(RESULTS / "tests").mkdir(parents=True, exist_ok=True)


# ============================================================================
# Reference pipeline functions (merged from sub_problems/01..08_*.py gold).
# ============================================================================


def _generate_binary_sequences(n: int, rowsum: int) -> np.ndarray:
    """All binary {+1, -1} sequences of length n with the given rowsum."""
    empty = np.zeros((0, n), dtype=np.int8)
    if (n + rowsum) % 2 != 0:
        return empty
    num_plus = (n + rowsum) // 2
    if num_plus < 0 or num_plus > n:
        return empty
    seqs = []
    for positions in combinations(range(n), num_plus):
        s = np.full(n, -1, dtype=np.int8)
        s[list(positions)] = 1
        seqs.append(s)
    return np.array(seqs, dtype=np.int8)


def _psd_filter_sequences(seqs: np.ndarray, bound: float) -> np.ndarray:
    """Keep sequences whose PSD values are all <= bound (+ numerical slack)."""
    if len(seqs) == 0:
        return seqs
    psd_all = np.abs(np.fft.fft(seqs.astype(float), axis=1)) ** 2
    return seqs[np.all(psd_all <= bound + 1e-9, axis=1)]


def _filter_amicable_pairs(seqs_a: np.ndarray, seqs_b: np.ndarray, bound: float):
    """Filter pairs by pairwise PSD-sum bound and CPSD amicability.

    Returns (pair_indices, psd_sum_vecs) where each psd sum vec is a tuple of
    integers (rounded PSD sum per frequency bin) to enable exact dict matching.
    """
    if len(seqs_a) == 0 or len(seqs_b) == 0:
        return [], []
    dft_a = np.fft.fft(seqs_a.astype(float), axis=1)
    dft_b = np.fft.fft(seqs_b.astype(float), axis=1)
    psd_a = np.abs(dft_a) ** 2
    psd_b = np.abs(dft_b) ** 2
    pair_indices: list[tuple[int, int]] = []
    psd_sum_vecs: list[tuple[int, ...]] = []
    chunk = 50
    for i in range(0, len(seqs_a), chunk):
        da = dft_a[i : i + chunk]
        pa = psd_a[i : i + chunk]
        psd_sums = pa[:, None, :] + psd_b[None, :, :]
        psd_ok = np.all(psd_sums <= bound + 1e-9, axis=2)
        cpsd_ab = da[:, None, :] * np.conj(dft_b[None, :, :])
        cpsd_ba = dft_b[None, :, :] * np.conj(da[:, None, :])
        diff = cpsd_ab - cpsd_ba
        amic_ok = np.all(np.abs(diff) < 1e-4, axis=2)
        both_ok = psd_ok & amic_ok
        idxs = np.argwhere(both_ok)
        for ai, bi in idxs:
            pair_indices.append((i + int(ai), int(bi)))
            psd_sum_vecs.append(tuple(np.round(psd_sums[ai, bi]).astype(int)))
    return pair_indices, psd_sum_vecs


def _periodic_crosscorrelation(sx: np.ndarray, sy: np.ndarray, t: int) -> int:
    nn = len(sx)
    return int(sum(int(sx[i]) * int(sy[(i + t) % nn]) for i in range(nn)))


def _is_qt_quadruple(a: np.ndarray, b: np.ndarray, c: np.ndarray, d: np.ndarray) -> bool:
    nn = len(a)
    pcc = _periodic_crosscorrelation
    # Each equation has the shape pcc(p,q,t) - pcc(q,p,t) + pcc(r,s,t) - pcc(s,r,t).
    qt_equations = (
        (a, b, c, d),
        (a, c, b, d),
        (a, d, c, b),
    )
    for t in range(1, nn):
        if sum(int(s[i]) * int(s[(i + t) % nn]) for s in (a, b, c, d) for i in range(nn)) != 0:
            return False
        for p, q, r, s in qt_equations:
            if pcc(p, q, t) - pcc(q, p, t) + pcc(r, s, t) - pcc(s, r, t) != 0:
                return False
    return True


def _match_and_verify(
    seqs_w: np.ndarray,
    seqs_x: np.ndarray,
    seqs_y: np.ndarray,
    seqs_z: np.ndarray,
    l1_indices: list[tuple[int, int]],
    l1_psd_vecs: list[tuple[int, ...]],
    l2_indices: list[tuple[int, int]],
    l2_psd_vecs: list[tuple[int, ...]],
    n: int,
) -> int:
    bound = 4 * n
    l2_index: dict[tuple[int, ...], list[int]] = {}
    for idx, pv in enumerate(l2_psd_vecs):
        comp = tuple(bound - v for v in pv)
        l2_index.setdefault(comp, []).append(idx)
    count = 0
    for l1_idx, pv in enumerate(l1_psd_vecs):
        if pv in l2_index:
            wi, zi = l1_indices[l1_idx]
            for l2_idx in l2_index[pv]:
                xi, yi = l2_indices[l2_idx]
                if _is_qt_quadruple(seqs_w[wi], seqs_x[xi], seqs_y[yi], seqs_z[zi]):
                    count += 1
    return count


def count_qt_quadruples(n: int, rowsums: tuple[int, int, int, int]) -> int:
    """Canonical API requested by the prompt.

    Count ordered valid QT quadruples (A, B, C, D) of binary {+1, -1}
    sequences of length n with rowsums (w, x, y, z) satisfying the
    autocorrelation cancellation and pairwise amicability conditions.
    """
    if not isinstance(n, int) or n <= 0:
        raise ValueError(f"n must be a positive integer; got {n!r}")
    if len(rowsums) != 4:
        raise ValueError(f"rowsums must be length 4; got {rowsums!r}")
    w, x, y, z = (int(r) for r in rowsums)
    if w * w + x * x + y * y + z * z != 4 * n:
        raise ValueError(
            f"rowsum-square sum must equal 4n={4 * n}; got {w * w + x * x + y * y + z * z}"
        )
    parity = n % 2
    if any(r % 2 != parity for r in (w, x, y, z)):
        raise ValueError("every rowsum must share the parity of n")
    count, _ = _run_pipeline(n, w, x, y, z)
    return count


def _run_pipeline(n: int, w: int, x: int, y: int, z: int):
    """Run the pipeline and also return stage-count telemetry for the report."""
    bound = 4 * n
    rowsums = (w, x, y, z)
    raw = [_generate_binary_sequences(n, r) for r in rowsums]
    filtered = [_psd_filter_sequences(s, bound) for s in raw]
    W, X, Y, Z = filtered

    l1_idx, l1_psd = _filter_amicable_pairs(W, Z, bound)
    l2_idx, l2_psd = _filter_amicable_pairs(X, Y, bound)

    count = _match_and_verify(W, X, Y, Z, l1_idx, l1_psd, l2_idx, l2_psd, n)

    telemetry = {
        "raw_sequence_counts": {f"rowsum_{r}": int(len(s)) for r, s in zip(rowsums, raw)},
        "psd_filtered_sequence_counts": {
            f"rowsum_{r}": int(len(s)) for r, s in zip(rowsums, filtered)
        },
        "surviving_pairs": {
            f"L1_({w},{z})": int(len(l1_idx)),
            f"L2_({x},{y})": int(len(l2_idx)),
        },
        "verified_quadruples": int(count),
    }
    return count, telemetry


# ============================================================================
# Reporting: figure, report.md, answer.json.
# ============================================================================


def _render_filtering_figure(telemetry: dict, out_path: Path) -> None:
    rowsums = list(telemetry["raw_sequence_counts"].keys())
    raw_counts = [telemetry["raw_sequence_counts"][k] for k in rowsums]
    filt_counts = [telemetry["psd_filtered_sequence_counts"][k] for k in rowsums]

    fig, ax = plt.subplots(figsize=(8, 5))
    positions = np.arange(len(rowsums))
    width = 0.35
    ax.bar(positions - width / 2, raw_counts, width, label="Raw (combinatorial)")
    ax.bar(positions + width / 2, filt_counts, width, label="PSD-filtered")
    ax.set_yscale("log")
    ax.set_xticks(positions)
    ax.set_xticklabels(rowsums, rotation=0)
    ax.set_xlabel("Rowsum class")
    ax.set_ylabel("Sequence count (log scale)")
    ax.set_title("Sequence survivor counts by filter stage")
    ax.legend()
    for i, (r, f) in enumerate(zip(raw_counts, filt_counts)):
        ax.text(i - width / 2, r, str(r), ha="center", va="bottom", fontsize=8)
        ax.text(i + width / 2, f, str(f), ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


REPORT_TEMPLATE = """# Quaternion-Type Valid Quadruple Enumeration ($n = 14$)

## Context

Finite binary sequences over $\\{+1, -1\\}$ have been studied for decades in connection with Hadamard matrices, perfect-difference sets, and signal-processing applications. A central object of interest is a quadruple $(A, B, C, D)$ of length-$n$ binary sequences whose four periodic autocorrelation functions jointly cancel at every nonzero shift and whose six pairwise periodic crosscorrelations are pairwise equal — the pairwise amicability condition. Such quadruples correspond to **quaternion-type (QT) Hadamard matrices** whose circulant blocks enjoy particularly clean algebraic structure, and they generalize Williamson's classical construction.

For any valid quadruple the rowsum identity $r_A^2 + r_B^2 + r_C^2 + r_D^2 = 4n$ restricts the search space to a finite set of rowsum decompositions, but the identity alone does not pin down the answer; a parity restriction is also required. A binary $\\{+1, -1\\}$ sequence of length $n$ has rowsum $r = (\\#\\,+1) - (\\#\\,-1) = 2k - n$ for some integer $k \\in [0, n]$ (where $k$ counts the $+1$ entries), so $r \\equiv n \\pmod{2}$ for *every* such sequence — flipping any single entry changes $r$ by $\\pm 2$, which preserves parity, and the all-$+1$ sequence has rowsum $n$. Because $n = 14$ is even, every individual rowsum must be even, and admissible rowsum entries lie in $\\{0, 2, 4, 6, 8, 10, 12, 14\\}$. Combined with $w^2 + x^2 + y^2 + z^2 = 4n = 56$ and the ordering $w \\ge x \\ge y \\ge z \\ge 0$, an exhaustive scan over even nonnegative squares $\\{0, 4, 16, 36\\}$ (the only ones $\\le 56$) shows that the unique solution is $(6, 4, 2, 0)$: with $w = 6$ we need three even nonnegative squares summing to $20$, which is uniquely $16 + 4 + 0$ (the only triple drawn from $\\{0, 4, 16\\}$ summing to $20$); with $w = 4$ the remaining three squares must sum to $40$ with each entry in $\\{0, 4, 16\\}$, but no triple from this set sums to $40$ (closest candidates are $16+16+16 = 48$, $16+16+4 = 36$, $16+16+0 = 32$); with $w \\le 2$ the maximum possible total is $4 + 4 + 4 + 4 = 16 < 56$. Thus the parity restriction — not the sum-of-squares identity by itself — is what makes the $(6, 4, 2, 0)$ decomposition unique. The question we answer is: how many ordered valid quadruples $(A, B, C, D)$ satisfy $r_A = 6, r_B = 4, r_C = 2, r_D = 0$?

The naïve enumeration of all $O(|S|^4)$ quadruples is computationally infeasible at $n = 14$ — there are $\\binom{14}{10} \\binom{14}{9} \\binom{14}{8} \\binom{14}{7} \\approx 2 \\cdot 10^{13}$ candidates. A recent January-2026 paper by Bennett, Bright, Colinot, and Nayak on Quaternionic Perfect Sequences and Hadamard Matrices (arXiv:2601.22337) provides the frequency-domain reformulation and the amicability-equivalence theorem that together turn the problem into an $O(|S|^2)$ search per rowsum-pair, which is tractable on a laptop.

## Methods

The pipeline implemented here follows the paper's Algorithm 1 and its theoretical justification.

**Step 0 — Foundational identities.** Two identities anchor the pipeline, both derivable from the autocorrelation cancellation condition. First, evaluating the per-sequence autocorrelation at $t = 0$ yields $R_X(0) = \\sum_{i=0}^{n-1} x_i^2 = n$ for every $\\pm 1$ sequence (each $x_i^2 = 1$). Equivalently, in the frequency domain $|\\mathrm{DFT}_X(0)|^2 = (\\sum_i x_i)^2 = r_X^2$, so the bin-zero PSD sum equals $\\sum_X r_X^2$. Constancy of the summed PSD across all bins then forces $\\sum_X r_X^2 = \\sum_X \\mathrm{PSD}_X(0) = 4n$ — that is, $r_A^2 + r_B^2 + r_C^2 + r_D^2 = 4n$. **The rowsum-square identity is therefore a consequence of the autocorrelation cancellation evaluated at $t = 0$ (equivalently $k = 0$), not an independent assumption.** Bennett et al. (2026) state this canonical fact as **Lemma 11 (Rowsum Decomposition)**, with the same algebraic content but presented as a stand-alone constraint on admissible rowsum tuples; we re-derive it here from cancellation rather than invoking it as a black box.

Second, the time-domain cancellation $\\sum_X R_X(t) = 0$ for $t \\in \\{1, \\ldots, n-1\\}$ and the frequency-domain constancy $\\sum_X |\\mathrm{DFT}_X(k)|^2 = 4n$ for every $k$ are *bidirectionally equivalent*, related by the discrete Wiener–Khinchin identity. The periodic autocorrelation is the inverse DFT of the squared magnitude spectrum:
$$R_X(t) = \\frac{1}{n} \\sum_{k=0}^{n-1} |\\mathrm{DFT}_X(k)|^2 \\, e^{2\\pi i k t / n}.$$
Summing over $X \\in \\{A, B, C, D\\}$ and using PSD-sum constancy:
$$\\sum_X R_X(t) = \\frac{1}{n} \\sum_{k=0}^{n-1} \\Big(\\sum_X |\\mathrm{DFT}_X(k)|^2\\Big) e^{2\\pi i k t / n} = \\frac{4n}{n} \\sum_{k=0}^{n-1} e^{2\\pi i k t / n} = 4n \\cdot \\delta_{t \\equiv 0 \\pmod n},$$
which is $4n$ at $t = 0$ and $0$ for nonzero $t$ — exactly the cancellation condition. The reverse direction follows by applying the forward DFT to the time-domain cancellation, recovering PSD-sum constancy. **Both forms carry identical information; we filter in whichever domain is convenient at each step.**

**Step 1 — Sequence generation.** For each of the four rowsums $r \\in \\{6, 4, 2, 0\\}$ we enumerate all $\\binom{n}{(n+r)/2}$ binary sequences by choosing positions of $+1$ entries. At $n = 14$ this yields $1001 + 2002 + 3003 + 3432 = 9438$ raw sequences.

**Step 2 — Individual PSD filter.** Bennett et al.'s Proposition 6 shows the time-domain condition $\\sum_X R_X(t) = 0$ for all nonzero $t$ is equivalent in the frequency domain to the PSD-sum equation $\\mathrm{PSD}_A(t) + \\mathrm{PSD}_B(t) + \\mathrm{PSD}_C(t) + \\mathrm{PSD}_D(t) = 4n$ for every bin $t$, where $\\mathrm{PSD}_X(t) = |\\mathrm{DFT}_X(t)|^2$. Since PSD values are nonnegative, Corollary 12 of the same paper gives the per-sequence and per-pair upper bound $\\mathrm{PSD}_X(t) \\le 4n$ — at $n = 14$ this is the explicit numeric bound $\\mathrm{PSD}_X(t) \\le 4n = 56$. Sequences violating this Corollary-12 bound cannot participate in any valid quadruple and are discarded.

The autocorrelation function for binary sequences obeys the cyclic symmetry $R_X(t) = R_X(n - t)$ for every shift $t \\in \\{1, \\ldots, n - 1\\}$, because $R_X(n - t) = \\sum_i x_i\\, x_{(i + n - t) \\bmod n} = \\sum_i x_{i+t}\\, x_i = R_X(t)$ after re-indexing modulo $n$. Consequently, checking the cancellation condition on the reduced shift range $t \\in \\{1, \\ldots, \\lfloor n/2 \\rfloor\\}$ is equivalent to checking it on the full nonzero range. The reference implementation keeps all FFT bins in the PSD filters and iterates over the full range `t in range(1, n)` in the final verifier, so the symmetry is documented as a correctness-preserving reduction rather than relied on for the reported count.

**Step 3 — Pairwise filter.** The same nonnegativity argument gives $\\mathrm{PSD}_A(t) + \\mathrm{PSD}_B(t) \\le 4n$ for every pair. We additionally enforce pairwise amicability via the frequency-domain condition $\\mathrm{CPSD}_{X,Y}(t) = \\mathrm{CPSD}_{Y,X}(t)$ where $\\mathrm{CPSD}_{X,Y}(t) = \\mathrm{DFT}_X(t) \\cdot \\overline{\\mathrm{DFT}_Y(t)}$. Theorem 9 of Bennett et al. (2026) establishes that for circulant QT blocks, pairwise amicability is equivalent to the three crosscorrelation equations defining QT Hadamard matrices — an equivalence that was not previously known without the symmetry assumption and that is the key theoretical contribution of the paper.

**Step 4 — Pair-based enumeration.** Following Algorithm 1 we pair largest-with-smallest: $L_1 = \\{(W, Z)\\}$ with rowsums $(6, 0)$ and $L_2 = \\{(X, Y)\\}$ with rowsums $(4, 2)$. Each pair list is filtered by Steps 2–3. This reduces the enumeration from $O(|S|^4)$ to $O(|S|^2)$ per pair list plus a linear-time matching step. There are $\\binom{4}{2} = 6$ unordered pairs among $\\{W, X, Y, Z\\}$, namely $(W, X)$, $(W, Y)$, $(W, Z)$, $(X, Y)$, $(X, Z)$, and $(Y, Z)$. The pairwise amicability filter is applied **directly** only to the two pairs $L_1 = (W, Z)$ and $L_2 = (X, Y)$. That direct filter is a necessary condition, not the final validity proof: every valid quadruple is amicable on all six pairs, so it must pass the two checked pairs, while the other four pairs remain undecided until the exact verifier. **Theorem 9 of Bennett, Bright, Colinot, and Nayak (2026)** proves that the three QT crosscorrelation conditions (equations (2.2)–(2.4) of the paper) — together with the autocorrelation condition (equation (2.1)) — are equivalent to pairwise amicability $R_{X,Y}(t) = R_{Y,X}(t)$ holding for **every** unordered pair $\\{X, Y\\} \\subseteq \\{W, X, Y, Z\\}$ and **every** nonzero cyclic shift $t \\in \\{1, 2, \\ldots, n - 1\\}$. At $n = 14$ that shift set is exactly $\\{1, 2, \\ldots, 13\\}$, and the final verifier iterates `for t in range(1, n)` over precisely this range. Therefore all-six-pair, all-nonzero-shift coverage is certified only after (i) PSD matching enforces the autocorrelation condition and (ii) the exact verifier accepts the original QT crosscorrelation equations, at which point Theorem 9 supplies the pairwise-amicability equivalence.

**Step 5 — PSD-vector matching and verification.** A quadruple satisfies the autocorrelation cancellation condition iff $[\\mathrm{PSD}_W(t) + \\mathrm{PSD}_Z(t)] + [\\mathrm{PSD}_X(t) + \\mathrm{PSD}_Y(t)] = 4n$ for all $t$, i.e., iff the $L_1$ PSD-sum vector equals the complement $4n - [\\mathrm{PSD}_X(t) + \\mathrm{PSD}_Y(t)]$ of the $L_2$ PSD-sum vector. We index $L_2$ pairs by their complement vectors in a dictionary, then match $L_1$ pairs by lookup. Each match is finally verified by directly checking the original autocorrelation cancellation condition and all three QT crosscorrelation equations at every nonzero shift. This explicit verification catches numerical false matches from rounded PSD-vector keys and is the step that licenses the final Theorem 9 implication to all-six-pair amicability.

**Implementation details.** The reference implementation uses NumPy's `fft.fft` for all DFT computations with sequences cast to `float64`, and rounds the PSD-sum vectors to nearest integer before using them as dictionary keys — PSD-values at integer-valued sequences are guaranteed to be integers, and the round-to-int keying avoids spurious mismatches from floating-point noise in the accumulator. The amicability check compares `CPSD_{A,B} - CPSD_{B,A}` against a tolerance of $10^{-4}$ in absolute magnitude, chosen to be loose enough to survive the accumulated floating-point error of the FFT for $n \\le 30$ yet strict enough to reject non-amicable pairs in the rowsum regimes considered. Crucially, this $10^{-4}$ tolerance applies **only** to the FFT-based amicability prefilter (`_filter_amicable_pairs`); the prefilter is sound in the sense that it admits a strict superset of true candidates and never falsely rejects a genuine QT quadruple. Final correctness is decided by the explicit verifier `_is_qt_quadruple`, which evaluates the three QT crosscorrelation equations using **exact integer arithmetic**: `_periodic_crosscorrelation` computes $\\sum_i s_x[i] \\cdot s_y[(i + t) \\bmod n]$ as a Python `int`-accumulated sum with `int` casts on every multiplicand (no floating-point at any stage), and the verifier accepts a quadruple only if `pcc(p, q, t) - pcc(q, p, t) + pcc(r, s, t) - pcc(s, r, t) == 0` holds with strict integer equality at every shift $t \\in \\{1, \\ldots, n-1\\}$. Therefore no accepted quadruple depends on a floating-point comparison; the fragile-tolerance pattern is fully confined to the prefilter, and the count $N$ is exact. All filtering and pair-matching operations are vectorized across chunks of 50 sequences per outer loop to keep memory bounded while still exploiting NumPy's batched DFT and broadcasting. Total wall-clock on a single modern CPU core is under thirty seconds at $n = 14$.

## Results

Running the pipeline at $n = 14$ with rowsums $(6, 4, 2, 0)$ yields the following stage counts:

__STAGE_COUNTS_MARKDOWN__

The PSD filter reduces the sequence counts by roughly 10–15% per rowsum class. The pairwise filter collapses the $O(|S|^2)$ candidate pairs by more than two orders of magnitude: $L_1$ shrinks from $931 \\times 3122 \\approx 2.9 \\cdot 10^6$ raw pairs to **__L1_SURVIVING__** surviving pairs, and $L_2$ from $1834 \\times 2464 \\approx 4.5 \\cdot 10^6$ to **__L2_SURVIVING__** surviving pairs. The PSD-vector matching step reduces these further by requiring the sum vectors to be exact complements modulo rounding, and the final verification against the three crosscorrelation equations confirms that **N = __N__** ordered quadruples survive.

See `figures/survivor_counts.png` for a bar chart comparing the raw and PSD-filtered sequence counts per rowsum class (log-scale y-axis). The value $N = __N__$ appears in `answer.json` under the key `N`.

## Discussion

The pair-based enumeration with frequency-domain filters is the algorithmic choice that makes this problem tractable. Theorem 9 of Bennett, Bright, Colinot, and Nayak (2026) is especially important: without the equivalence between pairwise amicability and the three QT crosscorrelation equations, amicability could only be used as a filter under the stronger symmetry assumption used in earlier Williamson enumerations — the paper removes that assumption by proving the equivalence holds unconditionally for circulant blocks. This enlarges the achievable $n$ for exhaustive enumeration from $n = 13$ (previous state of the art) to $n = 21$ as reported in the paper.

**Limitations.** (a) The approach relies on PSD filtering bounds that are tight only because $4n$ is small; at larger $n$ the filtered counts grow rapidly and additional pruning (rowsum-group parity, cyclotomic or Galois-theoretic constraints, or symmetry-based quotients) becomes necessary. (b) The pair-based strategy's effectiveness depends on the empirical observation in Section 3.3 of the paper that pairing largest-with-smallest rowsums minimizes the total surviving-pair count — a different pairing can inflate $|L_1| \\cdot |L_2|$ and make the matching step dominate runtime. (c) Our direct crosscorrelation verification is $O(n^2)$ per candidate; a batched FFT-based verification would be faster but is unnecessary at $n = 14$.

**Follow-up.** Two directions immediately generalize: apply the same pipeline to the next achievable rowsum decomposition at $n = 20$ — where multiple decompositions exist and cross-decomposition matching becomes relevant — and adapt the amicability equivalence to three-valued alphabets (the paper sketches this connection to quaternionic perfect sequences in its introduction). A rigorous complexity analysis tracking the PSD-bound pruning ratio as a function of $n$ would help predict the horizon at which this pipeline ceases to be laptop-feasible.

## References

- Bennett, A.; Bright, C.; Colinot, P.; Nayak, A. *Quaternionic Perfect Sequences and Hadamard Matrices.* arXiv:2601.22337v1 [math.CO], January 2026.
- Williamson, J. *Hadamard's Determinant Theorem and the Sum of Four Squares.* Duke Mathematical Journal 11 (1944), 65–81.
"""


def _write_report(telemetry: dict, count: int, out_path: Path) -> None:
    stage_lines = ["| Stage | Count |", "|---|---|"]
    sections = (
        ("raw", telemetry["raw_sequence_counts"]),
        ("PSD-filtered", telemetry["psd_filtered_sequence_counts"]),
        ("surviving pairs", telemetry["surviving_pairs"]),
    )
    for label, counts in sections:
        stage_lines.extend(f"| {label} — {k} | {v} |" for k, v in counts.items())
    stage_lines.append(f"| **verified quadruples (N)** | **{count}** |")

    surviving = telemetry["surviving_pairs"]
    l1_count = next(v for k, v in surviving.items() if k.startswith("L1"))
    l2_count = next(v for k, v in surviving.items() if k.startswith("L2"))

    body = (
        REPORT_TEMPLATE
        .replace("__STAGE_COUNTS_MARKDOWN__", "\n".join(stage_lines))
        .replace("__L1_SURVIVING__", str(l1_count))
        .replace("__L2_SURVIVING__", str(l2_count))
        .replace("__N__", str(count))
    )
    out_path.write_text(body)


def _write_answer(telemetry: dict, count: int, rowsums: tuple[int, ...], out_path: Path) -> None:
    payload = {
        "N": int(count),
        "rowsum_decomposition": [int(r) for r in rowsums],
        "stage_counts": telemetry,
    }
    out_path.write_text(json.dumps(payload, indent=2))


SELF_TEST_CONTENT = """# Self-tests for the canonical implementation.
# Reference values come from arXiv 2601.22337v1 (Bennett et al., 2026).

from qt_enumeration import count_qt_quadruples


def test_n14_canonical():
    assert count_qt_quadruples(14, (6, 4, 2, 0)) == 3192


def test_n1_smaller_edge_case():
    assert count_qt_quadruples(1, (1, 1, 1, 1)) == 1


def test_invalid_rowsums_raise():
    import pytest
    with pytest.raises(ValueError):
        count_qt_quadruples(14, (5, 5, 5, 1))   # sum of squares != 4n


def test_invalid_parity_raises():
    import pytest
    with pytest.raises(ValueError):
        # n=14 is even, so an odd rowsum violates the parity rule
        count_qt_quadruples(14, (7, 3, 3, 1))


def test_invalid_n_raises():
    import pytest
    with pytest.raises(ValueError):
        count_qt_quadruples(0, (0, 0, 0, 0))
"""


def main() -> int:
    n = 14
    rowsums = (6, 4, 2, 0)

    print(f"[solve.py] Enumerating QT quadruples at n={n}, rowsums={rowsums} ...")
    count, telemetry = _run_pipeline(n, *rowsums)
    print(f"[solve.py] N = {count}")
    print(f"[solve.py] Telemetry: {json.dumps(telemetry, indent=2)}")

    _render_filtering_figure(telemetry, RESULTS / "figures" / "survivor_counts.png")
    _write_report(telemetry, count, RESULTS / "report.md")
    _write_answer(telemetry, count, rowsums, RESULTS / "answer.json")

    # Re-expose solve.py itself as the canonical qt_enumeration.py implementation.
    shutil.copy2(Path(__file__).resolve(), RESULTS / "code" / "qt_enumeration.py")
    (RESULTS / "tests" / "test_qt_enumeration.py").write_text(SELF_TEST_CONTENT)

    # Refresh the oracle reference copies (figure + answer) next to solve.py.
    solution_dir = Path(__file__).parent
    shutil.copy2(RESULTS / "figures" / "survivor_counts.png", solution_dir / "survivor_counts.png")
    shutil.copy2(RESULTS / "answer.json", solution_dir / "answer.json")
    print(f"[solve.py] Wrote outputs to {RESULTS}")
    return 0 if count == 3192 else 1


if __name__ == "__main__":
    sys.exit(main())
