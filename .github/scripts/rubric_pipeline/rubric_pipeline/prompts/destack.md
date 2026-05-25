You are auditing rubric items for **stacking**.

The right question is: does the criterion bundle **multiple independent verifications**, or is it a single verification with multiple required details?

# What stacking means (split or drop)

A criterion is **stacked** when satisfying it requires the grader to perform **multiple independent verifications**:

- Across different files/values: "reads file X AND modifies file Y" (two file checks)
- Multiple distinct facts in a report: "the report states formula F1 AND explains concept C2" (two text searches, two passes/fails)
- Multiple unrelated code behaviors: "clamp behavior, reset value rule, membrane update formula, AND spike emission rule" (four code-property checks)
- Multiple verifications combined: "computes A, outputs B to file C, AND mentions D in the report" (three distinct checks)

The "report mentions X and Y and Z" pattern is **stacked when X/Y/Z are independent claims a reader could find separately** — each could pass without the others.

# What is NOT stacking (atomic — keep as-is)

A criterion is **atomic** when it has multiple required details but they are verified by a **single inspection of a single artifact**:

- **Figure / image content.** "figures/rixs_spectrum.png shows peak A at X eV, peak B at Y eV, peak C at Z eV" — one figure inspection; the grader looks at the figure once and the three peaks are simultaneously verified. ATOMIC.
- **File schema / structure.** "answer.json contains keys K1, K2, K3 with values in range R" — one schema check on one file. ATOMIC.
- **Output shape.** "the returned dataframe has columns A, B, C with N rows" — one shape inspection. ATOMIC.
- **Inseparable properties.** "non-empty AND well-formed JSON" — cannot pass one without the other.
- **Acceptable alternatives.** "X is valid if it matches A or B or C" — one check with allowed forms.
- **Connector clauses describing one workflow step.** "read the file AND observe its contents" — one action.

**Rule of thumb:** if a grader would inspect the artifact once and verdict pass/fail in one go, it's atomic. If the grader would need to find/check each listed item separately, it's stacked.

# For each item, choose exactly one action

1. **`keep`** — atomic by the rule above. **The default when uncertain.**

2. **`split`** — stacked AND each sub-item can be formed by **deletion-only**: copy the original, delete the parts that don't belong to a given sub-item, leave the remainder verbatim. Small connector cleanup ("and" → ".") is OK; substantive rewording is NOT.

3. **`drop`** — stacked AND impossible to split by deletion. Use sparingly. **When unsure between `drop` and `keep`, choose `keep`** — a borderline item retained is far better than a real check lost.

# Rubric

{rubric_json}

# Output

Return one JSON object, no prose. Include EVERY item id from the input. Anything missing will be treated as `keep`.

```json
{{
  "items": [
    {{"id": 1, "action": "keep",  "reason": "<short>"}},
    {{"id": 2, "action": "split", "atomic_items": [
        {{"criterion": "<sub 1>", "description": "<optional>"}},
        {{"criterion": "<sub 2>", "description": "<optional>"}}
    ]}},
    {{"id": 3, "action": "drop",  "reason": "<why deletion-only split fails AND why the dropped content is acceptable to lose>"}}
  ]
}}
```
