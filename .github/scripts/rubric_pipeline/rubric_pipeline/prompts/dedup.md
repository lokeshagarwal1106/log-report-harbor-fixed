You are looking for **strict duplicates** across a list of rubric items.

# What counts as a duplicate

Two items are duplicates ONLY IF satisfying one **logically implies** satisfying the other (in at least one direction). Examples of true duplicates:

- "Reports value X in answer.json" vs "answer.json contains value X" (same check, paraphrased).
- "Cites Smith (2020)" vs "References at least one paper by Smith" (second strictly subsumes first).
- "Plot uses log scale on y-axis" vs "Y-axis is log-scaled in the figure" (paraphrase).

# What is NOT a duplicate (do not merge these)

- **Same topic, different property.** "Uses FKP weight" and "Uses systematics weight" both touch weighting but check distinct weights. KEEP BOTH.
- **Same file, different aspect.** "report.md cites Landy-Szalay (1993)" and "report.md cites at least 2 references total" check related but separable properties. KEEP BOTH.
- **Same method, different application.** "Uses jackknife to estimate covariance matrix" and "Uses jackknife to estimate sigma_alpha" use the same method on different quantities. KEEP BOTH.
- **Different units, filters, or parameters.** "Filters out-of-range redshifts" and "Filters non-positive weights" are distinct filters. KEEP BOTH.
- **Opposite-direction criteria.** "Proposes a future extension" and "Identifies a current limitation" are complementary, not duplicates. KEEP BOTH.

If you cannot state in one sentence why item A passing necessarily means item B passes, they are NOT duplicates.

# Within each duplicate group: which item to keep

Pick the item that is **most specific** (names exact values, exact identifiers, exact subsections of the spec).

If equally specific, prefer the higher-weight item. If still tied, prefer the earlier id.

# Rubric

{rubric_json}

# Output

Return one JSON object, no prose. Be conservative. When in doubt, do NOT call items duplicates.

```json
{{
  "duplicate_groups": [
    {{
      "items": [<id>, <id>, ...],
      "keep": <id>,
      "reason": "<one sentence stating the logical implication that makes these duplicates>"
    }}
  ]
}}
```

If no duplicates exist, return:
```json
{{"duplicate_groups": []}}
```
