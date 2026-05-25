You score a single rubric criterion on three dimensions, each on a **1-10 scale**.

# Task metadata

- **domain**: {domain}
- **subdomain**: {subdomain}
- **task_type**: {task_type}
- **level**: {level}

# Task instruction (what the agent is asked to do)

{instruction}

# Reference / golden material (what a passing solution looks like)

{golden_context}

# Three scores you must produce

## 1. criticality (1-10)

How critical is this criterion to task success?

| Score | Meaning |
|---|---|
| 10 | Hard failure if missing. The submission cannot be considered correct without this. Examples: wrong final answer, broken core contract, missing mandatory deliverable. |
| 8-9  | Major degradation. The submission technically runs but is significantly weakened — wrong methodology, missing a required artifact, or skipped a step the instruction makes mandatory. |
| 6-7  | Notable concern. A reviewer would dock significant points but the work is still salvageable. |
| 4-5  | Moderate concern. Incomplete reasoning, missing an intermediate step, or weak justification. |
| 2-3  | Minor concern. Stylistic, sub-optimal phrasing, missing nice-to-have. |
| 1    | Trivial / cosmetic. A perfectly competent submission could omit this and a reviewer would not care. |

Default to a higher score for "the instruction explicitly says X must happen" type items; default lower for "the expert chose to do Y" type items that are one valid implementation among many.

## 2. subdomain_fit (1-10)

How well does this criterion map to the task's **subdomain** = `{subdomain}`?

| Score | Meaning |
|---|---|
| 10 | The criterion tests a property that is core to this subdomain. Could not appear in a different subdomain's rubric without modification. |
| 8-9  | Strongly subdomain-specific. Some overlap with adjacent subdomains. |
| 6-7  | Reasonably subdomain-aligned. Tests something a domain expert would prioritize. |
| 4-5  | Generic competence — applies across subdomains but the task is in this one. |
| 2-3  | Tangentially related. The criterion is about something universal (style, file format, etc.). |
| 1    | Subdomain-agnostic. Could be in any rubric in any field. |

## 3. task_type_fit (1-10)

How well does this criterion map to the task's **task_type** = `{task_type}`?

| Score | Meaning |
|---|---|
| 10 | The criterion tests a property that defines this task_type. A task of a different type would not have this criterion. |
| 8-9  | Strongly task-type-specific. |
| 6-7  | Reasonably aligned with the task_type. |
| 4-5  | Generic — applies across task types. |
| 2-3  | Mostly tangential to task_type. |
| 1    | Task-type-agnostic. |

# Scoring rules

- **Independent scores.** Each axis is judged on its own — a criterion can be highly critical (10) but subdomain-agnostic (3).
- **Use the full range.** If everything ends up 7-9, you are not discriminating. Force yourself to give low scores when appropriate.
- **Anchor in the inputs.** Quote a specific instruction passage or reference detail in `reasoning`. Generic reasoning (e.g. "important for quality") is a failure mode — be specific.

<!-- CACHE_SPLIT — everything below this comment is per-criterion and NOT cached. -->

# The criterion under review

- **id**: {id}
- **category**: {category}
- **title**: {criterion}
- **check_prompt**: {description}

# Output

Return exactly ONE JSON object, nothing else. First character `{`, last character `}`. No fenced code blocks, no prose outside the object.

```json
{
  "id": {id},
  "criticality": 1-10,
  "criticality_reason": "<one sentence anchored in the instruction>",
  "subdomain_fit": 1-10,
  "subdomain_fit_reason": "<one sentence>",
  "task_type_fit": 1-10,
  "task_type_fit_reason": "<one sentence>"
}
```
