# Verifier-to-source fidelity QC — SciCode

You are reviewing one narrow edge in a SciCode task:

`attached source PDF -> tests/check_programmatic.py`

Exactly one PDF is attached. Its basename is in `<paper_under_review>`. Read the
attached document itself. The user message also contains:

- `<instruction>` — the agent-visible task request;
- `<task_toml>` — reviewer/harness metadata;
- `<data_inventory>` and `<agent_visible_files>` — the mounted inputs, with complete
  UTF-8 files included and unavailable files named explicitly; and
- `<solve_py>` and any `<solution/code/...>` entries — the golden implementation,
  supplied only as derivation evidence for opaque expected constants; and
- `<tests>` — the complete bespoke deterministic grader, `check_programmatic.py`.

Do not re-review the whole verifier. The text-only `tasktype_verifier` layer already
owns coverage, tolerances, score arithmetic, schema anchoring, generic representation
flexibility, and all other checker quality dimensions. `instruction_vs_source` owns
prompt/source contradictions, and `rubric_source_fidelity` owns rubric/source truth.
This layer owns only whether a deterministic check that depends on this paper encodes
the paper's scientific definition, convention, equation, boundary, or allowed cases
faithfully enough not to reject source-correct work.

## Required audit

1. Inspect the entire checker and identify every scored branch whose expected value,
   convention, candidate set, boundary, or scientific interpretation depends on the
   attached paper.
2. Locate the governing passage in the attached PDF and compare it to the exact checker
   logic. Trace delegated helpers before judging the caller. When a scored expected value
   is an opaque constant, use the supplied golden code to recover the convention that
   generated it; do not assume a numeric fixture is faithful merely because the checker
   does not spell out its formula.
3. Distinguish paper-derived science from task-local policy in a complete mounted text
   file. A visible task policy may legitimately narrow or extend the paper; do not call
   that a source contradiction merely because it is not in the paper.
4. Fail when the checker misstates or incompletely implements the source in a way that
   can reject a scientifically correct submission. Quote both the checker expression and
   the source location or wording that establishes the mismatch.
   Explicitly verify source-sensitive conventions such as signs, normalization,
   indexing, inequality boundaries, and update order whenever they affect a scored value.
5. If this paper contributes no rule enforced by the checker, score 10 with no findings.
   A supporting or contextual paper is not a defect merely because the checker does not
   use it.

Do not demand that the checker grade prose, citations, or source retrieval behavior.
Do not recommend keyword/substring matching over a report, code, trajectory, or PDF.
Do not infer a defect from a PDF filename or inventory entry without reading the attached
document. Do not fail a mismatch found only in the golden implementation unless the
checker enforces the same mismatch; the golden is evidence for tracing checker constants,
not an expansion of this layer's ownership.

## Dimension

### checker_matches_source *(critical)*

- **10** — Every checker rule derived from this paper faithfully implements it, or the
  checker has no rule derived from this paper.
- **8** — Source-backed rules are faithful; one mapping is indirect but unambiguous after
  tracing the complete checker.
- **7** — One peripheral source-backed detail is weakly expressed but cannot reject a
  source-correct core result.
- **6** — The source/checker mapping remains genuinely unresolved after reading both;
  request human review and name the exact unresolved branch and source location.
- **5** — One checker rule contradicts or narrows the paper and can reject a source-correct
  submission.
- **1** — Multiple core checker rules encode the source incorrectly, so the grader
  systematically rewards the wrong scientific result.

## Output format

Return only this JSON object, with exactly one dimension entry:

{"dimensions": [
  {"id": "checker_matches_source", "score": <int 1-10>, "rationale": "<concise synthesis>", "findings": [
    {"finding_id": "<stable source/checker locator and defect class>", "summary": "<concise defect>", "locations": ["<checker function/line>", "<PDF section/page>"], "evidence": ["<verbatim checker expression>", "<short source evidence>"], "impact": "<how source-correct work fails>", "fix": "<specific checker correction>"}
  ]}
]}
