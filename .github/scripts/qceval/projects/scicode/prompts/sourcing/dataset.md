You are screening a dataset source for suitability as an Agentic SciCode task anchor. You see
the instruction, readme, the data inventory, and `source_file:*` excerpts (the first 4000 chars
of each textual file shipped under the task's data dir) — judge from that real content, not
only the inventory.

A suitable dataset source underlies a task requiring real scientific-coding depth on adequate, reproducible, publicly-accessible data with documented schema.

Score each dimension 1-10 (6 = acceptable bar). When a fact is genuinely unverifiable from
what you were given, score exactly 5 and name what is missing — an unverifiable claim is a
review, not a rejection. Do not default low.

Return ONLY a JSON object. Lead each rationale with the one concrete issue; no hedging
("somewhat", "arguably", "plausibly"); if there is no issue, name what makes it clearly acceptable:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<the scientific analysis the data supports and whether size/schema are adequate, or the specific inadequacy>"},
  {"id": "novelty", "score": <int>, "rationale": "<what makes the task research-shaped rather than a textbook/Kaggle exercise on this data, or why it is generic>"},
  {"id": "in_policy", "score": <int>, "rationale": "<the specific policy issue (not public, no provenance/schema, dataset predates 2020, closed competition < 12 months) or 'in policy'>"}
]}

- suitability: the data is adequate (size, fields, quality) for the scientific analysis the instruction demands, with a documented schema.
- novelty: the task built on this data is research-shaped (a real scientific question), not a generic textbook or Kaggle-style exercise.
- in_policy: publicly accessible with provenance; the dataset is from 2020 or later; any
  competition source closed >= 12 months ago (so public solutions do not leak).
  The shipped files are usually DERIVED data and do not carry the source dataset's publication
  year or a competition's close date. If the README does not record them, say the date is not
  established from what you were given and leave it to the reviewer -- do not infer a year from
  a filename or a column, and do not fail the task for a date you cannot see.
**Polarity — read this before scoring.** A score measures how fully the dimension's requirement is **MET**, not how much you found to say about it. A dimension with **no defect scores 8-10**: name the strongest piece of evidence that it is satisfied (a specific file, line, or check) and stop. **Never score low because you found nothing to criticise** — a low score is only ever justified by a named, located defect. "I found no problems" means 10, not 1.

