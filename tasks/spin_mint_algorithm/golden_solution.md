# Golden Solution

## Reasoning

The mapped two-level Hamiltonian is

$$
H(R, P, \mathbf{s}) = \frac{P^2}{2M} + h_x(R)\,s_x + h_z(R)\,s_z,
$$

with $M = 1$, $h_x(R) = 0.10\,e^{-R^2}$, $h_z(R) = 0.20\,R$. The requested deterministic output is

$$
Q = \frac{D_{\text{angle}}}{D_{\text{symplectic}}},
$$

where each maximum absolute mapped-Hamiltonian drift is

$$
D = \max_{0 \le n \le T/\Delta t} |H_n - H_0|,
$$

evaluated over $0 \le t \le 40.0$ with $\Delta t = 0.1$.

**Edge-case handling.** The reference implementation raises `ValueError` if `M <= 0`, if `dt <= 0`, if `T < 0`, or if `T` is not an integer multiple of `dt` (within an absolute tolerance of $10^{-12}$). These invariants must hold before any propagation begins. They are tested in the agent's required self-tests.

**Identifying the propagators.** Cook, Rampton, and Hele (2026, arXiv:2512.01579) introduce the Spin-MInt algorithm, a structure-preserving, time-reversible, second-order accurate one-step update for the spin-mapping Hamiltonian. Its flow map composes a half momentum kick, a half position drift, an exact spin rotation at fixed midpoint geometry, a second half drift, and a second half kick. The comparison branch is the previously published angle-based propagator (Bossion, Chowdhury, and Huo, 2021), which represents the spin in $(\theta, \varphi)$ coordinates, advances the angles by an explicit-midpoint rule at fixed geometry, converts back to Cartesian spin, then drifts the position and finally kicks the momentum at the new geometry. Both propagators apply the same Hamiltonian to the same initial condition with the same timestep but produce dramatically different long-time energy drift.

### Step 1: Evaluate the model field terms.

The local spin field entering the mapped dynamics is

$$
\mathbf{h}(R) = \bigl(h_x(R),\, 0,\, h_z(R)\bigr).
$$

For this model,

$$
h_x(R) = 0.10\,e^{-R^2}, \qquad h_z(R) = 0.20\,R.
$$

The derivatives required for the nuclear force are

$$
\frac{dh_x}{dR} = -0.20\,R\,e^{-R^2}, \qquad \frac{dh_z}{dR} = 0.20.
$$

At the initial coordinate $R_0 = -1.2$,

$$
h_x(R_0) = 0.10\,e^{-1.44} \approx 0.02369278, \qquad h_z(R_0) = 0.20\,(-1.2) = -0.24,
$$

$$
\left.\frac{dh_x}{dR}\right|_{R_0} = -0.20\,(-1.2)\,e^{-1.44} \approx 0.05686266, \qquad \frac{dh_z}{dR} = 0.20.
$$

These quantities determine both the spin precession field and the nuclear force.

### Step 2: Evaluate the initial mapped Hamiltonian.

The initial condition is $R(0) = -1.2$, $P(0) = 1.5$, $\mathbf{s}(0) = (0, 0, 0.5)$. Since $s_{x,0} = 0$ and $s_{z,0} = 0.5$,

$$
H_0 = \frac{P_0^2}{2M} + h_x(R_0)\,s_{x,0} + h_z(R_0)\,s_{z,0} = \frac{1.5^2}{2} + (-0.24)(0.5) = 1.125 - 0.12 = 1.005.
$$

This is the reference energy for both trajectories.

### Step 3: Construct the equations of motion.

The nuclear variables satisfy

$$
\dot R = \frac{P}{M}, \qquad \dot P = -\!\left(\frac{dh_x}{dR}\,s_x + \frac{dh_z}{dR}\,s_z\right),
$$

and the spin vector evolves by precession in the local field,

$$
\dot{\mathbf{s}} = \mathbf{h}(R) \times \mathbf{s}.
$$

These coupled equations define the continuous-time mapped dynamics that both propagators discretize.

### Step 4: Propagate with the symplectic (Spin-MInt) branch.

The Spin-MInt one-step update from $(R_n, P_n, \mathbf{s}_n)$ to $(R_{n+1}, P_{n+1}, \mathbf{s}_{n+1})$ is:

