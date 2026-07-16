<!-- Agent-facing instruction, authored directly (instruction.md is no longer
generated; you write this file). Keep the standard Execution mode and
File-writing preamble blockquote. Delete every other HTML comment before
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
Example: a local catalog lookup must resolve an accession to a structured record,
which must then be normalized before a downstream analysis tool can run.
If tool choice, order, or parameters do not affect correctness, this is the
wrong task type. -->

## Tool access

Invoke every tool through its normal installed local interface—a Python API or
CLI—not through benchmark-specific MCPs.

- Installed tools and interfaces:
  <!-- One bullet per tool: executable or import path, invocation form, and
  exact installed version. -->

<!-- List every tool the workflow drives: what it is, its version, and how it is
invoked. Every one must be installed in environment/Dockerfile. -->

Every input the workflow needs is under `/home/agent/data/`, and every tool is
installed in the image. The workflow runs end to end with no network.

<!-- COMMENT: Tools are LOCAL. No task may depend on the network: solve.py is
regenerated with networking disabled, and a live source cannot be graded fairly
(the agent could fetch data that has drifted from the golden's, and be punished
for a correct answer). Vendor every input into environment/data/ and install
every tool in the Dockerfile. -->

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
- Required intermediate artifacts: write content-bearing handoff and
  reproducibility artifacts to `results/intermediate/` (fetched records,
  normalized tables, validation outputs, per-stage logs). These artifacts
  document the workflow's data flow; they are not proof that a tool call ran.

<!-- COMMENT: one tool call with no meaningful parameters is too shallow for
this type. If a single call yields the answer, pick Code Generation or
End-to-end Analysis instead. -->

## Deliverables

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `code/` | Reproducible orchestration, rerunnable offline from `/home/agent/data/` |
| `intermediate/` | Content-bearing handoff and reproducibility artifacts (fetched records, normalized tables, validation outputs, per-stage logs); these document data flow rather than prove tool execution |
| `answer.json` | Workflow metadata plus the final scientific results |
| `report.md` | Tool choices, sequence, parameters, validation, results, limitations |
| `{{FIGURE_FILES}}` | Optional QC plots or handoff audits from workflow outputs <!-- delete this row if no figures are required --> |

`answer.json` must follow this schema:

<!-- Put the task-specific scientific answer in primary_results with concrete
numeric keys. Keep the controlled vocabularies for role and workflow_status. -->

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
  "limitations": ["string"]
}
```

`report.md` requirements:

- Sections: Why orchestration is needed, Tool selection, Stage sequence,
  Parameters, Intermediate validation, Results, Limitations
- Justify tool choices and the parameters set at each handoff.

Self-check before submitting:

- [ ] Every workflow stage ran and left an artifact in `results/intermediate/`
- [ ] Each handoff record was validated against its expected schema before use downstream
- [ ] `results/answer.json` parses, follows the schema, and contains the final scientific results
- [ ] The orchestration in `results/code/` reruns offline from `/home/agent/data/`
