# Scientific Computation: tracked membrane eigenmodes

## Objective

Determine the preferred vibration-mode track of an anisotropic perforated membrane while controlling unstructured-mesh uncertainty. The result is intended for simulation scientists deciding which mode is sufficiently stable for a downstream reduced-order model.

This is a tool-orchestration task. Correctness depends on transferring physical tags and numerical fields through four load-bearing stages:

1. Gmsh generates the three unstructured meshes prescribed by the protocol.
2. meshio reads the Gmsh output and preserves triangle and boundary-line connectivity.
3. scikit-fem assembles the anisotropic finite-element stiffness and consistent mass operators.
4. SciPy computes sparse generalized eigenpairs, matches modes between meshes, and solves the stated selection problem.

## Environment and inputs

The container is offline. It provides Python 3.11, Gmsh 4.13.1, meshio 5.3.5, scikit-fem 11.0.0, NumPy 1.26.4, SciPy 1.11.4, and h5py 3.11.0.

- `/home/agent/data/geometry.geo` is the parameterized geometry. Override its `lc` value from the command line for each required mesh size. Preserve physical surface tag 11 and boundary tag 21.
- `/home/agent/data/problem.json` is the complete numerical protocol. JSON numeric values use SI-consistent nondimensional units.
- `/home/agent/data/source_url.txt` records source provenance and is not a numerical input.

The workflow must complete on one CPU with 2 GB RAM in 180 seconds.

## Mathematical contract

On the meshed domain, solve

`a(u,v) = lambda m(u,v)`

with

`a(u,v) = integral(grad(v)^T K grad(u) + foundation*v*u) dOmega + integral(robin_alpha*v*u) dGamma`

and

`m(u,v) = integral(density*v*u) dOmega`.

Use continuous piecewise-linear triangular elements, the consistent mass matrix, and the full symmetric tensor `K` from the protocol. The Robin term applies to every curve carrying boundary tag 21. Do not impose essential boundary conditions. Sort eigenpairs by increasing eigenvalue and fix each eigenvector sign by making its largest-magnitude degree of freedom positive. Frequency is `sqrt(lambda)/(2*pi)`.

For each mesh, compute the requested number of modes. Evaluate every mode on the protocol's Cartesian probe grid, including the endpoints in `probe_bounds`, ordered as `[x_min, x_max, y_min, y_max]`. Exclude probes outside the domain or at a distance less than or equal to the corresponding `hole_exclusion_radii` value from the hole centers `(0.78, 0.82)` and `(1.73, 0.57)`. Normalize each sampled mode by its Euclidean probe norm. Use a deterministic nonzero starting vector for every sparse eigensolver call.

Match consecutive meshes by maximizing the absolute probe-vector inner product with a global one-to-one assignment. A track begins with a mode on the coarsest mesh and follows both assignments. Its minimum MAC is the minimum squared matched inner product over the two handoffs. Reject a track if this value is below `minimum_mac`.

For every surviving track, fit `f(h) = f_inf + c*h^p` to its three frequencies using bounded nonlinear least squares with `0.5 <= p <= 4.0`. Define uncertainty as `abs(f_finest - f_inf) / f_inf`.

Boundary participation on the finest mesh is the Robin-boundary quadratic contribution divided by the complete stiffness quadratic form, evaluated for the tracked eigenvector.

Eligible tracks must satisfy the frequency band, boundary-participation threshold, and minimum-MAC threshold. Min-max normalize each of these three quantities over eligible tracks:

- extrapolated frequency, lower is better;
- uncertainty, lower is better;
- boundary participation, higher is better.

For a constant column, its normalized value is zero. The selection score is the weighted sum specified in the protocol. Choose the smallest score, breaking ties by smaller coarsest-mesh mode index.

## Deliverables

Write exactly these artifacts below `/home/agent/results/`:

