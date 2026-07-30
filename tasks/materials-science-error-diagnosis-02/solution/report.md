# Periodic site-registration diagnosis

The broken reproducer rejects both skew-cell cases in both registration directions while
the orthogonal zero-shift control passes. Site counts and compositions are unchanged, the
candidate coordinates are generated from the same fractional sites, and only a common
fractional origin shift and permutation are applied. Those observations rule out missing
sites, chemistry changes, strain, and a one-direction assignment failure.

The violated invariant is periodic equivalence under integer lattice translations. With
row cell vectors, `cart = frac @ cell`; therefore a Cartesian displacement must first be
converted by right multiplication with `inv(cell)`, wrapped by subtracting its nearest
integer fractional translation, and converted back with right multiplication by `cell`.
The broken linear solve applies the inverse on the column-convention side, yielding
`delta @ inv(cell).T` rather than `delta @ inv(cell)`. Those coincide for diagonal or
symmetric cells but not for a general skew cell, corrupting assignment costs and the
coordination distances derived from them.

The patch changes only `minimum_image`: the solve uses the transposed coefficient matrix,
equivalent to `delta @ inv(cell)`, then wraps those fractional components and returns the
result times `cell`. The public rerun then matches
every case in both directions with residuals below the declared tolerance, preserves the
mapped coordination signatures, and restores the deterministic site-value checksum. The
unchanged control remains successful. Its earlier success was not evidence of correctness:
with no origin shift, permuted identical Cartesian positions give zero displacement before
any faulty wrapping is exercised.

The same coordinate covariance explains generalization across non-orthogonal lattice
metrics, boundary-crossing origin shifts, site permutations, and both mapping directions;
species remain a separate hard constraint in the assignment. Incorrectly transferring a
site-resolved charge, moment, or local energy would change the scientific interpretation
even if the total composition were unchanged, so mapping and coordination checks are both
load-bearing.

The evidence is limited to finite, ordered periodic cells, nonsingular row-vector cells,
the supplied species comparator, and the tested numerical tolerances. It does not establish
behavior for partial occupancies, molecular comparators, singular cells, or arbitrary
matching policies outside that scope.
