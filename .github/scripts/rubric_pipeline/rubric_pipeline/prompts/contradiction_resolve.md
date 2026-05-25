You are RESOLVING ONE contradiction between two rubric criteria. A prior pass
detected that A and B can produce opposite verdicts on the same agent output.
Your job: rewrite the rubric so the contradiction goes away while preserving
each original criterion's intent.

# What you output

One of four verdicts:

- **`rewrite_a`** — keep B unchanged; rewrite A so passing A now implies
  passing B, or A's scope narrows to stop conflicting. Preferred when A is
  the broader / less-specific criterion.
- **`rewrite_b`** — symmetric.
- **`merge`** — both criteria probe a real concern but the contradiction
  can only be eliminated by combining them. Output one combined title +
  check_prompt; the caller drops the second item.
- **`skip`** — the contradiction needs human judgment (e.g. the two criteria
  represent genuinely incompatible task-design choices).

# Hard rules for rewrites

- **Preserve testable content.** The rewritten check_prompt must still test
  something meaningful — not "the agent did anything reasonable."
- **No re-stacking.** If the original tests ONE behavior, the rewrite tests
  ONE behavior. Adding two extra "AND" clauses is too many; one tightly-
  coupled sub-clause is OK.
- **No overly specific test methods.** Don't name specific tools or CLI
  invocations a different-but-equivalent approach would fail.
- **Avoid the alignment_polish brittleness traps:** no temporal anchors
  like "the next message"; no require-specific-string when describing the
  mechanism would prove the same understanding; no "in a single planning
  step"; no broad "after any X" triggers.
- **Minimal, additive edits.** Prefer inserting a short sub-clause over
  restructuring the sentence. Stay within ±25% of the original length.

# Inputs

## shared_artifact
{shared_artifact}

## explanation (how the contradiction manifests)
{explanation}

## prior LLM's suggested_resolution (advisory)
{suggested_resolution}

## Criterion A
- id: {id_a}
- category: {bucket_a}
- severity: {severity_a}
- title: {title_a}
- check_prompt: {check_prompt_a}

## Criterion B
- id: {id_b}
- category: {bucket_b}
- severity: {severity_b}
- title: {title_b}
- check_prompt: {check_prompt_b}

# Output (strict)

Return EXACTLY one JSON object. First character `{`, last `}`. No prose.

```json
{
  "verdict": "rewrite_a" | "rewrite_b" | "merge" | "skip",
  "reason": "<1-2 sentences explaining the chosen verdict>",
  "rewrite": {
    "title": "<only when rewrite_a/rewrite_b/merge>",
    "check_prompt": "<only when rewrite_a/rewrite_b/merge>"
  }
}
```

If `verdict == "skip"`, omit `rewrite` or leave it empty.
