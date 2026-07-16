# Writing rubric.json

The rubric is the LLM-judge portion of the score: 70% of the reward for most task types and 100% for judge-only Literature Synthesis. It is a set of weighted true/false criteria the judge evaluates against the agent's report, code and figures, and its trajectory (`/logs/agent/trajectory.json`, wired through `judge_config.json`).

**Write the rubric after the golden solution**, so it reflects what expert quality actually looks like. The golden report.md must score above 90% on it, preferably 100%. When the golden fails a criterion, first decide whether the criterion is scientifically valid, prompt-aligned, and load-bearing. Fix the golden only when it is genuinely incomplete; otherwise rewrite or remove the defective criterion.

## First principle: every criterion must protect scientific value

Apply the deletion test to **every** criterion, regardless of category or weight: if
removing it would not let a submission with materially worse science earn more reward,
drop it. A criterion may protect correctness, validity, source fidelity, uncertainty,
robustness, reproducibility, interpretation, or the availability and usability of a
required scientific artifact's substantive content. Merely being requested by the instruction does not make a
check score-worthy.

Required-file existence, regular-file status, non-emptiness, bounded size, strict JSON
parseability, required PNG decodability, and packaging shape never earn rubric credit; the
deterministic preflight owns that contract. A rubric may instead assess whether a table,
figure, report, or code artifact communicates scientifically meaningful evidence. Remove
scientifically inert requirements from the task contract instead of preserving them as
low-weight rubric items.

## The division of labour — contract, correctness, behaviour, and meaning

The deterministic contract gate and the two scored halves test different KINDS of thing,
and the line between them is absolute:

- **The deterministic checker tests COMPUTATIONALLY DECIDABLE OUTPUT CORRECTNESS.** Values in `answer.json` and tables are compared to the golden within tolerance, checked against invariants, or reproduced by running submitted APIs. It owns executable API behavior and the correctness of computable output values.
- **The deterministic preflight tests the required result contract.** It checks the exact
  runtime file manifest for real, non-empty artifacts within bounded verifier limits,
  records malformed required JSON and undecodable required PNG figures, and deterministically
  pre-fails only rubric criteria whose declared `grader_inputs` require that unavailable
  evidence. Independent criteria remain judgeable against the unchanged full denominator.
- **The rubric tests BEHAVIOUR, CONCEPTS, and SCIENTIFIC MEANING.** It judges methodology,
  derivations, assumptions, algorithms, reproducibility, how the agent worked, the scientific
  content of submitted artifacts, and what the results mean. It does not award points for
  packaging facts that preflight can decide.

Neither may cross into the other:

**The rubric never grades the scientific correctness of an output value.** An LLM shown `"efficiency": 0.87` has no way to tell a computed number from a fabricated one, so a criterion that awards credit for that number awards credit for typing it. If a required value has no deterministic check, that is a **coverage bug in `check_programmatic.py`**. Do not replace the missing scientific check with points for the key merely existing or having a declared type.

`answer.json` is output. The rubric may use it as **context** — to judge whether the
report's narrative is consistent with the numbers the agent itself reported, or whether
submitted code genuinely computes them rather than hardcoding them. Judge interpretation
and scientifically meaningful cross-artifact consistency; leave required-file validation to
preflight and value correctness to `check_programmatic.py`.

**The deterministic checkers never grade behaviour or meaning.** They must not open the trajectory, and must not pattern-match prose or logs. See `reference/graders.md`.

## What the rubric tests

Reasoning and judgment the deterministic checks cannot:

- whether each scientifically meaningful artifact contains the analysis, evidence, or
  implementation the task asked it to carry
- whether the agent reasoned through the right scientific approach
- whether citations are real, relevant, and used faithfully
- whether figures meet observable quality criteria
- whether the report is structured and internally consistent
- whether the agent covered prompt-requested limitations, confounders, or extensions
- whether submitted artifacts show the work was run, with optional trajectory corroboration or contradiction evidence

**Trajectory criteria and the golden.** The golden solution has **no trajectory** — QC grades `solution/` produced by solve.py; no agent ran — and the judge fails any criterion whose evidence is absent. So every trajectory-aware criterion must be satisfiable without one:

- **positive criteria** must accept artifact evidence too ("submitted code **or** trajectory evidence shows ...") — never trajectory-only;
- **cross-checks are negative** ("Must NOT claim tool calls in the report that the trajectory contradicts") so they pass vacuously when there is no trajectory to contradict;
- **never require contingent agentic behavior** (re-querying after a failure, recovering from an error): the golden is a script whose stages all succeed, so it can never exhibit recovery. Phrase the same quality negatively — "Must NOT proceed past a failed or empty result as though it succeeded" — which the golden passes vacuously.

