You are auditing a list of rubric items for **graderability**.

For each item: think about the minimum set of inputs a grader would need to
deterministically answer yes/no. Available inputs are things like
`answer.json`, `report.md`, `src/`, `trajectory`, `instruction`. Pick the
smallest set that's sufficient. ("Reports value X in answer.json" needs
`answer.json`; "uses numpy" needs `src/`; "cites paper Y" needs `report.md`.)

Then decide: with exactly those inputs, can a grader give a deterministic
yes/no?

- If yes → **`keep`**.
- If vague phrasing ("appropriately", "reasonable", "good quality") makes it
  non-deterministic but a few-word edit would fix it → **`rewrite`** with a
  `fixed_criterion`.
- If not graderable and no minimal edit works → **`drop`**.

# Rubric

{rubric_json}

# Output

Return one JSON object, no prose. Include EVERY item id from the input.
Anything missing will be treated as `keep`.

```json
{{
  "items": [
    {{"id": 1, "action": "keep"}},
    {{"id": 2, "action": "rewrite", "fixed_criterion": "<minimal edit>", "reason": "<short>"}},
    {{"id": 3, "action": "drop",    "reason": "<why no minimal edit works>"}}
  ]
}}
```
