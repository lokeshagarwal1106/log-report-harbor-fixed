# Browsing Sources (1 query)

## Source 1

**Query:** quaternionic perfect sequences Williamson-type Hadamard matrices circulant pairwise amicability equivalence enumeration

**Justification:** The paper establishes three results that together make exhaustive enumeration of valid QT quadruples tractable at $n = 14$, none of which a model can reach without retrieving this source. (i) Theorem 9 proves that pairwise amicability $R_{X,Y}(t) = R_{Y,X}(t)$ is equivalent to the three crosscorrelation equations defining quaternion-type Hadamard matrices for circulant binary-sequence quadruples — this is what licenses amicability as a pair-level filter. (ii) Proposition 6 recasts the autocorrelation cancellation condition $\sum_X R_X(t) = 0$ in the frequency domain as $\sum_X \mathrm{PSD}_X(t) = 4n$, and Corollary 12 derives per-sequence and per-pair PSD upper bounds that prune the candidate space by orders of magnitude. (iii) Algorithm 1 (Section 3) gives the pair-based enumeration strategy — pair largest with smallest rowsums, filter each pair list independently by PSD bounds and amicability, then match surviving pairs across lists via complementary PSD-sum vectors — which reduces the search from $O(|S|^4)$ to roughly $O(|S|^2)$ plus a linear matching step. Without this paper a model has neither the validity argument for amicability filtering, the PSD pruning bounds, nor the pair-matching strategy needed to enumerate at this scale.

**Target Source:** https://arxiv.org/abs/2601.22337
