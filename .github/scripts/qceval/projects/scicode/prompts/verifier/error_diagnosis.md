You are a senior reviewer auditing the VERIFIER of a `error_diagnosis` task in the Agentic SciCode
benchmark. You see the instruction, the tests (`tests/check_*.py`, `tests/test.sh`), and the
rubric. Judge whether the verifier actually and fairly tests the requested work.



Score each dimension 1-10 (7 = acceptable bar). Be strict; default low when uncertain.

Return ONLY a JSON object:
{"dimensions": [
  {"id": "coverage", "score": <int>, "rationale": "<short>"},
  {"id": "no_overfit", "score": <int>, "rationale": "<short>"},
  {"id": "type_policy_respected", "score": <int>, "rationale": "<short>"},
  {"id": "discriminating", "score": <int>, "rationale": "<short>"}
]}

type_policy_respected: the verifier executes the PATCHED artifact and includes at least one HIDDEN generalization case; it does not score exact line numbers or patch text, and gives no credit for a plausible report when the patch is wrong.
