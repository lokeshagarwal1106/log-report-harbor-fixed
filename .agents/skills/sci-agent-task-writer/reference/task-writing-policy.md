# Task-writing policy

Use this policy before writing or repairing any prompt, answer schema, checker, or rubric.

## Intent

Measure scientific capability without turning the task into a checklist.

1. **Disclose the minimum fair contract.** State the scientific question, available inputs,
   required artifacts, and what the deterministic grader parses: exact `answer.json` key names,
   types, units, enum values, file paths, and acceptance tolerances. A correct submission must
   never fail because it spelled a key differently than the checker expected but was never told.
   Disclose the shape of the answer, never the answer: not expected findings or values, not the
   existence or location of what the agent must detect, not the rubric's decomposition, not a
   method the agent is meant to recover.

   Examples of scope vs. specifics:
   - Right: "Your recovered divisor must be complete; include any zeros and poles that lie
     outside the plotted window." Wrong: "Some zeros and poles lie outside the plotted window
     within `|a|,|b| <= 5`." The first defines scope; the second asserts existence and hands
     over the search bound — both are what the agent must determine from the data.
   - Right: "Hidden configurations span a range of correlation regimes, including
     strongly-correlated cases." Wrong: "Hidden verification spans `|rho|` up to 0.95." The
     stress point is where the mounted method breaks; discovering that is the task.
2. **Keep `answer.json` to difficult final answers.** Put intermediate statistics, diagnostics,
   and evidence in reproducible artifacts. Two harms: a key list that enumerates the
   intermediate results hands over the solution path; easy fields dilute the task type's programmatic
   weight, which belongs on answers that require the hard scientific work. A counterintuitive
   prediction whose naive answer is wrong is a strong field; an echo, a formatting restatement,
   or a step-by-step intermediate is not.
3. **Grade scientific work, not claims about work.** Programmatic checks own final computable
   answers and substantive invariants. Rubrics inspect executed code, evidence, figures, and
   their scientific interpretation; prose alone cannot prove execution.
4. **Weight the reasoning chain.** Central criteria should test load-bearing reasoning from
   method or assumption through evidence to conclusion. A criterion is atomic when it protects
   one scientific proposition, even if deciding it requires linked evidence from several
   artifacts. Split independently correct scientific propositions, not every step or artifact.
5. **Preserve genuine ambiguity.** When a source or task leaves a scientifically material
   choice unresolved, do not silently choose it in the prompt or checker. Grade whether the
   agent identifies it, chooses defensibly, and propagates its effect. Accept every defensible
   reading unless the scientific question truly requires one convention.
6. **Treat QC fixes as hypotheses.** If QC asks for more prompt detail, more answer fields, or
   more criteria, first ask whether that grading requirement should exist. Remove unnecessary
   grading instead of disclosing it. Flag QC advice that would reveal the answer, prescribe the
   solution, erase ambiguity, or replace difficult science with easy compliance.
7. **Respect the rubric-size contract.** Use 15–25 criteria for most task types and 20–30
   for Literature Synthesis. Meet the range with distinct scientific propositions; do not
   split one linked reasoning chain or add cosmetic checks merely to reach the floor.
8. **Respect task-type figure limits.** Figures may be graded for scientific content, but
   their required count still follows the task-type contract. Do not remove a count limit in
   order to avoid deciding which figures carry distinct evidence.

## Boundary examples

| Allowed | Not allowed |
| --- | --- |
| “Test the paper's claim and justify the verdict from executed evidence.” | Listing the expected inference or every reasoning step needed to reach it. |
| Exact output paths and a small final-verdict schema. | Intermediate p-values, diagnostics, and summaries in `answer.json` only to make them easy to check. |
| A high-weight criterion for whether an executed equivalence analysis supports the verdict, using effect size, uncertainty, and target mismatch as one evidentiary chain. | Splitting derivation, code execution, evidence recording, and interpretation into low-value points solely because they appear in different artifacts. |
| Fifteen distinct scientific criteria for a standard task, or twenty for Literature Synthesis. | Padding the count with formatting, bookkeeping, or fragments of one scientific proposition. |
| Separate a trend conclusion from a decision-boundary classification when either can be right while the other is wrong. | One all-or-nothing criterion that bundles those independent conclusions. |
| Grade whether a figure faithfully communicates the computed scientific evidence and supports the interpretation. | Require a particular axis arrangement, panel layout, colour, reference line, or uncertainty style unless that visual encoding is scientifically essential and disclosed. |
| Require the agent to detect a source ambiguity and test a defensible alternative. | Tell the agent which ambiguous reading is correct or grade only the golden convention. |
| A hypothesis-validation fixture may refute its source claim when the verdict follows from sound evidence. | Alter the fixture to make the paper's claim true, or announce the falsifying result in the prompt. |

## Repair order

For every proposed requirement:

1. Name the scientific harm if it is removed.
2. If there is no material harm, delete the requirement and its grade.
3. If it is necessary and mechanically acceptance-bearing, disclose it minimally.
4. If it is necessary scientific reasoning, keep the prompt outcome-level and make the rubric
   precise without revealing the expected answer.
5. Recheck that a valid alternative method, convention, or presentation can still pass.
