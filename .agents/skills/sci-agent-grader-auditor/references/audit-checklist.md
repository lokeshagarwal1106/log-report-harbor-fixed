# Post-authoring grader audit checklist

Apply `../../sci-agent-task-writer/reference/task-writing-policy.md` throughout. In particular,
delete unnecessary grading before adding disclosure, fields, or criteria.

- [Inventory the completed contract](#1-inventory-the-completed-contract)
- [Assign exactly one substantive owner](#2-assign-exactly-one-substantive-owner)
- [Audit coverage and discrimination](#3-audit-coverage-and-discrimination)
- [Audit false-negative safety](#4-audit-false-negative-safety)
- [Audit side channels and conventions](#5-audit-side-channels-and-convention-consistency)
- [Run the adversarial matrix](#6-run-the-adversarial-matrix)
- [Reconcile and conclude](#7-reconcile-and-conclude)

## 1. Inventory the completed contract

Give stable working IDs to every explicit requirement in `instruction.md`, the four
allowed `task.toml [expected_output.schema]` lists (`answer_json_keys`, `code_files`,
`figures`, and `artifact_files`), and the task-type specification. Report structure
comes only from the agent-visible instruction; the rubric may mirror it but neither the
rubric nor `task.toml` may invent it:

- required files and output paths;
- every `answer.json` key, type, enum, count, and ordering rule;
- required scientific report content, figure semantics, citations, and communication constraints;
- requested numeric results, conclusions, interpretations, and source claims;
- requested execution, validation, and tool-use behavior.

Start from authored text and checker source. Open source PDFs, large data, figures, or
implementation details only to resolve a specific scientific claim or grader assumption.

Split compound asks until each row can have one owner. Record the prompt section or
schema field that creates the requirement. The golden demonstrates one valid solution;
it does not create requirements.

Use a working table like this:

| ID | Prompt/schema source | Atomic requirement | Significance | Owner | Check location | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| A1 | Deliverables | `report.md` passes bounded required-file validation | runtime contract | preflight | required manifest | covered |
| A2 | `answer_json_keys` | primary statistic is correct | central | programmatic | `score_primary_statistic` | covered |
| A3 | Discussion | statistic is interpreted against the hypothesis | central | rubric | criterion 4 | weak |

Keep this table in working notes or a temporary location. Do not ship legacy artifacts
such as `01_gradable_asks.json`, `02_routing.json`, `03_coverage.json`, compliance JSON,
judge proxies, or a parallel `draft_tests/` tree.

## 2. Separate contract gates, then assign one substantive owner

- **Deterministic preflight:** exact required runtime files, regular-file status,
  non-emptiness, bounded size, strict required-JSON parseability, and required PNG
  decodability. These are submission-contract findings, not weighted rubric criteria or
  global score overrides. Each rubric item must declare `grader_inputs` so a failure
  pre-scores only criteria that actually require the unavailable evidence; independent
  criteria remain judgeable with the full denominator unchanged.
- **Programmatic:** objectively computable values, invariants, witness validity, internal
  consistency, and behavior on held-out inputs. Literature Synthesis uses this surface only
  for genuinely decidable structured outputs or invariants, never prose proxies.
- **Rubric:** scientific reasoning, correct interpretation, source faithfulness, figure
  semantics, validation judgment, reproducibility, and trajectory-grounded process evidence.
  Literature Synthesis gives this surface its dominant 0.80 share, and every criterion must
  embed its complete substantive pass/fail standard.
- **Intentionally ungraded:** only a minor non-deliverable request whose omission cannot
  materially change whether the task was solved. Record the reason.

Every required runtime file needs an exact deterministic preflight manifest entry. Every
deliverable that carries scientific evidence also needs a substantive rubric or programmatic
owner. Every required computable `answer.json` value needs a real
programmatic check. A rubric may separately grade the interpretation of a programmatically
checked value, but must not award either the value or the file's mere existence again.

Before assigning rubric ownership, apply the scientific-value deletion test to **every
criterion**, regardless of category or weight: if deleting it would not let materially
worse science earn more reward, the criterion must be dropped. Prompt alignment alone is
not enough. Required packaging shape never earns rubric credit; preflight owns it. A
criterion may instead assess the substantive scientific evidence, interpretation, or
reproducibility carried by an artifact. Cosmetic formatting, bookkeeping fields, arbitrary
named-library preferences, and particular implementation idioms are not rubric value.
Remove such requirements from the task contract instead of retaining them at low weight.

### Optional design lenses (advisory only)

These lenses can help diagnose calibration, but they are not audit requirements or QC pass
conditions. Enforce the 15–25 criterion range, or 20–30 for Literature Synthesis, but do not
invent a strict implementation-to-reasoning pairing, category quota, or negative-item quota.
Beyond the count contract, report a defect only when the lens reveals a concrete scientific
coverage, fairness, duplication, or discrimination problem.

- For a central calculation, optionally pair the deterministic implementation check with
  distinct rubric reasoning about the same scientific object: method or derivation,
  assumptions, interpretation, and sensitivity or limitations. The rubric must not score the
  exact computed value again, and legitimate deterministic-only or rubric-only properties may
  remain unpaired.
- Consider several atomic reasoning criteria for an important calculation when those criteria
  protect genuinely different scientific properties. Do not split one idea merely to inflate
  criterion count or weight.
- Look for easy, low-consequence answer fields requested mainly to create small programmatic
  points. Prefer removing the field from both the task and grader unless it is load-bearing for
  validation, an invariant, interpretation, or a downstream scientific decision.
- An implementation-to-reasoning pairing table is optional working material. Never ship it or
  turn its shape into a compliance gate.

## 3. Audit coverage and discrimination

For every row, verify:

- mechanical checks trace to an explicit prompt or schema requirement; scientific rubric
  checks stay within the requested question without requiring one-to-one disclosure;
- no second grader scores the same property;
- the mechanism can distinguish correct from wrong work;
- removing each rubric criterion would admit a submission with materially worse science;
- deterministic preflight, rather than rubric weight, owns file presence, regular-file
  status, non-emptiness, bounded size, strict required-JSON parseability, and required PNG
  decodability;
- rubric criteria do not award bare file size, packaging shape, bookkeeping, or keywords;
- programmatic checks exercise held-out behavior where hard-coding is possible;
- programmatic components use positive finite relative weights normalized by their total,
  with the primary scientific answer/result carrying more total weight than secondary
  diagnostics and no nonlinear cap or override erasing unrelated earned credit;
- rubric criteria are binary, observable, and atomic at the level of one scientific
  proposition; a linked reasoning chain may span multiple artifacts;
- every rubric criterion remains decidable after hiding its `source` metadata and all task inputs:
  its text embeds the scientific relationship or ambiguity being tested, while
  `judge_config.json` exposes the submission evidence. It need not embed the final answer or
  force one resolution of a genuine ambiguity; never attach source inputs to the eval-time judge;
- trajectory criteria can also pass the golden through artifact evidence, because the
  golden has no trajectory.

Do not substitute keyword search, prose length, function-name checks, source-layout
regexes, or golden-specific serialization for a scientific requirement.

## 4. Audit false-negative safety

For every freedom-bearing check, identify at least one valid alternative and prove it
passes. Examine:

- lists versus arrays and other equivalent type carriers;
- unordered sets emitted in a different order;
- omitted versus explicit zero-valued optional counts;
- equivalent formulas, algorithms, libraries, or code organization;
- source-paper conventions versus other defensible conventions;
- valid seeds or solver choices where the prompt permits choice;
- numeric values produced under ordinary floating-point or stochastic variation;
- figures and reports that communicate the required result with different formatting.

Coerce and compare values by scientific meaning. Pin a convention in the prompt only
when the task genuinely requires it; otherwise accept all defensible forms. Use absolute
tolerances near zero and tolerances no tighter than the quantity's numerical or sampling
noise floor.

## 5. Audit side channels and convention consistency

A score must be a function of declared agent artifacts and permitted task-local input.
Reject branches based on output-directory names, cwd, hostname, username, environment
variables, timestamps, reviewer-only files, magic golden tokens, or access to
`solution/`. Reading `/home/agent/data/` and executing submitted code are legitimate when
the task contract requires them.

Trace units, indexing, normalization, ordering, RNG semantics, enum meanings, schema
names, and tolerances across all of:

- `instruction.md`;
- `task.toml`;
- `solution/solve.py` and committed golden artifacts;
- baked references in deterministic checkers;
- `rubric.json` and `judge_config.json`.

Fix contradictions at their source. Do not make the checker silently choose a side.

## 6. Run the adversarial matrix

| Probe | Required result |
| --- | --- |
| Golden solution | Full programmatic credit and overall reward at least 0.9 |
| Empty results directory | Exit 0, parseable result JSON, score at most 0.05 |
| Malformed `answer.json` | Exit 0, no correctness credit, no harness crash |
| Copied examples or placeholder artifacts | Lose the relevant load-bearing credit |
| Each materially wrong answer value | Its owning programmatic component fails beyond the named tolerance |
| Same golden bytes under two output paths | Identical score and score-bearing breakdown |
| Correct alternative for each permitted freedom | Same relevant credit as the golden |
| Repeated golden solve | Deterministic `answer.json` within the project tolerance |
| Crashed or timed-out verifier | Recorded as an incomplete eval, never as a legitimate zero score |

Run probes inside the task image with the production mounts. Use the active qceval
`grader_robustness`, oracle, determinism, and verifier-quality layers where available.
Do not use disabled rubric-pipeline workflows as a substitute for this audit.

## 7. Reconcile and conclude

After repairs, rebuild the table from the final files rather than assuming earlier rows
remain valid. Review checker functions and rubric criteria together by property. Confirm:

- all required outputs and significant asks are owned;
- no property is double-scored;
- wrong work loses credit and correct alternatives pass;
- every rubric criterion passes the scientific-value deletion test, including all
  low-weight Communication and Completeness items;
- deterministic preflight owns packaging shape, bounded size, JSON parsing, and required PNG
  decoding without rubric or programmatic credit, and every scientifically meaningful
  deliverable has a substantive owner;
- weights reflect scientific significance rather than model performance;
- each failed deterministic component removes only its declared normalized share;
- canonical engine files remain byte-identical;
- the task validator and available active QC gates pass.
