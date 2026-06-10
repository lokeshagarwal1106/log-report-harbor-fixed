# scicode project (qceval plug-in)

QC for Agentic SciCode (sci-agent-260), built on the `qceval` engine. The engine is
project-agnostic; this folder is the entire SciCode-specific surface. Spec:
`../../../scicode-qc-implementation.md`.

```
manifest.toml   project values (layer_modules, 5 categories, 7 task types, band 0.35-0.65,
                tolerance 0.05, secret_files, target_models, eval_run_subdirs=[""])
adapter.py      classify_source_type, mutate_solution (oracle broken direction), deliverable_spec
layers/         the project's QC checks (the engine runs these):
                  static, llm_judges, execution, post, corpus + scicode_checks (tasktype_policy,
                  scicode_environment). Registered via layers/__init__.py.
prompts/        instruction/<type>.md, verifier/<type>.md, sourcing/<type>.md (7 types, 4 sources)
```

## Run
```bash
cd qc_final/qc_engine
# pre-Harbor on a task dir
python -m qceval run    --project scicode --task ../tasks/765__data_driven_variational_basis_learning
# post-Harbor on the eval grid
python -m qceval post   --project scicode --runs <evals_root>
# corpus-wide across all task defs
python -m qceval corpus --project scicode --tasks-root <tasks_root>
```
Add `--no-llm` / `--no-docker` / `--no-harness` to skip capabilities you don't have; those
layers report SKIPPED rather than failing. Real runs need ANTHROPIC_API_KEY (llm), a docker
daemon (build/oracle/determinism), and Harbor (refusal probe).

## Running
- pre stage: `python -m qceval run --project scicode --task tasks/<task> --phase static|llm|docker`
- post stage: `python -m qceval post --project scicode --runs <runs_root>`
- corpus stage: `python -m qceval corpus --project scicode --tasks-root tasks`

CI wires these in `.github/workflows/auto-qc.yml` (the static, llm, and docker phases run per
changed task; an aggregate job gates the PR on blocking failures).
