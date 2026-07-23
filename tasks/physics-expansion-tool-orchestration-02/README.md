# Physics Expansion Tool Orchestration 02

This Condensed Matter Physics task asks an agent to locate a finite-size orientational crossover in a periodic binary Lennard-Jones crystal. It is a Tool Orchestration task, not general software engineering: LAMMPS performs restrained FIRE relaxations, freud constructs periodic Voronoi neighborhoods and hexatic order, NetworkX tests defect-component winding, and SciPy compares radial correlation models.

The fixture is deterministic and offline. `snapshots.json` contains seven 256-particle states; `protocol.json` contains every interaction, relaxation, analysis, and decision parameter. The task deliberately requires stage handoffs because none of the four tools can produce the final joint scientific decision alone.

## Provenance

The claimed source is the LAMMPS project: <https://github.com/lammps/lammps>. The source URL is preserved in `environment/data/source_url.txt`. The fixture and scientific protocol are authored benchmark data rather than copied LAMMPS outputs.

## Evaluation

The task uses the current Tool Orchestration split: 55% programmatic and 45% judge. The deterministic checker owns exact answer and artifact consistency, canonical reruns, valid input perturbations, and malformed-input rejection. The judge owns scientific interpretation, bounded claims, and the meaning of the load-bearing handoffs.

Authored July 23, 2026.
