#!/usr/bin/env python3
# Regenerate figures and answer.json with PIL-only drawing and embedded metrics
import os, math, json
from PIL import Image, ImageDraw, ImageFont
import textwrap
os.makedirs('results/figures', exist_ok=True)
# Metrics (fill from papers)
emc_nubar_pcm = 330.5
emc_chi_pcm = 90.89
emc_rho_pcm = 92.54
emc_combined_analytic_pcm = 351.9
emc_combined_spherical_pcm = 431.2
quad_sum = math.sqrt(emc_nubar_pcm**2 + emc_chi_pcm**2 + emc_rho_pcm**2)
quad_discrepancy = quad_sum - emc_combined_analytic_pcm
vver_mean_shift_pcm = 29.21
vver_max_shift_pcm = 96.79
vver_speedup = 1.0/(1-0.425)
epr_speedup = 1.0/(1-0.1781)
exact_epp_error = 6.0
first_order_worst_error = 22015.0
plus7_speedup = 15.1
ratio_nd_to_shift = emc_combined_analytic_pcm / vver_mean_shift_pcm
ratio_exact_to_first = first_order_worst_error / exact_epp_error
# Save answer.json
papers = [
  {
    'paper_id': 'paper1',
    'authors_year': 'Biot, Ducru, Sobes, Lewis, Forget (2025)',
    'identifier': '10.1051/epjn/2025052',
    'error_budget': 'Epistemic nuclear-data variance on k_eff (ν, χ, ρ)',
    'mechanism': 'Embedded Monte Carlo (EMC) variance decomposition (Eq. 8)',
    'single_calc_or_efficiency': 'Single MC with M samples; subtract inner (aleatoric) variance; ~6–14× vs TMC',
    'degradation_regime': 'Large non-linear perturbations; tiny batches/parallel tallying issues',
    'headline_pcm': 'EMC combined 351.9 pcm; ν 330.5 pcm',
  },
  {
    'paper_id': 'paper2',
    'authors_year': 'Hashemi, Macián-Juan, Ohlerich (2026)',
    'identifier': '10.1038/s41598-026-35227-9',
    'error_budget': 'Representation-induced k_eff shift from ML-thinned library',
    'mechanism': '23-nuclide energy-grid/tabulation thinning in HDF5; baseline vs reduced',
    'single_calc_or_efficiency': 'Fewer lookups; wall time −42.5% (VVER), −17.81% (EPR)',
    'degradation_regime': 'Out-of-scope nuclides/spectra; slight persistent down-shift envelope <100 pcm',
    'headline_pcm': 'VVER |Δk_eff| mean 29.21 pcm; max 96.79 pcm',
  },
  {
    'paper_id': 'paper3',
    'authors_year': 'Jo, Lee (2026)',
    'identifier': '10.1051/epjn/2025068',
    'error_budget': 'Solver perturbation error in Δk_eff estimation',
    'mechanism': 'Exact perturbation with perturbed adjoint via PIFP (Eq. 7)',
    'single_calc_or_efficiency': 'Single unperturbed run covers 28 boron cases; 15.1× over DP',
    'degradation_regime': 'Not applicable if adjoint solved; 1st-order degrades for large Δ',
    'headline_pcm': 'EPP error 6 pcm at 5000 ppm; 1st-order up to 22015 pcm',
  }
]
computed_metrics = {
  'analytic_nubar_nd_uncertainty_pcm': emc_nubar_pcm,
  'analytic_combined_nd_uncertainty_pcm': emc_combined_analytic_pcm,
  'spherical_combined_nd_uncertainty_pcm': emc_combined_spherical_pcm,
  'combined_quadrature_sum_pcm': quad_sum,
  'combined_quadrature_discrepancy_pcm': quad_discrepancy,
  'vver_keff_library_shift_mean_pcm': vver_mean_shift_pcm,
  'vver_keff_library_shift_max_pcm': vver_max_shift_pcm,
  'vver_compression_speedup': vver_speedup,
  'epr_compression_speedup': epr_speedup,
  'plus7_boron_exact_pt_error_pcm': exact_epp_error,
  'plus7_boron_firstorder_error_pcm': first_order_worst_error,
  'plus7_boron_sweep_speedup': plus7_speedup,
  'nd_uncertainty_to_keff_shift_ratio': ratio_nd_to_shift,
  'exact_to_firstorder_perturbation_error_ratio': ratio_exact_to_first,
}
with open('results/answer.json','w') as f:
    json.dump({'papers': papers, 'computed_metrics': computed_metrics, 'evidence': {}}, f, indent=2)
# Draw methodology_comparison.png
W,H = 1920,1080
img = Image.new('RGB',(W,H),'white')
draw = ImageDraw.Draw(img)
try:
    font = ImageFont.truetype('DejaVuSans.ttf',28)
    font_b = ImageFont.truetype('DejaVuSans-Bold.ttf',32)
except:
    font = ImageFont.load_default(); font_b = font
