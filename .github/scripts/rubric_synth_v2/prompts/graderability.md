You are auditing a list of rubric items for **graderability**.

For each item, do two things:

1. **Declare** the minimum set of inputs a grader needs to judge it.
   Available kinds:
   - `"answer.json"` (the agent's structured answer file)
   - `"report.md"` (or another specific file the criterion references)
   - `"src/"` (the agent's source code)
   - `"trajectory"` (the agent's reasoning trace)
   - `"instruction"` (the task instruction)

   Pick the **smallest** set. "Reports value X in answer.json" needs `["answer.json"]`. "Uses numpy" needs `["src/"]`. "Cites paper Y" needs `["report.md"]`.

2. **Decide** whether a grader with exactly those inputs can deterministically answer yes/no.
   - Flag vague phrasing ("appropriately", "reasonable", "good quality") that can't be deterministically answered.
   - If fixable with a few-word minimal edit, `rewrite` it.
   - Otherwise, `drop` it.

# For each item, choose exactly one action

1. **`keep`**: graderable as written. Provide `grader_inputs`.
2. **`rewrite`**: graderable after a minimal edit. Provide `grader_inputs` and `fixed_criterion`.
3. **`drop`**: not graderable and not minimally fixable.

# Rubric

{rubric_json}

# Output

Return one JSON object, no prose. Include EVERY item id from the input. Anything missing will be treated as `keep` with `grader_inputs: ["answer.json"]`.

```json
{{
  "items": [
    {{"id": 1, "action": "keep",    "grader_inputs": ["answer.json"]}},
    {{"id": 2, "action": "rewrite", "grader_inputs": ["src/"],          "fixed_criterion": "<minimal edit>", "reason": "<short>"}},
    {{"id": 3, "action": "drop",    "reason": "<why no minimal edit works>"}}
  ]
}}
```
