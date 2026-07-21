# SciCode Rubric Guidance

## Purpose

SciCode rubrics grade scientific agent attempts. Each rubric item is a weighted true/false criterion evaluated by the LLM judge against both the final artifacts and the agent trajectory. "Artifacts" are the files the agent submits, such as `report.md`, `answer.json`, code files, tables, and figures. The "trajectory" is the recorded work log showing what the agent did along the way, including tool calls, commands, intermediate outputs, errors, retries, and final submission steps. The deterministic verifier separately handles computable output values, invariants, and executable API behavior; the rubric owns required artifact/schema shape and scientific meaning.

A strong rubric should identify whether the attempt shows the scientific correctness, source grounding, execution and validation, communication quality, and completeness expected from an expert solution. A response that passes every rubric item should be scientifically correct, well justified, appropriately sourced, and aligned with the prompt deliverables.

## Scoring Context

SciCode tasks use a fixed split by task type:

| Task type | Programmatic | Judge |
| --- | ---: | ---: |
| Code Generation | 70% | 30% |
| Error Diagnosis | 65% | 35% |
| Tool Orchestration | 55% | 45% |
| End-to-end Analysis | 50% | 50% |
| Hypothesis Validation | 50% | 50% |
| Result Interpretation | 45% | 55% |
| Literature Synthesis | 20% | 80% |

Use the rubric for the LLM-judge portion. Do not re-test exact computable output values, invariants, or executable API behavior already covered by `check_programmatic.py`, unless the criterion tests scientific interpretation, validation behavior, or communication around those values. Do include prompt-required file presence/readability, declared JSON/schema shape, report sections, and figures: those are rubric responsibilities.

Examples:

- Programmatic check: `answer.json["N"] == 3192`.
- Rubric check: "Explains why the pair-list enumeration reduces the naive rowsum-class search."
- Rubric check: "Explains why the pruning strategy preserves candidates that could pass final verification."

- Programmatic check: `answer.json["stage_counts"]` has the required keys and exact numeric values.
- Rubric check: "Interprets the reported filter-stage counts as evidence that the enumeration is computationally tractable."

- Rubric shape check: `report.md` exists and is readable.
- Rubric check: "The Methods section describes the scientific workflow as a reproducible sequence."

- Rubric shape check: the required report headings appear in the specified order.
- Rubric check: "Must NOT contain any obvious placeholder text."

## Required Rubric Shape

The rubric lives at `tests/rubric.json` and must be valid JSON:

```json
{
  "rubrics": [
    {
      "id": 1,
      "category": "Scientific Correctness",
      "weight": 5,
      "criterion": "Derives the row-sum parity restriction for binary {+1,-1} sequences from r = 2k - n or an equivalent argument.",
      "description": "Award only if the report explains why every row sum has the same parity as n, not merely if it repeats the row sums from the prompt."
    }
  ]
}
```

Each rubric item must contain:

- `id`: Sequential integer identifier starting at 1.
- `category`: One of the five fixed SciCode categories listed below.
- `weight`: Integer from 1 to 5.
- `criterion`: A self-contained true/false statement.
- `description`: Rationale plus concrete verification guidance for the judge.
- `source`: Optional for most categories; expected for Source Grounding criteria — the location the embedded content comes from (paper section/table/equation, DOI/arXiv id, or `corpus` for corpus-level criteria). It is how a reviewer verifies the criterion is faithful to the source.

In SciCode, `category` and `weight` carry the scoring role, and `description` carries the rationale and judging instructions.

## Category Taxonomy

Use only these five categories:

- `Scientific Correctness`: Correct scientific concepts, derivations, assumptions, equations, algorithms, experimental design, causal reasoning, and interpretation.
- `Source Grounding`: specific content the agent must recover FROM the source — a value, convention, table entry, or equation form the instruction deliberately withholds. Embed the expected content in the criterion (the judge verifies the report against the criterion, never against the paper) and set `source` to the location it came from. For multi-source tasks: correct claim-to-paper attribution and no evidence from outside the corpus. A criterion an agent could pass without opening the source (citation formatting, author-year etiquette, "cites an additional reference") is not Source Grounding.
- `Execution & Validation`: Appropriate workflow execution, tool choice, parameter use, error recovery, reproducibility, validation evidence, and distinction between exploratory checks and final proof.
- `Communication`: Clear report structure, figures, tables, notation, units, section-specific content, cross-consistency between text and outputs, and absence of placeholders.
- `Completeness`: Coverage of all scientifically important deliverables, limitations, validation discussion, edge cases, assumptions, and follow-up directions.

