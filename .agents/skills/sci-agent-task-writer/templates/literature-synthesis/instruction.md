<!-- Agent-facing instruction, authored directly. Delete all HTML comments before submitting.
Rules: outcome-based, self-contained, no harness boilerplate (mkdir, file
saving), no leaked conclusions. The synthesis and assumption audit are the
product, not a per-paper summary.
Do NOT ask the agent to "summarize these papers" with no cross-source
questions. Do NOT ask it to "find the best method" when the papers do not
support that conclusion. Do NOT require empirical validation unless you
provide the data and tools for it. Confident extrapolation presented as
proven is a task failure, and the rubric must penalize it. -->

# {{TASK_TITLE}}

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

## Final answers

Record only the difficult final synthesis verdict and named subclaim verdicts in
`answer.json`. Put source extraction, disagreements, assumptions, uncertainty, and the
reasoning that supports those verdicts in the report and evidence figures.

## Deliverables

Produce a source-grounded synthesis report that answers the cross-source questions and makes
the evidence, disagreements, assumption audit, limitations, and reasoning behind the verdicts
inspectable. Generate figures programmatically that faithfully communicate the evidence needed
for the synthesis; their visual presentation is your choice.

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `report.md` | Source-grounded synthesis and justification |
| `answer.json` | Difficult final synthesis and subclaim verdicts only |
| `code/` | Scripts that generate the scientific figures from submitted evidence |
| `{{FIGURE_FILES}}` | 1 to 3 figures that communicate evidence used in the synthesis |

`answer.json` must follow this schema:

```json
{
  "synthesis_verdict": "string",
  "subclaim_verdicts": {
    "{{CLAIM_ID}}": "supported|mixed|unsupported|indeterminate"
  }
}
```

Self-check before submitting:

- [ ] Every claim in the report cites a source ID from the provided set
- [ ] Each cross-source question is answered with evidence from at least two papers
- [ ] Every assumption carried to the target scenario has a status label, risk, and needed validation
- [ ] `results/answer.json` contains only the requested final verdicts
- [ ] The report and figures expose the evidence and reasoning needed to assess those verdicts