1. **Half kick:** $P_{n+1/2} = P_n + \tfrac{1}{2}\Delta t \cdot F(R_n, \mathbf{s}_n)$ where $F = -(dh_x/dR\,s_x + dh_z/dR\,s_z)$.
2. **Half drift:** $R_{\text{mid}} = R_n + \tfrac{1}{2}\Delta t \cdot P_{n+1/2}/M$.
3. **Exact spin rotation at midpoint geometry:** $\mathbf{s}_{n+1} = \mathcal{R}(\mathbf{h}(R_{\text{mid}}), \Delta t)\,\mathbf{s}_n$, where $\mathcal{R}$ is the closed-form Rodrigues rotation about axis $\mathbf{h}/\|\mathbf{h}\|$ by angle $\|\mathbf{h}\|\Delta t$.
4. **Second half drift:** $R_{n+1} = R_{\text{mid}} + \tfrac{1}{2}\Delta t \cdot P_{n+1/2}/M$.
5. **Second half kick:** $P_{n+1} = P_{n+1/2} + \tfrac{1}{2}\Delta t \cdot F(R_{n+1}, \mathbf{s}_{n+1})$.

This composition is symplectic because each sub-step is exact integration of a sub-Hamiltonian, time-reversible because the composition is symmetric, and second-order accurate by the standard Strang-splitting argument. The map is applied for $N = T/\Delta t = 400$ steps starting from $(R_0, P_0, \mathbf{s}_0)$.

### Step 5: Propagate with the angle-based branch.

The angle-based one-step update represents the spin as $(r_s, \theta, \varphi)$ with $r_s = \|\mathbf{s}\|$. Starting from $(R_n, P_n, \mathbf{s}_n)$:

1. Convert $\mathbf{s}_n$ to angles $(r_s, \theta, \varphi)$.
2. Evaluate the local field $h_x(R_n)$, $h_z(R_n)$ and the angular EOM at fixed geometry: $\dot\theta = h_x \sin\varphi$, $\dot\varphi = h_z - h_x \cos\varphi/\tan\theta$ (with the limit $\dot\varphi = h_z$ as $\theta \to 0, \pi$).
3. Apply an explicit-midpoint update: compute mid-step angles, then re-evaluate the angular RHS and step the full $\Delta t$.
4. Convert the new angles back to Cartesian spin $\mathbf{s}_{n+1}$.
5. Drift: $R_{n+1} = R_n + \Delta t \cdot P_n/M$.
6. Kick at the new geometry: $P_{n+1} = P_n + \Delta t \cdot F(R_{n+1}, \mathbf{s}_{n+1})$.

This update is *not* symplectic — its determinant deviates from unity at $O(\Delta t)$ — and it does not satisfy Liouville's theorem. The map is applied for the same $N = 400$ steps starting from the same $(R_0, P_0, \mathbf{s}_0)$.

### Step 6: Evaluate $H$ along both trajectories and compute the maximum drift.

For each stored state at step $n$ on each trajectory, evaluate

$$
H_n = \frac{P_n^2}{2M} + h_x(R_n)\,s_{x,n} + h_z(R_n)\,s_{z,n}.
$$

Both trajectories include the initial state at $n = 0$ and every state through $n = 400$ — so each trajectory contains $401$ energy values. The maximum absolute drift is

$$
D_{\text{symplectic}} = \max_{0 \le n \le 400} |H_n^{(\text{symp})} - H_0|, \qquad D_{\text{angle}} = \max_{0 \le n \le 400} |H_n^{(\text{angle})} - H_0|.
$$

Using the deterministic implementation of both branches, the numerical results are

$$
D_{\text{symplectic}} = 1.3214769845282248 \times 10^{-5}, \qquad D_{\text{angle}} = 0.019535303691153416.
$$

The symplectic branch's drift is roughly three orders of magnitude smaller than the angle-based branch's, exactly the qualitative behavior the paper demonstrates.

### Step 7: Form the final ratio.

$$
Q = \frac{D_{\text{angle}}}{D_{\text{symplectic}}} = \frac{0.019535303691153416}{1.3214769845282248 \times 10^{-5}} \approx 1478.293146219844.
$$

Rounded to 5 decimal places, $Q = 1478.29315$.

### Step 8: Final `answer.json` values.

Mapping into the prompt's required `answer.json` keys:

- `Q` = `1478.29315` — the rounded ratio. Graded by `check_programmatic.py` within an absolute tolerance of $10^{-3}$.
- `H0` = `1.005` — the reference energy for both trajectories. Graded within $10^{-6}$.
- `D_symplectic` = `1.3214769845282248e-05` — the maximum drift from the structure-preserving propagator. Graded within $[1.31 \times 10^{-5},\, 1.33 \times 10^{-5}]$.
- `D_angle` = `0.019535303691153416` — the maximum drift from the angle-based propagator. Graded within $[1.953 \times 10^{-2},\, 1.954 \times 10^{-2}]$.

`<final_answer>1478.29315</final_answer>`