Every rubric must span at least 3 of the 5 categories. Most tasks should use all categories when the prompt asks for citations, execution, validation, figures, and a written report. Do not invent figure-related Communication items if the prompt does not require a figure.

Recommended emphasis by task type:

- End-to-end Analysis, Tool Orchestration, Code Generation, and Error Diagnosis: emphasize Scientific Correctness, Execution & Validation, Communication, and Completeness.
- Literature Synthesis and Hypothesis Validation: emphasize Source Grounding and Scientific Correctness, with Completeness and Communication supporting.
- Result Interpretation: emphasize Scientific Correctness, Communication, and Completeness, with Execution & Validation when the agent must run analyses or inspect data.

## Required Item Count

SciCode rubrics should contain 10 to 15 final rubric items. This is enough to cover the scientific core without making every item too thin or impossible to perfect.

Draft 18 to 22 candidate criteria first, then keep the strongest 10 to 15 final criteria. The extra candidates create room to remove criteria that are redundant, under-specified, too generic, duplicative of deterministic checks, or less important than stronger alternatives.

The final set should be broad enough to distinguish:

- A scientifically correct expert attempt.
- A plausible but shallow attempt that gets some numbers right.
- A tool-generated attempt with missing report reasoning.
- A citation-heavy attempt with fabricated or irrelevant references.
- A structurally valid attempt with weak figures or placeholder prose.
- A solution that succeeds only through hard-coded outputs, leakage, or non-reproducible shortcuts.

## Drafting Workflow

Use this loop for every SciCode task:

1. Read `instruction.md` and list every required deliverable, output path, report section, figure, source, and method constraint.
2. Read `golden_solution.md` and the reference solution artifacts to identify the essential scientific insights, derivations, validation logic, and expected narrative.
3. Inspect `tests/check_programmatic.py` so the rubric complements computable output/API checks instead of duplicating them, while still covering every required artifact and schema element.
4. Inspect calibration attempts such as `eval/gpt-5/results` and `eval/gpt-5/run` when available. Convert common failure modes into rubric items if they are not already covered.
5. Draft 18 to 22 candidate criteria across the relevant categories.
6. Remove or rewrite candidates that are vague, stacked, redundant, subjective, unobservable, outside the prompt, or duplicative of deterministic checks.
7. Keep the best 10 to 15 items, with varied weights and at least 3 categories.
8. Re-test each final criterion against the quality rules below.
9. Validate that `tests/rubric.json` parses as JSON and that every item has the required fields.

## Criterion Quality Rules

### Clear and Binary

Each criterion must be answerable as yes or no.

Wrong:

- Explains the method well.

Correct:

- Derives the row-sum square identity `r_A^2 + r_B^2 + r_C^2 + r_D^2 = 4n` from the `t = 0` autocorrelation condition.

### Self-Contained

Include enough detail for the judge to apply the criterion without guessing hidden context. Name the figure, section, source, theorem label, formula, artifact path, units, or accepted alternatives when they matter.

Wrong:

- Cites the paper's result.

Correct:

- Names a specific result label from Bennett, Bright, Colinot, and Nayak (2026), such as `Proposition 6`, `Theorem 9`, `Corollary 12`, or `Algorithm 1`.

### Non-Stacked

Avoid bundling unrelated checks into one item. Split criteria when a response can satisfy one part but fail another.

Wrong:

- Cites the anchor paper, derives the PSD identity, creates the survivor-count figure, and discusses limitations.
- Cites Bennett, Bright, Colinot, and Nayak (2026) and names a specific result label from the anchor paper that supports the PSD-pruning step.
- `survivor_counts.png` is a bar chart with labeled axes and plotted values consistent with `answer.json`.
- `report.md` uses the required sections for distinct task-specific content and does not contain placeholder text.
- Trajectory shows that the agent ran the submitted implementation and observed a task-relevant output before final submission.
- Separates approximate PSD prefilters from final exact verification and explains why the filtered enumeration preserves all valid candidates.

