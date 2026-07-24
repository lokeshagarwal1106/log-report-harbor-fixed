# Tracked membrane eigenmodes

## Workflow
- Gmsh calls: `gmsh -setnumber lc 0.16 -2 /home/agent/data/geometry.geo -format msh4 -o /home/agent/results/intermediate/mesh_level_0.msh`, `gmsh -setnumber lc 0.105 -2 /home/agent/data/geometry.geo -format msh4 -o /home/agent/results/intermediate/mesh_level_1.msh`, `gmsh -setnumber lc 0.07199999999999999 -2 /home/agent/data/geometry.geo -format msh4 -o /home/agent/results/intermediate/mesh_level_2.msh`.
- `meshio.read` imported each `.msh` file, preserved triangle connectivity for physical surface tag `11`, preserved line connectivity for physical boundary tag `21`, and the pipeline canonicalized boundary physical tags by absolute value before validation because Gmsh-orientated line entities may carry a negative sign in `gmsh:physical`.
- `scikit-fem` assembled continuous P1 triangular operators: the full anisotropic tensor term `grad(v)^T K grad(u)`, the foundation term, the Robin boundary term on every tag-`21` facet, and the consistent mass matrix with no essential boundary conditions.
- `scipy.sparse.linalg.eigsh` solved the sparse generalized eigenproblem with `sigma=0.0`, `which='LM'`, `tol=1e-10`, `maxiter=18000`, and deterministic `v0 = np.linspace(1.0, 2.0, n)`.
- The common comparison grid used 666 probe points after keeping the protocol endpoints, excluding the two hole radii, and intersecting the evaluable points across all three unstructured meshes.

## Validation
- Triangle signed areas were reoriented to positive orientation and checked again after constructing the `scikit-fem` mesh.
- Physical tags `11` and `21` were required in every mesh, and the tag-`21` lines had to match the full discrete boundary exactly.
- The assembled stiffness and consistent mass operators were checked for symmetry and positive definiteness before eigensolving.
- Every eigenpair satisfied the relative residual criterion `||Au - lambda Mu|| / (||Au|| + |lambda| ||Mu||) <= 2e-07`; the maximum observed residual was `1.303e-12`.
- Consecutive-mesh matching used `scipy.optimize.linear_sum_assignment` on the absolute probe inner-product matrix and was validated as a global one-to-one assignment.
- Each three-mesh frequency track was fit with bounded nonlinear least squares for `f(h) = f_inf + c h^p` under `0.5 <= p <= 4.0`, and the selected answer was checked against its `track_summary.csv` row.

## Decision
- The selected track is `1` (coarse/middle/fine modes `1/1/1`).
- Extrapolated frequency `0.4099794997`, uncertainty `1.105824e-03`, boundary participation `0.544841`, minimum MAC `0.999770`.
- Track 1 was chosen with score 0. The next eligible competitor was track 3 with score 0.230512.
- The selection quantities play distinct roles: extrapolated frequency ranks the asymptotic low-frequency preference, mesh uncertainty penalizes poor three-level convergence, and boundary participation rewards modes whose stiffness energy is materially concentrated on the Robin boundary.

## Limitations
- The finest-mesh local relative spectral gap for the selected mode was `0.018812`; the protocol cluster diagnostic threshold was `0.025000`. This gap is reported as a tracking-stability diagnostic and is not itself part of the eligibility score.
- The common-grid tracking suppresses sign ambiguity and gives a mesh-independent comparison basis, but it does not remove all risk from genuinely clustered modes or from geometric approximation error near curved holes.
- The supplied material tensor, density, foundation stiffness, and Robin parameter are treated as exact inputs; their physical uncertainty is not propagated into the mode-selection score.
