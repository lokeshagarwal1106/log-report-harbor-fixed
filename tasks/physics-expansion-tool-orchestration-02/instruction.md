# Defect-mediated orientational crossover in a binary crystal

## Scientific objective

Identify the first state in the supplied quasistatic sequence that satisfies the complete finite-size crossover protocol. The decision is intended for condensed-matter researchers triaging states for larger finite-size studies. It is not a claim of a thermodynamic phase transition.

No single tool answers the question. LAMMPS must relax each interacting structure and export particle observables; freud must convert those relaxed coordinates into periodic Voronoi neighbors and sixfold bond order; NetworkX must determine whether the resulting defect graph wraps around the periodic cell; and SciPy must compare power-law and exponential radial correlation models. Every stage is load-bearing.

## Inputs and installed tools

All inputs are local:

- `/home/agent/data/snapshots.json`: seven periodic binary-crystal states, particle identifiers and types, coordinates in reduced Lennard-Jones units, box dimensions, and control parameters.
- `/home/agent/data/protocol.json`: pair coefficients, masses, relaxation controls, defect definition, fit controls, and the joint selection thresholds.
- `/home/agent/data/source_url.txt`: provenance for the claimed LAMMPS source.

The offline image provides:

- LAMMPS through the `lmp` CLI.
- freud 3.4 through the Python `freud` API.
- NetworkX 3.2 through the Python `networkx` API.
- SciPy 1.11 through `scipy.optimize`.

Run on one CPU within 180 seconds and 2 GB RAM.

## Required workflow

1. For every state, create a two-dimensional periodic LAMMPS system using exactly the supplied masses, `lj/cut` cutoff and pair coefficients. Apply `fix enforce2d` and the supplied harmonic self-restraint, use the supplied FIRE style and stopping limits, and export the relaxed particle IDs, types, wrapped coordinates, per-atom potential energy, in-plane stress components, and force components.
2. Preserve particle IDs when handing relaxed coordinates to freud. Use a periodic two-dimensional box, `freud.locality.Voronoi`, and `freud.order.Hexatic(k=6)`. A particle is defective when its Voronoi coordination is not six or its hexatic magnitude is below the supplied threshold.
3. Build an undirected NetworkX graph induced by defective particles and Voronoi adjacency. Retain periodic image offsets on edges. Determine connected components and whether the largest component has a nonzero lifted cycle displacement along x or y. A boundary crossing by itself is not winding.
4. From the same relaxed coordinates and complex hexatic values, calculate radial orientational correlation in the supplied number of equal-width bins up to half the shorter box length. Fit positive, populated bins to `A*r^(-eta)` and `A*exp(-r/xi)` with SciPy. Use RSS-based AICc with two fitted parameters for each model and report `AICc_power - AICc_exponential`.
5. Select the lowest state ID that simultaneously has an AICc difference at least `delta_aicc_required`, a largest-defect-component fraction at least `minimum_defect_component_fraction`, and the required periodic winding. Do not select from energy, stress, defect fraction, or model fitting alone.

Reject malformed inputs, duplicate state or particle IDs, missing particle types, nonfinite values, invalid boxes, too few fit bins, failed tool calls, or a sequence with no qualifying state.

## Deliverables

Write exactly these required artifacts beneath `/home/agent/results/`:

1. `/home/agent/results/code/pipeline.py`, a rerunnable implementation exposing `run_pipeline(data_dir, output_dir)` and a CLI with `--data-dir` and `--output-dir`.
2. `/home/agent/results/intermediate/lammps_observables.csv`, with one row per state and columns `state_id,control_parameter,mean_energy,shear_stress,maximum_force`.
3. `/home/agent/results/intermediate/local_order.csv`, with columns `state_id,mean_hexatic_magnitude,defect_fraction,largest_component_fraction,winding_x,winding_y`.
4. `/home/agent/results/intermediate/correlation_fits.csv`, with columns `state_id,power_exponent,power_aicc,correlation_length,exponential_aicc,delta_aicc_power_minus_exponential,n_fit_bins`.
5. `/home/agent/results/intermediate/selected_state_particles.csv`, with columns `id,type,x,y,potential_energy,coordination,hexatic_real,hexatic_imag,is_defect,in_largest_component`.
6. `/home/agent/results/answer.json`, containing exactly `transition_state_id` (integer), `transition_control_parameter` (number), `aicc_gap_power_minus_exponential` (number), `largest_defect_component_fraction` (number), and `dominant_winding_axis` (`"x"`, `"y"`, or `"xy"`).
7. `/home/agent/results/report.md`, explaining the handoffs, why all three selection gates are jointly necessary, comparison with the preceding state, and the limits of a finite static fixture.

CSV rows must be ordered by ascending state ID and particle ID. Numeric answer values must agree with the attached evidence to absolute tolerance `1e-6`.