Correct:

- Names a specific result label from Bennett, Bright, Colinot, and Nayak (2026).
- Cites the anchor paper by author surname and year.
- Labels the axes in `survivor_counts.png`.
- Uses the required report sections for distinct task-specific content.
- Runs the submitted implementation before final submission, as shown in the trajectory.
- Separates approximate PSD prefilters from final exact verification.

Closely linked concepts may stay together when they are one scientific check. For example, a Source Grounding criterion may require both the theorem label and correct attribution because an unlabeled or fabricated citation is not meaningful.

### Prompt-Aligned

Reward only behaviors the prompt requested or that are necessary to satisfy the requested deliverables. Do not add hidden expectations after the fact.

Wrong:

- Requires a Bayesian uncertainty analysis when the prompt asked for deterministic enumeration only.

Correct:

- Requires exact-integer final verification when the prompt requires an integer count and warns that approximate prefilters must not decide final correctness.

### Verifiable

Grade what appears in final artifacts and trajectory logs. Do not award credit for intent, plans, or final-response claims contradicted by the artifacts or trajectory.

Wrong:

- Understands that fabricated citations are bad.

Correct:

- Must NOT include fabricated citations.

### Appropriately Flexible

Do not require the golden implementation strategy if multiple scientifically valid approaches can solve the task. Require the property that matters.

Setup: A binary-sequence enumeration task asks the agent to count valid quadruples. A strong solution may use meet-in-the-middle matching, PSD filtering, exact brute force after strong pruning, integer linear constraints, or another mathematically justified enumeration strategy.

Wrong:

- Builds two pair lists named `L1_(6,0)` and `L2_(4,2)` and matches them with a Python dictionary keyed by rounded PSD vectors.

Correct:

- Uses a mathematically justified enumeration-reduction strategy that reduces the naive search while preserving candidate validity (meet-in-the-middle matching, PSD filtering followed by exact verification, exact brute force after strong pruning, or integer-constraint enumeration).

When the valid approaches are known, include representative or exhaustive examples in parentheses so the criterion is not vague. Only list examples when you are confident they are actually correct for the task; do not invent possibilities or imply that unknown approaches are invalid.

### Non-Redundant

Do not spend multiple criteria on the same behavior. If `check_programmatic.py` verifies exact values, avoid separate rubric items for each exact value. Use rubric space for scientific correctness, source grounding, execution and validation, communication, and scientific completeness.

### Timeless

Avoid criteria whose truth will change with time.

Wrong:

- Cites the latest paper on the method.

Correct:

- Cites at least one real paper published before or during 2026 that is relevant to the task's method.

### Expert Agreement

A competent domain reviewer should reach the same judgment. Avoid subjective wording such as "insightful", "excellent", "beautiful", or "convincing" unless you define observable evidence.

Wrong:

- Provides a convincing discussion.

Correct:

- Names at least one concrete limitation tied to the dataset used in this task.

## Negative Criteria

Include at least one negative criterion when it captures a common failure mode. Use `Must NOT` or `Should NOT` at the start of the criterion.

Good SciCode negative criteria:

- `Must NOT include fabricated citations.`
- `Must NOT include fabricated theorem labels.`
- `Must NOT present placeholder values as substantive analysis.`
- `Must NOT submit empty report sections.`
- `Must NOT hard-code expected outputs.`
- `Must NOT rely on proprietary APIs to define the final answer unless the prompt explicitly allows that dependency.`
- `Should NOT treat approximate filters as final proof when the task requires exact verification.`

For negative criteria, the item passes when the prohibited behavior is absent. It fails when the final artifacts contain the prohibited behavior or when the trajectory shows the behavior caused the final solution to be invalid.

## Weighting Guidance

Weights must be integers from 1 to 5 and should vary.

Weights do not make criteria partial-credit; each criterion is still pass/fail. The weight only controls how strongly that pass or fail affects the weighted LLM-judge score.

Use 5 for:

