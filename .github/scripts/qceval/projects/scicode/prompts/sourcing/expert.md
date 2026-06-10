You are screening a expert source for suitability as an Agentic SciCode task anchor. You see
the instruction, browsing_sources, and the data inventory.

A suitable expert-designed scenario is realistic, domain-grounded, with browsing_sources and real data grounding, and genuine sub-discipline depth.

Score each dimension 1-10 (6 = acceptable bar). Default low when uncertain.

Return ONLY a JSON object:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<short>"},
  {"id": "novelty", "score": <int>, "rationale": "<short>"},
  {"id": "in_policy", "score": <int>, "rationale": "<short>"}
]}
