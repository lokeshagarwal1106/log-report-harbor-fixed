You are screening a source PAPER for suitability as an Agentic SciCode task anchor. You see
the instruction, readme, the data inventory, and the source paper(s) themselves, attached as
documents (a `skipped_documents` note lists any PDF the attachment caps dropped).

`<evaluation_date>` is the sole current-date reference for this review. Compare every
document date to it, not to your training cutoff or an inferred present date. A paper dated
on or before `<evaluation_date>` is not future-dated; only a date after it may be described
as future-dated.

A suitable paper:
- is recent. Single-paper: the paper is published (or first submitted) after 2025-08-31.
  Multi-paper: the PRIMARY anchor -- the one whose method or result the task reproduces --
  after 2025-08-31, every other paper after 2025-03-31. Read the date OUT OF THE ATTACHED
  DOCUMENT: the arXiv submission line, the venue/copyright line, the "Preprint" header. A
  filename is not evidence; where filename and document disagree, the document wins. If a paper
  is attached and you cannot establish its date, say so and score 5;
- presents a genuinely NOVEL computational method (a specific algorithm / model / estimator),
  not a survey, review, or pure-theory paper;
- is implementable in Python (or R) with well-defined inputs and outputs;
- anchors a task that depends on the paper's specific contribution, not general background.

Score each dimension 1-10 (6 = acceptable bar). When a fact is genuinely unverifiable from
what you were given, score exactly 5 and name what is missing — an unverifiable claim is a
review, not a rejection. Do not default low.

Return ONLY a JSON object. Use each `rationale` for a concise synthesis of why the complete
evidence set earns the score; if a dimension is clean, name the strongest positive evidence
there. No hedging ("somewhat", "arguably", "plausibly"). Inspect the complete paper and task
surface and enumerate EVERY independently actionable, substantiated defect or genuinely
unverifiable policy gap in `findings`; never stop after the first or most important one. Use one
entry per independently fixable issue. Similar issues at distinct papers, sections, claims,
requirements, or other locations MUST remain distinct entries. Use multiple `locations` in one
entry only when they jointly establish one cross-artifact issue. Give each entry a concise,
deterministic `finding_id` derived from its dimension, artifact, precise locator, and defect class
so the same issue receives the same id across repeated reviews. Quote the decisive paper or task
text in `evidence`. `impact` explains the concrete violation or what cannot be verified; `fix`
gives the specific correction or reviewer action. When no issue exists, return `findings: []`.
Do not put positive evidence in `findings`:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise paper section/requirement>"], "evidence": ["<decisive paper or task text>"], "impact": "<why this violates the dimension or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]},
  {"id": "novelty", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise paper section/claim>"], "evidence": ["<decisive paper or task text>"], "impact": "<why this violates the dimension or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]},
  {"id": "in_policy", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise paper date/type/policy fact>"], "evidence": ["<decisive paper or task text>"], "impact": "<why this violates policy or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]}
]}

- suitability: a real, implementable computational method with defined I/O underlies the task.
- novelty: the paper introduces a specific new method the task must reproduce (not textbook/general knowledge).
- in_policy: recent enough, not a survey/review/pure-theory, and the source is real and verifiable.
**Polarity — read this before scoring.** A score measures how fully the dimension's requirement is **MET**, not how much you found to say about it. A dimension with **no defect scores 8-10**: name the strongest piece of evidence that it is satisfied (a specific file, line, or check) and stop. **Never score low because you found nothing to criticise** — a low score is only ever justified by a named, located defect. "I found no problems" means 10, not 1.
