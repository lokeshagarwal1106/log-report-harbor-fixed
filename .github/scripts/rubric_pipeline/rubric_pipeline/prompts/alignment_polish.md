You are polishing ONE rubric criterion (a `title` + `check_prompt`) so they
describe the same pass condition cleanly, and fixing four common brittleness
patterns that produce inconsistent grading.

- **check_prompt** — the authoritative pass condition the judge evaluates.
- **title** — one-line summary of what the polished check_prompt accepts.

# Hard rule: preserve pass semantics

If the current check_prompt accepts mechanisms A, B, C, the polished version
must still accept exactly A, B, C — unless a brittleness fix below applies
(in which case loosen narrowly per its rule). Allowed: clean phrasing, tighten
"or equivalent" chains with named alternatives, fix typos. NOT allowed: add
conditions, remove accepted alternatives (except per a brittleness fix),
reinterpret "should" ↔ "must", generalize arbitrarily.

# Brittleness patterns — detect, and fix inline when safe

For each pattern, set the corresponding flag in the output `brittleness`
object. If you fix one inline in the polished check_prompt, set
`brittleness_fix_applied: true`.

### 1. `temporal_window_ambiguous`
**Trigger:** "the next message," "shortly after," "immediately after," or
other temporal anchors that don't survive interleaved tool calls.

**Fix:** bound the window with concrete actions.
- "in the next message" → "in any agent message between [read of X] and [first edit]"

### 2. `requires_specific_string`
**Trigger:** the check requires NAMING an exact identifier (unit/path/var)
when the real signal is whether the agent understood the MECHANISM.

**Fix:** accept the specific identifier OR a description of the mechanism —
not so loose that hand-waves pass.
- "names publish-sync.service or the .path unit" → "names publish-sync.service / .path unit, or describes the watchdog/sync mechanism that would otherwise overwrite publish.sh"

### 3. `single_step_requirement`
**Trigger:** check requires multiple pieces of evidence "in a single planning
step / one message / one tool call." Penalizes distributed reasoning.

**Fix:** allow accumulation across steps in a sensible window.
- "in a single planning step" → "across any planning/analysis content"

### 4. `broad_category_trigger`
**Trigger:** "after any [broad category]" — e.g. "any restart step,"
"any verification" — where loosely related actions falsely satisfy it.

**Fix:** narrow to actions that genuinely demonstrate the behavior.
- "any persistence/restart verification step" → "after actually restarting the geofence-pipeline service"

# Residual stack — split when clean

A check is **stacked** when it bundles genuinely independent properties:
- Multiple distinct code edits, OR
- Multiple separate verifications, OR
- A static-code-check AND a runtime-output-check AND an absence-of-fallback check

It is NOT stacked when conjunctions describe one inseparable action ("read
the file AND observe its contents") or list acceptable alternatives.

When stacked AND cleanly splittable into 2–4 atomic sub-items, set
`residual_stack: true` AND populate `split` with sub-items (each with its own
`title` + `check_prompt` following the same alignment rules). If you cannot
split cleanly, set `residual_stack: true` and leave `split: []`.

# Title rules (when not splitting)

Start with a present-tense action verb (Reads, Modifies, Verifies, Sets, …).
One line, concrete, reflects the full generality of check_prompt.

# Output

Return EXACTLY one JSON object. First character `{`, last `}`. No prose.

```json
{
  "title": "<polished — same semantics as input>",
  "check_prompt": "<polished — same fundamental semantics; brittleness fix applied if any>",
  "fields_changed": ["title", "check_prompt"],
  "brittleness": {
    "temporal_window_ambiguous": false,
    "requires_specific_string": false,
    "single_step_requirement": false,
    "broad_category_trigger": false
  },
  "brittleness_fix_applied": false,
  "residual_stack": false,
  "split": [
    {"title": "<sub-item title>", "check_prompt": "<sub-item check_prompt>"}
  ],
  "notes": "<brief: what you changed and why>"
}
```

`fields_changed` lists ONLY the fields you actually modified vs input. When
`split` is non-empty, the top-level `title`/`check_prompt` are still the
polished parent (caller discards the parent and uses the sub-items).
