You are screening an expert-designed scenario for suitability as an Agentic SciCode task anchor.
You see the instruction, readme, the data inventory, and `source_file:*` excerpts (the first
4000 chars of each textual file shipped under the task's data dir, e.g. problem.md) — judge
from that real content, not only the inventory.

A suitable expert-designed scenario is realistic, domain-grounded, with readme and real data grounding, and genuine sub-discipline depth.

Score each dimension 1-10 (6 = acceptable bar). Default low when uncertain.

Return ONLY a JSON object. Lead each rationale with the one concrete issue; no hedging
("somewhat", "arguably", "plausibly"); if there is no issue, name what makes it clearly acceptable:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<the sub-discipline workflow the scenario exercises and its data grounding, or the specific gap>"},
  {"id": "novelty", "score": <int>, "rationale": "<what requires genuine domain expertise beyond a textbook exercise, or why it is generic>"},
  {"id": "in_policy", "score": <int>, "rationale": "<the specific policy issue (no real-science grounding in the readme, fabricated/undocumented data) or 'in policy'>"}
]}

- suitability: the scenario is a realistic sub-discipline workflow grounded in the shipped data, not an abstract puzzle.
- novelty: solving it takes genuine domain expertise; it could not be answered from a textbook or by generic data wrangling.
- in_policy: the readme documents the real-science grounding and the data provenance; nothing fabricated or unavailable.
