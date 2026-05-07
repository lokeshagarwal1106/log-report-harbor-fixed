# Source Dataset: Fixed Synthetic Mock Catalogs

This task uses fixed synthetic mock catalogs generated in 2026 specifically for
this Agentic SciCode task. The task is expert-designed rather than derived from
an official SDSS/BOSS catalog, Kaggle competition, public benchmark, or external
dataset landing page.

Synthetic dataset release date: 2026-04-25.

All data needed to solve and grade the task are committed in this task
directory. The source landing page for this expert-designed dataset is this
task directory: `source_dataset.md` documents provenance,
`data/data_dictionary.md` documents the schema, and `browsing_sources.md`
documents the scientific calibration anchors. No external dataset download is
needed.

## Calibration anchors

This is not a competition dataset and therefore has no Kaggle/OpenML-style
leaderboard. Difficulty and realism are instead anchored to public BAO analysis
literature. The mock target values were chosen to be scientifically plausible
for configuration-space galaxy-clustering analyses: the injected acoustic-scale
feature is near `105 h^-1 Mpc`, the expected distance-scale parameter is close
to `alpha_bao = 1`, and the workflow mirrors published SDSS/BOSS-style BAO
measurements that fit a smooth broadband model plus an acoustic feature.
Representative public anchors include Eisenstein et al. (2005), Anderson et al.
(2014), Alam et al. (2017), and DESI Collaboration et al. (2024). These papers
are not sources for the synthetic rows; they provide prior scientific baselines
for the analysis shape, scale of the BAO feature, and expected reporting
standards.

Canonical agent-visible inputs are committed under `environment/data/` and mirrored under `data/` for compatibility with the local Harbor task template.

## Files

- `galaxy_catalog.csv` — 9,030 rows, with 9,000 valid rows after deterministic cuts.
- `random_catalog.csv` — 30,024 rows, with 30,000 valid rows after deterministic cuts.
- `survey_regions.csv` — 16 rectangular jackknife regions.
- `fiducial_cosmology.json` — fixed flat Lambda-CDM parameters.
- `data_dictionary.md` — schema, units, and validation notes.

For column-level details, use `data/data_dictionary.md`. For scientific rationale and references, use `browsing_sources.md`.
