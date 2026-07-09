<!-- Golden report: the reference the rubric is written against. Must score
above 90% on tests/rubric.json, preferably 100%, so every rubric criterion must
be explicitly addressed here. Target 900 to 1,500 words. Write it as an expert
workflow narrative, not a literature review. Ground methodological choices in
the source with author-year citations. Keep the numbers consistent with
solution/answer.json. Delete all HTML comments when done. -->

# {{TASK_TITLE}}: golden report

## Context

<!-- State the research question and why it matters. What decision or claim the
analysis supports. One short paragraph. -->

## Data and QC

<!-- Describe the inputs as loaded from /home/agent/data: files, record and
sample counts, units. Then the QC applied: which records or samples were
excluded and why, with counts by reason. These counts must match
qc_summary in answer.json. -->

## Methods

<!-- The pipeline, stage by stage: ingest, clean, transform, analyze. Justify
the load-bearing methodological choice (why this normalization / model / test
is appropriate for this data), citing the source author-year. Name the train /
holdout split and the seed. -->

## Results

<!-- The primary effect with its uncertainty interval, and the baseline it is
compared against. Report top results if applicable. Interpret effect direction
consistently with the documented units. Numbers must match analysis_summary
and top_results in answer.json. -->

## Validation

<!-- The real check tied to the primary result: what was held out, the
validation metric on held-out data, and whether it passed. State explicitly
that the validation data was not used to fit the reported result. Numbers must
match validation_summary in answer.json. -->

## Limitations

<!-- At least one concrete limitation tied to THIS dataset or design (sample
size, a confounder, a batch effect, a units caveat), and an explicit statement
of what the evidence does NOT support. Generic caveats do not count. -->

## Conclusion

<!-- The primary finding, a confidence level (high / medium / low), and the
single recommended next check. Must be consistent with the conclusion object
in answer.json. -->
