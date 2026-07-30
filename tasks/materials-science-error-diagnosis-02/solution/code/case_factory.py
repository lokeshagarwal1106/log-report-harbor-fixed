from __future__ import annotations
import numpy as np
from cp2k_cell_audit import Structure


PUBLIC_CASES = (
    {
        "name": "triclinic_silicate_origin",
        "cell": [[4.8, 0.0, 0.0], [1.2, 5.1, 0.0], [-0.7, 1.4, 6.2]],
        "species": ["Si", "O", "O", "Na", "O", "Al"],
        "frac": [[.03,.11,.97],[.19,.42,.23],[.74,.08,.51],[.48,.79,.04],[.91,.61,.68],[.37,.28,.86]],
        "shift": [.43,-.38,.47], "perm": [4,1,5,2,0,3], "cutoff": 3.05,
    },
    {
        "name": "monoclinic_oxide_origin",
        "cell": [[5.3, 0.0, 0.0], [0.0, 5.7, 0.0], [1.6, 0.0, 7.4]],
        "species": ["Li", "Fe", "P", "O", "O", "O", "O"],
        "frac": [[.06,.17,.95],[.39,.63,.81],[.72,.26,.44],[.18,.47,.69],[.84,.55,.31],[.53,.89,.08],[.46,.12,.91]],
        "shift": [-.46,.41,.39], "perm": [6,2,4,0,5,1,3], "cutoff": 3.25,
    },
)

CONTROL = {
    "name": "orthogonal_zero_shift_control",
    "cell": [[5.0,0,0],[0,5.0,0],[0,0,5.0]],
    "species": ["C","C","C","C"],
    "frac": [[.1,.1,.1],[.1,.6,.6],[.6,.1,.6],[.6,.6,.1]],
    "shift": [0,0,0], "perm": [2,0,3,1], "cutoff": 3.7,
}


def build_pair(spec: dict) -> tuple[Structure, Structure]:
    cell = np.asarray(spec["cell"], dtype=float)
    frac = np.asarray(spec["frac"], dtype=float)
    species = tuple(spec["species"])
    values = np.arange(1, len(species) + 1, dtype=float) ** 2 + 0.125
    ref = Structure(cell, species, frac @ cell, values)
    shifted = (frac + np.asarray(spec["shift"], dtype=float)) % 1.0
    perm = np.asarray(spec["perm"], dtype=int)
    cand = Structure(cell, tuple(species[i] for i in perm), shifted[perm] @ cell, values[perm])
    return ref, cand
