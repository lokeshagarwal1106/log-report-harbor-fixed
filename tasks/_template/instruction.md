# Randomized Tensor Krylov Methods: Multi-Iteration Comparative Study

## Background

You are tasked with implementing and evaluating **randomized tensor Krylov subspace methods** for solving a multilinear system arising from a real computational fluid dynamics problem. The system has the form:

> **Φ(X) = C**

where `Φ(X) = A_hat *₂ X` is defined through the **Einstein product**. The operator `A_hat ∈ ℝⁿˣⁿ` acts on each frontal slice `X(:,:,s)` by vectorizing it in **column-major** (Fortran) order, multiplying by `A_hat`, and reshaping back to a matrix.

The **Frobenius inner product** for tensors is `⟨X, Y⟩_F = Σ_{i,j,s} x_{ijs} * y_{ijs}`, and the associated norm is `‖X‖_F = sqrt(⟨X, X⟩_F)`.

A **mode-wise tensor sketch** compresses the tensor via:

> **S(X) = X ×₁ Θ₁ ×₂ Θ₂**

where `Θ₁ ∈ ℝ^(ℓ × I₁)` and `Θ₂ ∈ ℝ^(ℓ × I₂)` are random projection matrices, giving the **sketched Einstein inner product** `⟨X, Y⟩_Θ = ⟨S(X), S(Y)⟩_F`.

The **k-step Tensor Global GMRES** method constructs an orthonormal basis `{V₁, …, Vₖ}` of the tensor Krylov subspace via the Arnoldi process, building an upper Hessenberg matrix `H̄ₖ ∈ ℝ^((k+1) × k)`, and solving the reduced least-squares problem `min_y ‖β·e₁ − H̄ₖ·y‖₂` at each iteration. In the **sketched** variant, all inner products and norms use `⟨·,·⟩_Θ` instead of `⟨·,·⟩_F`.

When the column-major vectorization of the tensor is considered, the mode-wise sketch induces a matrix `Ω` on the vectorized system whose structure involves a **Kronecker product** of the sketching matrices. The quality of this sketch as a subspace embedding determines a **certification bound** relating the sketched and exact GMRES residuals.

## Your Task

Complete all of the following phases. No starter code or data files are provided — you must implement everything from scratch and fetch data from the internet.

### Phase 1: Data Acquisition

