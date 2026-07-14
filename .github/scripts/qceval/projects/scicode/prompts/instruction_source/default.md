# Task QC — does the prompt contradict the paper the task ships?

The paper named in `<paper_under_review>` is attached. `<instruction>` is the prompt the
agent will receive. Both are shipped by the same task.

Check one thing: **does the prompt say anything this paper contradicts?**

This is an INTERNAL consistency check. You are NOT judging whether the paper is right, or
whether its method is good, or whether the task is scientifically interesting. Two
artifacts sit in the same repo; the only question is whether they disagree.

It matters because the agent is TOLD whatever the prompt says. If the prompt misstates the
paper, the agent either repeats the falsehood and is rewarded for it, or reads the paper,
reports what it actually says, and is marked down for being right. The rubric is authored
from the same belief, so the error is graded in both directions and nothing else in the
pipeline sees it: no other check reads the prompt next to the paper.

## Inputs

- the attached PDF — the source under review
- `<paper_under_review>` — its filename
- `<instruction>` — the prompt, verbatim
- `<readme>` — the reviewer-only record, for what role this source plays (may be absent)

Judge ONLY against the attached paper. The task may mount several; you are reviewing this
one, in its own call. If the prompt's claim comes from a different source, that is not a
defect here. **If the prompt makes no statement about this paper at all, say so and score
10** — silence is not a contradiction, and most papers of a multi-source task are discussed
by no sentence of the prompt.

## Dimension

### prompt_does_not_contradict_the_source  *(critical)*

Read the prompt for statements ABOUT this paper's content — its method, its framing, its
definitions, its results, what it does or does not establish — and check each against the
paper.

FAIL when the prompt:
- **misstates the method** — attributes to the paper a procedure, estimator, convention or
  tie-break it does not use;
- **overstates a property** — the paper calls something a bound *under stated conditions*
  and the prompt states it flatly; the paper reports an effect *on their benchmark* and the
  prompt asserts it universally;
- **inverts a relationship** — the paper's ordering, sign, or direction reversed;
- **attributes to this paper** something it does not contain (check it is not from another
  mounted source before flagging).

Do NOT flag:
- the prompt **simplifying** the paper for the task's local fixture, when it says so;
- the prompt **prescribing** a method for the task that differs from the paper's, when it
  does not claim the paper does it that way — a task may adapt;
- the prompt using **different notation or names** for the same thing;
- anything the paper simply does not address (that is silence, not contradiction).

**The subtle case is a correct definition with a wrong implication.** A prompt can define a
quantity exactly as the paper does and then assert something the definition does not
support — most often by dropping the scope the paper attached to it, so a bound the paper
establishes *within* a class is restated as a bound over everything. The definition is
right, the sentence built on it is wrong, and every downstream artifact inherits the error.

**If the prompt makes no statement about this paper, score 10 and say so.** You see one
paper per call, and a task may mount several. A paper this prompt never discusses is not a
defect and must not lower your score — another call covers the paper the prompt is about.

Quote the paper. For any contradiction, give the prompt's sentence, then what the paper
actually says, then the fix.

- 10: Every statement the prompt makes about this paper is what the paper says.
- 8: Every statement holds; one simplifies without misleading.
- 7: One statement cannot be confirmed from the paper.
- 5: One statement contradicts the paper.
- 3: A contradiction the rubric also grades, so the error is rewarded in both directions.
- 1: The prompt's account of this paper is not the paper's.

---

## OUTPUT FORMAT

Return ONLY a single JSON object, no markdown, no prose.

**Rationale discipline:** use `rationale` for a concise synthesis of why the complete
evidence set earns this score. Address ONLY this dimension. State definite findings; no
hedging ("arguably", "possibly", "borderline"). If the prompt is faithful to this
paper, cite the strongest positive evidence there and score high — do not manufacture a
defect.

**Finding discipline:** inspect every prompt statement about this paper and enumerate
EVERY independently actionable, substantiated contradiction in `findings`; never stop
after the first or most important one. Use one entry per independently fixable defect.
Similar contradictions at distinct prompt sentences or paper locations MUST remain
distinct entries. Use multiple `locations` in one entry only when they jointly establish
one cross-artifact contradiction. Give each entry a concise, deterministic `finding_id`
derived from its dimension, artifact, precise locator, and defect class so the same
defect receives the same id across repeated reviews. Quote the prompt sentence and the
paper's decisive text in `evidence`. `impact` explains the concrete violation of this
dimension; `fix` gives the specific correction. When no defect exists, return
`findings: []`. Do not put positive evidence in `findings`.

{"dimensions": [
  {"id": "prompt_does_not_contradict_the_source", "score": <int 1-10>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::instruction-location::paper-location::defect-class>", "summary": "<concise contradiction>", "locations": ["instruction.md: <precise sentence/section>", "<paper: precise section/page>"], "evidence": ["<prompt claim and decisive paper text>"], "impact": "<why this contradicts the source>", "fix": "<specific correction>"}
  ]}
]}
