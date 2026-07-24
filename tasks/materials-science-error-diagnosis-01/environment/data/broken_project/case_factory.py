from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from pymatgen.core import Lattice, Structure


@dataclass(frozen=True)
class CrystalCase:
    name: str
    lattice: tuple[tuple[float, float, float], ...]
    species: tuple[str, ...]
    frac_coords: tuple[tuple[float, float, float], ...]
    supercell_matrix: tuple[tuple[int, int, int], ...]
    translation: tuple[float, float, float]
    strain: tuple[float, float, float]
    permutation_stride: int


PUBLIC_CASES = (
    CrystalCase(
        name="triclinic_shear_oxide",
        lattice=((4.71, 0.00, 0.00), (1.13, 5.08, 0.00), (0.64, 1.27, 6.22)),
        species=("Li", "Fe", "P", "O", "O", "O", "O"),
        frac_coords=(
            (0.071, 0.133, 0.217),
            (0.381, 0.619, 0.827),
            (0.739, 0.271, 0.443),
            (0.192, 0.456, 0.682),
            (0.856, 0.544, 0.318),
            (0.524, 0.882, 0.091),
            (0.476, 0.118, 0.909),
        ),
        supercell_matrix=((2, 1, 0), (0, 1, 1), (0, 0, 1)),
        translation=(0.173, -0.287, 0.119),
        strain=(1.0008, 0.9993, 1.0004),
        permutation_stride=5,
    ),
    CrystalCase(
        name="monoclinic_ordered_spinel",
        lattice=((5.16, 0.00, 0.00), (0.00, 5.44, 0.00), (1.37, 0.00, 7.31)),
        species=("Mg", "Al", "O", "O", "O", "O"),
        frac_coords=(
            (0.125, 0.125, 0.125),
            (0.500, 0.500, 0.500),
            (0.262, 0.262, 0.262),
            (0.738, 0.738, 0.262),
            (0.738, 0.262, 0.738),
            (0.262, 0.738, 0.738),
        ),
        supercell_matrix=((1, 0, 1), (1, 2, 0), (0, 0, 1)),
        translation=(-0.211, 0.149, 0.337),
        strain=(0.9995, 1.0006, 1.0002),
        permutation_stride=7,
    ),
)


def build_pair(case: CrystalCase) -> tuple[Structure, Structure]:
    primitive = Structure(
        Lattice(np.asarray(case.lattice, dtype=float)),
        list(case.species),
        np.asarray(case.frac_coords, dtype=float),
    )
    target = primitive.copy()
    target.make_supercell(np.asarray(case.supercell_matrix, dtype=int))
    strained = np.asarray(target.lattice.matrix, dtype=float) * np.asarray(case.strain)[:, None]
    target = Structure(
        Lattice(strained),
        target.species,
        target.frac_coords,
        site_properties=target.site_properties,
    )
    target.translate_sites(
        list(range(len(target))),
        np.asarray(case.translation, dtype=float),
        frac_coords=True,
        to_unit_cell=True,
    )
    count = len(target)
    order = sorted(range(count), key=lambda idx: (idx * case.permutation_stride) % count)
    target = Structure.from_sites([target[idx] for idx in order])
    return target, primitive
