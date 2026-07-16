---
name: sci-agent-task-writer
description: Scaffold, write, and run schema or pre-flight validation for Sci Agent tasks. Use when starting a new task, scaffolding a task directory, filling task metadata or labels, completing a first draft, or writing any of the 7 task types - Code Generation, End-to-end Analysis, Error Diagnosis, Hypothesis Validation, Literature Synthesis, Result Interpretation, Tool Orchestration. Triggers include "new task", "scaffold a task", "task template", "start my scicode task", and "validate my task". For a post-authoring audit of grader coverage, fairness, false positives, or false negatives, use sci-agent-grader-auditor instead.
---

# SciCode Task Writer

Scaffolds a complete task directory from per-type templates and fills in the metadata. The project instructions document remains the source of truth for rules; this skill encodes its file layout, per-type requirements, and quality gates so a writer starts from a correct skeleton instead of a blank directory.

## Step 1 — Collect metadata

Gather these values; ask the writer only for what is not already known from the conversation or the repo:

| Placeholder | Meaning | Example |
| --- | --- | --- |
| `{{TASK_NAME}}` | Directory name, snake_case, matches the Studio claim | `spectral_deconvolution` |
| `{{TASK_TITLE}}` | Human-readable title | Spectral Deconvolution of Overlapping Peaks |
| `{{TASK_TYPE}}` | One of the 7 types, exactly as claimed in Studio | Code Generation |
| `{{DOMAIN_CODE}}` / `{{DOMAIN_NAME}}` | SCI label from the claim | `SCI-03` / Chemistry |
| `{{DATE}}` | Today's date, absolute | 2026-07-08 |
| `{{SOURCE_TITLE}}` / `{{SOURCE_AUTHORS}}` / `{{SOURCE_URL}}` / `{{SOURCE_DATE}}` / `{{SOURCE_LICENSE}}` | Primary source identity for `README.md` | arXiv URL, CC-BY 4.0 |

The 12 domains and their SCI codes (the writer names the domain; look up the code here):

| Code | Domain | Scope |
| --- | --- | --- |
| SCI-01 | Bioinformatics | Sequence analysis, genomics, protein structure prediction |
| SCI-02 | Scientific Computation | Solving scientific problems with algorithms and code |
| SCI-03 | Chemistry | Molecular-level computation using chemical databases and toolchains |
| SCI-04 | Materials Science | Crystal structure analysis, property prediction, synthesis pathways |
| SCI-05 | Data Science | Data cleaning, feature engineering, model building |
| SCI-06 | Physics Simulation | Numerical computation, equation solving, experimental design |
| SCI-07 | Literature Research | Literature retrieval, review generation, knowledge extraction |
| SCI-08 | Biology Expansion | Genetics, Neuroscience, Computational Biology |
| SCI-09 | Physics Expansion | Quantum Physics, Astrophysics, Condensed Matter |
| SCI-10 | CS Expansion | AI & ML, Algorithms |
| SCI-11 | Mathematics | Topology, Combinatorics, Number Theory |
| SCI-12 | Engineering | Mechanical, Electrical, Aerospace |

Domain and task type are fixed at claim time in Studio and recorded in `task.toml` automatically. They cannot be changed here — if the planned task does not match the claim, stop and tell the writer to resolve that in Studio first.

Check source eligibility before scaffolding: license must be CC0 or CC-BY (no other CC variant); primary paper published after 2025-08-31 (supporting papers after 2025-03-31); datasets 2020 or later, closed competitions ≥ 12 months.

Use this source-to-task-type mapping when selecting the source:

| Source type | Best for |
| --- | --- |
| Published papers (arXiv or journal; DOAJ recommended) | Code Generation, Literature Synthesis, and Hypothesis Validation derived from a single paper's method |
| Kaggle competitions or datasets | End-to-end Analysis, Result Interpretation, and tasks focused on data science or feature engineering |
| Open-source projects (GitHub) | Tool Orchestration, Error Diagnosis for broken pipelines, and Code Generation tied to real-world libraries |
| Expert-designed scenarios | Hypothesis Validation, including experimental-design tasks and domain-specific niches not covered by public papers or datasets |

## Step 2 — Confirm the task type fits

| The hard part is... | Type |
| --- | --- |
| Writing reusable scientific code against a stable API | Code Generation |
| Raw/semi-raw data → full pipeline → conclusions | End-to-end Analysis |
| Finding and minimally fixing an injected bug | Error Diagnosis |
| Designing and running a test of a provided claim | Hypothesis Validation |
| Integrating 3–10 papers with cross-source reasoning | Literature Synthesis |
| Explaining what existing results mean | Result Interpretation |
| Chaining 3+ local tools where order and parameters matter | Tool Orchestration |

