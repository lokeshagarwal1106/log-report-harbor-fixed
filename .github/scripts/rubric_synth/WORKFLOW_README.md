# Rubric Synth pipeline (CI integration)

This directory is invoked by `.github/workflows/rubric-synth.yml` after the
`Eval Baseline` workflow lands a fresh `eval/<model>/run/trajectory.json`.

## Bot-owned outputs

After a successful run, these files in each `tasks/<label>/` are owned by the
workflow and MUST NOT be edited by hand:

- `tasks/<label>/tests/synth/rubric.json`
- `tasks/<label>/tests/synth/rubric_eval.json`

The expert's own rubric stays at `tasks/<label>/tests/rubric.json` (top
level). The workflow stashes it across generation so the bot's output
never collides with it.

If you want different bot rubrics, change one of the *eval-affecting* inputs
(`instruction.md`, `task.toml`, `data/`, `solution/`, `tests/check_*.py`,
`golden_*`) and let the chain regenerate.

## Local equivalent

```sh
cd .github/scripts/rubric_synth
echo "OPENAI_API_KEY=<key>" > .env

# Generate to default location, then move into tests/synth/
python3 generate_rubrics.py path/to/tasks/<label> --key
mkdir -p path/to/tasks/<label>/tests/synth
mv path/to/tasks/<label>/tests/rubric.json \
   path/to/tasks/<label>/tests/synth/rubric.json

python3 eval_rubrics.py path/to/tasks/<label> \
  --rubric path/to/tasks/<label>/tests/synth/rubric.json \
  --output path/to/tasks/<label>/tests/synth/rubric_eval.json \
  --key
```

(`generate_rubrics.py` auto-resolves `eval/gpt-5/` first, then falls back to
`eval/gpt-5.5/`; pass `--eval-model <name>` to force a specific one.)