- `/home/agent/results/code/pipeline.py`: a rerunnable offline workflow. Running `python /home/agent/results/code/pipeline.py --data-dir /home/agent/data --output-dir DIR` must recreate every artifact listed below in `DIR`.
- `/home/agent/results/intermediate/mesh_level_0.msh`: tagged coarsest Gmsh mesh.
- `/home/agent/results/intermediate/mesh_level_1.msh`: tagged middle Gmsh mesh.
- `/home/agent/results/intermediate/mesh_level_2.msh`: tagged finest Gmsh mesh.
- `/home/agent/results/intermediate/mesh_manifest.json`: JSON object with `meshes`, an array in protocol order. Each row has JSON integer `level` equal to the zero-based mesh level, numeric `h`, string `path`, integer `n_vertices`, integer `n_triangles`, integer `n_boundary_lines`, integer-array `surface_tags`, and integer-array `boundary_tags`.
- `/home/agent/results/intermediate/modal_spectra.csv`: columns `level,h,mode_index,eigenvalue,frequency,boundary_participation`.
- `/home/agent/results/intermediate/mode_matches.csv`: columns `from_level,to_level,from_mode,to_mode,mac`.
- `/home/agent/results/intermediate/track_summary.csv`: columns `track_id,coarse_mode,middle_mode,fine_mode,minimum_mac,extrapolated_frequency,order_p,uncertainty,boundary_participation,eligible,selection_score`.
- `/home/agent/results/answer.json`: exactly `selected_track_id`, `selected_extrapolated_frequency`, `selected_uncertainty`, `selected_boundary_participation`, and `selected_minimum_mac`.
- `/home/agent/results/report.md`: a concise scientific report that identifies actual tool calls and parameters, explains the handoffs and validations, states the decision, and discusses numerical limitations.

CSV mode indices are zero-based. `track_summary.csv` must contain one row for every coarsest-mesh mode, exactly nine rows for this protocol, including ineligible tracks. `track_id` equals the zero-based coarsest mode index, so its values are 0 through 8. Fit and report the track quantities even for an ineligible track. The `eligible` column must use lowercase `true` or `false`. `selection_score` must be empty for every ineligible row and numeric only for eligible rows. JSON must be strict JSON. In the manifest, `surface_tags` and `boundary_tags` are arrays of integer physical tags. Floating-point CSV fields must retain at least ten significant digits. Paths in the manifest must be relative to the output directory.

The pipeline is a data-dependent scientific workflow, not a fixture-only script. It must accept another otherwise schema-compatible `problem.json` in which density is replaced by a finite value in the closed interval `[0.5, 5.0]` or the symmetric positive-definite 2 by 2 material tensor is replaced by another finite symmetric positive-definite tensor. It must recompute every affected numerical artifact and decision from that protocol. Verification may use undisclosed valid density and tensor substitutions in these stated domains.

Numeric acceptance uses `rtol=2e-6` and `atol=2e-8` for rounded `answer.json` values. Recomputed CSV quantities use `rtol=2e-8` and `atol=2e-10`; manifest mesh sizes use absolute tolerance `1e-12`. These tolerances apply after finite-value checks.

## Validation

Validate positive triangle orientation, preservation of both physical tags, symmetric positive-definite assembled mass and stiffness operators, eigenpair residuals, one-to-one mode assignments, fit bounds, and agreement between the selected answer and its track-summary row. A failed or schema-invalid stage must stop the workflow rather than being passed downstream.

The report must scientifically justify cross-mesh tracking and convergence control for reduced-order-mode selection. It must interpret tagged unstructured meshing, the complete anisotropic tensor, consistent mass, foundation stiffness, Robin stiffness, the common-grid comparison, global one-to-one assignment, the bounded convergence fit, boundary participation, and the distinct roles of all three selection quantities. State the eigensolver target and settings and report the relative residual acceptance threshold of `2e-7`. Support the final decision with comparative evidence against another eligible track or an explicit comparison under the selection rule. State that the supplied material and Robin parameters are treated as exact and that their physical uncertainty is not propagated.
