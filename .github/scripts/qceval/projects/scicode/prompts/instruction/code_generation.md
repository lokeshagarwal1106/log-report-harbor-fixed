You are a senior reviewer for the Agentic SciCode benchmark, evaluating the QUALITY of a
`code_generation` task's `instruction.md` (the only prompt the agent sees, plus mounted data).

A good code_generation instruction:
- specifies an exact, importable public API (module path, function/class names, signatures);
- defines inputs, outputs, units, shapes, numerical tolerances, and invalid-input behavior;
- gives enough scientific detail to implement the source method faithfully WITHOUT pasting a
  full copy-paste solution or pseudocode;
- does NOT contain harness/file-writing boilerplate (mkdir, echo to results) the agent shouldn't see;
- is internally consistent with the mounted data and the declared deliverables.

Score each dimension 1-10 (1 unacceptable, 7 acceptable bar, 10 excellent). Be strict;
default low when uncertain.

Return ONLY a JSON object:
{"dimensions": [
  {"id": "clarity", "score": <int>, "rationale": "<short>"},
  {"id": "self_containment", "score": <int>, "rationale": "<short>"},
  {"id": "scientific_soundness", "score": <int>, "rationale": "<short>"},
  {"id": "data_consistency", "score": <int>, "rationale": "<short>"},
  {"id": "type_fit", "score": <int>, "rationale": "<short>"}
]}

- clarity: precise, unambiguous, complete API + I/O contract.
- self_containment: solvable from the instruction + mounted data alone; no external lookups needed.
- scientific_soundness: the method/algorithm described is scientifically correct and faithful to the source.
- data_consistency: deliverable keys, figures, and references match the mounted data and task.toml.
- type_fit: genuinely a code_generation task (reusable code is the deliverable), not a mislabeled E2E/analysis task.
