<!-- Golden report: the reference the rubric is written against. Must score
above 90% on tests/rubric.json, preferably 100%, so every rubric criterion must
be explicitly addressed here. Cite each tool by name and version and each
scientific claim with an author-year reference. Keep it short: the workflow and
why it is correct, not a literature review. Delete all HTML comments when
done. -->

# {{TASK_TITLE}}: golden report

## Why orchestration is needed

<!-- State the scientific question and why no single tool answers it. Name the
load-bearing handoffs where one tool's output becomes the next tool's input. -->

## Tool selection

<!-- Which tool serves each stage and why it is the right one. Cite tool name
and version. -->

## Stage sequence

<!-- The ordered stages and what passes between each: the identifier, record,
or table handed from stage N to stage N+1. -->

## Parameters

<!-- The load-bearing parameters at each handoff: units, ID formats,
pagination, tool/database versions. -->

## Intermediate validation

<!-- The schema and consistency checks run on each handoff record before the
downstream call, plus the intermediate artifacts written to prove each stage
ran. -->

## Results

<!-- The final scientific results, tied to the primary_results fields in
answer.json, with author-year citation. -->

## Limitations

<!-- Fixture provenance, fallback status when live APIs were unavailable, and
any assumptions that bound the result. -->