If the writer's idea fits a different type than they claimed, say so now — reviewers reject type mismatches and the type cannot be relabeled.

Once the type is settled, **read `reference/task-types/<type>.md` in full before scaffolding or writing anything**. It is the complete specification for that type: required files, prompt requirements, answer.json shape, rubric focus, rejection reasons, and the pre-submit checklist. Answer the writer's questions about the type from that file, not from memory.

## Step 3 — Scaffold the directory

1. Copy `templates/_common/` into `tasks/{{TASK_NAME}}/`.
2. Copy the matching `templates/<type>/` over it (type dirs: `code-generation`, `end-to-end-analysis`, `error-diagnosis`, `hypothesis-validation`, `literature-synthesis`, `result-interpretation`, `tool-orchestration`).
3. For Literature Synthesis only, delete the common `tests/check_programmatic.py` after the overlay; that type is judge-only and the validator rejects the copied deterministic-grader stub.
4. Replace every `{{...}}` placeholder in every copied file. Use the Step 1 values for
   metadata, then replace each `{{SOURCE_LOCATION}}` occurrence separately with the exact local
   corpus location supporting that one rubric criterion, such as
   `2601.22337.pdf, Section 2, Eq. (3)`. Do not globally give multiple criteria one locator;
   `{{SOURCE_URL}}` is README provenance and is never a rubric `source` value.
5. Create the type's required extra content:

| Type | Extra requirements |
| --- | --- |
| Code Generation | Held-out `HIDDEN_CASES` in `tests/check_programmatic.py` (required); `environment/data/` only if the task reads input files |
| End-to-end Analysis | `environment/data/` required (raw or semi-raw inputs, schema documented in the prompt) |
| Error Diagnosis | Held-out `HIDDEN_CASES` in `tests/check_programmatic.py` (required); `environment/data/broken_project/` — fork upstream at a known-good commit, inject the bug |
| Hypothesis Validation | `solution/design.md` (template provided); `environment/data/` required; 1–3 evidence figures required |
| Literature Synthesis | `environment/data/` holds the 3–10 source PDFs; synthesis figures required; rubric is 20–30 items |
| Result Interpretation | `environment/data/` holds the precomputed result artifacts plus data dictionary |
| Tool Orchestration | Tools are LOCAL: every one installed in `environment/Dockerfile`, every input in `environment/data/`. No live APIs — nothing may depend on the network |

Nothing is generated: `instruction.md`, `task.toml`, and `README.md` are authored directly from the templates. The only files never hand-edited are `solution/answer.json` (written by solve.py) and `evals/` (written by the QC runs). Domain and task type in `task.toml [metadata]` come from the Studio claim and must not be changed.

**`environment/data/` is the agent's input and is agent-visible.** Nothing in it may leak the answer, the root cause, or construction notes; watch filenames and metadata too. Reviewer-only content belongs in `README.md`, `tests/`, and `solution/`. Harbor does not mount task files: data reaches the agent only through the image, so make sure `environment/Dockerfile` contains the exact `COPY data/ /home/agent/data/` instruction whenever the task ships data.

## Step 4 — Fill task.toml

Fill in `task.toml` from the template (the approved rich schema; keep exactly its section set and add no others):

- `[metadata]` — task_id, domain, domain_name, task_type exactly as claimed, and `tags` with at least one label from each of the five taxonomies (COG, TOOL, DATA, INT, TSK); two or three per taxonomy is typical. Propose labels from what the task actually tests, then confirm. Respect the per-label domain restrictions in `reference/labels.md`.
- `[task].description` / `[input_data]` — one-sentence task and input summaries; list each input file under `files` with name, size_mb, format, description. `data_path` stays `/home/agent/data/`.
- `[expected_output.schema]` — answer_json_keys, code_files, figures, and artifact_files. `artifact_files` is the exact allowlist for supplemental top-level generated data in a recognized table, array, database, or scientific/domain format; unknown suffixes, source, compiled files, documents, and images are rejected. All four lists must match the Deliverables section of instruction.md. Report structure is defined only in the agent-visible instruction; the rubric may grade only that exposed structure, and task.toml never declares it. Put at least one readable source/script/notebook under `code/` (text data/config may accompany it but cannot replace it), PNGs under `figures/`, and all prose in `report.md`.
- `[eval_config]` — weights are 0.30/0.70, except Literature Synthesis at 0.0/1.0 because it is judge-only. Leave `judge_model` and `rubric_file = "tests/rubric.json"` as templated. For non-Literature tasks, numeric tolerances live as named constants in tests/check_programmatic.py and must match the instruction's tolerance language.
- `[reference_solution]` — solve.py, answer.json, and figure paths.

## Step 5 — Write the content, in this order

