<!-- Agent-facing instruction, authored directly. Delete all HTML comments before submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no pseudocode that gives away the solution, no leaked answers.
Difficulty must come from choosing tools, sequencing calls, and setting
handoff parameters correctly, not from a single lookup. -->

# {{TASK_TITLE}}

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
| `answer.json` | Difficult final scientific result only |
| `report.md` | Evidence-grounded orchestration, validation, results, and limitations |
| `{{FIGURE_FILES}}` | Up to 3 optional QC plots or handoff audits from workflow outputs <!-- delete this row if no figures are required --> |

`answer.json` must follow this schema:

```json
{
  "primary_result": {}
}
```

The report must make the executed orchestration, scientifically consequential choices,
handoff validation, results, and limitations inspectable. Organize it as needed.

Self-check before submitting:

- [ ] Every workflow stage ran and left an artifact in `results/intermediate/`
- [ ] Each handoff record was validated against its expected schema before use downstream
- [ ] `results/answer.json` parses, follows the schema, and contains the final scientific results
- [ ] The orchestration in `results/code/` reruns offline from `/home/agent/data/`
