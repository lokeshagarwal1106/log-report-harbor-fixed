You are auditing a list of rubric items for **validity**.

Two questions per item:
1. Is this a real, testable property given the task spec below?
2. Would the EXPERT's solution (whose reasoning trajectory is below) satisfy this item? If the expert would NOT satisfy it, the rubric is broken (it would penalize the gold standard).

# For each item, choose exactly one action

1. **`keep`**: passes both checks, no change.
2. **`fix`**: fails one of the checks, BUT can be repaired with a few-word edit, a minor 1-3 word addition, or by deleting a clause. The intent must remain the expert's. Provide `fixed_criterion`.
3. **`drop`**: fails one of the checks and cannot be repaired with minimal modification.

# Task spec

{instruction}

# Expert trajectory

{trajectory}

# Rubric

{rubric_json}

# Output

Return one JSON object, no prose. Include EVERY item id from the input. Anything missing will be treated as `keep`.

```json
{{
  "items": [
    {{"id": 1, "action": "keep"}},
    {{"id": 2, "action": "fix",  "fixed_criterion": "<minimal edit>", "fixed_description": "<optional>", "reason": "<short>"}},
    {{"id": 3, "action": "drop", "reason": "<why no minimal fix exists>"}}
  ]
}}
```
