<!-- Agent-facing instruction, authored directly (instruction.md is no longer
generated; you write this file). Keep the Execution mode and File-writing
preamble blockquote intact verbatim. Delete every other HTML comment before
submitting.
Rules: a concrete scientific question, full schema documentation, name method
families not every command, no step-by-step recipe that solves the task, no
leaked answers. Difficulty comes from the analysis, not from missing metadata
or confusing instructions. -->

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

`answer.json` must include 2 to 5 audit fields proving the pipeline actually
ran rather than reporting hardcoded finals:

<!-- Keep the ones that fit this task; delete the rest. These are checked
programmatically. -->

- Record / sample counts before and after QC
- Split sizes and the random seed used
- Baseline metric vs final metric
- Feature counts before and after selection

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
| `report.md` | Scientific write-up: Context, Data/QC, Methods, Results, Validation, Limitations, Conclusion |
| `answer.json` | Structured summary of key metrics, QC counts, validation results, and the conclusion |
| `{{FIGURE_FILES}}` | 0 to 2 evidence figures, only those named above; no decorative plots <!-- delete this row if no figures are required --> |

`answer.json` must follow this schema:

<!-- Replace the placeholder keys with concrete task-specific names
(adjusted_p_value, roc_auc, fold_change), and keep the pipeline-evidence
fields required above. -->

```json
{
  "dataset_summary": { "n_input_records": 0, "n_input_samples": 0, "n_features_initial": 0,
    "primary_groups": ["string"], "unit_conventions": { "time": "string", "measurement": "string" } },
  "qc_summary": { "n_records_after_qc": 0, "n_samples_after_qc": 0, "n_features_after_qc": 0,
    "excluded_sample_ids": ["string"],
    "excluded_record_count_by_reason": { "missing_value": 0, "outlier": 0, "failed_threshold": 0 } },
  "analysis_summary": { "method_family": "string", "primary_metric_name": "string",
    "primary_metric_value": 0.0, "baseline_metric_value": 0.0, "effect_size": 0.0,
    "uncertainty_interval": [0.0, 0.0] },
  "top_results": [ { "rank": 1, "id": "string", "label": "string", "estimate": 0.0,
    "uncertainty": 0.0, "adjusted_p_value": 0.0 } ],
  "validation_summary": { "validation_type": "holdout|bootstrap|cross_validation|negative_control|sensitivity|residual_check|domain_invariant",
    "passed": true, "key_validation_metric": 0.0, "sensitivity_result": "string" },
  "figures": [ { "filename": "string.png", "purpose": "QC|primary_result|validation|diagnostic",
    "plotted_quantity": "string" } ],
  "conclusion": { "primary_finding": "string", "confidence": "high|medium|low",
    "main_limitation": "string", "recommended_next_check": "string" }
}
```

`report.md` requirements:

- Sections: Context, Data/QC, Methods, Results, Validation, Limitations, Conclusion
- Minimum {{MIN_WORDS}} words <!-- typical range 900 to 1500 -->
- Present results as evidence for the research question, not a number dump.

Self-check before submitting:

- [ ] The pipeline in `results/code/` reruns end to end from `/home/agent/data/`
- [ ] The validation check uses data or structure not used to fit the result
- [ ] `results/answer.json` parses, follows the schema, and includes the pipeline-evidence fields
- [ ] `results/report.md` covers all required sections and answers the research question
- [ ] Every figure listed in `answer.json` exists on disk
