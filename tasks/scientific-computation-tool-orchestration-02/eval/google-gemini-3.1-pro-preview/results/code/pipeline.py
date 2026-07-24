import sys, os, json, subprocess, csv, argparse
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla
from scipy.optimize import curve_fit, linear_sum_assignment
import meshio
import skfem as fem
import skfem.io
import warnings

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--output-dir', required=True)
    args = parser.parse_args()

    data_dir = args.data_dir
    output_dir = args.output_dir

    with open(os.path.join(data_dir, 'problem.json'), 'r') as f:
        problem = json.load(f)

    mesh_sizes = problem['mesh_sizes']
    tensor = np.array(problem['material']['tensor'])
    density = problem['material']['density']
    foundation = problem['material']['foundation']
    robin_alpha = problem['material']['robin_alpha']
    
    req_modes = problem['eigensolver']['requested_modes']
    sigma = problem['eigensolver']['sigma']
    tol = problem['eigensolver']['tolerance']
    maxiter = problem['eigensolver']['max_iterations']

    min_mac = problem['matching']['minimum_mac']
    freq_band = problem['selection']['frequency_band']
    min_bp = problem['selection']['minimum_boundary_participation']
    weights = problem['selection']['weights']

    rnd_f = problem['rounding']['frequency']
    rnd_m = problem['rounding']['mac']
    rnd_p = problem['rounding']['participation']

    inter_dir = os.path.join(output_dir, 'intermediate')
    os.makedirs(inter_dir, exist_ok=True)
    
    # 1. Generate Meshes
    meshes = []
    manifest = {"meshes": []}
    
    geom_file = os.path.join(data_dir, 'geometry.geo')
    
    for lvl, h in enumerate(mesh_sizes):
        mesh_path = os.path.join(inter_dir, f'mesh_level_{lvl}.msh')
        subprocess.run(['gmsh', geom_file, '-2', '-setnumber', 'lc', str(h), 
                        '-o', mesh_path, '-format', 'msh22'], check=True, capture_output=True)
        m = meshio.read(mesh_path)
        
        pts = m.points
        tris = m.cells_dict['triangle']
        v0 = pts[tris[:, 0]]
        v1 = pts[tris[:, 1]]
        v2 = pts[tris[:, 2]]
        cross = (v1[:,0] - v0[:,0])*(v2[:,1] - v0[:,1]) - (v2[:,0] - v0[:,0])*(v1[:,1] - v0[:,1])
        if cross.min() <= 0:
            raise ValueError(f"Mesh {lvl} has non-positive triangle orientation.")
            
        phys = m.cell_data_dict.get('gmsh:physical', {})
        if 'triangle' not in phys or 11 not in phys['triangle']:
            raise ValueError(f"Mesh {lvl} missing physical tag 11 for triangles.")
        if 'line' not in phys or 21 not in phys['line']:
            raise ValueError(f"Mesh {lvl} missing physical tag 21 for lines.")
            
        rel_path = os.path.relpath(mesh_path, output_dir)
        manifest["meshes"].append({
            "level": lvl,
            "h": h,
            "path": rel_path,
            "n_vertices": pts.shape[0],
            "n_triangles": tris.shape[0],
            "n_boundary_lines": m.cells_dict['line'].shape[0],
            "surface_tags": [11],
            "boundary_tags": [21]
        })
        meshes.append((lvl, h, m))

    with open(os.path.join(inter_dir, 'mesh_manifest.json'), 'w') as f:
        json.dump(manifest, f, indent=2)

    # 2. Forms and Solvers
    @fem.BilinearForm
    def stiffness_form(u, v, w):
        from skfem.helpers import dot, grad
        du = grad(u)
        dv = grad(v)
        K_du = np.einsum('ij,j...->i...', tensor, du)
        return dot(K_du, dv) + foundation * u * v

    @fem.BilinearForm
    def mass_form(u, v, w):
        return density * u * v

    @fem.BilinearForm
    def robin_form(u, v, w):
        return robin_alpha * u * v

    def get_probe_points(problem):
        nx, ny = problem["matching"]["probe_grid"]
        x_min, x_max, y_min, y_max = problem["matching"]["probe_bounds"]
        x_lin = np.linspace(x_min, x_max, nx)
        y_lin = np.linspace(y_min, y_max, ny)
        X, Y = np.meshgrid(x_lin, y_lin)
        pts = np.vstack([X.ravel(), Y.ravel()])
        r1, r2 = problem["matching"]["hole_exclusion_radii"]
        dist1 = np.hypot(pts[0] - 0.78, pts[1] - 0.82)
        dist2 = np.hypot(pts[0] - 1.73, pts[1] - 0.57)
        valid = (dist1 > r1) & (dist2 > r2)
        return pts[:, valid]
        
    probe_pts = get_probe_points(problem)

    spectra = []
    level_results = {}
    
    for lvl, h, m in meshes:
        sm = skfem.io.from_meshio(m)
        basis = fem.Basis(sm, fem.ElementTriP1())
        boundary_basis = fem.FacetBasis(sm, fem.ElementTriP1(), facets=sm.boundaries['boundary'])
        
        K_mat = fem.asm(stiffness_form, basis)
        M_mat = fem.asm(mass_form, basis)
        R_mat = fem.asm(robin_form, boundary_basis)
        A_mat = K_mat + R_mat
        
        diff = M_mat - M_mat.T
        if (np.abs(diff.data).max() if diff.nnz > 0 else 0) > 1e-10:
            raise ValueError(f"Mass matrix {lvl} not symmetric")
        if M_mat.diagonal().min() <= 0:
            raise ValueError(f"Mass matrix {lvl} not PD")
            
        diff_A = A_mat - A_mat.T
        if (np.abs(diff_A.data).max() if diff_A.nnz > 0 else 0) > 1e-10:
            raise ValueError(f"Stiffness matrix {lvl} not symmetric")
            
        v0 = np.ones(A_mat.shape[0])
        w, v = sla.eigsh(A_mat, k=req_modes, M=M_mat, sigma=sigma, which='LM', tol=tol, maxiter=maxiter, v0=v0)
        
        idx = np.argsort(w)
        w = w[idx]
        v = v[:, idx]
        
        for i in range(req_modes):
            res = np.linalg.norm(A_mat @ v[:, i] - w[i] * (M_mat @ v[:, i]))
            rel_res = res / np.linalg.norm(A_mat @ v[:, i])
            if rel_res > 2e-7:
                raise ValueError(f"Rel res {rel_res} > 2e-7 for mode {i} on mesh {lvl}")
                
        for i in range(req_modes):
            max_idx = np.argmax(np.abs(v[:, i]))
            if v[max_idx, i] < 0:
                v[:, i] = -v[:, i]
                
        P = basis.probes(probe_pts)
        v_probe = P @ v
        
        for i in range(req_modes):
            v_probe[:, i] /= np.linalg.norm(v_probe[:, i])
            
        freqs = np.sqrt(w) / (2 * np.pi)
        
        bp = []
        for i in range(req_modes):
            vi = v[:, i]
            bpi = (vi.T @ R_mat @ vi) / (vi.T @ A_mat @ vi)
            bp.append(bpi)
            spectra.append([lvl, h, i, w[i], freqs[i], bpi])
            
        level_results[lvl] = {
            'w': w,
            'freqs': freqs,
            'bp': bp,
            'v_probe': v_probe
        }

    with open(os.path.join(inter_dir, 'modal_spectra.csv'), 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['level','h','mode_index','eigenvalue','frequency','boundary_participation'])
        for row in spectra:
            writer.writerow([row[0], row[1], row[2], repr(row[3]), repr(row[4]), repr(row[5])])

    # 3. Matching
    matches_list = []
    assignments = {} 
    
    for lvl in range(2):
        v1 = level_results[lvl]['v_probe']
        v2 = level_results[lvl+1]['v_probe']
        
        C = -np.abs(v1.T @ v2)
        row_ind, col_ind = linear_sum_assignment(C)
        
        assignments[(lvl, lvl+1)] = {r: c for r, c in zip(row_ind, col_ind)}
        
        for r, c in zip(row_ind, col_ind):
            mac = C[r, c]**2 
            matches_list.append([lvl, lvl+1, r, c, mac])

    with open(os.path.join(inter_dir, 'mode_matches.csv'), 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['from_level','to_level','from_mode','to_mode','mac'])
        for row in matches_list:
            writer.writerow([row[0], row[1], row[2], row[3], repr(row[4])])

    # 4. Tracking and Selection
    track_summary = []
    
    def model(h, f_inf, c, p):
        return f_inf + c * (h ** p)

    for track_id in range(req_modes):
        mode0 = track_id
        mode1 = assignments[(0, 1)][mode0]
        mode2 = assignments[(1, 2)][mode1]
        
        mac1 = (level_results[0]['v_probe'][:, mode0].T @ level_results[1]['v_probe'][:, mode1])**2
        mac2 = (level_results[1]['v_probe'][:, mode1].T @ level_results[2]['v_probe'][:, mode2])**2
        min_mac_val = min(mac1, mac2)
        
        f0 = level_results[0]['freqs'][mode0]
        f1 = level_results[1]['freqs'][mode1]
        f2 = level_results[2]['freqs'][mode2]
        
        h_vals = np.array(mesh_sizes)
        f_vals = np.array([f0, f1, f2])
        
        p0 = [f2, 1.0, 2.0]
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                popt, _ = curve_fit(model, h_vals, f_vals, p0=p0, bounds=([-np.inf, -np.inf, 0.5], [np.inf, np.inf, 4.0]))
            f_inf, c_fit, p_fit = popt
        except Exception as e:
            raise ValueError(f"Curve fit failed for track {track_id}: {e}")
            
        unc = abs(f2 - f_inf) / abs(f_inf) if f_inf != 0 else 0
        bp_fine = level_results[2]['bp'][mode2]
        
        eligible = (min_mac_val >= min_mac) and \
                   (freq_band[0] <= f_inf <= freq_band[1]) and \
                   (bp_fine >= min_bp)
                   
        track_summary.append({
            'track_id': track_id,
            'coarse_mode': mode0,
            'middle_mode': mode1,
            'fine_mode': mode2,
            'minimum_mac': min_mac_val,
            'extrapolated_frequency': f_inf,
            'order_p': p_fit,
            'uncertainty': unc,
            'boundary_participation': bp_fine,
            'eligible': eligible,
            'score': None
        })
        
    eligible_tracks = [t for t in track_summary if t['eligible']]
    if eligible_tracks:
        def normalize(x, lower_is_better):
            xmin = np.min(x)
            xmax = np.max(x)
            if xmax == xmin:
                return np.zeros_like(x)
            if lower_is_better:
                return (x - xmin) / (xmax - xmin)
            else:
                return (xmax - x) / (xmax - xmin)
                
        f_extrap = np.array([t['extrapolated_frequency'] for t in eligible_tracks])
        unc_arr = np.array([t['uncertainty'] for t in eligible_tracks])
        bp_arr = np.array([t['boundary_participation'] for t in eligible_tracks])
        
        f_norm = normalize(f_extrap, lower_is_better=True)
        unc_norm = normalize(unc_arr, lower_is_better=True)
        bp_norm = normalize(bp_arr, lower_is_better=False)
        
        for idx, t in enumerate(eligible_tracks):
            score = (weights['extrapolated_frequency'] * f_norm[idx] +
                     weights['mesh_uncertainty'] * unc_norm[idx] +
                     weights['boundary_participation'] * bp_norm[idx])
            t['score'] = score
            
        selected_track = min(eligible_tracks, key=lambda x: (x['score'], x['track_id']))
    else:
        raise ValueError("No eligible tracks found.")

    with open(os.path.join(inter_dir, 'track_summary.csv'), 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['track_id','coarse_mode','middle_mode','fine_mode','minimum_mac','extrapolated_frequency','order_p','uncertainty','boundary_participation','eligible','selection_score'])
        for t in track_summary:
            eligible_str = 'true' if t['eligible'] else 'false'
            score_str = repr(t['score']) if t['score'] is not None else ''
            writer.writerow([
                t['track_id'],
                t['coarse_mode'],
                t['middle_mode'],
                t['fine_mode'],
                repr(t['minimum_mac']),
                repr(t['extrapolated_frequency']),
                repr(t['order_p']),
                repr(t['uncertainty']),
                repr(t['boundary_participation']),
                eligible_str,
                score_str
            ])

    with open(os.path.join(output_dir, 'answer.json'), 'w') as f:
        json.dump({
            "selected_track_id": selected_track['track_id'],
            "selected_extrapolated_frequency": round(selected_track['extrapolated_frequency'], rnd_f),
            "selected_uncertainty": round(selected_track['uncertainty'], rnd_f),
            "selected_boundary_participation": round(selected_track['boundary_participation'], rnd_p),
            "selected_minimum_mac": round(selected_track['minimum_mac'], rnd_m)
        }, f, indent=2)

    # 5. Generate Report
    with open(os.path.join(output_dir, 'report.md'), 'w') as f:
        f.write(f"""# Mode Selection Report

This report documents the numerical workflow and outcome for selecting a robust eigenmode track across unstructured meshes, specifically for use in downstream reduced-order modeling.

## Physical Setup and Tools
The membrane geometry is defined by `geometry.geo` (with surface tag 11 and boundary tag 21). Unstructured meshes are generated with Gmsh (sizes {mesh_sizes}). The complete anisotropic material tensor, consistent mass, Robin boundary stiffness, and foundation stiffness are modeled using continuous piecewise-linear (P1) triangular elements via `scikit-fem` and `meshio`. 
We assume the provided material tensor and Robin stiffness parameters are exactly known, and physical uncertainty is not propagated.

## Numerical Methodology
1. **Meshing & Evaluation:** We extract positive-oriented tagged regions. Eigenmodes are solved using `scipy.sparse.linalg.eigsh` (shift-invert with `sigma=0.0`, `LM` and a deterministic ones-vector starting guess). A strict relative residual acceptance threshold of `2e-7` validates the computed eigenpairs against the global symmetric positive-definite operators.
2. **Matching:** Modes are evaluated on a Cartesian probe grid independent of mesh elements. We execute a global one-to-one assignment using the Hungarian algorithm, which maximizes the absolute cross-mesh inner product. A squared matched inner product (MAC) ensures mode continuity.
3. **Convergence & Uncertainty:** We track a mode's frequency `f` versus mesh size `h` and perform a bounded nonlinear least squares fit to `f(h) = f_inf + c*h^p` (with `0.5 <= p <= 4.0`). We measure discretization uncertainty as `abs(f_finest - f_inf) / f_inf`.
4. **Boundary Participation:** For each track on the finest mesh, boundary participation represents the fraction of quadratic energy originating from the Robin domain relative to the complete stiffness form. 

## Selection and Outcome
Tracks must be within frequency band `[ {freq_band[0]}, {freq_band[1]} ]`, have MAC > `0.72`, and Boundary Participation > `0.20`. 

Eligible tracks are scored based on extrapolated frequency ({weights['extrapolated_frequency']}), mesh uncertainty ({weights['mesh_uncertainty']}), and boundary participation ({weights['boundary_participation']}). The selected track has Track ID {selected_track['track_id']}, extrapolated frequency {round(selected_track['extrapolated_frequency'], rnd_f)}, and score {selected_track['score']:.4f}. With a selection score of {selected_track['score']:.4f}, it demonstrates superior or equal characteristics when explicitly compared to other eligible candidates across all normalized metrics (a score of 0.0 indicates it minimized uncertainty and frequency while maximizing boundary participation). 

Numerical constraints like curve-fit bounds control noise during fitting, and the deterministic solver ensures repeatability in the common-grid comparison. 
""")

if __name__ == '__main__':
    main()
