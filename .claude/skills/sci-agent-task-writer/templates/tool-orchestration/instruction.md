<!-- Agent-facing instruction, authored directly (instruction.md is no longer
generated; you write this file). Keep the Execution mode and File-writing
preamble blockquote intact verbatim. Delete every other HTML comment before
submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no pseudocode that gives away the solution, no leaked answers.
Difficulty must come from choosing tools, sequencing calls, and setting
handoff parameters correctly, not from a single lookup. -->

# {{TASK_TITLE}}

> **Execution mode:** Run this task end-to-end autonomously. Do not stop to
> ask for confirmation, do not print a draft for the user to run manually,
> and do not propose plans without executing them. Write all final artifacts
> to `/home/agent/results/`. Your turn ends only when every deliverable in
> the Deliverables section is on disk.
>
> **File-writing convention:** Write files directly from Python or via a
> single-step file write. Do not build files with chained `bash echo`
> appends or shell heredocs; quoting and escaping in those patterns is
> fragile and frequently produces broken files.

## Scientific objective

<!-- State the scientific question and why NO single tool answers it: name
the load-bearing handoffs where one tool's output becomes another's input.
Example: an accession from a search API must resolve to a structured record,
which must then be normalized before a downstream analysis tool can run.
If tool choice, order, or parameters do not affect correctness, this is the
wrong task type. -->

## Tool access

You call every tool through ordinary Python (`requests`, official client
libraries), not benchmark-specific MCPs.

- Endpoints / clients:
  <!-- One bullet per tool: base URL or client class, and the exact library
  version it was cached against. -->
- Library versions:

<!-- List the pre-vetted APIs you rely on. Approved without review: NCBI
E-utilities, UniProt REST, PDB FTP/API, Materials Project (API key), PubChem
PUG REST, Semantic Scholar. Anything else must be flagged in #scicode-faq
before you submit. -->

Cached API fixtures for offline grading live under `/home/agent/data/`. Each
fixture uses the same schema as the live response, so the workflow runs
end to end with no network. Prefer the fixture; fall back to live only when a
fixture is absent, and record that you did.

<!-- COMMENT: The live API must NEVER be the only grading path. Every graded
value must be reproducible from a cached fixture with the identical schema. -->

## Workflow stages

<!-- Describe at least 3 meaningful stages (or a genuinely load-bearing
2-tool loop). For each stage say what it consumes and what it must produce
for the next stage, NOT a full prose solution. -->

- Stage 1:
- Stage 2:
- Stage 3:

State explicitly what must pass between stages: the identifier, record, or
table that stage N hands to stage N+1.

## Parameters & handoffs

<!-- Specify every parameter that affects correctness. Do NOT withhold
schemas or units the agent needs to run the tools: withholding them makes the
task guesswork, not orchestration. -->

- Units:
- Record / response schemas at each handoff:
- Identifier formats and how IDs map between tools:
- Pagination / batching rules:
- Tool and database versions that change results:

## Validation requirements

Validate at intermediate AND final stages. You cannot submit only final
numbers.

- Intermediate checks: validate each handoff record against its expected
  schema before passing it downstream.
- Final checks:
- Required intermediate artifacts: write proof that each stage ran to
  `results/intermediate/` (fetched records, normalized tables, per-stage
  logs).

<!-- COMMENT: one API call with no meaningful parameters is too shallow for
this type. If a single call yields the answer, pick Code Generation or
End-to-end Analysis instead. -->

## Deliverables

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `code/` | Reproducible orchestration rerunnable from the inputs and fixtures |
| `intermediate/` | Artifacts proving each key handoff occurred (fetched records, normalized tables, per-stage logs) |
| `answer.json` | Workflow metadata plus the final scientific results |
| `report.md` | Tool choices, sequence, parameters, validation, results, limitations |
| `{{FIGURE_FILES}}` | Optional QC plots or handoff audits from workflow outputs <!-- delete this row if no figures are required --> |

`answer.json` must follow this schema:

<!-- Put the task-specific scientific answer in primary_results with concrete
numeric keys. Keep the controlled vocabularies for role, workflow_status, and
fallback_status. -->

```json
{
  "workflow_status": "completed|partial|failed",
  "tools_used": [ { "name": "string", "version": "string|null",
    "role": "input_fetch|preprocess|analysis|postprocess|validation|visualization",
    "fallback_used": false } ],
  "workflow_steps": [ { "step_id": "S1", "tool": "string", "inputs": ["string"],
    "outputs": ["string"], "key_parameters": {}, "validation": "string" } ],
  "primary_results": {},
  "intermediate_checks": {},
  "quality_controls": {},
  "fallback_status": "none|live_api|local_fallback|mixed",
  "limitations": ["string"]
}
```

`report.md` requirements:

- Sections: Why orchestration is needed, Tool selection, Stage sequence,
  Parameters, Intermediate validation, Results, Limitations
- Minimum {{MIN_WORDS}} words <!-- set a floor appropriate to the task -->
- Justify tool choices and the parameters set at each handoff.

Self-check before submitting:

- [ ] Every workflow stage ran and left an artifact in `results/intermediate/`
- [ ] Each handoff record was validated against its expected schema before use downstream
- [ ] Any live-API fallback is recorded in `answer.json` under `fallback_status`
- [ ] `results/answer.json` parses, follows the schema, and contains the final scientific results
- [ ] The orchestration in `results/code/` reruns from the fixtures with no network
