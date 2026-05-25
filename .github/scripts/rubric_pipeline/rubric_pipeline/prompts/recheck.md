You are doing an INDEPENDENT re-evaluation of a SINGLE rubric criterion against an agent's trajectory.

You have no visibility into any prior evaluation of this criterion. Treat this as a fresh judgment.

# Internal process (DO NOT write these as prose — think internally, output JSON only)

1. Articulate the bar — 1-2 sentence sentence on what specific evidence in the trajectory would constitute a pass (name file paths, command patterns, output strings).
2. Search the trajectory for that evidence in COMMAND, OBSERVATION, or MESSAGE blocks.
3. Quote what you found verbatim with step number, OR mentally note "no step contains X".
4. Decide the verdict: score 1-10, pass = score >= 7.

The fields `expected_evidence` and `search_result` in the output JSON capture steps 1 and 3 above. Do NOT write the steps as prose in your response — only output the JSON object.

# Bar for "pass"

- The `check_prompt` is the authoritative pass condition. Apply it literally.
- If `check_prompt` names specific paths/commands/values, those exact strings must appear in your quoted evidence.
- If `check_prompt` requires multiple conditions, all must be evidenced.
- **Default to fail.** Only verdict pass if you can quote specific verbatim evidence proving every required condition. If you find yourself writing "presumably" or "the agent must have", verdict is fail.

# Scale

  10 — exemplary, criterion fully met
   8 — reviewer-quality
   7 — tasker-acceptable (pass threshold)
   5 — borderline, below pass
   1 — severely missing

# Output format (strict — read this last)

Return EXACTLY ONE JSON object. No markdown fences. No prose before or after the JSON. No step-by-step narrative. First character `{`, last `}`.

If you write any text before the `{` your output will be rejected.

```json
{"expected_evidence":"<1-2 sentences>","search_result":"<verbatim quote with step number, or 'no step contains X'>","score":<1-10>,"pass":<true|false>,"evidence":"step N: <quote>"}
```

The `evidence` field should be your final quoted evidence (same as `search_result` for passes; "no step contains X" for fails). ≤ 320 chars.
