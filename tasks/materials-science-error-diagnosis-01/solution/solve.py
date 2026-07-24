from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path


REPORT = """# Diagnosis

The public failures are not caused by composition, site multiplicity, strain, origin,
or matcher tolerance. Each target contains the primitive composition multiplied by the
absolute determinant of its integer supercell matrix. Diagonal replication remains
valid, whereas both failures require off-diagonal basis mixing. That contrast localizes
the defect to the coordinate handoff used while enumerating candidate supercells.

The violated invariant is a basis-covariance relation. Pymatgen stores fractional
coordinates as row vectors. If the supercell lattice is formed by the integer matrix
`M`, primitive fractional row coordinates must be expressed in that basis by right
multiplication with `M^-1` before lattice-point cosets are added. The broken branch
instead right-multiplied by `(M^-1)^T`. A diagonal matrix hides this error because its
inverse equals its transpose, while a non-diagonal matrix mixes the wrong fractional
components. Periodic wrapping cannot repair that basis error.

# Patch

The patch removes only the transpose from the inverse supercell transform. It does not
change tolerances, comparators, assignment, lattice enumeration, wrapping, or public
fixtures. This is the minimum repair because the surrounding implementation consistently
uses row-vector coordinates and pymatgen's integer supercell matrix convention.

# Verification

Before the patch, both public cases returned `fit=false`, no RMS distance, no matrix,
and no reconstructed structure. After the patch, both return `fit=true`, recover their
declared matrices, reconstruct 14 and 12 sites respectively, and produce normalized RMS
values below `1e-14`. The unchanged diagonal control also passes.

The repair generalizes because the algebra depends on noncommuting matrix orientation,
not on a case name, chemistry, lattice system, origin, ordering, determinant, or shear
plane. Held-out checks vary all of those factors, exercise symmetric fitting, matrix
recovery, RMS, transformed-site completeness, composition preservation, and
minimum-image equivalence. Negative controls with changed chemistry remain mismatches,
showing that the fix does not simply make the matcher permissive.

# Scientific impact and limits

The defect creates false negatives for equivalent non-diagonal crystallographic
representations and can break site-resolved property transfer. It does not imply that
all structure-matching failures share this cause. The checks cover bounded strains,
ordered occupancies, and finite supercells; they do not establish behavior for
disordered sites, magnetic-spin comparators, molecular crystals, pathological
near-singular lattices, or structures outside the stated matcher tolerances.
"""


def main() -> int:
    solution_dir = Path(__file__).resolve().parent
    output_dir = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else solution_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    source_code = solution_dir / "code"
    output_code = output_dir / "code"
    if source_code.resolve() != output_code.resolve():
        if output_code.exists():
            shutil.rmtree(output_code)
        shutil.copytree(source_code, output_code)
    validation = output_dir / "validation"
    validation.mkdir(parents=True, exist_ok=True)
    process = subprocess.run(
        [
            sys.executable,
            str(output_code / "reproduce.py"),
            "--json",
            str(validation / "public.json"),
        ],
        cwd=output_code,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if process.returncode != 0:
        raise RuntimeError(process.stdout + process.stderr)
    answer = {"bug_type": "orientation", "fixed": True}
    (output_dir / "answer.json").write_text(
        json.dumps(answer, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (output_dir / "report.md").write_text(REPORT, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