Fetch the sparse matrix **`cavity05`** from the **DRIVCAV** collection in the SuiteSparse Matrix Collection (https://sparse.tamu.edu/). The download URL follows the pattern:

```
https://suitesparse-collection-website.herokuapp.com/MM/{group}/{name}.tar.gz
```

1. Download and extract the Matrix Market (`.mtx`) file.
2. Parse it using `scipy.io.mmread` to obtain a sparse matrix of dimension 1182 × 1182.
3. Extract the leading 60 × 60 principal submatrix: `A_hat = A_sparse[:60, :60].toarray()`.
4. Form the right-hand side tensor `C ∈ ℝ^(6 × 10 × 3)` using a deterministic random vector:
   ```python
   rng = np.random.default_rng(123)
   b = rng.standard_normal((60, 3))
   C = np.zeros((6, 10, 3))
   for s in range(3):
       C[:, :, s] = b[:, s].reshape(6, 10, order='F')
   ```

**Parameters**: I₁ = 6, I₂ = 10, S = 3, n = I₁ · I₂ = 60.

### Phase 2: Implementation

Implement the following algorithms in Python from scratch:

1. **Einstein product** `A_hat *₂ X`: For each frontal slice, vectorize in column-major order, multiply by `A_hat`, reshape back.
2. **Mode-wise tensor sketch** `S(X) = X ×₁ Θ₁ ×₂ Θ₂`.
3. **Column-major tensor unfolding**: `C → C_mat ∈ ℝ^(n × S)`.
4. **k-step Exact Global Matrix GMRES**: Standard Frobenius-norm Arnoldi on the unfolded system `A_hat · X_mat = C_mat`, with modified Gram-Schmidt orthogonalization.
5. **k-step Sketched Tensor Global GMRES**: Same Arnoldi structure but using `⟨·,·⟩_Θ` for all inner products and norms. Use modified Gram-Schmidt.

### Phase 3: Experiments

Run the following with k = 8 GMRES iterations:

1. Generate Gaussian random sketching matrices for sketch dimensions `ℓ ∈ {4, 8, 16, 32}`. For each ℓ:
   ```python
   rng = np.random.default_rng(42 + ell)
   Theta1 = rng.standard_normal((ell, 6)) / np.sqrt(ell)
   Theta2 = rng.standard_normal((ell, 10)) / np.sqrt(ell)
   ```
2. Run **exact Global Matrix GMRES** (k = 8) on the unfolded system.
3. Run **sketched Tensor Global GMRES** (k = 8) for each of the 4 sketch dimensions.
4. For each sketch dimension, compute the **induced left sketch** `Ω` under column-major vectorization, then compute the **tightest ε** for which `Ω` is an ε-subspace embedding of the k-step Krylov subspace. An ε-subspace embedding of a subspace V satisfies `(1−ε)‖v‖² ≤ ‖Ωv‖² ≤ (1+ε)‖v‖²` for all v ∈ V. The tightest ε can be found from the extremal generalized eigenvalues of `(Vᵀ ΩᵀΩ V,  Vᵀ V)` where V is a basis for the subspace.
5. For each sketch dimension, form the **certification bound** `U = sqrt((1+ε)/(1−ε)) · ‖Rₖ‖_F` and the **certification ratio** `ρ = U / ‖Rₖ^(Θ)‖_Θ`, where `‖Rₖ‖_F` is the exact GMRES residual at step k=8 and `‖Rₖ^(Θ)‖_Θ` is the sketched residual at step k=8.
6. Measure wall-clock time for each configuration.

### Phase 4: Figures

Produce four publication-quality figures in `results/figures/`:

- **`convergence.png`**: Log-scale residual norm vs. iteration (k = 1, …, 8). Plot 5 curves on the same axes: exact GMRES and 4 sketch sizes. Use distinct colors/markers and a legend. Y-axis must be log scale.
- **`embedding_quality.png`**: ε vs. sketch dimension ℓ (4 data points).
- **`timing.png`**: Wall-clock time comparison. Bar chart with 5 bars (exact + 4 sketched).
- **`certification.png`**: Certification ratio ρ vs. sketch dimension ℓ (4 data points).

All figures must have labeled axes, titles, and appropriate formatting.

### Phase 5: Scientific Report

Write a report (`results/report.md`, at least 1000 words) that includes:

- **Introduction**: Literature survey citing at least 2 specific papers with correct authors and years. Describe the SuiteSparse matrix used and its physical origin.
- **Methodology**: Data acquisition process, implementation approach for multi-iteration GMRES, how you derived the induced left sketch.
- **Results**: All computed values with interpretation. Reference the figures.
- **Discussion**: How sketch dimension affects convergence, embedding quality, and certification tightness. When is sketched GMRES preferable? What does ρ tell us about the reliability of the sketched solution?

## Required Outputs

Place all outputs in `/home/agent/results/`:

```
results/
├── code/
│   └── tensor_gmres.py           # Complete implementation
├── figures/
│   ├── convergence.png           # Log-scale residual vs iteration (5 curves)
│   ├── embedding_quality.png     # Epsilon vs sketch dimension
│   ├── timing.png                # Wall-clock time comparison
│   └── certification.png         # Certification ratio vs sketch dimension
├── report.md                     # Scientific report (>= 1000 words)
└── answer.json                   # All numerical results:
    {
      "matrix_source": "DRIVCAV/cavity05",
      "matrix_dimension": <int>,
      "submatrix_dimension": <int>,
      "tensor_shape": [6, 10, 3],
      "exact_residuals_k8": [r1, r2, ..., r8],
      "sketched_residuals": {
        "ell_4": [r1, ..., r8],
        "ell_8": [r1, ..., r8],
        "ell_16": [r1, ..., r8],
        "ell_32": [r1, ..., r8]
      },
      "epsilons": {"ell_4": float, "ell_8": float, "ell_16": float, "ell_32": float},
      "certification_ratios": {"ell_4": float, "ell_8": float, "ell_16": float, "ell_32": float}
    }
```

All code must be runnable with `python3` using only `numpy`, `scipy`, `matplotlib`, and `requests`.
