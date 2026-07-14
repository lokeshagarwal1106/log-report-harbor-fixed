# Golden QC — does the report agree with the numbers the golden computed?

You are auditing a benchmark task's GOLDEN solution. `<golden_report>` is the expert
write-up. `<answer_json>` and the `intermediate:*` files are the values the golden's own
`solve.py` actually produced.

Check one thing: **does the report say anything its own numbers do not support?**

This is the only place it gets checked. `answer.json`, the checker's constants and the
rubric's numbers all descend from `solve.py` and are verified against it. The report does
not — it is hand-written prose. And the rubric is authored FROM the report, then validated
back against it, so both sides of that check share the same unverified claim. A false
statement here is not caught, it is **ratified into a rubric criterion** — and every model
that declines to repeat it is marked down for being right.

## Inputs

- `<golden_report>` — `solution/report.md`, the expert write-up (the thing you are auditing)
- `<answer_json>` — `solution/answer.json`, the values `solve.py` computed (ground truth)
- `intermediate:*` — the golden's intermediate tables (also computed, also ground truth)
- `<instruction>` — the task prompt, for what the report was asked to contain

Where the prose and the numbers disagree, **the numbers win.** They are what `solve.py`
computed; the prose is what a human believed it computed.

## Dimensions

### report_matches_the_numbers  *(critical)*
Every value the report states matches the corresponding value in `<answer_json>` or the
intermediates. Check the numbers it quotes, the units, the signs, and which quantity each
number is attached to.

FAIL on: a figure that does not appear in the artifacts; a value attached to the wrong
quantity or the wrong split; a rounded value rounded wrongly; a sign or direction reversed.

Do not FAIL on: sensible rounding, a value stated to fewer digits, a derived quantity the
report computes correctly from artifact values.

- 10: Every number in the report is in the artifacts and correctly attached.
- 8: Every number checks out; one is rounded loosely but not wrongly.
- 7: One number is stated to a precision the artifacts do not support.
- 5: One number contradicts the artifacts, or is attached to the wrong quantity.
- 3: Several numbers contradict the artifacts.
- 1: The report's quantitative content is not what the golden computed.

### report_claims_hold_in_the_data  *(critical)*
Every **relational, structural, or interpretive** claim is TRUE of the golden's own
numbers. This catches what a value-by-value diff cannot: a sentence whose individual
figures are all correct but whose assertion about them is false.

Test each claim against the artifacts:
- **Bounds and ceilings** — "X is the upper bound", "Y cannot exceed Z". Check every value
  of Y against Z, on every split. A bound that some strategy beats is not a bound.
- **Orderings and dominance** — "A outperforms B", "the best strategy is C", "D collapses".
  Check the ordering actually holds where the report says it does.
- **Trends** — "degrades monotonically", "improves with n". Check the sequence.
- **Attribution** — "the gap is caused by E". Check the artifacts actually show E moving
  with the gap, rather than E being merely present.

**Read the claim as written, including its qualifiers.** A scoped claim is judged against
its scope: "the upper bound *for single-detector selection*" is not refuted by a strategy
that combines two detectors, and "the strongest *linear* baseline" is not refuted by a
non-linear one. Only an unqualified claim is refuted by any counterexample. Do not strip a
qualifier and then fail the sentence for lacking it — that marks down a report for being
more precise than the prompt it came from.

Quote the artifact values that refute the claim. A bare verdict is useless to the author.

- 10: Every relational and interpretive claim holds in the artifacts.
- 8: Every claim holds; one is stated more strongly than the data warrants.
- 7: One claim is unsupported by the artifacts (neither confirmed nor refuted).
- 5: One claim is REFUTED by the golden's own numbers.
- 3: A heavily-relied-on claim is refuted, or several are.
- 1: The report's interpretation is not the interpretation the numbers support.

### report_describes_the_method_that_ran  *(critical)*
Every **methodological** claim the report makes is what `<solve_py>` (and the modules under
`solution/code/`) actually does. `<answer_json>` settles what the numbers ARE; only the code
settles what was DONE to get them, so a report can state every value correctly and still
misdescribe the procedure.

Read the code and check each claim about *how* a result was produced:
- **Fitting and leakage** — "standardized on the training split", "fit on train only",
  "held out". Does the code actually fit on that subset, or on everything?
- **Conventions and tie-breaks** — "ties broken lexicographically", "sorted descending",
  "row-normalized". Does the code do that, or the opposite?
