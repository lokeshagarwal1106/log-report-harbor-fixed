<!-- Top-level reviewer-facing task record. It never enters the agent image
and is never shown to the agent. Documents why the task is valid and how it
was built, not the solution. Scientific citations and how each source informs
the solution belong in solution/report.md, not here.
Delete all HTML comments when done. -->

# Task record: {{TASK_NAME}}

- Domain: {{DOMAIN_CODE}} ({{DOMAIN_NAME}})
- Task type: {{TASK_TYPE}}
- Created: {{DATE}}

## Source

| Field | Value |
| --- | --- |
| Title | {{SOURCE_TITLE}} |
| Authors | {{SOURCE_AUTHORS}} |
| Identifier / URL | {{SOURCE_URL}} |
| Publication date | {{SOURCE_DATE}} |
| License | {{SOURCE_LICENSE}} |
| Role | {{SOURCE_ROLE}} |
| Unique insight | {{SOURCE_UNIQUE_INSIGHT}} |
| Necessity | {{SOURCE_NECESSITY}} |

<!-- Multi-source tasks: add one table per source. Primary paper must be
published after 2025-08-31, supporting papers after 2025-03-31, datasets 2020
or later, closed competitions >= 12 months. License must be CC0 or CC-BY. -->

<!-- Role / Unique insight / Necessity are the task's DECLARATION OF INTENT, and
they are required. This file is reviewer-only -- the agent never sees it -- so it
is the one place you can state plainly what the source is FOR.

  Role            what this source does for the task (primary method? grounds one
                  component? supplies a convention?)
  Unique insight  the contribution the agent is meant to RECOVER from it
  Necessity       what the task cannot do without it

The rule these exist to enforce: WHATEVER YOU NAME AS A SOURCE'S CONTRIBUTION MUST
NOT APPEAR IN instruction.md. Write "unique insight: probability-weighted top-k
combination" here and then spell that combination out as a numbered step in the
prompt, and you have transcribed the paper into the task: the source is decorative,
browsing is fictional, and every Source Grounding rubric point is unearnable by
reading and unloseable by not reading. QC checks the prompt against these fields
(instruction SC12), so a leak shows up as the contradiction it is. -->


## Eligibility

<!-- Why this source qualifies: real, relevant, post-cutoff/novel, not a
duplicate of an existing task, allowed license. -->

## Construction

<!-- How the task was built from the source.
Error Diagnosis: upstream repo URL, known-good commit, files changed, the
injected bug, and why it is realistic.
Expert-designed: the data-generating mechanism and scientific rationale.
Kaggle/dataset: landing page, schema documentation, leaderboard context.
Literature Synthesis: why this paper set creates synthesis pressure. -->

## Reviewer notes

<!-- The reviewer-only reasoning for this task type; the required structure is
in the "Reviewer notes (README.md)" section of reference/task-types/<type>.md.
Examples: Error Diagnosis needs the expected diagnostic path, hypotheses ruled
out, and common failure modes; Tool Orchestration needs the reference call
sequence and operation-completeness expectations. Explain why the golden
decisions follow from the source; do not restate solution/report.md. -->
