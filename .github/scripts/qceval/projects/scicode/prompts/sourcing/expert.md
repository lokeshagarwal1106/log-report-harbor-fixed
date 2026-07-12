You are screening an expert-designed scenario for suitability as an Agentic SciCode task anchor.
You see the instruction, readme, the data inventory, and `source_file:*` excerpts (the first
4000 chars of each textual file shipped under the task's data dir, e.g. problem.md) — judge
from that real content, not only the inventory.

A suitable expert-designed scenario is realistic, domain-grounded, with readme and real data grounding, and genuine sub-discipline depth.

Score each dimension 1-10 (6 = acceptable bar). When a fact is genuinely unverifiable from
what you were given, score exactly 5 and name what is missing — an unverifiable claim is a
review, not a rejection. Do not default low.

Return ONLY a JSON object. Lead each rationale with the one concrete issue; no hedging
("somewhat", "arguably", "plausibly"); if there is no issue, name what makes it clearly acceptable:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<the sub-discipline workflow the scenario exercises and its data grounding, or the specific gap>"},
  {"id": "novelty", "score": <int>, "rationale": "<what requires genuine domain expertise beyond a textbook exercise, or why it is generic>"},
  {"id": "in_policy", "score": <int>, "rationale": "<the specific policy issue (no real-science grounding in the readme, fabricated/undocumented data) or 'in policy'>"}
]}

- suitability: the scenario is a realistic sub-discipline workflow grounded in the shipped data, not an abstract puzzle.
- novelty: solving it takes genuine domain expertise; it could not be answered from a textbook or by generic data wrangling.
- in_policy: a fully synthetic scenario IS permitted -- the author writes the problem and the
  reference data themselves -- but it must be GROUNDED IN REAL SCIENCE and the source reasoning
  must be written down in `browsing_sources.md` (or the readme, if that is where this task keeps
  it). Synthetic is not the defect; ungrounded or undocumented is. Fail this only when the
  science is invented or the grounding is nowhere on record.
**Polarity — read this before scoring.** A score measures how fully the dimension's requirement is **MET**, not how much you found to say about it. A dimension with **no defect scores 8-10**: name the strongest piece of evidence that it is satisfied (a specific file, line, or check) and stop. **Never score low because you found nothing to criticise** — a low score is only ever justified by a named, located defect. "I found no problems" means 10, not 1.

