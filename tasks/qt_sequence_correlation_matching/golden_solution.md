# Golden Solution

## Reasoning

The problem asks to count all ordered valid quadruples $(A, B, C, D)$ of binary $\{+1, -1\}$ sequences of length $n = 14$ with rowsums $(6, 4, 2, 0)$ satisfying autocorrelation cancellation and pairwise amicability.

**Edge-case handling.** The reference implementation raises `ValueError` if `n <= 0` or if the supplied rowsums fail $w^2 + x^2 + y^2 + z^2 = 4n$ with parity matching $n$. Both invariants must hold before any enumeration begins.

The emitted self-tests cover both the canonical $n = 14$ case and a smaller valid edge case, $n = 1$ with rowsums $(1, 1, 1, 1)$, where the only quadruple consists of the four length-one all-$+1$ sequences.

### Step 1: Rowsum parity and decomposition

A binary $\{+1, -1\}$ sequence of length $n$ has rowsum $r = (\#\,+1) - (\#\,-1) = 2k - n$ for some integer $k \in [0, n]$ (where $k$ counts the $+1$ entries), so $r \equiv n \pmod{2}$. Equivalently, flipping any single $\pm 1$ entry changes the rowsum by $\pm 2$, and the all-$+1$ sequence has rowsum $n$, so every reachable rowsum shares the parity of $n$. Since $n = 14$ is even, every individual rowsum must be even, with $r \in \{0, 2, 4, 6, 8, 10, 12, 14\}$.

Combined with $r_A^2 + r_B^2 + r_C^2 + r_D^2 = 4n = 56$ and the ordering $w \ge x \ge y \ge z \ge 0$, an exhaustive scan over even nonnegative squares $\{0, 4, 16, 36\}$ (the only ones $\le 56$) shows that the unique decomposition is $(6, 4, 2, 0)$: with $w = 6$ we need three even nonnegative squares summing to $20$, which is uniquely $16 + 4 + 0$; with $w = 4$ the remaining three must sum to $40$ from $\{0, 4, 16\}$, but no triple from this set sums to $40$ (closest candidates $48, 36, 32$ all miss); with $w \le 2$ the maximum total is $4 + 4 + 4 + 4 = 16 < 56$. The parity restriction — not the sum-of-squares identity by itself — is what makes the decomposition unique.

### Step 2: Sequence generation

For rowsum $r$ and length $n = 14$, the number of $+1$ entries is $(n + r)/2$. We generate all binary sequences via combinations:
- rowsum $6$: $\binom{14}{10} = 1001$ sequences
- rowsum $4$: $\binom{14}{9} = 2002$ sequences
- rowsum $2$: $\binom{14}{8} = 3003$ sequences
- rowsum $0$: $\binom{14}{7} = 3432$ sequences

### Step 3: Frequency-domain characterization (Proposition 6)

**Proposition 6 of Bennett, Bright, Colinot, Nayak (2026)** establishes that the autocorrelation condition $\sum_X R_X(t) = 0$ is equivalent in the frequency domain (via the DFT convolution theorem) to

$$\mathrm{PSD}_A(t) + \mathrm{PSD}_B(t) + \mathrm{PSD}_C(t) + \mathrm{PSD}_D(t) = 4n \quad \text{for all } t,$$

where $\mathrm{PSD}_X(t) = |\mathrm{DFT}_X(t)|^2$.

### Step 4: PSD filtering (Corollary 12)

**Corollary 12 of Bennett et al. (2026)** uses nonnegativity of PSD values together with the sum rule from Step 3 to derive $\mathrm{PSD}_X(t) \le 4n = 56$ for each individual sequence (and $\mathrm{PSD}_W(t) + \mathrm{PSD}_Z(t) \le 4n$ for any pair drawn from a valid quadruple). Applying the per-sequence bound:
- rowsum $6$: $1001 \to 931$ sequences
- rowsum $4$: $2002 \to 1834$ sequences
- rowsum $2$: $3003 \to 2464$ sequences
- rowsum $0$: $3432 \to 3122$ sequences

### Step 5: Pairwise amicability across all six pairs (Theorem 9)

There are $\binom{4}{2} = 6$ unordered pairs among $\{W, X, Y, Z\}$: $(W, X)$, $(W, Y)$, $(W, Z)$, $(X, Y)$, $(X, Z)$, and $(Y, Z)$. The amicability condition $R_{X,Y}(t) = R_{Y,X}(t)$ for all nonzero $t$ is equivalent to $\mathrm{CPSD}_{X,Y}(t) = \mathrm{CPSD}_{Y,X}(t)$, where $\mathrm{CPSD}_{X,Y}(t) = \mathrm{DFT}_X(t) \cdot \overline{\mathrm{DFT}_Y(t)}$. **Theorem 9 of Bennett, Bright, Colinot, Nayak (2026)** proves that for circulant binary-sequence quadruples satisfying the autocorrelation condition (equation (2.1) of the paper), the three QT crosscorrelation equations (equations (2.2)–(2.4)) are equivalent to pairwise amicability holding for **every** unordered pair $\{X, Y\} \subseteq \{W, X, Y, Z\}$ and **every** nonzero cyclic shift $t \in \{1, 2, \ldots, n - 1\}$. At $n = 14$ that shift set is $\{1, \ldots, 13\}$. This equivalence is used at final verification time: once a candidate has passed the exact QT crosscorrelation equations and autocorrelation condition, Theorem 9 certifies the all-six-pair amicability requirement. Before that point, pairwise amicability on selected pairs is only a necessary pruning filter.

### Step 6: Pair enumeration with two-pair direct filter

We pair largest with smallest: $L_1 = (W \times Z)$ with rowsums $(6, 0)$ and $L_2 = (X \times Y)$ with rowsums $(4, 2)$. The pairwise amicability filter is applied **directly** only to these two pairs out of the six total. This is sound as a rejection filter because any valid quadruple is pairwise amicable on all six pairs, so it must also be amicable on $(W, Z)$ and $(X, Y)$. The remaining four pairs $\{(W, X), (W, Y), (X, Z), (Y, Z)\}$ are not assumed to be amicable at this stage; they are covered only after the candidate passes the exact verifier in Step 7.

For each of $L_1$ and $L_2$ we check:
1. $\mathrm{PSD}_a(t) + \mathrm{PSD}_b(t) \le 56$ for all $t$ (PSD pairwise upper bound)
2. CPSD amicability via floating-point prefilter at tolerance $10^{-4}$

Results:
- $L_1$: $3066$ amicable pairs out of $931 \times 3122 = 2{,}906{,}582$ raw pairs
- $L_2$: $2268$ amicable pairs out of $1834 \times 2464 = 4{,}518{,}976$ raw pairs
- Total surviving pairs: $5334$

### Step 7: Correlation vector matching and verification

For $L_1$, compute the rounded PSD sum vector $[\mathrm{PSD}_W(t) + \mathrm{PSD}_Z(t)]$ for each pair. For $L_2$, compute the complement $[56 - \mathrm{PSD}_X(t) - \mathrm{PSD}_Y(t)]$. Matching PSD vectors between $L_1$ and $L_2$ identifies candidate quadruples where the autocorrelation condition (Proposition 6) holds.

Each candidate is then verified by checking all three crosscorrelation equations:

$$R_{A,B}(t) - R_{B,A}(t) + R_{C,D}(t) - R_{D,C}(t) = 0$$

$$R_{A,C}(t) - R_{C,A}(t) + R_{B,D}(t) - R_{D,B}(t) = 0$$

$$R_{A,D}(t) - R_{D,A}(t) + R_{C,B}(t) - R_{B,C}(t) = 0$$

The two-pair amicability filter is not used as the final proof of validity. Instead, the exact verifier checks the original autocorrelation cancellation condition and the three QT crosscorrelation equations. For accepted candidates, **Theorem 9 of Bennett et al. (2026)** then implies pairwise amicability across all six unordered pairs and all shifts.

**Numerical precision.** The $10^{-4}$ tolerance from Step 6 is a *prefilter* only: it admits a strict superset of true candidates (no false rejections) but does not decide final correctness. The verifier `_is_qt_quadruple` evaluates the three crosscorrelation equations using **exact integer arithmetic** — `_periodic_crosscorrelation` accumulates $\sum_i s_x[i] \cdot s_y[(i + t) \bmod n]$ as a Python `int` with `int` casts on each multiplicand (no floating-point), and a quadruple is accepted only if `pcc(p, q, t) - pcc(q, p, t) + pcc(r, s, t) - pcc(s, r, t) == 0` holds with strict integer equality at every $t \in \{1, \ldots, 13\}$. Therefore the count $N$ is exact and does not depend on any floating-point comparison.

### Step 8: Final `answer.json` values

The total number of valid ordered quadruples $(A, B, C, D)$ with rowsums $(6, 4, 2, 0)$ for $n = 14$ is $\mathbf{3192}$. Mapping into the prompt's required `answer.json` keys:

- `N` = `3192` — the final count from Step 7. Graded by exact integer match.
- `rowsum_decomposition` = `[6, 4, 2, 0]` — from Step 1; the unique even decomposition of $4n = 56$. Graded by exact list match.
- `stage_counts` — exact telemetry from Steps 2, 4, 6, and 7. The grader checks the required schema and reference values for `raw_sequence_counts`, `psd_filtered_sequence_counts`, `surviving_pairs`, and `verified_quadruples`.

`<final_answer>3192</final_answer>`
