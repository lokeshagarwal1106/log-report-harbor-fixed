<!-- Agent-facing instruction, authored directly (instruction.md is no longer
generated; you write this file). Keep the Execution mode and File-writing
preamble blockquote intact verbatim. Delete every other HTML comment before
submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no pseudocode that gives away the solution, no leaked answers.
Difficulty must come from the science. -->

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

## Background

<!-- The scientific implementation target and its bounded source context:
what the method does and why it matters. If literature retrieval is part of
the difficulty, point at the literature without naming the paper. -->

## Implementation requirements

Implement the method as an importable Python module at `results/code/<module>.py`.

Public API:

- `function_name(arg1: type, arg2: type) -> return_type`

<!-- One bullet per public function. Names must be exact: hidden tests import
the agent's code by these names. -->

Behavioral contract:

- Units:
- Input shapes and dtypes:
- Output tolerances:
- Invalid input behavior: <!-- raise ValueError? return NaN? Be exact. -->
- Random seed: <!-- if applicable; results must be reproducible -->
- Allowed libraries:

## Reference example

<!-- One worked input/output example the agent can check against. The
held-out cases in tests/check_programmatic.py must use different inputs than
shown here. -->

## Validation requirements

Write self-tests under `results/tests/` covering normal, boundary, and edge
cases, and run them before submitting.

## Deliverables

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `code/{{MODULE_NAME}}.py` | The implementation module exposing the exact public API above |
| `tests/test_{{MODULE_NAME}}.py` | Your self-tests covering normal, boundary, and edge cases |
| `report.md` | Short explanation of what you built and how you tested it |
| `answer.json` | Compact structured summary of outputs; backup evidence, not a substitute for working code |

`answer.json` must follow this schema:

<!-- Replace the placeholder keys and values with the task-specific entry
points, metrics, and invariants. Keep it compact: the grader runs the code;
answer.json is a receipt, not the product. -->

```json
{
  "status": "completed",
  "implementation": {
    "module_path": "results/code/{{MODULE_NAME}}.py",
    "entry_points": [
      { "name": "{{FUNCTION_NAME}}",
        "signature": "{{FUNCTION_NAME}}(arg1, arg2, ...) -> output_type" }
    ],
    "dependencies": ["numpy"],
    "random_seed": {{SEED_OR_NULL}}
  },
  "validation": {
    "self_tests_passed": true,
    "tolerances": { "absolute": 1e-08, "relative": 1e-06 },
    "reference_cases": [
      { "case_id": "reference_case_1",
        "inputs_summary": {},
        "outputs": { "{{PRIMARY_METRIC}}": 0.0 },
        "max_abs_error": 0.0 }
    ],
    "invariants_checked": [
      { "name": "{{INVARIANT_NAME}}", "max_violation": 0.0 }
    ]
  },
  "artifacts": { "tests": ["results/tests/test_{{MODULE_NAME}}.py"], "figures": [] }
}
```

`report.md` requirements:

- Sections: {{REPORT_SECTIONS}} <!-- e.g. Implementation, Source mapping, Validation, Assumptions, Limitations -->
- Minimum {{MIN_WORDS}} words <!-- set a floor appropriate to the task -->
- State what was implemented, how it maps to the source, what was tested,
  and what assumptions were made.

Self-check before submitting:

- [ ] `results/code/{{MODULE_NAME}}.py` imports cleanly and exposes the exact public API
- [ ] Self-tests under `results/tests/` run and pass
- [ ] The reference example reproduces within the stated tolerances
- [ ] `results/answer.json` parses and follows the schema above
- [ ] `results/report.md` covers all required sections
