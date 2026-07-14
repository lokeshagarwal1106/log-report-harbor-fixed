# Post-authoring grader audit checklist

- [Inventory the completed contract](#1-inventory-the-completed-contract)
- [Assign exactly one substantive owner](#2-assign-exactly-one-substantive-owner)
- [Audit coverage and discrimination](#3-audit-coverage-and-discrimination)
- [Audit false-negative safety](#4-audit-false-negative-safety)
- [Audit side channels and conventions](#5-audit-side-channels-and-convention-consistency)
- [Run the adversarial matrix](#6-run-the-adversarial-matrix)
- [Reconcile and conclude](#7-reconcile-and-conclude)

## 1. Inventory the completed contract

Give stable working IDs to every explicit requirement in `instruction.md`,
`task.toml [expected_output.schema]`, and the task-type specification:

- required files and output paths;
- every `answer.json` key, type, enum, count, and ordering rule;
- required report sections, figures, citations, and format constraints;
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
| A1 | Deliverables | `report.md` exists | required artifact | structural | `score_report_file` | covered |
| A2 | `answer_json_keys` | primary statistic is correct | central | programmatic | `score_primary_statistic` | covered |
| A3 | Discussion | statistic is interpreted against the hypothesis | central | rubric | criterion 4 | weak |

Keep this table in working notes or a temporary location. Do not ship legacy artifacts
such as `01_gradable_asks.json`, `02_routing.json`, `03_coverage.json`, compliance JSON,
judge proxies, or a parallel `draft_tests/` tree.

## 2. Assign exactly one substantive owner

- **Structural:** existence, parseability, declared keys and types, required headings or
  counts, importability, and valid non-empty images.
- **Programmatic:** objectively computable values, invariants, witness validity, internal
  consistency, and behavior on held-out inputs.
- **Rubric:** scientific reasoning, correct interpretation, source faithfulness, figure
  semantics, validation judgment, and trajectory-grounded process evidence.
- **Intentionally ungraded:** only a minor non-deliverable request whose omission cannot
  materially change whether the task was solved. Record the reason.

Every required deliverable needs at least a structural gate. Every required
`answer.json` value needs a real programmatic check. Every significant ask needs a
load-bearing owner. A rubric may separately grade the interpretation of a
programmatically checked value, but must not award the value again.

## 3. Audit coverage and discrimination

For every row, verify:

- the check traces to an explicit prompt or schema requirement;
- no second grader scores the same property;
- the mechanism can distinguish correct from wrong work;
- removing a high-weight check would admit a materially incomplete or wrong solution;
- structural checks establish content or shape rather than bare file size or keywords;
- programmatic checks exercise held-out behavior where hard-coding is possible;
- rubric criteria are atomic, binary, observable, and tied to the correct conclusion;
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
- weights reflect scientific significance rather than model performance;
- canonical engine files remain byte-identical;
- the task validator and available active QC gates pass.
