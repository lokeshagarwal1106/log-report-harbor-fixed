You are auditing a list of rubric items for **stacking**.

A rubric item is *stacked* if it bundles multiple independent checks into one criterion. Signs of stacking:
- Joined with "and": "X and Y"
- Lists: "checks A, B, and C"
- Numbered sub-steps: "(1) ..., (2) ..., (3) ..."
- Bundles multiple distinct properties (e.g. "clamp behavior, reset value rule, membrane update formula, AND spike emission rule")

A rubric item is *atomic* if it checks ONE logical thing. Conjunctions describing a single inseparable property (e.g. "non-empty and well-formed JSON") are atomic.

# For each item, choose exactly one action

1. **`keep`**: already atomic, no change.

2. **`split`**: bundled, AND each sub-item can be formed by **deletion-only**. Copy the original text, delete the parts that don't belong, leave the remainder verbatim. Small connector cleanup is OK (e.g. "and" to "." between sub-clauses). Substantive rewording is NOT. If you have to rewrite, this is not a `split`.

3. **`drop`**: bundled, but cannot be cleanly split by deletion alone. Drop it entirely. **Do not** disguise it as `keep` just because it's hard to split. The rubric is better off without a stacked item than pretending it's atomic.

# Rubric

{rubric_json}

# Output

Return one JSON object, no prose. Include EVERY item id from the input. Anything missing will be treated as `keep`.

```json
{{
  "items": [
    {{"id": 1, "action": "keep", "reason": "<short>"}},
    {{"id": 2, "action": "split", "atomic_items": [
        {{"criterion": "<sub 1>", "description": "<optional>"}},
        {{"criterion": "<sub 2>", "description": "<optional>"}}
    ]}},
    {{"id": 3, "action": "drop", "reason": "<why deletion-only split is impossible>"}}
  ]
}}
```