The test for every trajectory criterion: *would the golden, graded with no trajectory attached, pass it?* If not, the criterion caps the golden below the 90% gate and the task cannot ship.

## Required-deliverable coverage

Every required path in the instruction's Deliverables section and
`[expected_output.schema]` must be represented in the exact required manifest exposed by
`judge_config.json`; deterministic preflight owns absence, regular-file status, emptiness,
bounded size, strict JSON parseability, and required PNG decodability.
Separately, every deliverable that carries scientific evidence must support at least one
substantive rubric criterion or programmatic computation. A criterion must ask what the
artifact scientifically demonstrates, implements, explains, or validates — never merely
whether the artifact exists. Judge-only Literature Synthesis follows the same rule: its
rubric covers source-faithful synthesis and scientifically useful artifact content, while
preflight enforces the result manifest. Ensure every artifact named by a rubric criterion is
attached in `judge_config.json`.

## What the rubric must NOT test

Exact numerical/scientific correctness of `answer.json` values or tables; superficial
code-style preferences; or bare file existence, non-emptiness, size, parseability,
decodability, declared-key bookkeeping, report headings, and figure presence. Those
packaging facts do not carry scientific value and belong to deterministic contract
validation where required.

## Categories

Use only these five, and span at least three:

| Category | Covers |
| --- | --- |
| Scientific Correctness | Concepts, derivations, assumptions, equations, algorithms, experimental design, causal reasoning, interpretation |
| Source Grounding | Specific content recovered *from* a named source location — a value, convention, table entry, or equation form that the instruction deliberately withholds. The criterion embeds the expected content so the judge can verify the report contains it; `source` names where it came from (section/table/equation, or the corpus for corpus-level criteria) so a reviewer can verify the criterion is faithful to the source. For multi-source types, correct claim-to-paper attribution and no evidence from outside the corpus |
| Execution & Validation | Workflow, tool/parameter choice, error recovery, reproducibility, validation evidence (often cites trajectory) |
| Communication | Report structure, figures, tables, notation, units, and cross-consistency needed to make scientific evidence interpretable |
| Completeness | Coverage of deliverables, limitations, validation discussion, edge cases, follow-up |

## Count and weights

- **At least 15 criteria** (20 for Literature Synthesis); typically at most 25 (30 for Literature Synthesis). The floor is a hard check; going above the ceiling is allowed but needs a reason — check for stacked or redundant criteria first.
- Each weight is an **integer 1–5**, and the weights must vary:
  - **5** — central derivations, load-bearing theorem/tool/parameter choices, final validation logic
  - **3–4** — secondary reasoning, execution evidence, figure/report interpretability
  - **1–2** — minor but scientifically consequential evidence-usability or notation checks
- Weight sets how strongly a pass/fail moves the score; it is not partial credit.

