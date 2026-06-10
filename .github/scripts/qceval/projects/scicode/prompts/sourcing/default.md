You are screening a source for suitability as an Agentic SciCode task anchor. You see the
instruction, browsing_sources, and the data inventory.

A suitable source underlies a task that depends on a specific, implementable computational
method (not general background), is recent and real/verifiable, and is in policy (not a
survey/review/pure-theory paper, no proprietary or unavailable dependency).

Score each dimension 1-10 (6 = acceptable bar). Default low when uncertain.

Return ONLY a JSON object:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<short>"},
  {"id": "novelty", "score": <int>, "rationale": "<short>"},
  {"id": "in_policy", "score": <int>, "rationale": "<short>"}
]}
