# Writing rubric.json

The rubric is the LLM-judge portion of the score: 70% of the reward for most task types, 85% for Literature Synthesis. It is a set of weighted true/false criteria the judge evaluates against the agent's report, code and figures, and its trajectory (`/logs/agent/trajectory.json`, wired through `judge_config.json`).

**Write the rubric after the golden solution**, so it reflects what expert quality actually looks like. The golden report.md must score above 90% on it, preferably 100%. When the golden fails a criterion, first decide whether the criterion is scientifically valid, prompt-aligned, and load-bearing. Fix the golden only when it is genuinely incomplete; otherwise rewrite or remove the defective criterion.

## The division of labour — output vs behaviour and meaning

The two halves of the grade test different KINDS of thing, and the line between them is absolute:

- **The deterministic checkers test OUTPUT.** What the agent produced: the values in `answer.json`, the artifacts on disk, schema and types. An output is graded by **computing on it** — compared to the golden within tolerance, checked against an invariant, reproduced by re-running the submitted code. This is the only place output correctness is decided.
- **The rubric tests BEHAVIOUR and MEANING.** How the agent worked (the trajectory: did it actually run the tools, use each observation downstream, recover from errors) and what it understood (the report: is the method justified, the interpretation sound, the limitations real, the citations faithful). No computation settles these; only a reader can.

Neither may cross into the other:

**The rubric never grades an output value.** Not because it would duplicate a checker — because the judge **cannot verify one**. An LLM shown `"efficiency": 0.87` has no way to tell a computed number from a fabricated one, so a criterion that awards credit for that number awards credit for typing it. That is exactly how an agent gets full marks without doing the work. If a required value has no deterministic check, that is a **coverage bug in `check_programmatic.py`** — fix the checker; it is not a licence for the rubric to grade the value.

`answer.json` is output. The rubric may use it as **context** — to judge whether the report's narrative is consistent with the numbers the agent itself reported, or whether the submitted code genuinely computes them rather than hardcoding them — but **no criterion may be satisfied by the content of `answer.json`**. Judge the interpretation of a value, never the value.

**The deterministic checkers never grade behaviour or meaning.** They must not open the trajectory, and must not pattern-match prose or logs. See `reference/graders.md`.

## What the rubric tests

Reasoning and judgment the deterministic checks cannot:

- whether the agent reasoned through the right scientific approach
- whether citations are real, relevant, and used faithfully
- whether figures meet observable quality criteria
- whether the report is structured and internally consistent
- whether the agent covered prompt-requested limitations, confounders, or extensions
- whether the trajectory shows the work was actually run (ran the code, observed the output, recovered from errors)

**Trajectory criteria and the golden.** The golden solution has **no trajectory** — QC grades `solution/` produced by solve.py; no agent ran — and the judge fails any criterion whose evidence is absent. So every trajectory-aware criterion must be satisfiable without one:

- **positive criteria** must accept artifact evidence too ("submitted code **or** trajectory evidence shows ...") — never trajectory-only;
- **cross-checks are negative** ("Must NOT claim tool calls in the report that the trajectory contradicts") so they pass vacuously when there is no trajectory to contradict;
- **never require contingent agentic behavior** (re-querying after a failure, recovering from an error): the golden is a script whose stages all succeed, so it can never exhibit recovery. Phrase the same quality negatively — "Must NOT proceed past a failed or empty result as though it succeeded" — which the golden passes vacuously.

The test for every trajectory criterion: *would the golden, graded with no trajectory attached, pass it?* If not, the criterion caps the golden below the 90% gate and the task cannot ship.

## What the rubric must NOT test

Output. Exact `answer.json` values, file existence, schema/keys, code style — all of it belongs to the deterministic checkers, and none of it is verifiable by a judge.

## Categories

Use only these five, and span at least three:

| Category | Covers |
| --- | --- |
| Scientific Correctness | Concepts, derivations, assumptions, equations, algorithms, experimental design, causal reasoning, interpretation |
| Source Grounding | Specific content recovered *from* a named source location — a value, convention, table entry, or equation form that the instruction deliberately withholds. The criterion embeds the expected content so the judge can verify the report contains it; `source` names where it came from (section/table/equation, or the corpus for corpus-level criteria) so a reviewer can verify the criterion is faithful to the source. For multi-source types, correct claim-to-paper attribution and no evidence from outside the corpus |
| Execution & Validation | Workflow, tool/parameter choice, error recovery, reproducibility, validation evidence (often cites trajectory) |
| Communication | Report structure, figures, tables, notation, units, cross-consistency, no placeholders |
| Completeness | Coverage of deliverables, limitations, validation discussion, edge cases, follow-up |

## Count and weights

- **At least 15 criteria** (20 for Literature Synthesis); typically at most 25 (30 for Literature Synthesis). The floor is a hard check; going above the ceiling is allowed but needs a reason — check for stacked or redundant criteria first.
- Each weight is an **integer 1–5**, and the weights must vary:
  - **5** — central derivations, load-bearing theorem/tool/parameter choices, final validation logic
  - **3–4** — secondary reasoning, execution evidence, figure/report interpretability
  - **1–2** — minor communication or notation polish
- Weight sets how strongly a pass/fail moves the score; it is not partial credit.

Weights express scientific significance before calibration: central conclusions and
validation logic stay high-weight even when every current model passes them, and minor
polish stays low-weight even when models often fail it. Never reprice criteria from model
pass/fail rates. If calibration exposes an easy task, add or strengthen a prompt-aligned,
load-bearing discriminator instead.

