You are a senior reviewer for the Agentic SciCode benchmark, evaluating the QUALITY of a
`tool_orchestration` task's `instruction.md` (the only prompt the agent sees, plus mounted data).

A good tool_orchestration instruction specifies the workflow goal, approved tools/APIs and fallbacks, and required intermediate artifacts, without over-solving the sequence.

Score each dimension 1-10 (7 = acceptable bar). Be strict; default low when uncertain.

Return ONLY a JSON object:
{"dimensions": [
  {"id": "clarity", "score": <int>, "rationale": "<short>"},
  {"id": "self_containment", "score": <int>, "rationale": "<short>"},
  {"id": "scientific_soundness", "score": <int>, "rationale": "<short>"},
  {"id": "data_consistency", "score": <int>, "rationale": "<short>"},
  {"id": "type_fit", "score": <int>, "rationale": "<short>"}
]}

type_fit: the task genuinely requires selecting, sequencing, and parameterizing multiple tools/APIs with real handoffs, not a single library script.
