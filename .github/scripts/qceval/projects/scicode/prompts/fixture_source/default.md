# Fixture/source QC (ADVISORY) — does the fixture serve the task's scientific intent?

The paper named in `<paper_under_review>` is attached. `<answer_json>` contains the difficult
final answers computed by the golden solution on the task fixture.

Ask one question: **does the fixture create a valid test of the source claim for this task?**

This layer is advisory and never rejects a task. Report decisive source-to-fixture comparisons
for human review; do not assume every task is meant to reproduce its paper.

## Inputs

- attached PDF and `<paper_under_review>` — the source
- `<instruction>` and `<readme>` — the task's scientific intent
- `<answer_json>` and `<golden_report>` — the golden result and its justification

## Dimension

### fixture_exhibits_the_source_phenomenon *(advisory — never blocks)*

Classify the source's role before comparing it with the fixture:

- **Reproduction:** assess whether the relevant qualitative claim survives in the fixture.
- **Hypothesis validation, critique, or falsification:** assess whether the fixture meaningfully
  tests the claim and whether the golden verdict follows. A sound refutation is a success, not a
  fixture defect.
- **Supporting source:** if the paper only grounds a method or component, score 10 unless that
  role is contradicted.

Compare the scientifically relevant shape—trade-off, ordering, degradation, bound, or other
claim—not exact paper-scale magnitudes. State the claim, decisive fixture values or evidence, and
whether they support the task's intended test. If uncertainty or a source ambiguity prevents a
unique comparison, say so; do not force one interpretation.

Do not recommend changing a valid fixture to make the paper true. Do not recommend announcing a
falsifying golden result in the prompt. A valid fix repairs a fixture that cannot test the stated
question, corrects a golden conclusion that does not follow, or asks for human review where the
task intent or source is genuinely indeterminate.

- 10: The fixture validly serves the stated source role; this includes a sound refutation in a
      validation task and a correctly scoped supporting source.
- 8: The intended comparison is valid; magnitudes differ harmlessly from the paper.
- 6: The comparison is weak or noisy but still informative; human review is useful.
- 4: The fixture cannot meaningfully support or challenge the stated claim.
- 2: The fixture evidence and golden interpretation conflict with the task's stated intent.
- 1: The task's central scientific conclusion is invalid because the fixture cannot test it or
     the golden verdict reverses its evidence.

---

## OUTPUT FORMAT

Return ONLY a single JSON object, no markdown, no prose.

Use `rationale` for a concise synthesis. Put only independently actionable defects in
`findings`; do not turn a scientifically valid refutation into a defect. Each finding must name
the source claim, task intent, decisive fixture evidence, impact, and an allowed fix. When the
dimension is clean, return `findings: []`.

{"dimensions": [
  {"id": "fixture_exhibits_the_source_phenomenon", "score": <int 1-10>, "rationale": "<task intent and decisive source-to-fixture comparison>", "findings": [
    {"finding_id": "<dimension::claim::location::defect>", "summary": "<concise defect>", "locations": ["<paper: claim location>", "<task artifact: evidence location>"], "evidence": ["<claim, task intent, and decisive comparison>"], "impact": "<why the task's scientific test is invalid or unreliable>", "fix": "<repair that preserves valid falsification and ambiguity>"}
  ]}
]}
