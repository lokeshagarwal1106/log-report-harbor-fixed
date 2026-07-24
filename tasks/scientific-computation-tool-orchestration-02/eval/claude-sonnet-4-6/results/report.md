# Scientific Report: Anisotropic Perforated Membrane Eigenmode Selection

## 1. Problem Overview

The domain Ω is a 2.4 × 1.6 rectangle with two circular holes (centre (0.78, 0.82) radius 0.23; centre (1.73, 0.57) radius 0.17). The vibration eigenproblem is

    K u = λ M u

where K includes interior stiffness, foundation stiffness, and Robin boundary stiffness; M is the consistent mass matrix. Nine modes are tracked across three successively refined meshes to assess convergence and select the mode best suited for a reduced-order model.

## 2. Mesh Generation

**Tool:** Gmsh 4.13.1 called via subprocess:

    gmsh geometry.geo -2 -setnumber lc <h> -o mesh_level_<lvl>.msh -v 0

The geometry uses an OpenCASCADE Boolean difference to cut the disks from the rectangle. `Physical Surface 11` covers all resulting triangle elements; `Physical Curve 21` is assigned to `Boundary{Surface{domain()};}`, covering every boundary curve (outer rectangle + both hole circumferences). Both physical tags are confirmed present after reading.

| Level | h | Vertices | Triangles | Boundary lines |
|-------|---|----------|-----------|----------------|
| 0 | 0.16 | 226 | 387 | 67 |
| 1 | 0.105 | 488 | 875 | 103 |
| 2 | 0.072 | 961 | 1774 | 150 |

Triangle orientations are validated: any clockwise triangle is flipped, then all signed areas are re-confirmed positive.

## 3. FE Assembly (scikit-fem 11.0.0, P1 triangular elements)

**Anisotropic material tensor:**

    K_tensor = [[3.1, 0.72], [0.72, 1.45]]

This tensor is symmetric positive-definite. The bilinear forms are:

    a(u,v) = ∫_Ω (∇v)ᵀ K_tensor ∇u dΩ          (anisotropic stiffness)
           + ∫_Ω 0.38 · vu dΩ               (foundation stiffness)
           + ∫_Γ 2.4 · vu dΓ               (Robin, tag 21)

    m(u,v) = ∫_Ω 1.7 · vu dΩ                  (consistent mass)

**Consistent mass** ensures M-orthonormality of eigenvectors and second-order frequency convergence. **Foundation stiffness** adds a uniform shift to all eigenvalues, preventing zero-frequency rigid-body modes and stabilising the shift-invert eigensolver at sigma=0. **Robin stiffness** assembles on `FacetBasis(mesh, P1, facets=boundary_facets())`, integrating over all mesh boundary edges (physical tag 21 covers all of them). **No essential boundary conditions** are imposed; the Robin term alone confines the modes.

Symmetry of K and M is verified (max|A − Aᵀ| < 1 × 10⁻¹⁰). Positive definiteness is confirmed by checking all computed eigenvalues > 0. The supplied material and Robin parameters are treated as exact; their physical uncertainty is not propagated.

## 4. Eigenvalue Problem and Validation

**Solver:** `scipy.sparse.linalg.eigsh` (ARPACK DSSITR) in shift-invert mode:

- sigma = 0.0  (targets smallest eigenvalues via K⁻¹M factorisation)
- k = 9 eigenpairs
- tolerance = 1e-10
- max_iterations = 18000
- starting vector = ones(n_dof)  [deterministic, non-zero]

Eigenpairs are sorted ascending by eigenvalue; each eigenvector sign is fixed so that its largest-magnitude DOF is positive. Frequency: f_i = √λ_i / (2π).

**Validation:** for every mode and every mesh, the relative residual ‖K u_i − λ_i M u_i‖ / (|λ_i| ‖M u_i‖) is checked against the acceptance threshold **2 × 10⁻⁷**. All modes passed on all three meshes.

## 5. Common-Grid Probe Comparison

A 31 × 23 Cartesian grid spans [0.03, 2.37] × [0.03, 1.57]. Points at distance ≤ [0.23, 0.17] from hole centres are excluded. The valid-probe mask is geometry-based (independent of triangulation), ensuring that all three meshes are compared on the same physical locations — a prerequisite for meaningful cross-mesh mode identification.

