# Materials Science Error Diagnosis 01

## Source and eligibility

- Upstream: https://github.com/materialsproject/pymatgen
- Release: `v2026.5.4`
- Pymatgen commit: `8495e941504cd5123701635b6572942c78d9589c`
- Pymatgen-core submodule commit: `bc7b4d571bbc797d3e5b7edc8efdd4834676cc4c`
- License: MIT
- Source role: known-good implementation of periodic structure matching and
  supercell fractional-coordinate generation.

## Construction record

The task vendors `pymatgen.core.structure_matcher` from the pinned pymatgen-core
commit as `broken_project/crystal_matcher.py`. One realistic regression was injected
in the branch used to generate primitive fractional coordinates for a candidate
non-diagonal supercell. Public fixtures are authored crystal-registration cases; they
contain no expected patch or answer.

## Reviewer notes

The public symptom isolates the supercell branch because diagonal controls remain
valid while determinant-preserving non-diagonal expansions fail under chemically
ordered matching. A strong diagnosis distinguishes lattice-vector conventions from
species assignment, tolerances, origin shifts, strain, and site order. The violated
invariant is that row-vector fractional coordinates transformed into a supercell basis
must use the inverse integer basis transform on the right, consistently with
`Structure.make_supercell` and `lattice_points_in_supercell`.

The minimal repair removes the unintended transpose on that inverse. The public cases
cover triclinic and monoclinic lattices. Hidden cases retain the same root cause while
varying determinant, shear plane, signs, lattice system, chemistry, origin, strain,
and site permutation. Additional controls check diagonal matrices, unimodular basis
changes, matrix recovery, symmetric fitting, RMS bounds, reconstruction completeness,
species preservation, and minimum-image coordinate agreement.

Replacing the module with a different upstream revision is outside the task contract.
The verifier executes the submitted module behavior rather than comparing patch text,
so equivalent minimal repairs remain acceptable.
