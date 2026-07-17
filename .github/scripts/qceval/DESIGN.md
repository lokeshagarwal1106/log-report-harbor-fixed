# qceval QC system: design and modification guide

A handoff reference for the QC system that powers the **Auto QC** workflow. It explains how
the engine is built, how to change or extend it, and how the GitHub Actions wiring works
(including how to split it into separate per-phase workflow files).

---

## 1. Mental model

Two pieces, deliberately separated:

- **`qceval/`** is a project-agnostic engine. It knows nothing about SciCode. It discovers
  checks, decides which apply, runs them by phase, and aggregates the result into a verdict.
- **`projects/scicode/`** is the plug-in that holds the actual SciCode checks, the LLM judge
  prompts, the tunable values (manifest), and a few project hooks (adapter).

A **check** is just a small Python function decorated with `@layer`. The engine runs whatever
functions are registered. To add or change QC behavior you write or edit a layer; you do not
touch the engine.

Two design rules the layers follow:

1. **Schema validation is delegated, not skipped.** The layers themselves do not re-implement
   schema checks for `task.toml` / `rubric.json`. That job belongs to the authoring validator
   (`scripts/validate_task.py`), which qceval runs as a single blocking layer,
   `skill_validator` — a FAIL there becomes a critical check, so the gate still enforces it.
   Don't add a second, parallel schema check to a layer; extend the validator.