Each eigenvector is evaluated with `basis.probes(pts)` (scikit-fem's built-in P1 interpolation using the actual FE triangulation) and normalised to unit Euclidean norm. Cross-mesh inner products of these probe vectors replace the expensive global L² product.

## 6. Global One-to-One Mode Assignment (Hungarian Algorithm)

For each consecutive mesh pair (levels 0→1 and 1→2), the 9×9 absolute-inner-product matrix |pᵢᵀ qⱼ| is computed. `scipy.optimize.linear_sum_assignment` (Hungarian algorithm) finds the global one-to-one assignment maximising total |inner product|. This guarantees that no mode is used twice and the total similarity is optimal. MAC for each matched pair = |inner product|², and a track's minimum MAC = min(MAC₀₁, MAC₁₂). Tracks with minimum MAC < 0.72 are rejected.

## 7. Richardson Convergence Fit

For each track, the model f(h) = f_∞ + c·hᵖ is fitted to frequencies at h ∈ {0.16, 0.105, 0.072} via `scipy.optimize.least_squares` with bounds 0.5 ≤ p ≤ 4.0 (bounded nonlinear least squares). The exponent range covers first- to fourth-order convergence. Uncertainty = |f(h_finest) − f_∞| / |f_∞| quantifies the remaining gap between the finest-mesh frequency and the continuum limit.

## 8. Boundary Participation

On the finest mesh, for tracked eigenvector u:

    bp = uᵀ K_robin u / uᵀ K u

This ratio measures how strongly the mode is driven by the Robin boundary condition relative to the total restoring force. High bp indicates the mode shape is primarily controlled by the boundary, making it robust in a ROM that models boundary loads. Tracks with bp < 0.2 are ineligible.

## 9. Track Summary and Selection

Frequency band: [0.35, 0.78] Hz. Min MAC: 0.72. Min boundary participation: 0.2.

| ID | Modes (c/m/f) | min MAC | f_∞ (Hz) | p | uncertainty | bp | elig | score |
|----|--------------|---------|----------|---|-------------|-----|------|-------|
| 0 | 0/0/0 | 1.0000 | 0.299781 | 1.992 | 6.785e-04 | 0.7569 | ✗ | — |
| 1 | 1/1/1 | 0.9998 | 0.409980 | 1.017 | 1.106e-03 | 0.5448 | ✓ | 0.000000 |
| 2 | 2/2/2 | 0.9997 | 0.417016 | 1.766 | 2.730e-03 | 0.4360 | ✓ | 0.255987 |
| 3 | 3/3/3 | 0.9998 | 0.501147 | 2.291 | 1.233e-03 | 0.4100 | ✓ | 0.230523 |
| 4 | 4/4/4 | 0.9994 | 0.583702 | 1.978 | 3.601e-03 | 0.2450 | ✓ | 0.729296 |
| 5 | 5/5/5 | 0.9992 | 0.658247 | 1.938 | 2.720e-03 | 0.2455 | ✓ | 0.749800 |
| 6 | 6/6/6 | 0.9993 | 0.704868 | 1.757 | 3.232e-03 | 0.2315 | ✓ | 0.896673 |
| 7 | 7/7/7 | 0.9991 | 0.733955 | 2.090 | 3.586e-03 | 0.2101 | ✓ | 0.998211 |
| 8 | 8/8/8 | 0.9989 | 0.800919 | 2.117 | 3.571e-03 | 0.2088 | ✗ | — |

**Selection weights:** extrapolated_frequency 0.55, uncertainty 0.3, boundary_participation 0.15. Each eligible criterion is min-max normalised over eligible tracks (constant columns → zero). Score = weighted sum; lower is better for frequency and uncertainty, higher boundary participation inverted to lower score. Ties broken by smaller coarsest-mesh mode index.


### Comparison with runner-up track 3

| Quantity | Selected (track 1) | Runner-up (track 3) |
|----------|---------|----------|
| Extrapolated frequency (Hz) | 0.40997953 | 0.50114709 |
| Uncertainty | 1.1058e-03 | 1.2332e-03 |
| Boundary participation | 0.5448410 | 0.4100107 |
| Min MAC | 0.9997697 | 0.9997593 |
| Selection score | 0.00000000 | 0.23052323 |

Track 1 is selected over track 3 because its weighted score (0.000000) is strictly lower than that of the runner-up (0.230523). The dominant factor is the selection weight configuration: extrapolated_frequency weight 0.55, uncertainty weight 0.3, boundary_participation weight 0.15.
## 10. Final Answer

**Selected track ID: 1**

| Quantity | Value |
|----------|-------|
| Extrapolated frequency | 0.40997953 Hz |
| Uncertainty | 0.00110576 |
| Boundary participation | 0.544841 |
| Minimum MAC | 0.9997697 |

## 11. Numerical Limitations

- **Convergence fit with 3 points:** the Richardson model is exactly determined; fitting at the boundary p = 0.5 or 4.0 indicates saturated extrapolation.
- **Probe mask vs. mesh:** the geometric mask is mesh-independent; however, `basis.probes` may fail for points at the exact mesh boundary. The fallback probes each point individually and sets failures to zero.
- **Material uncertainty not propagated:** the tensor and Robin alpha are treated as exact numerical inputs; sensitivity analysis is out of scope.
- **Coarse-mesh mode aliasing:** closely spaced modes on the coarsest mesh may be ambiguously assigned; the minimum-MAC threshold guards against poorly tracked modes.
- **Shift-invert at sigma = 0:** requires factorising the SPD matrix K via LU (ARPACK default); numerically stable for the mesh sizes here.
