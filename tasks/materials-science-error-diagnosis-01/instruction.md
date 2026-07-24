# Diagnose non-diagonal crystal supercell registration

## Scientific context

The supplied project registers a primitive crystal against strained, translated, and
site-permuted supercells using pymatgen's periodic structure matcher. This registration
is used before comparing site-resolved properties across crystallographic
representations. A false mismatch discards physically equivalent structures, while an
incomplete transformation silently associates properties with the wrong periodic sites.

## Symptom

The project correctly handles simple diagonal replications but rejects the two supplied
chemically ordered non-diagonal supercells. The failed cases are physically equivalent
to their primitive structures: their compositions and site multiplicities agree with
the determinants of the supplied integer supercell matrices, and the applied strains
are within the declared matcher tolerances. Both cases report `fit: false`, no RMS
result, no recovered matrix, and no transformed structure.

## Reproduction

The broken project is at `/home/agent/data/broken_project/`.

Reproduce the symptom with:

```bash
cd /home/agent/data/broken_project && python reproduce.py --json /tmp/broken.json
```

The command is deterministic and exits `2` while either public structure pair fails.

## Diagnostic scope

Investigate the complete handoff from integer supercell construction through fractional
coordinate generation, periodic matching, transformation recovery, and reconstruction.
Use crystallographic invariants rather than treating the symptom as a generic numerical
failure. The correct patch must preserve species identity, work for triclinic and
monoclinic lattices, tolerate origin shifts and site permutations, and leave diagonal
supercell behavior unchanged.

The runtime contains Python 3.11, pymatgen 2026.5.4, NumPy 2.2, and SciPy 1.15. Work
offline and finish within four CPU cores, 2 GB RAM, and 180 seconds.

## Allowed fix

- Apply one minimal, general patch within the supplied project.
- Preserve the public API and the existing reproduction cases.
- Do not delete, skip, weaken, or replace validation.
- Do not hardcode case names, matrices, species, coordinates, site counts, or expected
  outputs.
- Do not replace the project or its matcher module with an upstream copy.

## Deliverables

Write exactly these artifacts under `/home/agent/results/`:

1. `/home/agent/results/code/crystal_matcher.py`: the complete patched matcher module.
2. `/home/agent/results/code/case_factory.py`: the unchanged public case factory.
3. `/home/agent/results/code/reproduce.py`: the unchanged reproduction driver.
4. `/home/agent/results/validation/public.json`: the JSON produced by running the
   reproduction command against the submitted code. It must contain both public cases.
5. `/home/agent/results/answer.json`, containing exactly:
   - `bug_type`: one of `indexing`, `orientation`, `unit_conversion`,
     `statistical_formula`, `parser`, `sparse_access`, `numerical_stability`,
     `data_alignment`, or `other`;
   - `fixed`: a Boolean.
6. `/home/agent/results/report.md`: explain the observed evidence, hypotheses tested,
   violated crystallographic invariant, minimal patch logic, before/after public
   verification, and why the same repair generalizes across non-diagonal matrices,
   lattice systems, origin shifts, species orderings, and cell multiplicities. Explain
   why the diagonal control can pass despite the defect and bound what the tests do not
   establish.

The submitted `reproduce.py` must run from `/home/agent/results/code/` and write the
required public validation file. Numeric RMS values are assessed with absolute tolerance
`1e-7`; integer matrices and site counts are exact. Extra files are not required.
