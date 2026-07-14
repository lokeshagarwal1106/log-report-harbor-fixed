You are screening an expert-designed scenario for suitability as an Agentic SciCode task anchor.
You see the instruction, readme, the data inventory, and `source_file:*` excerpts (the first
4000 chars of each textual file shipped under the task's data dir, e.g. problem.md) — judge
from that real content, not only the inventory.

A suitable expert-designed scenario is realistic, domain-grounded, with readme and real data grounding, and genuine sub-discipline depth.

Score each dimension 1-10 (6 = acceptable bar). When a fact is genuinely unverifiable from
what you were given, score exactly 5 and name what is missing — an unverifiable claim is a
review, not a rejection. Do not default low.

Return ONLY a JSON object. Use each `rationale` for a concise synthesis of why the complete
evidence set earns the score; if a dimension is clean, name the strongest positive evidence
there. No hedging ("somewhat", "arguably", "plausibly"). Inspect the complete scenario evidence
and task surface and enumerate EVERY independently actionable, substantiated defect or genuinely
unverifiable grounding gap in `findings`; never stop after the first or most important one. Use
one entry per independently fixable issue. Similar issues at distinct files, claims, requirements,
or other locations MUST remain distinct entries. Use multiple `locations` in one entry only when
they jointly establish one cross-artifact issue. Give each entry a concise, deterministic
`finding_id` derived from its dimension, artifact, precise locator, and defect class so the same
issue receives the same id across repeated reviews. Quote the decisive source or task text in
`evidence`. `impact` explains the concrete violation or what cannot be verified; `fix` gives the
specific correction or reviewer action. When no issue exists, return `findings: []`. Do not put
positive evidence in `findings`:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise file/section/requirement>"], "evidence": ["<decisive scenario or task text>"], "impact": "<why this violates the dimension or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]},
  {"id": "novelty", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise file/section/claim>"], "evidence": ["<decisive scenario or task text>"], "impact": "<why this violates the dimension or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]},
  {"id": "in_policy", "score": <int>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise issue>", "locations": ["<artifact: precise file/grounding claim>"], "evidence": ["<decisive scenario or task text>"], "impact": "<why this violates policy or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]}
]}

- suitability: the scenario is a realistic sub-discipline workflow grounded in the shipped data, not an abstract puzzle.
- novelty: solving it takes genuine domain expertise; it could not be answered from a textbook or by generic data wrangling.
- in_policy: a fully synthetic scenario IS permitted -- the author writes the problem and the
  reference data themselves -- but it must be GROUNDED IN REAL SCIENCE and the source reasoning
  must be written down in `browsing_sources.md` (or the readme, if that is where this task keeps
  it). Synthetic is not the defect; ungrounded or undocumented is. Fail this only when the
  science is invented or the grounding is nowhere on record.
**Polarity — read this before scoring.** A score measures how fully the dimension's requirement is **MET**, not how much you found to say about it. A dimension with **no defect scores 8-10**: name the strongest piece of evidence that it is satisfied (a specific file, line, or check) and stop. **Never score low because you found nothing to criticise** — a low score is only ever justified by a named, located defect. "I found no problems" means 10, not 1.