## Grade correct conclusions, not plausible activity

A fluent derivation, a described workflow, or agreement between report and figure is not
enough when it ends at the wrong scientific conclusion. Tie reasoning criteria to the
correct conclusion and to evidence that the relevant execution occurred. Self-consistency
is necessary, not sufficient: several artifacts can repeat the same fabricated value.

Keep the `criterion` a short, verb-led, atomic assertion. Put the application detail in
`description`: the evidence the judge must inspect, the correct interpretation, and the
specific plausible-but-wrong reading that must fail. Formulas, paths, theorem labels, or
thresholds may remain in the criterion when they are required to make it self-contained;
do not ban useful specificity merely to shorten the line.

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

`id` sequential from 1 · `category` one of the five · `weight` integer 1–5 · `criterion` a self-contained true/false statement · `description` the rationale plus what evidence the judge should check · `source` optional elsewhere, expected for Source Grounding items: the location the embedded content comes from (paper section/table/equation, or `corpus` for corpus-level criteria) — the judge grades report-vs-criterion; the reviewer grades criterion-vs-source.

## Criterion quality rules

- **Binary** — answerable yes/no ("Derives identity X from Y", not "explains the method well").
- **Self-contained** — name the figure, section, source, theorem label, formula, path, or units it refers to; the judge gets no hidden context.
- **Atomic — no stacking.** One check per item. "Cites the paper, derives the identity, and labels the figure" must be split into three, so a response can pass one part and fail another. This is the most common rubric defect reviewers flag.
- **Conclusion-anchored** — reward reasoning only when it supports the scientifically correct conclusion. Describe the wrong-but-plausible interpretation that must fail.
- **Discriminating** — a polished fake, fabricated citation, described-but-unexecuted workflow, or hard-coded result must fail at least one load-bearing item.
- **Prompt-aligned** — reward only behavior the prompt asked for or the deliverables require; no hidden expectations.
- **Verifiable** — grade what appears in the artifacts and trajectory, not intent or claims the artifacts contradict.
- **Flexible** — when several scientifically valid approaches exist, require the property that matters, not the golden implementation (list representative valid approaches in parentheses).
- **Non-redundant** — no two items grading the same behavior; no duplication of a deterministic check.
- **Timeless** — no "the latest paper" or "last month" references.
- **Objective** — a competent domain reviewer would reach the same verdict. Avoid "insightful", "elegant", "convincing" unless tied to observable evidence.
- **At least one negative criterion** for a common failure mode — a criterion that prohibits a behavior ("Must not include fabricated citations"; "No credit if expected outputs are hard-coded"). A negative item passes when the prohibited behavior is absent. Any natural negative phrasing works; the validator flags a rubric where it detects none, as a review comment.

## Trajectory-aware criteria

Execution & Validation items can grade process by reading trajectory.json. Say exactly what evidence matters:

- "Trajectory shows the agent ran the submitted code and observed a task-relevant output before submitting."
- "Recovers from a failed file write by rewriting and rerunning, rather than submitting without the artifact."

Never award credit for a claim the trajectory contradicts.

## Final checklist before accepting rubric.json

- [ ] Valid JSON with a top-level `rubrics` array
- [ ] At least 15 items (20 for Literature Synthesis; typically at most 25/30), sequential ids
- [ ] Every item has category / weight / criterion / description
- [ ] Categories from the five, spanning at least three
- [ ] Weights are integers 1–5 and vary
- [ ] Source Grounding items carry a `source`
- [ ] `source` names WHERE the content came from — paper + section/table/equation, or
      `corpus` for a criterion spanning the set. Never a URL or DOI: the agent reads the
      mounted paper, so a link is not a place anyone can check the criterion against.
      `validate_task.py` fails this.
- [ ] Every Source Grounding item pins content **only the source supplies** — not the
      paper's title, not something `instruction.md` already states, not general domain
      knowledge, and not a contentless "grounds X in paper Y". A criterion a model can
      satisfy without opening the source tests nothing while still carrying weight
      (QC: `source_grounding_requires_the_source`).
- [ ] Every Source Grounding claim is **what the paper actually says**. The grading judge
      never opens the paper — it checks the report against your criterion, so your
      criterion IS the ground truth. Assert a value the paper does not have and you
      invert the grade: the submission that read the paper fails, the one that guessed
      passes (QC: `rubric_source_fidelity`, which reads the corpus and checks you).
- [ ] Every Source Grounding item pins content **only the source supplies** — not the
      paper's title, not something the instruction already states, not general domain
      knowledge, and not a contentless "grounds X in paper Y". QC blocks on this
      (`source_grounding_requires_the_source`): a grounding criterion a model can
      satisfy without opening the source tests nothing while still carrying weight. naming the location (or the corpus)
- [ ] Every Source Grounding criterion would FAIL for an agent that never opened the source — citation formatting, author-year etiquette, and "cites an additional reference" test nothing retrieved and are not Source Grounding
- [ ] Execution & Validation items name the artifact or trajectory evidence
- [ ] At least one negative (anti-gaming) criterion
- [ ] No item duplicates a deterministic check
- [ ] No item is satisfiable by `answer.json` content — the rubric grades meaning and behaviour, never output values (a judge cannot tell a computed number from a typed one)
- [ ] Every required `answer.json` value IS covered by `check_programmatic.py` — a value no checker tests is a value nobody tests
- [ ] Every major prompt requirement is covered by a rubric, structural, or programmatic check
- [ ] No item rewards unrequested behavior or forces the golden implementation
- [ ] Golden report.md scores above 90%, preferably 100%