1. **`instruction.md`** — the agent-facing prompt, authored directly. Keep the standard **Execution mode** preamble, write the scientific body (outcome-based, self-contained, all inputs/paths/units/schemas named, no leaked answer or root cause), and fill the **Deliverables** section (required-files table, answer.json schema, report requirements). The template's HTML comments are authoring guidance: delete every one before submitting.

   **Give the inputs, not the method.** Name every path, parameter, threshold, grid size and schema key the agent needs — those are inputs, and withholding them is unfairness, not difficulty. But the *method* is what the mounted source is for: the estimator, the fitting procedure, the combination rule, the tie-break, the equation's form. Write those into the prompt and the paper becomes decorative — the agent finishes without opening it, and any Source Grounding weight grades nothing. "Run a Mann-Whitney U test at α=0.05" leaks the method; "test whether the two distributions differ significantly" states the goal and leaves the method where it belongs. A required `answer.json` key named after the mechanism leaks just as hard as the prose. When a task has no readable mounted source (a dataset- or scenario-derived task), the method has nowhere else to come from and the prompt must specify it — that is not a leak.
2. **`solution/solve.py`** + **`solution/solve.sh`** — the deterministic oracle (seeded, no wall clock, **no network**) and its runner. QC runs `solve.py` with networking disabled, twice, and compares the two `answer.json` outputs, so a network call fails the determinism gate. **Every task is offline: tools are installed in `environment/Dockerfile`, inputs live in `environment/data/`, and nothing — golden, grader, or agent workflow — may depend on a live service.** A live source cannot be graded fairly: the agent's container can reach the internet, so it could fetch data that has drifted from the golden's, then be marked wrong for a correct answer. Copy `solve.sh` from the template unchanged; it self-locates and passes the output dir, so never hard-code a path to `solve.py`. `solve.py` writes `answer.json` and every artifact INTO the results dir given as `argv[1]` (default the solution dir), in the exact layout the graders read: `figures/*.png` and `code/*.py` in those subdirs, not at the top level. The committed `solution/` must hold that same layout, because QC mounts `solution/` as the results dir. **Populate it by running `solve.sh` inside the task image, not on your host** (`reference/local-testing.md` has the exact `docker build` / `docker run` invocation): QC regenerates the golden in that image and compares it to the committed `answer.json` at a near-exact tolerance (1e-9 relative, sized to absorb BLAS float non-associativity and nothing else), so an answer produced against your host's BLAS/numpy can diverge from the image's and fail the determinism gate even though solve.py is perfectly deterministic. The golden must clear the QC gate of reward >= 0.9. For most types reward is 0.30 x programmatic + 0.70 x judge; Literature Synthesis is judge-only and reward equals the rubric judge score. For Hypothesis Validation, write `solution/design.md` before treating results as evidence.
3. **`solution/report.md`** — the golden write-up, following the type's section skeleton. Written against the source with author-year citations.
4. **`tests/rubric.json`** — written **after** the golden solution. Read `reference/rubric-writing.md` in full before writing it: 15–25 binary weighted criteria (20–30 for Literature Synthesis; the floor is a hard check, the ceiling advisory), ≥3 of the 5 categories, integer weights 1–5 and varied, ≥1 negative criterion, no duplication of deterministic checks. Every criterion declares a non-empty `grader_inputs` list naming all attached result artifacts needed to decide it; this routes a missing or invalid artifact to only the dependent criteria while the full denominator stays fixed. The golden report must score above 90% on it, preferably 100%.
5. **`README.md`** — the task record: source identity, eligibility, construction provenance (for Error Diagnosis: upstream repo, commit, injected bug), plus the type's reviewer notes (the reasoning a reviewer needs to grade against, per the "Reviewer notes" section of `reference/task-types/<type>.md`; explains why the golden decisions follow from the source, without restating solution/report.md). Reviewer-facing; never enters the agent image.

   **Listing a mounted paper here is a promise about the prompt.** A mounted source is not provenance — it is where the agent is supposed to get the method. The prompt gives the *inputs* (paths, parameters, thresholds, schemas); the source gives the *method* (the estimator, the combination rule, the convention, the equation). So **whatever you mount a paper to contribute must not also be written into `instruction.md`.** State the contribution per source (`Role` / `Unique insight` / `Necessity` in the template) — it is the fastest way to catch yourself: write "unique insight: probability-weighted top-k combination", then find you have spelled that combination out as a numbered step in the prompt, and you have transcribed the paper into the task. The paper is then decorative, browsing is fictional, and every Source Grounding rubric point is unearnable by reading and unloseable by not reading. QC checks the prompt against the sources you declare (instruction SC12), and a task that fully specifies its method next to mounted papers it does not need will be flagged.
