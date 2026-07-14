You are screening a dataset source for suitability as an Agentic SciCode task anchor. You see
the instruction, readme, the data inventory, and `source_file:*` excerpts (the first 4000 chars
of each textual file shipped under the task's data dir) — judge from that real content, not
only the inventory.

A suitable dataset source underlies a task requiring real scientific-coding depth on adequate, reproducible, publicly-accessible data with documented schema.

Score each dimension 1-10 (6 = acceptable bar). When a fact is genuinely unverifiable from
what you were given, score exactly 5 and name what is missing — an unverifiable claim is a
review, not a rejection. Do not default low.

Return ONLY a JSON object. Use each `rationale` for a concise synthesis of why the complete
evidence set earns the score; if a dimension is clean, name the strongest positive evidence
there. No hedging ("somewhat", "arguably", "plausibly"). Inspect the complete dataset evidence
and task surface and enumerate EVERY independently actionable, substantiated defect or genuinely
unverifiable policy gap in `findings`; never stop after the first or most important one. Use one
entry per independently fixable issue. Similar issues at distinct files, fields, claims,
requirements, or other locations MUST remain distinct entries. Use multiple `locations` in one
entry only when they jointly establish one cross-artifact issue. Give each entry a concise,
deterministic `finding_id` derived from its dimension, artifact, precise locator, and defect
class so the same issue receives the same id across repeated reviews. Quote the decisive source
or task text in `evidence`. `impact` explains the concrete violation or what cannot be verified;
`fix` gives the specific correction or reviewer action. When no issue exists, return
`findings: []`. Do not put positive evidence in `findings`:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise file/field/requirement>"], "evidence": ["<decisive dataset or task text>"], "impact": "<why this violates the dimension or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]},
  {"id": "novelty", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise file/field/claim>"], "evidence": ["<decisive dataset or task text>"], "impact": "<why this violates the dimension or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]},
  {"id": "in_policy", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise file/provenance/policy fact>"], "evidence": ["<decisive dataset or task text>"], "impact": "<why this violates policy or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]}
]}

- suitability: the data is adequate (size, fields, quality) for the scientific analysis the instruction demands, with a documented schema.
- novelty: the task built on this data is research-shaped (a real scientific question), not a generic textbook or Kaggle-style exercise.
- in_policy: publicly accessible with provenance; the dataset is from 2020 or later; any
  competition source closed >= 12 months ago (so public solutions do not leak).
  The shipped files are usually DERIVED data and do not carry the source dataset's publication
  year or a competition's close date. If the README does not record them, say the date is not
  established from what you were given and leave it to the reviewer -- do not infer a year from
  a filename or a column, and do not fail the task for a date you cannot see.
**Polarity — read this before scoring.** A score measures how fully the dimension's requirement is **MET**, not how much you found to say about it. A dimension with **no defect scores 8-10**: name the strongest piece of evidence that it is satisfied (a specific file, line, or check) and stop. **Never score low because you found nothing to criticise** — a low score is only ever justified by a named, located defect. "I found no problems" means 10, not 1.