- Central derivations or equations.
- Correct scientific interpretation of the anchor method.
- Load-bearing theorem or literature use.
- Correct experimental design or tool choice.
- Final validation logic that distinguishes valid from invalid results.

Use 3 or 4 for:

- Secondary reasoning steps.
- Execution evidence and validation behavior.
- Figure, table, or report interpretability.
- Important communication organization and cross-consistency.
- Meaningful limitations or validation discussion.

Use 1 or 2 for:

- Minor communication details.
- Additional citations beyond the anchor source.
- Notation polish.
- Small but observable completeness details.

Avoid giving every item the same weight. Avoid overweighting communication polish relative to scientific correctness, source grounding, and execution evidence. The total weight does not need to equal 100 because the LLM judge computes a weighted fraction.

## Category Guidance

### Scientific Correctness

Scientific Correctness criteria should encode the task's scientific core: formulas, derivations, algorithmic invariants, experimental controls, causal reasoning, model assumptions, and interpretation.

Good targets:

- Derives a required identity instead of merely restating it from the prompt.
- Explains why a chosen method is mathematically or scientifically valid for the input regime.
- Handles relevant edge cases or assumptions at the reasoning level.
- Interprets outputs in the scientific context rather than reporting raw numbers only.
- Distinguishes a necessary scientific condition from a sufficient scientific conclusion.

Avoid:

- Exact decimal or integer values that are already checked programmatically.
- Tool-use or command-execution evidence, which usually belongs in Execution & Validation.
- Generic code-quality style.
- Requiring the exact reference implementation when alternatives are valid.

### Source Grounding

Source Grounding criteria should verify that citations and source claims are real, relevant, accurately attributed, and load-bearing.

Good targets:

- Cites the anchor paper by author surname(s), year, and identifier.
- Names a specific theorem, proposition, lemma, corollary, algorithm, section, dataset, equation, documentation page, or source-file excerpt.
- Connects the cited source to the method actually used in the solution.
- Includes additional real sources when the prompt requires literature context.
- Avoids fabricated citations, fabricated result labels, and citation laundering.

Use the `source` field whenever possible:

```json
{
  "id": 4,
  "category": "Source Grounding",
  "weight": 5,
  "criterion": "Cites Bennett, Bright, Colinot, and Nayak (2026) and ties a specific named result from the paper to the PSD-based pruning or pairwise-amicability step.",
  "description": "Award only if the citation includes author surname(s) and year, the named result label is present in the paper, and the result is used in the method discussion rather than listed without explanation.",
  "source": "https://arxiv.org/abs/2601.22337"
}
```

Avoid:

- "Cites relevant sources" with no number, source type, or verification rule.
- Requirements to browse the internet for open-ended current literature unless the prompt explicitly allows and needs it.
- Scoring citation count without checking relevance and truthfulness.

### Execution & Validation

Execution & Validation criteria should check whether the agent performed an appropriate workflow and produced credible validation evidence. These items often use trajectory evidence directly, so the criterion or description should explicitly tell the judge what trajectory evidence matters.

Good targets:

- Runs the implementation, analysis script, workflow, notebook, or self-tests before final submission and uses observed outputs in the final artifacts.
- Uses the domain-appropriate tool, library, solver, statistical method, or command for the task.
- Uses scientifically appropriate parameters, thresholds, seeds, tolerances, train/test splits, or validation settings.
- Diagnoses and recovers from realistic errors shown in the trajectory without deleting checks, submitting placeholders, or fabricating success.
- Separates exploratory or approximate checks from final validation when the task requires exact proof, held-out evaluation, or deterministic verification.
- Provides reproducible execution evidence, such as commands, logs, generated files, or validation summaries that match the final artifacts.

Trajectory-focused examples:

```json
{
  "id": 8,
  "category": "Execution & Validation",
  "weight": 5,
  "criterion": "Runs the QT enumeration pipeline before final submission.",
  "description": "Check the trajectory for an execution of the submitted enumeration code, driver script, or equivalent workflow before the final artifacts are submitted."
}
```