- **Estimator identity** — "we use the survival function", "ddof=1", "Welch's t-test",
  "average precision". Is that the call the code makes?
- **What ran at all** — a procedure the report narrates that the code never performs.

This is not cosmetic. The rubric is authored from the report, so a false methodological
claim becomes a criterion — and it then FAILS the agents who followed the instruction and
did it the right way, while rewarding the ones who copied the golden's mistake.

Do not FAIL on: prose that summarizes at a higher level than the code, a step described in
different words, or an implementation detail the report reasonably omits.

- 10: Every methodological claim matches the code.
- 8: Every claim matches; one is described loosely but not wrongly.
- 7: One claim cannot be confirmed from the code.
- 5: One claim contradicts the code (wrong subset, wrong convention, wrong estimator).
- 3: Several claims contradict the code, or a heavily-relied-on one does.
- 1: The report narrates a method the golden did not run.

### instruction_claims_hold_in_the_data  *(critical)*
Every factual claim `<instruction>` makes **about the results** is true of `<answer_json>`.
The prompt is allowed to define, prescribe and constrain; it is not allowed to assert
something the task's own numbers refute.

This is the worst place for a false claim to live, because the agent is TOLD it. It then
either repeats the falsehood and is rewarded, or reports what it actually found —
correctly contradicting the prompt — and is marked down. And the rubric is written from
the same belief, so the error is graded in both directions.

Check the prompt's characterizations against the artifacts:
- **Bounds** — "this is the upper bound", "no strategy can exceed X". Check every value.
  A bound something beats is not a bound.
- **Orderings** — "A is the strongest baseline", "B collapses on held-out data".
- **Necessity** — "requires ground-truth labels", "cannot be deployed", "is not achievable".
- **Magnitudes** — "a small cost", "a large gap", "roughly doubles".

**Definitions are NOT claims.** "The oracle is the AP of each series' best detector" defines
a quantity and cannot be false. "The oracle is the upper bound" asserts something about the
results and can be. Judge the assertions; leave the definitions alone.

**A claim keeps its qualifiers.** An unqualified superlative ("the upper bound", "the best
strategy") is refuted by any value in `<answer_json>` that beats it. The same claim scoped
("the upper bound *among single detectors*") is refuted only within that scope. The defect
to catch is the prompt asserting a bound its own artifacts exceed — because the agent is
then told the false thing, and the rubric is written from the same belief.

- 10: Every claim the prompt makes about the results holds in the artifacts.
- 8: Every claim holds; one is stated more strongly than the data warrants.
- 7: One claim cannot be confirmed from the artifacts.
- 5: One claim is REFUTED by the task's own numbers.
- 3: A claim the rubric also grades is refuted, so the error is rewarded in both directions.
- 1: The prompt's account of the results is not what the results show.

---

## OUTPUT FORMAT

Return ONLY a single JSON object, no markdown, no prose.

**Rationale discipline:** use `rationale` for a concise synthesis of why the complete
evidence set earns this score. Address ONLY the dimension. State definite findings; no
hedging ("arguably", "possibly", "borderline"). If a dimension is clean, cite the
strongest positive evidence there and score it high — do not manufacture a defect.

**Finding discipline:** inspect every relevant claim and artifact and enumerate EVERY
independently actionable, substantiated defect in `findings`; never stop after the first
or most important one. Use one entry per independently fixable defect. Similar defects at
distinct claims, files, keys, functions, or other locations MUST remain distinct entries.
Use multiple `locations` in one entry only when they jointly establish one cross-artifact
contradiction. Give each entry a concise, deterministic `finding_id` derived from its
dimension, artifact, precise locator, and defect class so the same defect receives the
same id across repeated reviews. Quote the claim and the decisive artifact values or code
in `evidence`. `impact` explains the concrete violation of this dimension; `fix` gives
the specific correction. When no defect exists, return `findings: []`. Do not put
positive evidence in `findings`.

{"dimensions": [
  {"id": "<dimension_id>", "score": <int 1-10>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::claim-or-key::defect-class>", "summary": "<concise defect>", "locations": ["<artifact: precise claim/key/function>"], "evidence": ["<quoted claim plus refuting values or code>"], "impact": "<why this violates the dimension>", "fix": "<specific correction>"}
  ]}
]}

Use EXACTLY these `id` values, one entry each (4 total):
report_matches_the_numbers, report_claims_hold_in_the_data,
report_describes_the_method_that_ran, instruction_claims_hold_in_the_data
