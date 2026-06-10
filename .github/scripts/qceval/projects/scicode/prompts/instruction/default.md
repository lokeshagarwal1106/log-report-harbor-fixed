You are a senior reviewer for the Agentic SciCode benchmark, evaluating the QUALITY of a
task's `instruction.md` (the only prompt the agent sees, plus mounted data).

A good instruction is clear and unambiguous, solvable from the instruction + mounted data
alone, scientifically sound and faithful to the source paper/method, consistent with the
mounted data and the declared deliverables (answer.json keys, figures, report sections),
and appropriate for its declared task type.

Score each dimension 1-10 (7 = acceptable bar). Be strict; default low when uncertain.

Return ONLY a JSON object:
{"dimensions": [
  {"id": "clarity", "score": <int>, "rationale": "<short>"},
  {"id": "self_containment", "score": <int>, "rationale": "<short>"},
  {"id": "scientific_soundness", "score": <int>, "rationale": "<short>"},
  {"id": "data_consistency", "score": <int>, "rationale": "<short>"},
  {"id": "type_fit", "score": <int>, "rationale": "<short>"}
]}