cols = ['Paper','Error budget','Mechanism','Single-calc / efficiency','Degradation regime','Benchmark','Headline magnitude']
rows = [
  ['Biot et al. (2025)','Epistemic ND variance on k_eff (ν, χ, ρ)','EMC variance decomposition; Eq. (8)','Single MC; ~6–14× vs TMC','Large non-linear Δ; tiny batches/parallel pitfalls','Analytic infinite-medium; spherical Pu/U/H','ν=330.5 pcm; χ=90.89 pcm; ρ=92.54 pcm; Comb=351.9 pcm'],
  ['Hashemi et al. (2026)','Library-representation keff shift','ML-thinned 23-nuclide HDF5; baseline vs reduced','Wall time −42.5% (VVER), −17.81% (EPR)','Outside selected nuclides; small down-shift','EPR full core; VVER-1000 depletion (365 d)','Mean |Δk_eff| 29.21 pcm; Max 96.79 pcm'],
  ['Jo & Lee (2026)','Perturbation-solver error on Δk_eff','Exact PT via perturbed adjoint (PIFP); Eq. (7)','Single base run; 15.1× vs DP (28 boron cases)','N/A if adjoint solved; 1st-order degrades for large Δ','Godiva; PLUS7 assembly (boron/gadolinia)','EPP 6 pcm at 5000 ppm; 1st-order up to 22015 pcm']
]
col_w = [250, 290, 320, 360, 300, 240, 330]
left, top = 30, 90
# Title
draw.text((left, 30),'Methodology Comparison',font=font_b,fill='black')
# Header
y = top
for i,hdr in enumerate(cols):
    x0 = left + sum(col_w[:i])
    x1 = left + sum(col_w[:i+1]) - 8
    draw.rectangle([x0, y-40, x1, y], outline='black', width=2)
    draw.text((x0+8, y-36), hdr, font=font_b, fill='black')
# Rows
row_h = int((H - top - 40)/3)
for r, row in enumerate(rows):
    y0 = top + r*row_h + 5
    for i,cell in enumerate(row):
        x0 = left + sum(col_w[:i])
        x1 = left + sum(col_w[:i+1]) - 8
        y1 = y0 + row_h - 10
        draw.rectangle([x0, y0, x1, y1], outline='black', width=2)
        maxw = x1-x0-16
        wrap_w = max(15, int(maxw/12))
        lines = textwrap.wrap(cell, width=wrap_w)
        yy = y0 + 8
        for ln in lines:
            draw.text((x0+8, yy), ln, font=font, fill='black')
            yy += 30
img.save('results/figures/methodology_comparison.png')
# Draw error_budget_map.png
W,H = 1920,1080
img2 = Image.new('RGB',(W,H),'white')
d2 = ImageDraw.Draw(img2)
try:
    font2 = ImageFont.truetype('DejaVuSans.ttf',30)
    font2b = ImageFont.truetype('DejaVuSans-Bold.ttf',36)
except:
    font2 = ImageFont.load_default(); font2b = font2
# Title
d2.text((40,30),'Error Budget Map: What Each Method Quantifies and Contrasts', font=font2b, fill='black')
# Boxes
def box(x,y,w,h,label,body,outline=(0,0,0)):
    d2.rectangle([x,y,x+w,y+h], outline=outline, width=3)
    d2.text((x+10,y+8), label, font=font2b, fill='black')
    for i,ln in enumerate(textwrap.wrap(body, width=int((w-20)/12))):
        d2.text((x+10, y+60 + i*32), ln, font=font2, fill='black')
box(100,180,640,300,'Biot et al. (2025)','Epistemic ND uncertainty (random). EMC: ⟨Δ^2 Z⟩=⟨σ^2_{Ẑ}⟩−⟨Σ_Y⟩/N. Analytic combined 351.9 pcm; ν 330.5 pcm.',)
box(1180,180,640,300,'Hashemi et al. (2026)','Representation shift (deterministic bias). ML-thinned 23-nuclide HDF5 vs baseline. VVER mean |Δk_eff| 29.21 pcm; max 96.79 pcm.',)
box(650,560,620,320,'Jo & Lee (2026)','Perturbation-solver error (method). EPT via perturbed adjoint (PIFP). Error 6 pcm at 5000 ppm; 15.1× faster than DP; 1st-order up to 22015 pcm.',)
# Arrows/notes
d2.line([740,330,1180,330], fill=(0,0,0), width=3)
d2.polygon([1180,330,1160,320,1160,340], fill=(0,0,0))
d2.text((800,280),'Variance vs bias (not commensurate)', font=font2, fill='black')
d2.line([960,480,960,560], fill=(0,0,0), width=3)
d2.polygon([960,560,950,540,970,540], fill=(0,0,0))
d2.text((980,500),'Failure regimes contrast:\n• First-order breaks for large Δ\n• EPT remains accurate', font=font2, fill='black')
foot = 'Notes: Compare on common pcm scale only for k_eff. EMC contributions combine in quadrature if independent (Eq. 11). ML-thinned shift is a signed bias; use |Δk_eff| statistics.'
for i,ln in enumerate(textwrap.wrap(foot, width=120)):
    d2.text((40, 1000 + i*30), ln, font=font2, fill='black')
img2.save('results/figures/error_budget_map.png')
print('Generated figures and answer.json')
