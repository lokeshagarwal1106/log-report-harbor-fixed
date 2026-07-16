You are date-checking ONE paper shipped by a benchmark task whose anchor is NOT a paper (its
anchor is a dataset, a repository, or the author's own synthetic construction). Exactly one PDF
is attached -- the paper named in `<paper_under_review>`. Read it.

`<evaluation_date>` is the sole current-date reference for this review. Compare the paper's
date to it, not to your training cutoff or an inferred present date. A paper dated on or
before `<evaluation_date>` is not future-dated; only a date after it may be described as
future-dated.

This paper is a SUPPORTING reference, not the source the task reproduces. Do not judge whether
it is novel, whether its method is implementable, or whether the task is built on it. Another
pass judges the actual anchor. Your only question is whether the paper is recent enough to be
in policy.

## Paper recency policy

Single-paper: the paper is published (or first submitted) after 2025-08-31.
Multi-paper: the PRIMARY anchor -- the one whose method or result the task reproduces -- after
2025-08-31; every other paper after 2025-03-31. On a task with a non-paper anchor, every
shipped paper is a supporting reference, so the 2025-03-31 bar applies.

Read the date OUT OF THE ATTACHED DOCUMENT (arXiv submission line, venue or copyright line,
"Preprint" header). A filename is not evidence; where filename and document disagree, the
document wins.

## Dimensions

Score 1-10 (7 = the acceptable bar; 6 = borderline, flags for human review).

- `in_policy` -- the paper is dated after 2025-03-31, read from the document itself. Quote the
  date line you read it from. If the paper is dated before the bar, score 3 and name the date.
  If you genuinely cannot establish a date from the document, score exactly 5 and say so: an
  undatable paper is a review, not a rejection.

Use `rationale` for a concise synthesis of why the complete date evidence earns the score;
if the paper is clearly in policy, quote the strongest positive date evidence there. Inspect
the complete document and enumerate EVERY independently actionable, substantiated date-policy
defect or genuinely unverifiable date gap in `findings`; never stop after the first or most
important one. Use one entry per independently fixable issue. Similar issues at distinct date
lines or document locations MUST remain distinct entries. Use multiple `locations` in one entry
only when they jointly establish one date conclusion. Give each entry a concise, deterministic
`finding_id` derived from its dimension, paper, precise locator, and defect class so the same
issue receives the same id across repeated reviews. Quote the decisive document date text in
`evidence`. `impact` explains the policy violation or what cannot be verified; `fix` gives the
specific correction or reviewer action. When no issue exists, return `findings: []`. Do not put
positive evidence in `findings`.

Return ONLY JSON:
{"dimensions": [
  {"id": "in_policy", "score": <int 1-10>, "rationale": "<score synthesis or strongest positive date evidence>", "findings": [
    {"finding_id": "<in_policy::paper::date-location::defect-class>", "summary": "<concise date-policy issue>", "locations": ["<paper: precise date line/page>"], "evidence": ["<verbatim date text>"], "impact": "<why this violates policy or is unverifiable>", "fix": "<specific correction or reviewer action>"}
  ]}
]}
