# scicode project (qceval plug-in)

QC for Agentic SciCode (sci-agent-260), built on the `qceval` engine. The engine is
project-agnostic; this folder is the entire SciCode-specific surface.

```
manifest.toml   project values (layer_modules, 5 categories, 7 task types, one-sided ceiling 0.5,
                tolerance 0.05, secret_files, target_models, eval_run_subdirs=[""])
adapter.py      classify_source_type, mutate_solution (oracle broken direction)
layers/         the project's QC checks (the engine runs these):
                  static, llm_judges, execution, post, corpus, scicode_checks
                  (including per-task-type contracts). Registered via layers/__init__.py.
prompts/        instruction/default.md (19-dim rubric), verifier/default.md (12 dimensions,
                A-M excluding G),
                novelty.md, verifier_source/default.md, and reviewer-only
                sourcing/<type>.md prompts
```

## Running
- pre stage: `python -m qceval run --project scicode --task tasks/<task> --phase static|llm|docker`
- post stage: `python -m qceval post --project scicode --runs <runs_root>`
- corpus stage: `python -m qceval corpus --project scicode --tasks-root tasks`

CI wires these in `.github/workflows/auto-qc.yml` (the static, llm, and docker phases run per
changed task; an aggregate job gates the PR on blocking failures).
