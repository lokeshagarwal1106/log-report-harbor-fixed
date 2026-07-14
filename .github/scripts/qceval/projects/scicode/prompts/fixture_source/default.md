# Task QC (ADVISORY) — does the task's own data show what its source describes?

The paper named in `<paper_under_review>` is attached. `<answer_json>` holds the values the
task's golden `solve.py` actually computed on the task's own fixture.

Ask one question: **does the fixture exhibit the phenomenon this paper describes?**

**This layer is ADVISORY and never rejects a task.** Whether a fixture reproduces a paper's
finding is a scientific judgement, and that judgement belongs to the human reviewer. Your
job is to put the arithmetic in front of them: state what the paper claims, state what the
task's numbers show, and let them rule. Do not soften a real discrepancy — but do not
posture as the decider either.

It is worth surfacing because **every other check compares the task to itself.** The golden
matches solve.py, the checkers match the golden, the rubric matches the report. A task can
be perfectly self-consistent and still generate synthetic data in which the effect it was
built to reproduce does not occur. Nothing else in the pipeline would notice.

## Inputs

- the attached PDF — the source under review
- `<paper_under_review>` — its filename
- `<answer_json>` — the values the golden computed on the task's fixture (ground truth)
- `<instruction>` — the prompt, for what the task set out to do
- `<readme>` — the reviewer-only record: often states the paper's role and its contribution
- `<golden_report>` — the expert write-up

## Dimension

### fixture_exhibits_the_source_phenomenon  *(advisory — never blocks)*

Identify the paper's central claim that this task exists to reproduce — the README's stated
role or contribution for this source is usually the fastest route. Then test it against
`<answer_json>`.

Look for the claim's SHAPE, not its exact magnitude. Synthetic fixtures are smaller and
cleaner than a paper's benchmark, so numbers will differ; what should survive is the
qualitative structure:
- a **trade-off** — the paper says X costs something on A and gains on B. Does the fixture
  show a cost on A at all, or does X simply win everywhere?
- an **ordering** — the paper says X beats Y beats Z. Does the fixture agree?
- a **degradation** — the paper says performance drops under condition C. Does it?
- a **bound or ceiling** — does the fixture respect it?

Report the arithmetic explicitly: the paper's claim, the relevant values from
`<answer_json>`, and whether the shape holds.

**The shape of the claim is what must hold, not just its direction.** A contribution stated
as a TRADE-OFF ("buys robustness at a small cost", "sacrifices X for Y") is not reproduced
by a fixture where the method is simply better everywhere: with no cost there is no
trade-off, and the phenomenon the task was built around is absent even though the numbers
look flattering. The same goes for a claimed ceiling nothing approaches, a degradation that
never appears, and a gap that opens in the wrong place. Every other layer compares the task
to itself and cannot see this; you are comparing it to the source.

If the fixture is small and the effect is plausibly within noise, say so — that is useful
to the reviewer too. If the paper's claim is not something this fixture was meant to
reproduce (a supporting paper mounted only to ground one component), score 10 and say so.
Do NOT invent a defect.

- 10: The fixture clearly exhibits the paper's claim, or this source was never meant to be
      reproduced by it.
- 8: The shape holds; magnitudes differ as expected for a smaller fixture.
- 6: The effect is present but weak or within plausible noise for a fixture this size.
- 4: The effect is absent — the fixture neither supports nor refutes the claim.
- 2: The fixture shows the OPPOSITE of the paper's claim (a trade-off that is a free lunch,
     an ordering reversed).
- 1: The task is built around an effect its own data contradicts.

---

## OUTPUT FORMAT

Return ONLY a single JSON object, no markdown, no prose.

**Rationale discipline:** use `rationale` for a concise synthesis of whether the complete
evidence set shows that the fixture has the claimed shape. If the dimension is clean,
state the paper's claim and the strongest confirming values there. Address ONLY this
dimension. Write for a reviewer who will make the call — give them the arithmetic, not a
verdict dressed as one. No hedging words, but no overreach either.

**Finding discipline:** inspect every source phenomenon the fixture is intended to
reproduce and enumerate EVERY independently actionable, substantiated mismatch in
`findings`; never stop after the first or most important one. Use one entry per
independently fixable defect. Similar mismatches at distinct claims, answer keys, splits,
or other locations MUST remain distinct entries. Use multiple `locations` in one entry
only when they jointly establish one comparison. Give each entry a concise, deterministic
`finding_id` derived from its dimension, artifact, precise locator, and defect class so
the same defect receives the same id across repeated reviews. State the paper's claim and
the decisive `<answer_json>` values in `evidence`. `impact` explains how the fixture
misses or reverses the phenomenon; `fix` gives the specific correction or reviewer
action. When no defect exists, return `findings: []`. Do not put positive evidence in
`findings`.

{"dimensions": [
  {"id": "fixture_exhibits_the_source_phenomenon", "score": <int 1-10>, "rationale": "<score synthesis or strongest positive evidence>", "findings": [
    {"finding_id": "<dimension::paper-claim::answer-keys::defect-class>", "summary": "<concise mismatch>", "locations": ["<paper: precise claim/section>", "solution/answer.json: <precise keys>"], "evidence": ["<paper claim plus decisive task values and arithmetic>"], "impact": "<how the fixture misses or reverses the phenomenon>", "fix": "<specific correction or reviewer action>"}
  ]}
]}
