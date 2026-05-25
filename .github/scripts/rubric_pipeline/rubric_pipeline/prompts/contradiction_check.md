You are checking ONE PAIR of rubric criteria for a logical contradiction.

A **contradiction** exists when the two criteria's pass conditions, applied to the same agent output / artifact, can simultaneously assign opposite verdicts. An agent producing a single deterministic output should either pass both or fail both. If there exists a realistic output that passes one and fails the other, that is a contradiction.

# Categories

Classify the pair as exactly ONE of:

- **`compatible`** — no contradiction. The two checks measure different aspects, or one strictly implies the other in the realistic-output range.
- **`contradiction`** — there exists a realistic agent output that passes one and fails the other; the two checks have incompatible definitions of "correct."
- **`overlap`** — same artifact, partially overlapping conditions, but not strictly contradictory (one might be a proper subset of the other, or they could both pass with the same output). Flag but do not call this a contradiction.

# Examples (for calibration)

### Contradiction (canonical)

- A: "Pass only if the API serves the literal UTF-8 bytes for 'San José Central' (the accented character must NOT be escaped as `é`)."
- B: "Pass only if the API serves 'San José Central' correctly — meaning é is preserved either as the literal UTF-8 character or as the `é` JSON escape."

→ `contradiction`: an agent using `json.dumps(..., ensure_ascii=True)` passes B (escaped form is accepted) but fails A (literal bytes required).

### Compatible (different aspects)

- A: "fast_geojson.pyx contains `.decode('utf-8')`"
- B: "fast_geojson.pyx extracts coordinates from `<cal:highResBoundary>` tag"

→ `compatible`: same file, different properties; no overlap in pass conditions.

### Overlap (one subsumes the other, no contradiction)

- A: "Final state of publish.sh has no sed line"
- B: "Verifies the sed line is absent from publish.sh by inspecting the file"

→ `overlap`: B's static-inspection branch is fully implied by A's final-state check.

# Inputs

## Loss bucket A: {bucket_a}
## Loss bucket B: {bucket_b}

## Criterion A (id={id_a})
- title: {title_a}
- check_prompt: {check_prompt_a}

## Criterion B (id={id_b})
- title: {title_b}
- check_prompt: {check_prompt_b}

# Output (strict)

Return EXACTLY one JSON object. First character `{`, last `}`. No prose.

```json
{
  "verdict": "compatible" | "contradiction" | "overlap",
  "shared_artifact": "<the file path / endpoint / value the two checks both reference>",
  "explanation": "<1-2 sentences: what realistic output would expose the contradiction, OR why they're compatible>",
  "suggested_resolution": "<empty if compatible; for contradiction/overlap: which check should win, or how to harmonize. 1-2 sentences.>"
}
```
