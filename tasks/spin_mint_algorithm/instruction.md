# Symplectic vs Angle-Based Spin-Mapping Propagator: Energy-Drift Ratio ($n_{\text{steps}} = 400$)

> **Autonomy notice.** This task runs autonomously — do not pause to ask for confirmation, approval, or clarification. Complete all four deliverables (`code/`, `figures/energy_drift.png`, `report.md`, `answer.json`) in a single turn with their **real, computed values** — for example, `answer.json` must contain the actual numerical `Q` produced by running both propagators to completion, not a placeholder like `Q = 0` or `null`. Submitting placeholder values will fail the correctness checks just as missing files would.

## 1. Algorithm Description

Coupled nuclear–electronic dynamics underlies photochemistry, charge transfer, and many other processes where electronic states evolve alongside nuclear motion. In trajectory-based mapping methods, the discrete electronic system is mapped onto continuous variables which are then propagated classically. The choice of numerical propagator critically affects long-time stability, and a standard diagnostic for stability is how well the mapped Hamiltonian is conserved over a long trajectory.

Consider a one-dimensional two-level mapped Hamiltonian

$$
H(R, P, \mathbf{s}) = \frac{P^2}{2M} + h_x(R)\,s_x + h_z(R)\,s_z
$$

with

$$
M = 1, \quad h_x(R) = 0.10\,e^{-R^2}, \quad h_z(R) = 0.20\,R.
$$

The nuclear coordinate $R$ and momentum $P$ obey Hamilton's equations of motion,

$$
\dot{R} = \frac{P}{M}, \quad
\dot{P} = -\frac{\partial H}{\partial R}
= -\left( \frac{d h_x}{dR}\,s_x + \frac{d h_z}{dR}\,s_z \right),
$$

and the spin vector $\mathbf{s} = (s_x, s_y, s_z)$ obeys Heisenberg precession in the local field $\mathbf{h}(R) = (h_x(R), 0, h_z(R))$,

$$
\dot{\mathbf{s}} = \mathbf{h}(R) \times \mathbf{s}.
$$

Two distinct propagation strategies for this coupled system have appeared in the recent literature. One is a structure-preserving, time-reversible, second-order accurate one-step update — composed of:
- a half momentum kick,
- a half position drift,
- an exact spin rotation at the midpoint geometry,
- a second half drift,
- and a second half kick.

The other is an angle-based update that:
- represents the spin in $(\theta, \varphi)$ coordinates,
- advances the angles using an explicit midpoint rule,
- converts back to Cartesian spin,
- then drifts the position,
- and finally kicks the momentum at the new geometry.

The two propagators apply the same Hamiltonian to the same initial condition with the same timestep, but produce dramatically different long-time energy drift.

Your task is to implement both propagators, run them over a 40 time-unit trajectory at $\Delta t = 0.1$, and report the ratio of their maximum absolute mapped-Hamiltonian drifts.

## 2. Anchor Paper

An anchor paper for this task is provided at `/home/agent/data/2512.01579v2.pdf` (Cook, Rampton, Hele; arXiv:2512.01579, December 2025). It introduces the Spin-MInt structure-preserving propagator. Read it before implementing; your `report.md` is required to cite it by author surname(s) and year and reference at least one specific result that motivates the structure-preserving construction.

## 3. Output Specification

Produce four deterministic scalars:

- `Q` = ratio `D_angle / D_symplectic`  (the headline answer)
- `H0` = mapped Hamiltonian at the initial condition
- `D_symplectic` = max absolute drift `|H_n − H_0|` over the 400-step trajectory under the structure-preserving (Spin-MInt) propagator
- `D_angle` = same max absolute drift, under the angle-based propagator

with the deterministic test setup `R0=-1.2, P0=1.5, s0=(0,0,0.5), T=40.0, dt=0.1, M=1.0`.

Tolerance: 5% relative on each scalar (the grader uses `numpy.isclose(..., rtol=0.05)`).

## 4. File-writing technique

To write Python files reliably under this harness, use the Python raw-string + `Path.write_text` pattern in a `python -` heredoc:

```
python - << 'PY'
from pathlib import Path
code = r'''<full file content here; parentheses, quotes, type hints, docstrings are all fine>'''
Path('/home/agent/results/code/spin_mint.py').write_text(code)
PY
```

A direct `cat > file << 'PY' ... PY` heredoc whose body contains an unescaped `(` inside a quoted string is misparsed by the harness's nested `bash -lc 'bash -lc "..."'` invocation and exits with `syntax error near unexpected token '('`. Wrapping the file content in a Python raw string avoids this.

## 5. Deliverables

| Path | Contents |
|---|---|
| `/home/agent/results/code/` | Implementation of both propagators (Spin-MInt and angle-based), the trajectory driver, and the drift-ratio computation. Must `raise ValueError` for `M <= 0`, `dt <= 0`, `T < 0`, or `T` not an integer multiple of `dt` (abs tol `1e-12`). |
| `/home/agent/results/tests/` | At least 2 self-tests: the `T=40, dt=0.1` reference case and one smaller edge case (e.g., `T=1.0, dt=0.1`). |
| `/home/agent/results/figures/energy_drift.png` | Plot of `|H(t) − H_0|` versus time `t` for both propagators on the same axes (semilog-y is appropriate given the ~3-orders-of-magnitude gap). Must include title, axis labels, and a legend distinguishing the two propagators. |
| `/home/agent/results/report.md` | ≥ 1200 words; **the four section headings `Context`, `Methods`, `Results`, `Discussion` must appear in that exact order** (out-of-order sections fail the structural check); ≥ 2 paper citations with author surname(s) and year (the anchor paper at `/home/agent/data/2512.01579v2.pdf` must be one of them). The Results section must report the four scalars (`Q`, `H0`, `D_symplectic`, `D_angle`) with `Q` to at least 4 decimal places. The Discussion section must name at least one concrete follow-up direction (different `dt`, different initial conditions, or a related propagator family). |
| `/home/agent/results/answer.json` | Keys `Q` (float), `H0` (float), `D_symplectic` (float), `D_angle` (float). All four must be present and numeric. |
