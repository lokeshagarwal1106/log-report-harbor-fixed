# Testing the verifier locally

Run your task's verifier end-to-end on your own machine before pushing. The
verifier runs **inside the task's Docker container**, where `/tests/`,
`/home/agent/results/`, and `/logs/verifier/` exist; the scripts will not run
directly on your host.

`tests/test.sh` and `tests/llm_judge.py` are canonical, hash-pinned files
vendored from this skill's templates (`templates/_common/tests/test.sh`, or
`templates/literature-synthesis/tests/test.sh` for that type) — never edit
them per task. What you are testing locally is your **bespoke grader**
(`check_programmatic.py`; Literature Synthesis has none and is judge-only) and
your golden artifacts.

## 1. Generate the golden artifacts

`solution/` must contain what the agent is expected to produce (answer.json,
report.md, code/, figures). If you have not run the oracle yet:

```bash
docker build -t my-task environment/
docker run --rm \
  -v "$(pwd)/solution":/home/agent/solution:rw \
  -v "$(pwd)/environment/data":/home/agent/data:ro \
  my-task bash /home/agent/solution/solve.sh /home/agent/solution
```

## 2. Run the verifier against the golden

Mount `tests/` and treat `solution/` as the agent's results directory:

```bash
docker run --rm \
  -v "$(pwd)/tests":/tests:ro \
  -v "$(pwd)/solution":/home/agent/results:ro \
  -e ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  my-task bash -c "bash /tests/test.sh; echo '---'; cat /logs/verifier/reward.txt"
```

The last line is the reward. For the golden it should be high (the QC oracle
gate requires >= 0.9). Without `ANTHROPIC_API_KEY` the LLM-judge step scores 0
and test.sh still writes a reward — useful for a fast programmatic-only check
(expect roughly the programmatic weight as the ceiling).

## 3. Debug a low or zero reward

Add `-it` and drop into a shell:

```bash
docker run --rm -it \
  -v "$(pwd)/tests":/tests:ro \
  -v "$(pwd)/solution":/home/agent/results:ro \
  -e ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  my-task bash
# then inside:
bash /tests/test.sh
cat /logs/verifier/reward.txt
cat /tmp/eval/llm_judge.json         # rubric-judge breakdown (all task types)
test ! -f /tmp/eval/programmatic.json || cat /tmp/eval/programmatic.json
                                      # deterministic breakdown (non-Literature only)
cat /logs/verifier/*.log             # per-grader stdout/stderr traces
```

`reward_details.json` (next to reward.txt) shows the component scores and any
`setup_errors` — a grader that crashed shows up there instead of silently
scoring 0.

## 4. Sanity checks worth doing before pushing

- Graders accept exactly `--output` and `--result-file` — nothing else.
  test.sh passes nothing else; tolerances are named constants in the script.
- Run each grader against an **empty** directory: it must exit 0 and score 0,
  not crash (QC's grader_robustness layer enforces this).
- Run the verifier twice: answer.json must reproduce (QC's determinism layer
  compares runs field-by-field at a near-exact tolerance — no timings or
  timestamps in answer.json).
- `python3 <skill>/scripts/validate_task.py <task_dir>` passes.
