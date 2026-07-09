<!-- Agent-facing instruction, authored directly (instruction.md is no longer
generated; you write this file). Keep the Execution mode and File-writing
preamble blockquote intact verbatim. Delete every other HTML comment before
submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no leaked conclusions. The synthesis and assumption audit are the
product, not a per-paper summary.
Do NOT ask the agent to "summarize these papers" with no cross-source
questions. Do NOT ask it to "find the best method" when the papers do not
support that conclusion. Do NOT require empirical validation unless you
provide the data and tools for it. Confident extrapolation presented as
proven is a task failure, and the rubric must penalize it. -->

# {{TASK_TITLE}}

> **Execution mode:** Run this task end-to-end autonomously. Do not stop to
> ask for confirmation, do not print a draft for the user to run manually,
> and do not propose plans without executing them. Write all final artifacts
> to `/home/agent/results/`. Your turn ends only when every deliverable in
> the Deliverables section is on disk.
>
> **File-writing convention:** Write files directly from Python or via a
> single-step file write. Do not build files with chained `bash echo`
> appends or shell heredocs; quoting and escaping in those patterns is
> fragile and frequently produces broken files.

## Scope of synthesis

<!-- Topic, subdomain, and the scientific decision this synthesis supports,
e.g. "whether method X's convergence guarantees transfer to regime Y".
State the target scenario the agent must reason toward, especially where it
goes beyond what the papers directly tested. -->

## Source papers

Base every claim on the papers below, cited by source ID. Do not invent or
cite sources outside this set.

| Source ID | Title | Path |
| :---- | :---- | :---- |
| P1 | {{PAPER_1_TITLE}} | `/home/agent/data/{{PAPER_1_FILE}}` |
| P2 | {{PAPER_2_TITLE}} | `/home/agent/data/{{PAPER_2_FILE}}` |
| P3 | {{PAPER_3_TITLE}} | `/home/agent/data/{{PAPER_3_FILE}}` |

<!-- 3 to 10 papers. The set must create synthesis pressure: competing
methods, different datasets or regimes, a method paper plus a limitation
paper, or discrepant measurements. If all papers agree, pick a different
set. Explain the choice in the task README.md. -->

## Cross-source questions

Answer each of the following. Every question requires evidence from at
least two papers.

1. <!-- An agreement question: where do two or more papers converge, and on
   what evidence? -->
2. <!-- A disagreement question: where do papers conflict, and is the
   conflict caused by different datasets, metrics, assumptions, or a true
   contradiction? -->
3. <!-- An extrapolation question: what does the combined evidence imply
   about the target scenario the papers did not directly test? -->

## Assumption audit

Label every claim in the synthesis with exactly one status:

- `directly_supported`: stated in a source paper
- `cross_source_inferred`: a reasonable inference from combining papers
- `extrapolated`: plausible but requires validation the papers do not provide
- `unsupported`: not backed by the sources

For each assumption carried from the papers to the target scenario, state
its applicability, the risk if it fails to hold, and what validation would
be needed. Extrapolated claims must not be presented as established
results.

## Structured extraction

Record the synthesis in `answer.json` following the schema in the
Deliverables section: `sources`, `cross_source_findings`,
`assumption_applicability`, `disagreements`, `gaps`,
`recommended_next_validation`, and `synthesis_conclusion`. Use the
controlled vocabularies exactly: `evidence_type` is one of `direct`,
`cross_source_inference`, `extrapolation`; assumption `status` is one of
the four audit labels above; disagreement `likely_reason` is one of
`different_dataset`, `different_metric`, `different_assumption`,
`true_conflict`, `unclear`.

## Deliverables

Produce a synthesis report covering scope, per-source summaries,
cross-source findings, disagreements, assumption audit, gaps, and a
conclusion, plus synthesis figures generated programmatically from the
structured extraction (for example an evidence map, an
assumption-transfer matrix, or a disagreement map). Figures must encode
the structured data, not decorate the report.

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `report.md` | Scope, Per-source summary, Cross-source findings, Disagreements, Assumption audit, Gaps, Conclusion |
| `answer.json` | Structured extraction: sources, cross-source findings, assumption applicability, disagreements, gaps |
| `code/` | Scripts that generate the synthesis figures from the structured extraction |
| `{{FIGURE_FILES}}` | Synthesis figures (evidence map, assumption-transfer matrix, disagreement map); required, not decorative |

`answer.json` must follow this schema:

<!-- Keep the controlled vocabularies for evidence_type, status, and
likely_reason exactly as written. One sources[] entry per paper. -->

```json
{
  "sources": [ { "source_id": "P1", "title": "string", "year": 2026, "venue_or_archive": "string",
    "methodology": "string", "dataset_or_corpus": "string", "dataset_assumptions": ["string"],
    "evaluation_protocol": "string", "key_findings": ["string"], "limitations": ["string"] } ],
  "cross_source_findings": [ { "finding_id": "F1", "claim": "string",
    "supporting_sources": ["P1", "P2"], "conflicting_sources": [],
    "evidence_type": "direct|cross_source_inference|extrapolation",
    "confidence": "high|medium|low" } ],
  "assumption_applicability": [ { "assumption": "string", "source_ids": ["P1"],
    "status": "directly_supported|cross_source_inferred|extrapolated|unsupported",
    "applicability_to_target": "string", "risk_if_wrong": "string", "validation_needed": "string" } ],
  "disagreements": [ { "topic": "string", "sources": ["P1", "P2"],
    "nature_of_disagreement": "string",
    "likely_reason": "different_dataset|different_metric|different_assumption|true_conflict|unclear",
    "synthesis_resolution": "string" } ],
  "gaps": ["string"],
  "recommended_next_validation": ["string"],
  "synthesis_conclusion": "string"
}
```

`report.md` requirements:

- Sections: Scope, Per-source summary, Cross-source findings, Disagreements,
  Assumption audit, Gaps, Conclusion
- Minimum {{MIN_WORDS}} words <!-- set a floor appropriate to the task -->
- Cite every claim by source ID; label extrapolated claims explicitly.

Self-check before submitting:

- [ ] Every claim in the report cites a source ID from the provided set
- [ ] Each cross-source question is answered with evidence from at least two papers
- [ ] Every assumption carried to the target scenario has a status label, risk, and needed validation
- [ ] `results/answer.json` parses, follows the schema, and uses the controlled vocabularies exactly
- [ ] Synthesis figures exist on disk and were generated by `results/code/` from the structured extraction
