# Writing Tests for Harbor Evaluation

## The One Rule

**Do not upload a `tests/test.sh`.** CI always overwrites it with the canonical version at `.github/scripts/test.sh`. If you include your own, it gets replaced and any differences will cause silent failures.

---

## How to Verify Locally

The canonical `test.sh` runs **inside a Docker container** where paths like `/tests/`, `/home/agent/results/`, and `/logs/verifier/` exist. It will not work directly on your Mac. Follow these exact steps:

### 1. Copy the canonical `test.sh` into your task

```bash
cp .github/scripts/test.sh your-task/tests/test.sh
```

### 2. Build your task's Docker image

```bash
docker build -t my-task-test your-task/environment/
```

### 3. Run the solution to generate fake agent output (if not already done)

```bash
docker run --rm \
  -v $(pwd)/your-task/solution:/solution \
  -v $(pwd)/your-task/data:/home/agent/data \
  my-task-test \
  bash -c "cd /solution && python3 solve.py"
```

This produces `answer.json`, figures, etc. in your solution directory.

### 4. Run the verifier inside the container

```bash
docker run --rm \
  -v $(pwd)/your-task/tests:/tests \
  -v $(pwd)/your-task/solution:/home/agent/results \
  -e ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  my-task-test \
  bash -c "bash /tests/test.sh && echo '---' && cat /logs/verifier/reward.txt"
```

This mounts:
- Your `tests/` directory (with `check_programmatic.py`, `llm_judge.py`, `rubric.json`, and the canonical `test.sh`) → `/tests/`
- Your `solution/` directory (with `answer.json`, figures, report) → `/home/agent/results/` (simulating agent output)

### 5. Check the result

The last line of output is the reward. If it's a **non-zero float** (e.g. `0.65`), your scripts are compatible. If it's `0.0` or errors out, something doesn't match the expected interface.

**Tip:** To debug, add `-it` to the `docker run` command and drop into a shell:

```bash
docker run --rm -it \
  -v $(pwd)/your-task/tests:/tests \
  -v $(pwd)/your-task/solution:/home/agent/results \
  -e ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  my-task-test \
  bash
# Then manually run:
bash /tests/test.sh
cat /logs/verifier/reward.txt
cat /tmp/eval/programmatic.json
cat /tmp/eval/llm_judge.json
```

---

## What the Canonical `test.sh` Does

It calls your two scripts with these exact invocations:

```bash
python3 /tests/check_programmatic.py \
  --output /home/agent/results/ \
  --reference /tests/reference/ \
  --tolerance 0.05 \
  --result-file /tmp/eval/programmatic.json

python3 /tests/llm_judge.py \
  --agent-output /home/agent/results/ \
  --rubric /tests/rubric.json \
  --result-file /tmp/eval/llm_judge.json
```

Then combines: `final = 0.30 × programmatic_score + 0.70 × llm_score` → writes `reward.txt`.

If your script crashes, it falls back to score `0.0` for that component.

---

## `check_programmatic.py`

Must:
1. **Accept CLI args:** `--output`, `--reference`, `--tolerance`, `--result-file`
2. **Write JSON** to `--result-file` with at minimum `{"score": <float 0-1>}`
3. **Inline reference values** as constants — `--reference` path won't have your golden files

See `tasks/_template/tests/check_programmatic.py` for a working example. Key pattern:

```python
REFERENCE = {
    "key1": 1182,
    "key2": [8.758, 6.965],
    # all golden values inlined here
}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--reference", required=False)   # accept, ignore
    parser.add_argument("--tolerance", type=float, default=0.05)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()
    # ... check agent output against REFERENCE ...
    result = {"score": 0.85, "checks": {...}}
    Path(args.result_file).parent.mkdir(parents=True, exist_ok=True)
    Path(args.result_file).write_text(json.dumps(result, indent=2))
```

---

## `llm_judge.py`

Must:
1. **Accept CLI args:** `--agent-output`, `--rubric`, `--result-file`
2. **Write JSON** to `--result-file` with at minimum `{"score_fraction": <float 0-1>}`

See `tasks/_template/tests/llm_judge.py` for a working example. Key pattern:

```python
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-output", required=True)
    parser.add_argument("--rubric", required=True)
    parser.add_argument("--result-file", required=True)
    args = parser.parse_args()
    # ... load rubric, call Claude, compute score ...
    result = {"score_fraction": 0.72, ...}
    Path(args.result_file).parent.mkdir(parents=True, exist_ok=True)
    Path(args.result_file).write_text(json.dumps(result, indent=2))
```

---

## Checklist

- [ ] **No `test.sh` in your PR** — CI injects the canonical one
- [ ] `check_programmatic.py` accepts `--output`, `--reference`, `--tolerance`, `--result-file`
- [ ] Writes JSON with `"score"` key (float 0–1) to `--result-file`
- [ ] Golden reference values are **inlined as constants**
- [ ] `llm_judge.py` accepts `--agent-output`, `--rubric`, `--result-file`
- [ ] Writes JSON with `"score_fraction"` key (float 0–1) to `--result-file`
- [ ] `rubric.json` exists in `tests/` with a `"rubrics"` array
- [ ] Dockerfile installs `anthropic`
- [ ] `task.toml` has `ANTHROPIC_API_KEY = "${ANTHROPIC_API_KEY}"` under `[verifier.env]`
- [ ] Tested locally with the canonical `test.sh` → non-zero `reward.txt`
