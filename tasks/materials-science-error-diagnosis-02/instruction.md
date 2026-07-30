# Diagnose periodic crystal site-registration failure

## Scientific context

The supplied project registers chemically ordered periodic structures before transferring
site-resolved materials properties. Cell vectors are rows, so Cartesian positions obey
`cartesian = fractional @ cell`. A false mismatch discards equivalent crystal
representations; a permissive or incorrect mapping silently transfers properties to the
wrong chemical sites.

## Symptom and reproduction

The two supplied skew-cell cases represent the same sites after a common fractional
origin shift and a site permutation, yet registration fails in both directions. The
orthogonal zero-shift control succeeds.

```bash
cd /home/agent/data/broken_project
python reproduce.py --json /tmp/broken.json
```

The command is deterministic and exits 2 while the defect remains.

## Task

Diagnose the single scientific convention defect and make one minimal general patch.
Preserve the public API and the supplied case factory and reproduction driver. The repair
must work for periodic, chemically ordered skew cells; preserve one-to-one species
mapping, coordination signatures, and site-value transfer; work in both registration
directions; and retain orthogonal-cell behavior.

Do not delete or weaken validation, hardcode the public cases or expected mappings, add
case-name branches, replace the project wholesale, or use network access. The installed
runtime has Python 3.11, NumPy 2.2, and SciPy 1.15. Finish within 180 seconds on four CPUs
and 2 GB RAM.

## Deliverables

Write exactly these artifacts under `/home/agent/results/`:

1. `code/cp2k_cell_audit.py`: complete patched audit module.
2. `code/case_factory.py`: unchanged supplied case factory.
3. `code/reproduce.py`: unchanged supplied reproduction driver.
4. `validation/broken.json`: output from the unmodified broken project.
5. `validation/public.json`: output from running the submitted code. Both public cases
   must match in both directions, preserve coordination, and have maximum residual no
   greater than `1e-8`; the control must still match.
6. `answer.json`, containing exactly `{"fixed": true}` after successful validation.
7. `report.md`: describe the observed evidence, competing hypotheses tested, violated
   crystallographic invariant, minimal repair, before/after validation, scientific impact
   on site-resolved property transfer, why the control masked the defect, and the bounded
   scope of the evidence. Limit conclusions to finite, ordered periodic cells under the
   tested numerical tolerances; do not claim universal behavior outside that scope.

Extra files are not required.