2. **No ad hoc text scanning.** A layer answers a question exactly or not at all. Decidable
   things — a file exists, a count, a JSON enum value, an AST fact about shipped Python — are
   checked here. Semantic questions about prose ("is this harness boilerplate?", "does the
   prompt demand a follow-up analysis?") are NOT: a keyword/regex scan cannot decide them at
   100% precision, and every one that was tried here rejected correct tasks on phrasing.
   Those belong to an LLM judge with a declared dimension. This is the same rule `graders.md`
   imposes on task authors ("avoid grading soundness through keyword greps"); it applies to QC
   itself.

---

## 2. Repo layout

```
.github/
  workflows/
    auto-qc.yml            # the QC workflow (detect -> static/llm/docker -> report)
    eval-baseline.yml      # downstream: runs harbor; chains off "Auto QC"
    qc-aggregate.yml       # owns the sticky PR comment (re-renders after the above)
    # post-qc.yml.disabled, rubric-pipeline.yml.disabled — see "The post stage" below
  scripts/qceval/
    pyproject.toml         # deps: openai, anthropic, pillow (poetry, no-root)
    qceval/                # the ENGINE (project-agnostic)
      registry.py          #   @layer decorator + the registry
      engine.py            #   discover -> filter -> run by phase -> collect
      context.py           #   Context, TaskBundle, RunGrid (typed, lazy file access)
      result.py            #   LayerResult, CheckResult, verdicts, check()/checks()/skip()
      report.py            #   aggregate(results) -> gate decision, to_json/to_markdown
      helpers.py           #   llm_judge(): prompt + dimensions -> verdict
      config/manifest.py   #   Manifest dataclass + loader
      services/            #   llm.py, docker.py, harness.py (real backends)
      cli.py, __main__.py  #   `python -m qceval run|post|corpus|list`
    projects/scicode/
      manifest.toml        # the tunable knobs (see section 6)
      adapter.py           # project hooks (classify_source_type, mutate_solution)
      layers/              # THE CHECKS (one module per group)
        static.py          #   file/leak/env/solution static checks
        scicode_checks.py  #   scicode environment check
        llm_judges.py      #   LLM judge layers
        execution.py       #   docker + harness layers (build, oracle, determinism)
        post.py            #   post-Harbor run-grid checks
        corpus.py          #   cross-task checks
      prompts/             # LLM prompts (instruction/, verifier/, novelty.md; reviewer sourcing/)
```

The full per-layer catalog (what each check does, what it catches, why) lives in
`scicode-qc-layer-reference.md` in the QC working repo (not vendored here).

---

## 3. Core concepts

### Layers and the `@layer` decorator

```python
from qceval import Context, LayerResult, check, checks, skip
from qceval.registry import layer

@layer(phase="static", blocking=True)
def my_check(ctx: Context) -> LayerResult:
    t = ctx.task
    ok = t.exists("instruction.md")
    return check("instruction_present", ok, critical=True,
                 fix="add instruction.md")
```

`@layer` parameters:

- `phase` (required): one of `static`, `llm`, `docker`, `harness`, `post`, `corpus`.
  The phase determines two things automatically:
  - **stage**: static/llm/docker/harness -> `pre`; post -> `post`; corpus -> `corpus`.
  - **required capability**: `llm` needs an LLM service, `docker` needs Docker, `harness`
    needs the harness. If the capability is absent the layer is reported `SKIPPED`.
- `blocking` (default `True`): a blocking failure gates delivery; an advisory layer
  (`blocking=False`) only surfaces.
- `task_types` (optional set): restrict the layer to tasks of those types. Other types are
  reported not-applicable / `SKIPPED`. This is how the per-type checks dispatch.
- `requires` (optional): override the capability set in the rare case a layer needs
  something its phase does not imply.

A layer function takes a `Context` and returns a `LayerResult`. It must never raise; the
engine wraps each call and turns an exception into an `ERROR` verdict.

### Building a result

Use the helpers in `result.py`, do not construct verdicts by hand:

- `check(name, passed, *, critical=False, detail="", fix="")` -> single-check result.
- `checks([CheckResult, ...], notes="")` -> multi-check result.
- `ok(name, detail)` / `fail(name, fix=..., critical=..., detail=...)` -> build CheckResults.
- `skip(reason)` -> the layer does not apply here.
- `error(message)` -> a contract failure (not a content judgment).

### Verdict aggregation

`compute_verdict(checks)`:
- any **critical** check failed -> `REJECT`
- all checks passed -> `APPROVE`
- otherwise -> `NEEDS_REVIEW`
- no checks -> `ERROR`

`report.aggregate(results)` rolls the per-layer verdicts into one gate decision. **Advisory
layers are excluded from the gate** (they go into a separate advisory list). The run's
top-level verdict is the worst blocking verdict. CLI exit code is `0` only when `APPROVE`.

**An empty result set is `ERROR`, not `APPROVE`.** If no layer ran at all, nothing was
verified, and calling that a pass is how a misconfigured invocation turns into a green check:
`qceval run --phase post` selects no phases (`run` is the *pre* stage), the engine returns
`[]`, and the job would otherwise exit 0 having checked nothing. Layers that ran and reported
`SKIPPED` (a docker layer with no daemon, a per-type layer for another task type) still
aggregate to `APPROVE` — that is deliberate and unchanged.

### Context: typed, lazy, defensive file access

Layers never touch raw paths. They use:

- `ctx.task` (`TaskBundle`) in the pre stage: `.instruction`, `.toml`, `.task_type`,
  `.dockerfile`, `.rubric`, `.data_dir` (resolves `environment/data/`), `.data_inventory()`,
  `.files(*globs)`, `.has_dir(glob)`, `.text(rel)`, `.json(rel)`, `.exists(rel)`,
  `.dockerfile_copies()`, `.copies_into(prefix)`, `.matches(name, globs)`.
- `ctx.runs` (`RunGrid`) in the post stage: `.cells()` -> `RunCell(task, model, run, path)`.
- `ctx.corpus` (list of `TaskBundle`) in the corpus stage.
- `ctx.prompt(rel)` loads a file from `projects/<name>/prompts/`.
- `ctx.manifest` is the loaded manifest; `ctx.adapter` is the project adapter.

A missing or malformed file degrades to `None`/empty rather than raising.

### LLM judges

LLM layers are thin wrappers over `helpers.llm_judge`:

```python
return llm_judge(
    ctx,
    prompt=ctx.prompt("instruction/default.md"),
    targets={"instruction": ctx.task.instruction, "data_inventory": ctx.task.data_inventory()},
    dimensions=["scientific_framing", "internal_consistency", ...],   # see llm_judges.py
    critical={"scientific_framing", "internal_consistency"},
    pass_at=7,
)
```

The judge prompt must return JSON scoring exactly the declared `dimensions` (1 to 10). Every
dimension also returns an exhaustive `findings` array: one independently actionable defect per
entry, with a stable source anchor, evidence, impact, and fix. The service runs N samples
(default 3, `QCEVAL_LLM_SAMPLES`) and takes a **consensus with quorum**: the score is the median
per dimension and its summary rationale comes from a sample that actually scored near that
median, never an outlier's. Findings are aggregated separately: they are unioned across every
sample that scored the dimension and conservatively deduplicated by their stable source anchor.
Similar defects at distinct locations remain distinct findings. Support counts show how many
samples independently reported each item. Partial findings without a stable ID or enough
location-plus-defect identity remain separate rather than risking a false merge.

Findings are evidence attached to the consensus score. They never alter pass/fail, criticality,
the contested calculation, or the gate verdict. Findings attached to unanimously passing,
complete dimensions are rendered as non-blocking advisory items as well as retained in the JSON
artifact. A mixed pass/fail sample set is itself a disagreement and therefore NEEDS_REVIEW,
independently of whether its median clears the bar. Legacy
judge responses that omit the structured array retain distinct failing-sample rationales as
fallback findings, so upgrading the output contract cannot silently lose the behavior it replaces.
Likewise, a valid finding attached to an unusable score is retained as evidence, but an
evidence-only response does not vote, but it remains a physical quorum gap and therefore
stays in the denominator used to set the score quorum.

Scoring rules, all of which exist to stop judge noise from destroying a good task:

- A dimension APPROVEs only when **every scored sample** clears `pass_at` and every physical
  sample scored that dimension. A split such as `[5, 10, 10]` or `[5, 5, 10]` is contested and
  becomes `NEEDS_REVIEW`, regardless of which side has the median.
- A physical sample that omits or malforms the dimension score remains a quorum gap. Even when
  the remaining scores establish a median, the incomplete result becomes `NEEDS_REVIEW` rather
  than APPROVE or REJECT.
- A complete dimension whose samples all score below `pass_at` **fails**.
- A **critical** dimension REJECTs only when it scores **`pass_at - 2` or lower** — a clear
  defect. Exactly one point below the bar is treated as **borderline**: the 3-sample median
  measurably flaps by a point run-to-run, so it downgrades to a non-critical fail
  (`NEEDS_REVIEW`, a human call) rather than an auto-REJECT.
- A dimension the judge did **not** score (absent, unusable value, or no quorum) does **NOT**
  fail closed. Judge noncompliance is not evidence the task is defective, so it can never
  REJECT: it is surfaced as a non-critical failure (`NEEDS_REVIEW`) so a human looks. For the
  same reason an unparseable score ("8/10", "PASS", "N/A") becomes `None`, not `1` — coercing
  it to the floor once turned a formatting slip into a silent REJECT on a critical dimension.
- If the judge returns **none** of the declared dimensions, the layer returns `ERROR`
  (prompt/dimension drift), not a content rejection.

Model selection (`services/llm.py`): `--model` or `QCEVAL_LLM_MODEL`, default `gpt-5.6-terra`.
A name starting with `claude` uses Anthropic, otherwise OpenAI. Keys come from the
environment (CI injects `OPENAI_API_KEY`); a local `.env` is auto-loaded if present.

---

## 4. Execution flow

`python -m qceval run --project scicode --task <dir> --phase static`:

1. **CLI** (`cli.py`) loads the project: manifest, adapter, optional `enabled.toml` allow-list.
2. **Compose layers**: `registry.discover(manifest.layer_modules)` imports the project's layer
   modules, which registers their `@layer` functions.
3. **Services**: builds `LlmService` / `DockerService` / `HarnessService` only if available and
   not disabled by `--no-llm` / `--no-docker` / `--no-harness`.
4. **Context** is constructed for the stage (task / runs / corpus).
5. **`engine.run`** iterates phases in order, filters layers by stage, `--only`, `enabled.toml`,
   applicability (capability + `task_types`), and runs the survivors. static/llm/post/corpus
   phases run in parallel threads; docker/harness run serially (they share an image cache).
6. **`report.aggregate`** -> gate decision -> `--json` or markdown to stdout; exit code reflects
   the verdict.

Running parts independently (this is what makes splitting workflows easy):

- **by stage**: `qceval run` (pre), `qceval post`, `qceval corpus`
- **by phase**: `--phase static` (or several: `--phase static llm`)
- **by capability**: `--no-llm`, `--no-docker`, `--no-harness`
- **by name**: `--only oracle_bidirectional determinism`
- **by allow-list**: `projects/scicode/enabled.toml` with `enabled = ["layer_a", ...]`

---

## 5. How to modify

### Add a new static check
Add a function to the relevant module under `projects/scicode/layers/` (e.g. `static.py`),
decorate it with `@layer(phase="static")`, return via `check`/`checks`. It auto-registers
on import. No engine change.

### Add a per-task-type check
Scope any layer with `task_types`:

```python
@layer(phase="static", blocking=True, task_types={"code_generation"})
def code_generation_extra(ctx: Context) -> LayerResult:
    ...
```

It runs only for that type and is `SKIPPED` for the rest. Before adding one, check it is
not already a presence/enum/count fact validate_task.py enforces (skill_validator re-runs
that in CI) or a semantic question an LLM judge already owns — the old tasktype.py module
was deleted because every check in it was one of those.

### Add or change an LLM judge
1. Drop a prompt at `projects/scicode/prompts/<area>/<name>.md` that returns the dimension JSON.
2. Add a layer in `llm_judges.py` calling `llm_judge(...)` with matching `dimensions`.
Keep the prompt's dimension ids and the layer's `dimensions` list in sync (mismatch -> `ERROR`).

### Change a policy value (no code)
Edit `projects/scicode/manifest.toml`. Common knobs in section 6. Examples: add a reviewer-only
file to `secret_files`, change `calibration_band`, add a `base_images` entry.

### Add a whole new project (e.g. a different benchmark)
Create `projects/<name>/` with `manifest.toml` (set `layer_modules = ["projects.<name>.layers"]`),
an `adapter.py` if you need hooks, a `layers/` package, and `prompts/`. Run with
`--project <name>`. The engine is unchanged.

### Adapter hooks (`adapter.py`)
Optional project hooks the engine calls if present:
- `classify_source_type(task) -> str` identifies the anchor type for novelty checks and the
  optional reviewer-only `sourcing/<type>.md` helper.
- `mutate_solution(task_dir) -> Path` builds the degraded no-op variant for the bidirectional
  oracle (must score <= broken_max_reward, default 0.3; the golden bar is >= 0.9).

---

## 6. Manifest knobs (`projects/scicode/manifest.toml`)

| Key | Used by | Meaning |
|-----|---------|---------|
| `layer_modules` | engine | modules to import so their layers register |
| `secret_files` | answer_leak_scan | globs that must never reach the agent |
| `mount_paths` | leak/mount/docker layers | container paths for data/results/tests/solution |
| `base_images` (extra) | scicode_environment | allowlisted Dockerfile bases |
| `golden_min_reward` / `broken_max_reward` (extra) | oracle_bidirectional | the golden must score >= 0.9; a no-op solution <= 0.3 |
| `attribution_terms` | provenance_scrub | harness author tells to flag. Only tokens that CANNOT occur in science prose: a generic word flags a legitimate task (`terminus` is a Harbor agent name *and* ordinary biology/geoscience vocabulary — "the amino terminus", "glacier terminus" — so it was removed). |
| `calibration_band` | calibration_band | one-sided ceiling on mean reward (e.g. [_, 0.5]); a task is a keeper if any model's mean is below the upper bound, rejected as too easy only when every model is at/above it. Lower bound unused (no too-hard floor). |
| `target_models`, `eval_run_subdirs`, `runs_per_cell` | post stage | expected run grid shape |
| `canonical_test_sh` | oracle | a test.sh to inject before running the verifier |

`_KNOWN` manifest fields are derived from the dataclass; anything else in the TOML lands in
`manifest.extra` (that is where `base_images`, `build_archs`, `golden_min_reward`,
`broken_max_reward` live).

**Removed as dead** — declared but read by nothing. Do not re-add one without a layer that
consumes it:

- `tolerance` — the `determinism` layer deliberately does **not** use the loose grading
  tolerance. A deterministic `solve.py` reproduces `answer.json` bit-for-bit, so it compares at
  a near-exact `1e-9` relative tolerance (`execution._DETERMINISM_TOL`) that only absorbs BLAS
  float non-associativity. Setting this key changed nothing.
- `agent_timeout_sec` — passed to `post.classify()` and never referenced. The stored cell
  records no run duration (`meta.json` has a store timestamp, not elapsed time), so a budget
  cannot be applied; timeouts are detected from the logs.
- `rubric_taxonomy`, `task_types` — rubric categories are enforced by `validate_task.py` (which
  carries its own `ALLOWED_CATEGORIES`), and per-type dispatch uses the `task_types={...}`
  argument on each `@layer`, not a manifest list.
- `require_anthropic_in_image` — a text scan passed on a Dockerfile that merely *mentioned* the
  package in a comment, which is the exact failure it existed to prevent. Importability is a
  runtime property and is proved at runtime: `oracle_bidirectional` runs `llm_judge.py` inside
  the image and reads the verifier's `setup_errors`.

---

## 7. The GitHub Actions wiring (`auto-qc.yml`)

One workflow, named **Auto QC**, with these jobs:

- **detect-task**: on a `tasks/**` PR (or `workflow_dispatch` with `task_path`), picks the
  changed task directory and exposes it as an output.
- **static**: `poetry install`, then `qceval run --phase static`. No secrets.
- **llm**: assumes the AWS role, pulls `code-envs-llm-api-keys` from Secrets Manager, sets
  `OPENAI_API_KEY`, then `qceval run --phase llm`.
- **docker**: `qceval run --phase docker` (the runner has Docker).
- **report**: downloads the three phase JSON artifacts, aggregates the top-level verdict
  into the run summary, and **exits 1 on a blocking verdict** (REJECT/ERROR). This is the
  gate; NEEDS_REVIEW is advisory. The sticky PR comment is owned by `qc-aggregate.yml`,
  which re-renders after Auto QC and Eval Baseline complete (folding in eval rewards from
  the PR head). The former Rubric Pipeline is disabled and is not part of this chain.

Each phase job is `continue-on-error: true` (so one phase failing does not cancel the others);
`report` is the single gate.

Triggers: `pull_request_target` on `tasks/**` (excluding only `_template`), plus
`workflow_dispatch`. Secrets: `AWS_ROLE_ARN` and the `code-envs-llm-api-keys` secret.
Bot commits under a task's `eval/` directory therefore rerun Auto QC; immutable PR-head
checks keep those reruns tied to the current revision.

The workflow keeps the name **"Auto QC"** on purpose: `eval-baseline.yml` triggers on
`workflow_run: workflows: ["Auto QC"]`. So the live chain is **Auto QC -> Eval Baseline**, with
`qc-aggregate.yml` re-rendering the sticky comment after each. If you rename the workflow,
update `eval-baseline.yml`'s `workflow_run.workflows` list to match.

### Standalone post-stage execution is disabled; aggregate calibration is live

`rubric-pipeline.yml` and `post-qc.yml` are both `.disabled`, so no workflow invokes the
`qceval post` subcommand or its `calibration_band` layer. Difficulty calibration still runs
in CI: `qc-aggregate.yml` calls `render_report.py`, which reads the committed eval matrix,
classifies the task, and makes an incomplete, crashed, or above-ceiling matrix a blocking
ERROR/REJECT in the canonical gate.

`post-qc.yml` was disabled because its invocation was a no-op: it ran
`qceval run --task <dir> --phase post`, but `run` is the **pre** stage (`cli.py` hardcodes
`stage="pre"`), so the phase filter intersected to nothing, zero layers executed, and the job
reported APPROVE and exited 0 while claiming to quarantine bad runs. (`aggregate([])` now
returns ERROR, so that class of misconfiguration fails loudly instead.)

To re-enable the standalone layer as well, use its own subcommand **and a run grid**, not a
task dir:

```sh
python -m qceval post --project scicode --runs <evals_root>
```

`qceval run` does not accept `--runs`, and with `ctx.runs` unset every post layer SKIPs with
"no run grid" — so fixing the `--phase` flag alone is not enough.

---

## 8. Splitting into separate per-phase workflow files

Because the engine runs any phase independently, splitting is mostly copy-and-trim. Two ways:

### Option A: one file per phase (simplest)
Create `static-qc.yml`, `llm-qc.yml`, `docker-qc.yml`. Each is a trimmed copy of `auto-qc.yml`
that keeps `detect-task` plus its single phase job, and runs the matching command:

```yaml
# static-qc.yml (sketch)
name: Static QC
on:
  pull_request_target: { paths: ['tasks/**', '!tasks/_template/**'] }
jobs:
  detect-task: { ... same selector as auto-qc.yml ... }
  static:
    needs: detect-task
    if: needs.detect-task.outputs.has_task == 'true'
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.11' }
      - uses: snok/install-poetry@v1
      - run: poetry install --no-interaction --no-root
        working-directory: .github/scripts/qceval
      - run: poetry run python -m qceval run --project scicode
               --task "$GITHUB_WORKSPACE/${{ needs.detect-task.outputs.task }}"
               --phase static --no-llm --no-docker --no-harness
        working-directory: .github/scripts/qceval
```

`llm-qc.yml` adds the AWS-role + Secrets Manager steps and runs `--phase llm`. `docker-qc.yml`
runs `--phase docker`. Each file becomes its own PR check, so reviewers see static/llm/docker
status separately.

Trade-off: you lose the single pass/fail gate (the sticky comment already lives in qc-aggregate.yml, which would keep working). If you
want them back, keep a small `report` workflow that triggers on `workflow_run` of the three
phase workflows and aggregates their artifacts.

### Option B: one reusable workflow, three callers (less duplication)
Factor the phase job into a reusable workflow and call it three times:

```yaml
# _qc-phase.yml  (reusable)
on:
  workflow_call:
    inputs:
      task:    { required: true, type: string }
      phase:   { required: true, type: string }   # static | llm | docker
      needs_llm_key: { default: false, type: boolean }
jobs:
  run:
    runs-on: blacksmith-2vcpu-ubuntu-2404
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.11' }
      - uses: snok/install-poetry@v1
      - run: poetry install --no-interaction --no-root
        working-directory: .github/scripts/qceval
      # (conditionally add the AWS + secrets steps when needs_llm_key)
      - run: poetry run python -m qceval run --project scicode
               --task "$GITHUB_WORKSPACE/${{ inputs.task }}" --phase ${{ inputs.phase }} --json > /tmp/${{ inputs.phase }}.json
        working-directory: .github/scripts/qceval
      - uses: actions/upload-artifact@v4
        with: { name: qceval-${{ inputs.phase }}, path: /tmp/${{ inputs.phase }}.json }
```

Then `auto-qc.yml` (or per-phase callers) invokes it with `uses: ./.github/workflows/_qc-phase.yml`
and the right `phase`. This keeps one definition for the install/run boilerplate.

### What stays the same regardless of how you split
- The **commands** are identical: `qceval run --project scicode --task <dir> --phase <p>`.
- The **gate**: aggregate the phase JSON top-level `verdict` fields; fail on `REJECT`/`ERROR`.
- The **chain**: whichever workflow is the QC entrypoint must be the one
  `eval-baseline.yml` keys its `workflow_run` on (by name). If you split into three, point
  Eval Baseline at the aggregator/report workflow instead, so it only runs after all phases.

---

## 9. Local testing

```sh
# from .github/scripts (uses the justfile)
just --justfile .github/scripts/justfile qc bao_distance_scale static
just --justfile .github/scripts/justfile qc bao_distance_scale llm     # needs OPENAI_API_KEY in .env

# or directly
cd .github/scripts/qceval
poetry install --no-root
poetry run python -m qceval run --project scicode --task ../../../tasks/<task> --phase static
poetry run python -m qceval list --project scicode   # list every registered layer
```

The phase commands print a markdown gate report, or clean JSON with `--json`.

---

## 10. Gotchas and limits

- **Docker phase needs a daemon.** Without one (local sandbox) the docker layers report
  `SKIPPED` rather than failing. The CI runner has Docker, so they run there.
- **`pull_request_target` runs the workflow from the default branch.** A new or edited
  workflow only executes once it is on `main`; you cannot see it run on the PR that adds it.
- **LLM cost vs stability.** Default is 3-sample consensus. `QCEVAL_LLM_SAMPLES=1` is cheaper
  but noisier; use the default in CI.
- **Generator-owned files.** No layer *re-implements* `task.toml` / `rubric.json` schema
  checks — but they ARE enforced: the `skill_validator` layer shells out to the authoring
  validator (`scripts/validate_task.py`) and turns each FAIL into a critical check. Extend the
  validator rather than adding a second, parallel schema check to a layer.
- **No ad hoc text scanning.** A layer answers a question exactly or not at all. Don't add a
  regex/keyword scan over `instruction.md` to decide a semantic question — it cannot be right
  100% of the time, and every one that was tried rejected correct tasks on phrasing (the
  follow-up scan missed "recommend additional analyses…"; the API scan flagged a docs URL in a
  comment; `terminus` flagged "the amino terminus"). Put it to an LLM judge with a declared
  dimension instead.
- **Data location.** SciCode data is read from `environment/data/` (the canonical location);
  a mirrored top-level `data/` may exist for compatibility but is not what the checks read.
- **Prompt/dimension drift.** If you change a judge prompt, keep its returned dimension ids
  equal to the layer's `dimensions` list, or the layer returns `ERROR`.
