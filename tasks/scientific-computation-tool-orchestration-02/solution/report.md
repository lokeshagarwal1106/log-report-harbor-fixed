# Scientific objective

I computed a mesh-controlled vibration-mode decision for the anisotropic perforated membrane. The purpose was to select a mode track that is numerically stable enough for reduced-order modeling, not merely to list eigenvalues from one discretization.

# Executed workflow

I invoked Gmsh 4.13.1 three times with `lc` set to 0.16, 0.105, and 0.072 and requested MSH2 output. Tagged unstructured meshing is necessary here because the two curved perforations cannot be represented faithfully by a rectangular grid and every outer and hole curve contributes to the Robin condition. meshio 5.3.5 then read each file and transferred its triangles, boundary lines, and physical tags. The meshes contained 226, 488, and 961 vertices. Their triangle counts were 387, 875, and 1774, so the size parameter produced a genuine refinement ladder.

For each transferred mesh, scikit-fem 11.0.0 assembled continuous P1 operators with fourth-order integration. The complete symmetric tensor, including both 0.72 off-diagonal entries, represents directional coupling and rotating it away would change the modal stiffness. The consistent density-weighted mass matrix is required because the generalized eigenproblem represents distributed inertia; mass lumping would define a different discrete spectrum. The foundation term adds distributed restoring stiffness. The Robin matrix adds edge restoring stiffness, including on both hole boundaries, so omitting it would disproportionately alter boundary-active modes. I verified that tag-21 line pairs exactly equal all inferred finite-element boundary facets before using those facets.

SciPy's shift-invert `eigsh` call targeted the nine lowest generalized eigenpairs at sigma zero with tolerance `1e-10` and a deterministic nonzero starting vector. Shift-invert is appropriate because the low spectrum is the scientific target. I checked symmetry and positive definiteness of both assembled operators and required every relative eigenpair residual to be at most `2e-7`.

I sampled the modes on the common 31 by 23 admissible probe grid because coefficient vectors on different meshes have different degrees of freedom and cannot be compared directly. SciPy's Hungarian assignment maximized total absolute cross-mesh correlation globally at each handoff. A global bijection prevents two coarse modes from claiming the same fine mode and is safer than greedy or raw-index matching when a cluster reorders. The squared correlations became MAC values. Finally, bounded nonlinear least squares fitted the three-level frequency model with the order constrained to `[0.5, 4.0]`, and the protocol's normalized weighted score selected among eligible tracks.

# Handoff validation

meshio found only surface tag 11 and boundary tag 21, including the hole boundaries. Every triangle was nondegenerate and was oriented positively before finite-element construction. The assembled operators were symmetric, their relevant spectra were positive, and every retained eigenpair passed the relative residual check.

Both assignment tables are one-to-one at both source and destination endpoints. Track 1 retained mode index 1 at all three levels and its minimum MAC was 0.9997696888. The fitted order was 1.0169251, inside the required bounds. Boundary participation is the Robin-boundary quadratic contribution divided by the complete stiffness quadratic form for the finest tracked eigenvector; it therefore measures how strongly edge restoration contributes to that mode.

# Results

Track 1 had extrapolated frequency 0.4099795012, relative mesh uncertainty 0.0011058207, and finest-mesh boundary participation 0.5448409504. Frequency limits the spectral location, uncertainty penalizes mesh-sensitive tracks, and boundary participation rewards modes that express the boundary mechanism of interest. These are distinct scientific roles, not repeated accuracy measures. Track 1 was eligible and received selection score zero after min-max normalization. The next-lowest score was track 3 at 0.2305119969, so the preferred track is not a numerical tie.

# Limitations

Three mesh levels support only a compact asymptotic model, and the estimated order can be sensitive to pre-asymptotic behavior. Point-sampled MAC can also miss behavior between probes, although the common dense admissible grid avoids incompatible degrees of freedom. This computation treats the supplied material tensor and Robin coefficient as exact and does not propagate physical-parameter uncertainty.
