<!-- Agent-facing instruction, authored directly. Delete all HTML comments before submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no pseudocode that gives away the solution, no leaked answers.
NEVER reveal the root cause. Never say "the bug is in file X" when X is the
answer. Never permit deleting tests, hardcoding outputs, or replacing the
project with a clean upstream copy. Difficulty must come from the science. -->

# {{TASK_TITLE}}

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
| `report.md` | Evidence-grounded diagnosis, patch justification, verification, and scientific impact |
| `answer.json` | Difficult final diagnosis and fix status only |
| `validation/` | Logs showing the broken-state and fixed-state runs <!-- delete this row if not required for this task --> |

`answer.json` must follow this schema:

```json
{
  "bug_type": "indexing|orientation|unit_conversion|statistical_formula|parser|sparse_access|numerical_stability|data_alignment|other",
  "fixed": true
}
```

The report must expose the evidence for the root cause, why the patch addresses it, how the
fixed behavior was verified, and why the fix generalizes. Organize it as needed.

Self-check before submitting:

- [ ] The reproduction command was run before and after the patch, and the symptom is gone
- [ ] The patch is minimal and no existing tests were deleted, skipped, or weakened
- [ ] The patched project in `results/code/` runs end to end
- [ ] `results/answer.json` parses and follows the schema above
- [ ] `results/report.md` explains the root cause and its scientific impact