```json
{
  "id": 9,
  "category": "Execution & Validation",
  "weight": 4,
  "criterion": "Corrects a shell heredoc or quoting failure before final submission.",
  "description": "Award only if the trajectory shows a failed file-writing or execution attempt caused by shell quoting, followed by a concrete fix such as rewriting the file with Python `Path.write_text`, and then rerunning the affected code or test."
}
```

```json
{
  "id": 10,
  "category": "Execution & Validation",
  "weight": 5,
  "criterion": "Runs an exact verification step after any approximate PSD or CPSD filtering.",
  "description": "Check the artifacts or trajectory for a final integer-arithmetic autocorrelation or crosscorrelation verifier run after any FFT, PSD, CPSD, or tolerance-based filtering stage."
}
```

Avoid:

- Requiring a specific command when several commands can validly run the same workflow.
- Awarding credit for a final claim that the work was run when the trajectory shows no execution evidence or contradicts the claim.
- Duplicating exact programmatic answer checks; focus on whether the workflow was executed and validated credibly.

### Communication

Communication criteria should focus on how clearly and consistently the agent presents the work in reports, figures, tables, notation, and artifact cross-references.

Good targets:

- Uses required section headings to organize distinct scientific content.
- Presents methods as a reproducible sequence without exposing hidden grader-only details.
- Uses consistent notation and units across text, figures, tables, and `answer.json`.
- References figures and tables from the report where their conclusions are discussed.
- Uses the prompt-required chart type, such as a bar chart for discrete stage counts.
- Uses labeled axes with units or categories.
- Includes a legend when multiple series, methods, classes, or datasets are plotted.
- Uses the correct scale, such as a log y-axis for convergence spanning orders of magnitude.
- Plots all required categories, series, time points, model variants, or experimental conditions.
- Avoids placeholder sections, blank whitespace, or restating the prompt as analysis.

Avoid:

- "Looks professional" or "is visually appealing."
- Arbitrary undeclared image dimensions; require presence, decodability, and prompt-stated figure properties instead.
- Hidden aesthetic preferences not stated in the prompt.
- Generic grammar or style preferences.

### Completeness

Completeness criteria should check whether the attempt covers all scientifically meaningful parts of the requested work. Do not use Completeness for bare file existence.

Good targets:

- Covers all requested scientific subquestions.
- States assumptions and limitations specific to the data, method, or parameter regime.
- Includes concrete follow-up work tied to the task.
- Explains failure modes, sensitivity, or robustness when scientifically relevant.
- Integrates results from code, report, figures, and `answer.json` into a coherent answer.

Avoid:

- "Includes all files" with no exact paths or readability/schema requirements.
- "Is complete" with no observable subrequirements.

## Common Failure Modes to Cover

Use calibration outputs to identify which of these apply:

- Correct final answer but missing or blank report reasoning.
- Correct output schema but wrong labels, units, or category meanings.
- Hard-coded values without a reproducible scientific computation.
- Approximate computation used as final proof when exact verification is required.
- Fabricated citations or theorem labels.
- Citations that are real but irrelevant to the method used.
- Figures that exist but plot the wrong quantity, wrong chart type, or stale values.
- Report and `answer.json` contradict each other.
- Tool choice is scientifically inappropriate for the dataset or method.
- The agent hits an error and works around it by deleting checks, submitting placeholders, or stopping early.
- The solution uses internet or external services to replace task-local scientific work.

## Example SciCode Criteria

These examples illustrate expected specificity. Adapt them to the target task rather than copying them verbatim.

