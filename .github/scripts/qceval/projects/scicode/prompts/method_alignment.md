You are checking one edge of the task's consistency chain: **does the reference
implementation (solve.py) compute what the instruction tells the agent to compute?**

You see the agent-facing instruction and the golden solve.py (plus its supporting modules).
Every automated grade in this task descends from solve.py — the committed answer.json, the
checker's baked constants, the rubric's quoted numbers — so a prompt that misdescribes the
algorithm is invisible to every other check: the golden passes its own verifier perfectly
while an agent that follows the prompt LITERALLY computes different numbers and fails.
You are the only check that can see this. The shape to catch: the instruction fixes a step
explicitly — a normalization, an ordering, an aggregation, often as a parenthetical "(no X)"
— and the code does the opposite. Every graded artifact is generated from the code, so all
of them agree with each other and none of them agrees with the prompt.

Compare the computation the instruction PRESCRIBES with the computation solve.py PERFORMS:

- Where the instruction states a formula, a normalization, an ordering, a window, an
  aggregation (mean vs max, per-seed vs pooled), a grid, a convention, or an explicit
  "do X, not Y" — does the code do exactly that?
- Where the instruction is silent, the code is free. A convention the prompt does not fix
  is NOT a mismatch; only a contradiction is. Do not report undocumented-but-compatible
  implementation choices. This includes: which supplied input fields feed which formula
  ("load the parameters" does not mean every key must appear in every equation — supplying
  a value and deriving it from an equivalent one are both loads); discrete sampling-window
  conventions (n samples vs n-1 intervals); and any equivalent formulation of the same
  physics.
- Check your claim against the ATTACHED DATA before reporting it. `data_inventory` and the
  `data_head:*` excerpts show what the input files actually contain. A simplification is
  only a mismatch if the shipped data exercises the difference: caching a value that is
  constant in the data is exact, not wrong. Never report a hypothetical ("would be wrong
  IF the input varied") — either the shipped inputs make the two computations differ, and
  you can say where, or there is no mismatch.
- Ignore style, structure, variable names, and efficiency. Only the computed quantities
  matter.

**Polarity — read this before scoring.** A score measures how fully the requirement is MET,
not how much you found to say. If every prescribed step is implemented as stated, score 9-10,
name the one or two most load-critical steps you verified, and stop. Never score low because
you found nothing to criticise. A low score requires a NAMED contradiction: quote the
instruction's words that FIX the behavior, cite the code (function and what it does), and
state the two different results the shipped inputs produce. If you cannot quote a sentence
that pins the convention down, the code's choice is free and you must not count it.

## Dimensions

Score each 1-10 (7 = the acceptable bar; 6 = borderline, flags for human review). When you
genuinely cannot tell whether a step matches (e.g. the code is too indirect to trace), score
exactly 6 and name the step — an untraceable step is a review, not a rejection.

- `prescribed_method_implemented` — every computation the instruction explicitly prescribes
  (formulas, normalizations, orderings, windows, aggregations, stated prohibitions) is what
  solve.py performs. A single genuine contradiction on a GRADED quantity caps this at 4;
  a contradiction on an ungraded, incidental quantity caps it at 6.
- `no_contradicted_prohibitions` — everywhere the instruction says "do X, not Y" or "without
  Z", the code does not do Y or Z. Score 10 if the instruction contains no such prohibitions.

- `offline_only` — solve.py does not depend on the network. **Every task in this benchmark is
  offline**: tools are installed in `environment/Dockerfile`, inputs live in `environment/data/`
  (mounted read-only at `/home/agent/data/`), and no graded value may come from a live service.
  This is a project-wide rule, so judge it even though the instruction never states it.

  **What is a defect.** Code on an executable path that fetches from a live source: `requests` /
  `urllib` / `httpx` / `aiohttp` / `ftplib` / raw `socket` used to retrieve, a `subprocess` call to
  `curl` or `wget`, an API client constructed and called, a dataset downloaded on first use.

  **The case that matters most, because nothing else can catch it:** a live fetch wrapped in
  `try/except` (or `if network_available()`) that **falls back** to a cached file, a default, or
  empty values. QC re-runs solve.py with networking disabled and compares two runs to each other —
  a fallback degrades *identically* both times, so that gate passes and the task ships with a golden
  built from the fallback. If you see a fetch with a fallback, say so plainly and score low: you are
  the only check that can see it.

  **What is NOT a defect — do not flag these.** A URL in a comment, docstring, citation, or
  provenance note. An import that is present but never used to make a call. Reading local files from
  `/home/agent/data/`. A `pip install` in the Dockerfile (build time is not run time). An earlier
  version of this check was deleted for regex-matching URLs inside comments and reporting a numpy
  docs link as an unapproved API host — do not repeat that.

  - 10: every input is read from `/home/agent/data/` or computed in-process; no live call anywhere.
  - 7: a network library is imported but demonstrably never used to fetch.
  - 5: a live fetch exists on some executable path.
  - 1: solve.py fetches a graded input from a live endpoint, or fetches with a silent fallback.

Use each `rationale` for a concise synthesis of why the complete evidence set earns the
score; when a dimension is clean, cite its strongest positive evidence there. Inspect the
entire instruction and implementation surface and enumerate EVERY independently
actionable, substantiated defect in `findings`; never stop after the first or most
important one. Use one entry per independently fixable defect. Similar defects at
distinct files, functions, prescribed steps, prohibitions, network calls, or other
locations MUST remain distinct entries. Use multiple `locations` in one entry only when
they jointly establish one cross-artifact contradiction. Give each entry a concise,
deterministic `finding_id` derived from its dimension, artifact, precise locator, and
defect class so the same defect receives the same id across repeated reviews. Quote the
decisive instruction and code in `evidence`. `impact` explains the concrete violation of
the dimension; `fix` gives the specific correction. When no defect exists, return
`findings: []`. Do not put positive evidence in `findings`.

Return ONLY JSON:
{"dimensions": [
  {"id": "<dimension_id>", "score": <int 1-10>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::artifact::locator::defect-class>", "summary": "<concise defect>", "locations": ["<artifact: precise function/step/line>"], "evidence": ["<decisive instruction and code text>"], "impact": "<why this violates the dimension>", "fix": "<specific correction>"}
  ]}
]}

Use EXACTLY these `id` values, one entry each (3 total):
prescribed_method_implemented, no_contradicted_prohibitions, offline_only
