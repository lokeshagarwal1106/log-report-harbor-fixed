<!-- Golden diagnosis report: the reference the rubric is written against.
Must score above 90% on tests/rubric.json, preferably 100%, so every rubric
criterion must be explicitly addressed here. Ground claims in the source with
author-year citations. Keep it short: the diagnostic path and why the fix is
correct, not a literature review. Delete all HTML comments when done. -->

# {{TASK_TITLE}}: golden diagnosis report

## Symptom

<!-- The observed wrong behavior, reproduced with the exact command from the
prompt, and the invariant or expectation it violates. -->

## Investigation

<!-- The diagnostic path: what was checked and ruled out, and what evidence
narrowed the search to the defect. -->

## Root Cause

<!-- The actual defect and the causal chain from defect to symptom, with the
correct science it violates, cited author-year. -->

## Patch

<!-- The minimal change applied and why nothing broader was needed. No test
was deleted, skipped, or weakened. -->

## Verification

<!-- Broken-state vs fixed-state results on the public reproduction case AND
the held-out HIDDEN_CASES, showing the fix generalizes beyond the visible case. -->

## Scientific Impact

<!-- What conclusions the bug would have corrupted and at what magnitude, not
just what code changed. -->
