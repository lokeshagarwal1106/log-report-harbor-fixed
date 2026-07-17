<!-- Agent-facing instruction, authored directly. Delete all HTML comments before submitting.
Rules: a concrete scientific question, full schema documentation, name method
families not every command, no step-by-step recipe that solves the task, no
leaked answers. Difficulty comes from the analysis, not from missing metadata
or confusing instructions. -->

# {{TASK_TITLE}}

## Background

<!-- Frame the science and pose a CONCRETE research question. Not "analyze
this dataset" but a specific, answerable question, e.g. "Which measured
covariate best predicts <outcome>, and does the effect survive on held-out
samples?" State why the question matters and any bounded domain context needed
to make defensible methodological choices. If literature retrieval is part of
the difficulty, point at the literature without naming the paper. -->

## Research question

<!-- One or two sentences: the single question the pipeline must answer. -->

## Input data

All inputs are provided at `/home/agent/data/`. The data is semi-raw:
loadable but not yet analyzed.

| File | One record is | Columns (name, unit, dtype) | Record / sample count | Identifiers | Known quirks |
| --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |

<!-- Document EVERY file. Give the full column list with units and dtypes,
record and sample counts, identifier columns, and known quirks (missing-value
encodings, duplicate ids, outliers, mixed units, batch labels). Withholding
schema to make the task harder is a rejection reason. If the final result is
precomputed in environment/data/, this is the wrong task type. -->

## Required outcomes

<!-- Name the scientific results to produce and the method FAMILIES that are
appropriate (e.g. "a regularized regression or tree-based model",
"count-aware normalization then differential testing"). Do not name every
command or hyperparameter. The agent chooses the specific method and justifies
it. Expect 4 to 6 meaningful stages: ingest, clean, transform, analyze,
validate. -->

- Produce:
- Report the primary effect with an uncertainty estimate.

## Validation requirement

The primary finding must be supported by at least one real check that uses
data or structure NOT used to fit the reported result. Choose the one
appropriate to the method and question:

<!-- Keep the options that fit; delete the rest. -->

- Holdout or cross-validation on samples not used for fitting
- Comparison against a stated baseline the result must beat
- Sensitivity analysis over a key preprocessing or modelling choice
- Negative control (permuted labels or a shuffled feature)
- Residual or calibration diagnostic

## Pipeline evidence

Make the executed pipeline and the evidence supporting its final result inspectable in the
submitted code, report, tables, and figures. Do not use self-reported audit fields as proof.

<!-- Optional; delete if the grader does not rerun the code. -->
## Code entry point

The pipeline must rerun end to end via:

```
python run_analysis.py --input /home/agent/data --output /home/agent/results
```

## Deliverables

Write every file below under `/home/agent/results/`.

| Path | Contents |
| :---- | :---- |
| `code/` | Reproducible pipeline that regenerates the results from `/home/agent/data/` |
| `report.md` | Scientific analysis and justification of the final result |
| `answer.json` | Difficult final result or verdict only |
| `{{FIGURE_FILES}}` | Up to 2 figures that communicate evidence used in the analysis <!-- delete this row if no figures are required --> |

`answer.json` must follow this schema:

```json
{
  "primary_result": 0.0,
  "verdict": "string"
}
```

`report.md` must make the executed method, evidence, validation, limitations, and inference
inspectable. Organize it as needed for this analysis.

Self-check before submitting:

- [ ] The pipeline in `results/code/` reruns end to end from `/home/agent/data/`
- [ ] The validation check uses data or structure not used to fit the result
- [ ] `results/answer.json` parses and contains only the requested difficult final answers
- [ ] `results/report.md` covers all required sections and answers the research question
- [ ] Every named figure exists on disk and communicates distinct scientific evidence
