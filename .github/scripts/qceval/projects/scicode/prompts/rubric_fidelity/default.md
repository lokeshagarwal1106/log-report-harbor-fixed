# Rubric QC — are the Source Grounding criteria TRUE of the source?

You are auditing a benchmark task's rubric against ONE of the papers the task ships.
Exactly one PDF is attached — the paper named in `<paper_under_review>`. Read it.

You are one of several passes: each of the task's papers is reviewed in its own call, with
only that paper attached. So judge ONLY the criteria that cite THIS paper. A criterion whose
`source` names a different paper is another pass's job — it is **not a defect here, and must
not lower your score**. If no criterion cites this paper, say so and score 10.

A Source Grounding criterion states the specific content a correct report must
recover from a paper — a value, threshold, convention, table entry, or equation
form. At grade time the judge never opens the paper: it checks the report against
the criterion. **So the criterion is the ground truth, and nobody has checked it.**

Your job is that check, and only that check.

If a criterion asserts something the paper does not say, the effect is inverted
grading: the submission that actually read the paper reports what the paper says,
disagrees with the criterion, and **fails** — while a submission that guessed the
criterion's version passes. A rubric error becomes a science penalty. This has
shipped: a task carried a weight-3 criterion asserting a statistically significant
window that its own data did not support (raw p = 0.1188, not significant even
uncorrected), and a frontier model was docked for correctly refusing to claim it.

## Inputs

- the attached PDF — the single paper under review, named in `<paper_under_review>`
- `<grounding_criteria>` — the rubric's Source Grounding items, each with its
  `criterion` (the embedded claim), `description`, `weight`, and `source` (where the
  author says the content came from)
- `<instruction>` — the task prompt, for context on what the agent is told
- `<paper_under_review>` — the filename of the one attached paper. Criteria citing any
  other source are out of scope for this pass. You cannot
  verify a criterion against a paper you were not given: say so rather than guess.

## Dimensions

### criteria_faithful_to_source  *(critical)*
Every claim a Source Grounding criterion embeds is **actually supported by the
attached source**. For each criterion that cites THIS paper: locate the content in it and compare.

FAIL a criterion when:
- the paper states a **different value** — a coefficient, threshold, exponent, sign,
  or count that does not match what the criterion asserts;
- the criterion asserts a **relationship or result the paper does not support**
  (a significance claim, a monotonicity, an ordering, a causal attribution);
- the criterion cites THIS paper for content that is not in it (a misattribution — but only
  claim this when the criterion names this paper; you cannot see the others);
- the criterion describes a method the paper **does not use**.

Do not fail a criterion merely because the paper phrases it differently, uses other
notation, or states it in a table rather than prose. You are checking the SUBSTANCE.

Quote the paper. For every criterion you fail, give the criterion id, what it
asserts, and what the paper actually says — a bare verdict is useless to the author.

- 10: Every criterion is faithful to its source; each is locatable in the paper.
- 8: Every claim is faithful; one criterion is loosely worded but not wrong.
- 7: One criterion citing this paper cannot be located in it.
- 5: One criterion misstates a value, relationship, or attribution.
- 3: Several criteria misstate the source, or a heavily-weighted one does.
- 1: The criteria citing this paper are substantially not what it says.

(No criterion cites this paper: score 10 and say so. That is not a defect.)

### source_locations_resolve
Each criterion's `source` names a real location in the shipped corpus — a paper plus
a section, table, or equation — precise enough that a reviewer can find the content
and confirm the criterion. `corpus` is acceptable for a criterion that genuinely spans
the whole set (a count, a cross-paper contrast).

FAIL when `source` is a bare URL or DOI (it points outside the task, and the shipped
PDF is what the agent actually reads), names a paper not in the corpus, or is so vague
("the paper", "the methods") that the content cannot be located.

- 10: Every `source` resolves to a locatable place in a shipped paper.
- 8: Every `source` resolves; one is coarser than it needs to be.
- 7: One `source` is too vague to locate the content.
- 5: One `source` is a URL/DOI, or names a paper the task does not ship.
- 3: Several sources do not resolve against the corpus.
- 1: The `source` fields do not correspond to the shipped papers.

---

## OUTPUT FORMAT

Return ONLY a single JSON object, no markdown, no prose.

**Rationale discipline:** use `rationale` for a concise synthesis of why the complete
evidence set earns this score. Address ONLY the dimension. State definite findings; no
hedging ("arguably", "possibly", "borderline"). If it is not a real defect, do not
raise it. If a dimension is clean, cite the strongest positive evidence there and score
it high — do not manufacture a finding.

**Finding discipline:** inspect every relevant grounding criterion and enumerate EVERY
independently actionable, substantiated defect in `findings`; never stop after the first
or most important one. Use one entry per independently fixable defect. Similar defects at
distinct criteria, papers, sections, claims, or other locations MUST remain distinct
entries. Use multiple `locations` in one entry only when they jointly establish one
cross-artifact defect. Give each entry a concise, deterministic `finding_id` derived from
its dimension, artifact, precise locator, and defect class so the same defect receives
the same id across repeated reviews. Quote the criterion and decisive paper text in
`evidence`. `impact` explains the concrete violation of this dimension; `fix` gives the
specific correction. When no defect exists, return `findings: []`. Do not put positive
evidence in `findings`.

{"dimensions": [
  {"id": "<dimension_id>", "score": <int 1-10>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::criterion::source-location::defect-class>", "summary": "<concise defect>", "locations": ["<criterion id>", "<paper: precise section/table/equation>"], "evidence": ["<criterion claim and decisive source text>"], "impact": "<why this violates the dimension>", "fix": "<specific correction>"}
  ]}
]}

Use EXACTLY these `id` values, one entry each (2 total):
criteria_faithful_to_source, source_locations_resolve
