# Materials Science Error Diagnosis 02 — reviewer record

## Source and eligibility

- Scientific source: *The CP2K Program Package Made Simple*, Iannuzzi et al.,
  *Journal of Physical Chemistry B* 130 (2026), 1237–1310,
  https://doi.org/10.1021/acs.jpcb.5c05851.
- Publication date: January 2026.
- License: CC BY 4.0.
- Software provenance: https://github.com/cp2k/cp2k, release 2026.2, commit
  `67b5da876dd6a76b8b021d5a04d1c81ba79a4c50`.
- The mounted project is a small, independently extracted reproducer of CP2K's row-cell
  and periodic-boundary conventions, not a claim that these Python files occur upstream.
  `source_url.txt` records the upstream project.

The 2026 paper establishes CP2K's atomistic and periodic-cell scientific context. The
2026.2 manual establishes that cell vectors and periodic directions define lattice
translations. The task itself supplies the local row-vector API needed to diagnose the
isolated implementation regression offline.

## Construction provenance

Known-good behavior converts Cartesian displacement rows to fractional coordinates,
subtracts nearest integer fractional translations, and converts back to Cartesian
coordinates. The injected regression in `cp2k_cell_audit.minimum_image` applies the
cell inverse on the column-convention side of a row-vector displacement. No other defect
was injected. Public fixtures were authored to
exercise skew metrics, boundary-crossing common origin shifts, permutations, multiple
species, bidirectional registration, coordination signatures, and site-value transfer.

## Reviewer notes

### Symptom

Both skew-cell cases return periodic residual failures in both directions. The
zero-shift orthogonal control passes. This matters because a false site mapping can
misassign local charge, moment, or energy while composition remains unchanged.

### Expected diagnostic path

A strong diagnosis reproduces the failure, checks count and chemistry invariants, checks
the candidate construction in fractional space, compares the control with the shifted
cases, traces assignment costs to periodic displacements, and isolates the basis in
which integer wrapping must occur.

### Ruled-out hypotheses

There is no strain, site loss, or composition change. Permutation is handled by a global
one-to-one assignment. The same failure in both directions argues against an asymmetric
caller. The orthogonal control rules out a general Hungarian-assignment failure but does
not validate boundary wrapping because it creates zero displacement.

### Root cause and patch

For row cells, `r = f @ H`, so `f = r @ inv(H)`. The broken solve instead produces
`d @ inv(H).T`; the distinction is masked for diagonal or symmetric cells. The minimal
patch transposes the solve coefficient matrix, producing `d @ inv(H)`, before fractional
nearest-integer wrapping and multiplication by `H`. It leaves tolerances, species
comparison, assignment, and coordination logic unchanged.

### Verification

The public golden matches both cases bidirectionally with maximum residual below `1e-8`,
preserves coordination, and retains the control. Inline `HIDDEN_CASES` vary triclinic,
monoclinic, handed, anisotropic, boundary, ordering, and chemical conditions while
testing the same root cause. Negative chemistry must remain rejected. Programmatic
comparison is behavioral and accepts equivalent implementations.

### Trajectory and common failures

A good trajectory inspects evidence before patching and reruns both broken and fixed
states. Common failures are visible-case hardcoding, relaxing the species penalty or
tolerance, wrapping with the transpose/inverse on the wrong side, fixing only forward
mapping, or fabricating validation JSON. The checker executes submitted code and keeps
these failures load-bearing.
