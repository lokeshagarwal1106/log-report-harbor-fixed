You are a senior reviewer auditing the VERIFIER of a `hypothesis_validation` task in the Agentic SciCode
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

type_policy_respected: design.md is a required artifact, the controlled verdict is validated, numeric metrics are checked within tolerance, and the code reruns to reproduce answer.json.
