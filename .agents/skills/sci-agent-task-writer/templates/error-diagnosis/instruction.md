<!-- Agent-facing instruction, authored directly (instruction.md is no longer
generated; you write this file). Keep the Execution mode and File-writing
preamble blockquote intact verbatim. Delete every other HTML comment before
submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no pseudocode that gives away the solution, no leaked answers.
NEVER reveal the root cause. Never say "the bug is in file X" when X is the
answer. Never permit deleting tests, hardcoding outputs, or replacing the
project with a clean upstream copy. Difficulty must come from the science. -->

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

## Scientific context

<!-- What the project is supposed to compute and why correctness matters
scientifically: what downstream conclusions the wrong results would corrupt.
If literature retrieval is part of the difficulty, point at the literature
without naming the paper. -->

## Symptom

<!-- Describe ONLY what is observably wrong: a value that violates a physical
invariant, results that disagree with a known reference, outputs that change
when they should not. Phrase it as a symptom ("indices are inconsistent",
"total energy drifts"), never as a diagnosis ("function X is reversed").
The bug may not crash; silently wrong science is a valid symptom. -->

## Reproduction

The broken project is at `/home/agent/data/broken_project/`.

Reproduce the symptom with:

```
{{REPRODUCTION_COMMAND}}
```

<!-- Exact command, runnable repeatedly with identical results. State what
the agent should observe when it runs (the symptomatic output), not why. -->

## Diagnostic scope

<!-- Which parts of the project are in scope for the investigation, framed
broadly enough that the scope does not name the answer. Listing a whole
package or pipeline stage is fine; naming the single buggy module is not. -->

## Allowed fixes

- Apply a minimal patch to the existing code. Do not rewrite modules that are
  not implicated by the root cause.
- Keep all existing tests intact. Do not delete, skip, or weaken them.
- The fix must address the underlying defect so it generalizes beyond the
  reproduction case above, not just make the visible command produce the
  expected output.
- Do not hardcode expected values and do not replace project files with
  copies from an upstream repository.

## Deliverables

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `code/` | The patched copy of the project (or a minimal diff plus instructions to apply it) |
| `report.md` | Diagnosis: Symptom, Investigation, Root cause, Patch, Verification, Scientific impact |
| `answer.json` | Structured audit trail of the diagnosis and fix |
| `validation/` | Logs showing the broken-state and fixed-state runs <!-- delete this row if not required for this task --> |

`answer.json` must follow this schema:

<!-- Keep the controlled vocabulary for bug_type. Fill string fields with the
actual diagnosis; do not leave placeholders in the submission. -->

```json
{
  "bug_file": "string",
  "bug_location": "string",
  "root_cause_summary": "string",
  "affected_functions": ["string"],
  "bug_type": "indexing|orientation|unit_conversion|statistical_formula|parser|sparse_access|numerical_stability|data_alignment|other",
  "symptom_reproduced": true,
  "broken_reproduction_command": "string",
  "patch_summary": "string",
  "changed_files": ["string"],
  "visible_tests_before": "pass|fail|mixed|not_run",
  "visible_tests_after": "pass|fail|mixed|not_run",
  "hidden_generalization_claim": "string",
  "scientific_impact": "string",
  "fixed": true
}
```

`report.md` requirements:

- Sections: Symptom, Investigation, Root cause, Patch, Verification, Scientific impact
- Minimum {{MIN_WORDS}} words <!-- set a floor appropriate to the task -->
- Explain what was ruled out during the investigation and why the fix
  generalizes beyond the visible reproduction case.

Self-check before submitting:

- [ ] The reproduction command was run before and after the patch, and the symptom is gone
- [ ] The patch is minimal and no existing tests were deleted, skipped, or weakened
- [ ] The patched project in `results/code/` runs end to end
- [ ] `results/answer.json` parses and follows the schema above
- [ ] `results/report.md` explains the root cause and its scientific impact