6. **`environment/Dockerfile`** — keep the canonical **single-stage** template and add only packages the task needs; multi-stage Dockerfiles are rejected. Everything solve.py and the expected agent workflow import must install in that one runtime stage. Keep the template's `FROM` line: QC rejects any external `FROM` image whose repository is not on the allowlist (`base_images` in qceval's `projects/scicode/manifest.toml`; currently `python:3.11-slim`). The same stage must directly install the `anthropic` Python package with pip or `uv pip` because `tests/llm_judge.py` runs there—an OS package, comment, or install in a discarded stage does not count. If the task ships data, keep the exact `COPY data/ /home/agent/data/` line.
7. **`tests/` graders** — read `reference/graders.md` before writing them. `check_programmatic.py` is bespoke per task (Literature Synthesis ships no task-specific programmatic grader and is judge-only; there is no `check_structural.py` for any type) and **must be fair**: golden values baked from solve.py (never hand-typed), tolerances matching the prompt, outcome-based (any scientifically valid approach passes), no hidden expectations, degenerate output scores 0 without crashing. Use explicit positive relative weights for distinct deterministic components and normalize by their total; the primary scientific answer/result/API behavior must carry more total programmatic weight than secondary diagnostics or consistency checks. Unequal additive shares are valid linear weights, not caps: a failed component loses exactly its declared share. Never conditionally limit or overwrite the total with score caps, forced zeroes, early returns, multiplicative penalties, or post-hoc overrides. For Code Generation and Error Diagnosis, `check_programmatic.py` must carry held-out `HIDDEN_CASES` whose inputs differ from every example in the prompt, with expected values from running solve.py. `llm_judge.py` is the canonical project judge copied byte-identical (never edited, no local fallbacks); you author only `judge_config.json`, whose exact required manifest drives shared deterministic preflight. Preflight records failures and uses the rubric's `grader_inputs` dependencies to force only affected criteria to FAIL; it never imposes a nonlinear cap on unrelated scientific work.
8. **Post-authoring grader audit** — once the prompt, schema, golden, and all graders exist, hand the completed task to `$sci-agent-grader-auditor`. That separate skill reconstructs coverage, tests both error directions, and repairs cross-grader defects without bloating the authoring workflow.

Shipped prose must carry no model/AI-attribution markers: QC scans every `.md` file plus `task.toml` (not vendored code or data) for attribution tells and flags hits as an advisory finding. Legitimate model names in eval config keys (`judge_model`) are excluded; what it catches is authoring-tool provenance left in the task record or reports.

## Step 6 — Verify before Ready for Review

First run the validation script; it must exit 0 before anything else is worth checking:

```
python3 scripts/validate_task.py tasks/{{TASK_NAME}}
```

It checks required files per task type, the closed `tests/` interface, declared input/golden directory contents, Python compilation, JSON parsing, rubric and labels schema, the single-stage Dockerfile's Anthropic install and exact data COPY, and leftover template placeholders (reads the type from task.toml, or pass `--type`; `--json` for machine-readable output). Fix every FAIL; treat WARNs as review comments.

Then run the pre-submit checklist at the end of `reference/task-types/<type>.md`, then the gates:

- solve.py runs deterministically and the golden clears the QC gate: reward >= 0.9. For most types this is 0.30 x programmatic + 0.70 x judge, with the programmatic component at full marks; Literature Synthesis is 1.0 x judge.
- Golden report scores > 90% on the rubric; a degenerate submission scores ≤ 30%. The
  deterministic judge preflight records a missing or invalid required result and forces only
  criteria routed to it by `grader_inputs` to FAIL, including for Literature Synthesis; rubric
  weight must discriminate scientific quality rather than repeat that file-manifest check.
- Auto QC (qceval) verdict has no blocking REJECT/ERROR.
- Calibration: 1× per model over the 3-model matrix (codex/gpt-5.4, gemini-cli/google/gemini-3.1-pro-preview, claude-code/claude-sonnet-4-6). The task **passes** if any model *legitimately* scores **at or below 50%**, and **fails** (too easy) otherwise. There is no too-hard floor. A crashed, refused or timed-out run has no legitimate score, so it cannot earn a pass — re-run it to get one.

If calibration shows the task is too easy, reduce prompt leakage or strengthen the prompt-aligned scientific/retrieval burden and its load-bearing checks. Never tune rubric weights from which criteria the current models happened to pass or fail; weights reflect scientific significance, not calibration performance.

## Distribution note

Install `sci-agent-task-writer/` and `sci-agent-grader-auditor/` together in the
harness's skills directory: `.claude/skills/` (Claude Code) or `.agents/skills/`
(OpenAI Codex). The writer hands completed tasks to the auditor for the separate final
grader pass.
