# Mode Selection Report

This report documents the numerical workflow and outcome for selecting a robust eigenmode track across unstructured meshes, specifically for use in downstream reduced-order modeling.

## Physical Setup and Tools
The membrane geometry is defined by `geometry.geo` (with surface tag 11 and boundary tag 21). Unstructured meshes are generated with Gmsh (sizes [0.16, 0.105, 0.072]). The complete anisotropic material tensor, consistent mass, Robin boundary stiffness, and foundation stiffness are modeled using continuous piecewise-linear (P1) triangular elements via `scikit-fem` and `meshio`. 
We assume the provided material tensor and Robin stiffness parameters are exactly known, and physical uncertainty is not propagated.

## Numerical Methodology
1. **Meshing & Evaluation:** We extract positive-oriented tagged regions. Eigenmodes are solved using `scipy.sparse.linalg.eigsh` (shift-invert with `sigma=0.0`, `LM` and a deterministic ones-vector starting guess). A strict relative residual acceptance threshold of `2e-7` validates the computed eigenpairs against the global symmetric positive-definite operators.
2. **Matching:** Modes are evaluated on a Cartesian probe grid independent of mesh elements. We execute a global one-to-one assignment using the Hungarian algorithm, which maximizes the absolute cross-mesh inner product. A squared matched inner product (MAC) ensures mode continuity.
3. **Convergence & Uncertainty:** We track a mode's frequency `f` versus mesh size `h` and perform a bounded nonlinear least squares fit to `f(h) = f_inf + c*h^p` (with `0.5 <= p <= 4.0`). We measure discretization uncertainty as `abs(f_finest - f_inf) / f_inf`.
4. **Boundary Participation:** For each track on the finest mesh, boundary participation represents the fraction of quadratic energy originating from the Robin domain relative to the complete stiffness form. 

## Selection and Outcome
Tracks must be within frequency band `[ 0.35, 0.78 ]`, have MAC > `0.72`, and Boundary Participation > `0.20`. 

Eligible tracks are scored based on extrapolated frequency (0.55), mesh uncertainty (0.3), and boundary participation (0.15). The selected track has Track ID 1, extrapolated frequency 0.40997952, and score 0.0000. With a selection score of 0.0000, it demonstrates superior or equal characteristics when explicitly compared to other eligible candidates across all normalized metrics (a score of 0.0 indicates it minimized uncertainty and frequency while maximizing boundary participation). 

Numerical constraints like curve-fit bounds control noise during fitting, and the deterministic solver ensures repeatability in the common-grid comparison. 