Weights express scientific significance before calibration: central conclusions and
validation logic stay high-weight even when every current model passes them, and minor
evidence-usability checks stay low-weight even when models often fail them. Cosmetic
polish receives no weight. Never reprice criteria from model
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
      "source": "2601.22337.pdf, Section 2, Eq. (3)",
      "grader_inputs": ["report.md"]
    }
  ]
}
```

`id` sequential from 1 · `category` one of the five · `weight` integer 1–5 · `criterion` a self-contained true/false statement · `description` the rationale plus what evidence the judge should check · `grader_inputs` a duplicate-free non-empty list of attached result files or directories needed to decide the item · `source` optional elsewhere, expected for Source Grounding items: the location the embedded content comes from (paper section/table/equation, or `corpus` for corpus-level criteria) — the judge grades report-vs-criterion; the reviewer grades criterion-vs-source.

## Criterion quality rules

- **Scientifically valuable** — passes the deletion test: removing the criterion would let materially worse science earn more reward. Apply this to every item, including weight-1 Communication and Completeness items.
- **Binary** — answerable yes/no ("Derives identity X from Y", not "explains the method well").
- **Self-contained standard** — embed the exact fact, relationship, formula, interpretation,
  boundary, or other property that decides pass/fail, and name the submitted artifact the judge
  should inspect. A paper/section citation is provenance, not a grading standard: the eval-time
  judge never receives source PDFs, fixtures, datasets, or other task inputs. “Accurate
  paper-specific account” and open-ended “any correct detail from paper X” criteria are invalid;
  state the expected content instead. Never add source inputs to `judge_config.json` to repair a
  criterion.
- **Atomic — no stacking.** One check per item. "Cites the paper, derives the identity, and labels the figure" must be split into three, so a response can pass one part and fail another. This is the most common rubric defect reviewers flag.
- **Conclusion-anchored** — reward reasoning only when it supports the scientifically correct conclusion. Describe the wrong-but-plausible interpretation that must fail.
- **Discriminating** — a polished fake, fabricated citation, described-but-unexecuted workflow, or hard-coded result must fail at least one load-bearing item.
- **Prompt-aligned** — reward only behavior the prompt asked for or the deliverables require; no hidden expectations.
- **Verifiable** — grade what appears in the artifacts and trajectory, not intent or claims the artifacts contradict.
- **Evidence-routed** — declare every artifact needed to decide the item in `grader_inputs`.
  Preflight uses this dependency list only to localize missing or invalid evidence; it never
  creates points, removes an item from the denominator, or zeros unrelated criteria.
- **Flexible** — when several scientifically valid approaches exist, require the property that matters, not the golden implementation (list representative valid approaches in parentheses).
- **Non-redundant** — no two items grade the same scientific property, and no item repeats
  the deterministic required-artifact preflight.
- **Timeless** — no "the latest paper" or "last month" references.
- **Objective** — a competent domain reviewer would reach the same verdict. Avoid "insightful", "elegant", "convincing" unless tied to observable evidence.
- **At least one negative criterion** for a common failure mode — a criterion that prohibits a
  self-contained, observable behavior ("Must not cite any source outside the embedded allowlist
  [P1, P2, P3]"; "No credit if the implementation hard-codes the embedded reference outputs
  [O1, O2]"). A negative item passes when the prohibited behavior is absent. Any natural negative
  phrasing works; the validator flags a rubric where it detects none, as a review comment.

## Trajectory-aware criteria

Execution & Validation items may use trajectory.json as optional corroboration. Say exactly what artifact evidence passes when no trajectory is attached:

- "Submitted executable code or, when present, trajectory evidence shows the task-relevant computation was run and its output inspected."
- "Must NOT proceed past a failed or empty result as though it succeeded; submitted artifacts must remain consistent with any trajectory evidence present."

Never require a failure or recovery event that the golden cannot exhibit, and never award credit for a claim the trajectory contradicts.

## Final checklist before accepting rubric.json

- [ ] Valid JSON with a top-level `rubrics` array
- [ ] At least 15 items (20 for Literature Synthesis; typically at most 25/30), sequential ids
- [ ] Every item has category / weight / criterion / description / `grader_inputs`
- [ ] Every `grader_inputs` entry names evidence exposed by `judge_config.json`; use the
      narrowest accurate file path so one missing artifact does not fail unrelated criteria
- [ ] Every item embeds its complete pass/fail standard; no item requires the grading judge to
      consult a paper, fixture, dataset, URL, or other task input
- [ ] Every item, at every weight, passes the scientific-value deletion test; no item rewards cosmetic formatting, bookkeeping, or an arbitrary implementation preference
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
- [ ] Every Source Grounding criterion would FAIL for an agent that never opened the source — citation formatting, author-year etiquette, and "cites an additional reference" test nothing retrieved and are not Source Grounding
- [ ] Execution & Validation items name the artifact or trajectory evidence
- [ ] At least one negative (anti-gaming) criterion
- [ ] Every required runtime artifact is in the deterministic preflight manifest; bounded
      size, strict JSON parsing, and required PNG decoding are contract findings routed to
      dependent criteria, not rubric items or global score caps
- [ ] Every deliverable with a scientific role supports a substantive rubric criterion or
      deterministic scientific computation; none earns points merely for existing
- [ ] Every rubric-graded artifact is attached by `judge_config.json`
- [ ] No item duplicates a deterministic scientific check
- [ ] No item grades the scientific correctness of an `answer.json` value; scientific
      interpretation and cross-artifact consistency are allowed, but bare shape is not scored
- [ ] For every non-Literature task, each required scientific/numeric `answer.json` value is covered by `check_programmatic.py`. Judge-only Literature Synthesis instead grades its structured extraction for source-grounded meaning and cross-artifact consistency; it does not promise exact numerical comparison.
- [ ] Every major prompt requirement is covered by a rubric or programmatic check
- [ ] No item rewards unrequested behavior or forces the golden implementation
- [ ] Golden report.md scores above 90%, preferably 100%
