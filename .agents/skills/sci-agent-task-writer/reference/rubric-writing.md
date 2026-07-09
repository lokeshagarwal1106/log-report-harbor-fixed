# Writing rubric.json

The rubric is the LLM-judge portion of the score: 70% of the reward for most task types, 85% for Literature Synthesis. It is a set of weighted true/false criteria the judge evaluates against the agent's artifacts (report.md, answer.json, code, figures) and its trajectory (evals/.../trajectory.jsonl).

**Write the rubric after the golden solution**, so it reflects what expert quality actually looks like. The golden report.md must score above 90% on it, preferably 100%. If a criterion is worth keeping but the golden report fails it, add the missing explanation to the golden report rather than deleting the criterion.

## What the rubric tests

Reasoning and judgment the deterministic checks cannot:

- whether the agent reasoned through the right scientific approach
- whether citations are real, relevant, and used faithfully
- whether figures meet observable quality criteria
- whether the report is structured and internally consistent
- whether the agent surfaced non-obvious insights (limitations, confounders, extensions)
- whether the trajectory shows the work was actually run (ran the code, observed the output, recovered from errors)

## What the rubric must NOT test

Anything the programmatic and structural checks already cover: exact answer.json values, file existence, schema/keys, word counts, code style. A criterion may judge the *interpretation* of a value, just not the value itself.

## Categories

Use only these five, and span at least three:

| Category | Covers |
| --- | --- |
| Scientific Correctness | Concepts, derivations, assumptions, equations, algorithms, experimental design, causal reasoning, interpretation |
| Source Grounding | Real, relevant, correctly attributed citations; paper-faithful use; no fabrication |
| Execution & Validation | Workflow, tool/parameter choice, error recovery, reproducibility, validation evidence (often cites trajectory) |
| Communication | Report structure, figures, tables, notation, units, cross-consistency, no placeholders |
| Completeness | Coverage of deliverables, limitations, validation discussion, edge cases, follow-up |

## Count and weights

- **15–25 criteria** (20–30 for Literature Synthesis).
- Each weight is an **integer 1–5**, and the weights must vary:
  - **5** — central derivations, load-bearing theorem/tool/parameter choices, final validation logic
  - **3–4** — secondary reasoning, execution evidence, figure/report interpretability
  - **1–2** — minor communication or notation polish
- Weight sets how strongly a pass/fail moves the score; it is not partial credit.

## rubric.json shape

```json
{
  "rubrics": [
    {
      "id": 1,
      "category": "Scientific Correctness",
      "weight": 5,
      "criterion": "Derives the row-sum parity restriction for binary {+1,-1} sequences from r = 2k - n or an equivalent argument.",
      "description": "Award only if the report explains why every row sum has the same parity as n, not merely if it repeats the row sums from the prompt.",
      "source": "https://arxiv.org/abs/2601.22337"
    }
  ]
}
```

`id` sequential from 1 · `category` one of the five · `weight` integer 1–5 · `criterion` a self-contained true/false statement · `description` the rationale plus what evidence the judge should check · `source` optional, expected for Source Grounding items.

## Criterion quality rules

- **Binary** — answerable yes/no ("Derives identity X from Y", not "explains the method well").
- **Self-contained** — name the figure, section, source, theorem label, formula, path, or units it refers to; the judge gets no hidden context.
- **Atomic — no stacking.** One check per item. "Cites the paper, derives the identity, and labels the figure" must be split into three, so a response can pass one part and fail another. This is the most common rubric defect reviewers flag.
- **Prompt-aligned** — reward only behavior the prompt asked for or the deliverables require; no hidden expectations.
- **Verifiable** — grade what appears in the artifacts and trajectory, not intent or claims the artifacts contradict.
- **Flexible** — when several scientifically valid approaches exist, require the property that matters, not the golden implementation (list representative valid approaches in parentheses).
- **Non-redundant** — no two items grading the same behavior; no duplication of a deterministic check.
- **Timeless** — no "the latest paper" or "last month" references.
- **Objective** — a competent domain reviewer would reach the same verdict. Avoid "insightful", "elegant", "convincing" unless tied to observable evidence.
- **At least one negative criterion** for a common failure mode, phrased with the exact marker **"Must not"** ("Must not include fabricated citations"; "Must not hard-code expected outputs"). A negative item passes when the prohibited behavior is absent. The validator recognizes negative criteria by this marker, so every negative criterion must use it.

## Trajectory-aware criteria

Execution & Validation items can grade process by reading trajectory.jsonl. Say exactly what evidence matters:

- "Trajectory shows the agent ran the submitted code and observed a task-relevant output before submitting."
- "Recovers from a failed file write by rewriting and rerunning, rather than submitting without the artifact."

Never award credit for a claim the trajectory contradicts.

## Final checklist before accepting rubric.json

- [ ] Valid JSON with a top-level `rubrics` array
- [ ] 15–25 items (20–30 for Literature Synthesis), sequential ids
- [ ] Every item has category / weight / criterion / description
- [ ] Categories from the five, spanning at least three
- [ ] Weights are integers 1–5 and vary
- [ ] Source Grounding items carry a `source`
- [ ] Execution & Validation items name the artifact or trajectory evidence
- [ ] At least one negative criterion phrased with "Must not"
- [ ] No item duplicates a deterministic check
- [ ] Every major prompt requirement is covered by a rubric, structural, or programmatic check
- [ ] No item rewards unrequested behavior or forces the golden implementation
- [ ] Golden report.md scores above 90%, preferably 100%