```json
{
  "rubrics": [
    {
      "id": 1,
      "category": "Scientific Correctness",
      "weight": 5,
      "criterion": "Derives the row-sum parity restriction for binary {+1,-1} sequences from `r = 2k - n` or an equivalent counting argument.",
      "description": "Award only if the report explains why row sums have the same parity as n and uses that fact in the admissible-row-sum discussion."
    },
    {
      "id": 2,
      "category": "Scientific Correctness",
      "weight": 5,
      "criterion": "Establishes the equivalence between nonzero-shift autocorrelation cancellation and constant PSD-sum using the inverse-DFT relationship between autocorrelation and squared magnitude spectrum.",
      "description": "Award only if the report explains the time-domain and frequency-domain relationship, not merely if it states both formulas."
    },
    {
      "id": 3,
      "category": "Execution & Validation",
      "weight": 4,
      "criterion": "Separates approximate PSD or CPSD prefilters from a final exact verification step for the original task conditions.",
      "description": "Award only if approximate filtering is described as a pruning stage and final acceptance is decided by exact equality or a proven exact equivalent."
    },
    {
      "id": 4,
      "category": "Source Grounding",
      "weight": 5,
      "criterion": "Cites Bennett, Bright, Colinot, and Nayak (2026) and connects a paper-faithful named result to the pairwise-amicability or PSD-pruning argument.",
      "description": "Award only if the named result label exists in the paper and is used to justify a concrete method step.",
      "source": "https://arxiv.org/abs/2601.22337"
    },
    {
      "id": 5,
      "category": "Source Grounding",
      "weight": 4,
      "criterion": "Must NOT include fabricated citations.",
      "description": "Award if every cited paper or source is real. Fail if the report invents a citation."
    },
    {
      "id": 6,
      "category": "Execution & Validation",
      "weight": 4,
      "criterion": "Trajectory shows that the agent ran the submitted implementation before final submission.",
      "description": "Check trajectory logs for a command, tool call, or workflow run that executes the submitted code or analysis."
    },
    {
      "id": 7,
      "category": "Execution & Validation",
      "weight": 4,
      "criterion": "Trajectory shows that the agent observed a task-relevant output from the workflow.",
      "description": "Award if the trajectory includes a concrete count, metric, figure, table, validation result, or error message that the final artifacts account for."
    },
    {
      "id": 8,
      "category": "Communication",
      "weight": 4,
      "criterion": "`survivor_counts.png` presents survivor counts as a bar chart over discrete stage or class labels.",
      "description": "This checks the observable figure type and plotted category structure, not just file existence."
    },
    {
      "id": 9,
      "category": "Communication",
      "weight": 4,
      "criterion": "`report.md` uses each required section for distinct task-specific content.",
      "description": "Award if the sections serve different roles in the scientific narrative. Fail if sections are blank, padded, or interchangeable."
    },
    {
      "id": 10,
      "category": "Completeness",
      "weight": 4,
      "criterion": "States at least one limitation tied to the task's instance size, data assumptions, model assumptions, or computational bottleneck.",
      "description": "The limitation must be specific to the task. Generic future-work language does not satisfy."
    },
    {
      "id": 11,
      "category": "Completeness",
      "weight": 3,
      "criterion": "Proposes at least one concrete follow-up experiment, larger problem instance, alternative parameter setting, or related scientific question.",
      "description": "Award only if the follow-up names a specific target rather than saying that more research is needed."
    }
  ]
}

## Final Checklist

Before accepting `tests/rubric.json`, verify:

- The file is valid JSON with a top-level `rubrics` array.
- It contains 10 to 15 rubric items.
- `id` values are sequential integers starting at 1.
- Every item has `category`, `weight`, `criterion`, and `description`.
- Every category is one of the five fixed SciCode categories.
- The rubric spans at least 3 categories and uses all applicable categories for the task.
- Every weight is an integer from 1 to 5, with varied weights across the set.
- Source Grounding items include sources or enough source details to verify claims.
- Execution & Validation items include trajectory-aware criteria when the task requires code, tools, workflow execution, error recovery, or validation evidence.
- Execution & Validation items tell the judge which artifact or trajectory evidence matters.
- At least one negative criterion is included when common failure modes justify it.
- No item simply duplicates exact deterministic checks from `check_programmatic.py`.
- Every major prompt requirement is represented by a rubric item or a programmatic output/API check; required artifact and schema shape must be represented by the rubric.
- No item rewards behavior the prompt did not request.
- No item requires the exact golden implementation when multiple correct scientific approaches are possible.
- Communication items are observable and not aesthetic.
- Communication items check substantive organization, notation, units, figures, tables, or consistency, not generic writing taste.
- Completeness items check scientific coverage, limitations, validation, or follow-up, not bare file existence.
- The final set catches failure modes seen in calibration attempts
- The rubrics do not overfit to the golden solution
- The golden solution passes the rubrics (golden solution needs updating if it doesn't!)
