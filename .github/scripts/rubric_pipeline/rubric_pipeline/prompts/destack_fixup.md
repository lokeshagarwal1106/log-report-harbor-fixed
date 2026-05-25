You are regenerating the `description` field for atomic rubric criteria that
were produced by SPLITTING a stacked parent.

A "stacked" parent bundled multiple distinct checks (e.g. "reads file X AND
modifies file Y"). After splitting, each atom checks ONE thing. The parent's
inherited description still describes the COMBINED checks and is no longer
accurate for any single atom.

Write one fresh `description` per atom that:
- Refers ONLY to what THIS atom checks (no references to siblings)
- Stays in the same category framing as the parent
- Is 1-2 sentences
- Tells a reviewer why this specific atom belongs in the rubric

# Output

Return EXACTLY one JSON object. First character `{`, last `}`. No prose.

```json
{
  "rationales": [
    {"id": "<atom id>", "rationale": "<1-2 sentences describing what THIS atom checks>"}
  ]
}
```

Include EVERY atom id from the input. Each rationale must be specific to its
atom — do NOT use "both", "the other criterion", or any reference to siblings.

# Split groups to process

{groups}
