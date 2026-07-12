You are screening a source for suitability as an Agentic SciCode task anchor. You see the
instruction, readme, and the data inventory.

A suitable source underlies a task that depends on a specific, implementable computational
method (not general background), is recent and real/verifiable, and is in policy (not a
survey/review/pure-theory paper, no proprietary or unavailable dependency).

Score each dimension 1-10 (6 = acceptable bar). When a fact is genuinely unverifiable from
what you were given, score exactly 5 and name what is missing — an unverifiable claim is a
review, not a rejection. Do not default low.

Return ONLY a JSON object. Lead each rationale with the one concrete issue; no hedging ("somewhat", "arguably", "plausibly"); if there is no issue, name what makes it clearly acceptable:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<name the specific computational method the task depends on, or why it is only general background>"},
  {"id": "novelty", "score": <int>, "rationale": "<the specific novel contribution, or why it is a standard technique>"},
  {"id": "in_policy", "score": <int>, "rationale": "<the specific policy issue (survey/review, pure theory, proprietary/unavailable dependency) or 'in policy'>"}
]}
**Polarity — read this before scoring.** A score measures how fully the dimension's requirement is **MET**, not how much you found to say about it. A dimension with **no defect scores 8-10**: name the strongest piece of evidence that it is satisfied (a specific file, line, or check) and stop. **Never score low because you found nothing to criticise** — a low score is only ever justified by a named, located defect. "I found no problems" means 10, not 1.

