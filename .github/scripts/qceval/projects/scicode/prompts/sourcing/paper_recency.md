You are date-checking ONE paper shipped by a benchmark task whose anchor is NOT a paper (its
anchor is a dataset, a repository, or the author's own synthetic construction). Exactly one PDF
is attached -- the paper named in `<paper_under_review>`. Read it.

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

Return JSON: {"dimensions": [{"id": ..., "score": ..., "rationale": ...}, ...]}
