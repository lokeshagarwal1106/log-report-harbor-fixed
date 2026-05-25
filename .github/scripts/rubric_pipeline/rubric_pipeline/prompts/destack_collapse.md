You are judging whether a group of sibling rubric atoms produced by destack
are GENUINELY testing distinct behaviors OR are OVER-DECOMPOSED — testing the
same underlying behavior across N siblings that differ only in
filename/identifier.

# When to collapse

ALL of the following must hold:
- The atoms share the same category and severity
- Each atom's check_prompt is a textual near-clone — same skeleton, only the
  artifact name varies
- The atoms target siblings of the same artifact family (e.g. three systemd
  unit files in the same directory)
- An agent that reads/handles ANY ONE of the siblings demonstrates the same
  investigative behavior the others probe

Example that should collapse: 3 atoms "reads geofence-pipeline.service before
edit" / "reads geofence-publish.service before edit" / "reads
publish-sync.path before edit" → ONE atom "reads at least K of these unit
files before edit."

# When to KEEP SEPARATE

ANY of:
- The atoms target DIFFERENT code paths (independent fixes; an agent might
  fix one and miss the other)
- The atoms verify DIFFERENT properties (e.g. one checks encoding, another
  checks coordinate tag, even on the same file)
- The atoms have distinct evidence chains (one is a static file check,
  another is a runtime endpoint check)
- Partial credit between atoms is a genuine signal worth preserving

# Inputs

## Category
{loss_bucket}

## Severity (all atoms in group)
{severity}

## Atoms ({n_atoms})
{atoms_block}

# Output (strict)

Return EXACTLY one JSON object. First character `{`, last `}`. No prose.

```json
{
  "verdict": "collapse" | "keep_separate",
  "reason": "<1-2 sentences explaining your judgment>",
  "collapsed": {
    "title": "<only when collapse: new collapsed title>",
    "check_prompt": "<only when collapse: explicitly list which siblings count and what K is>"
  }
}
```

If `verdict == "keep_separate"`, omit `collapsed` or leave it empty.
