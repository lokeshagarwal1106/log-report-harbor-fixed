from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

class VerifierContract(ProgrammaticLayer):
    layer_name = "verifier_contract"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "answer_json_keys_match_verifier",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if not inputs.tests_files and not inputs.solution_files:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="neither tests/ nor solution/ present",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        return [
            self._pngs_in_expected_directory(inputs),
            self._answer_json_keys_match_verifier(inputs),
            self._answer_json_keys_match_instruction(inputs),
            self._report_wordcount(inputs),
            self._weights_sum_to_one(inputs),
        ]

    def _pngs_in_expected_directory(self, inputs: TaskInputs) -> CheckResult:
        # Find actual PNG locations under solution/.
        actual = sorted({
            Path(p).parent.as_posix()
            for p in inputs.solution_inventory
            if p.lower().endswith(".png")
        })
        if not actual:
            return CheckResult(
                name="pngs_in_expected_directory",
                passed=True,
                detail="no PNGs in solution/",
            )
        # Search check files + rubric for expected png paths.
        verifier_text = "\n".join(inputs.tests_files.values())
        # Match solution/foo.png or figures/foo.png patterns.
        expected_dirs: set[str] = set()
        for m in re.finditer(r"([\w./]+\.png)", verifier_text):
            expected_dirs.add(str(Path(m.group(1)).parent.as_posix()))
        if not expected_dirs:
            return CheckResult(
                name="pngs_in_expected_directory",
                passed=True,
                detail=f"PNGs present in {actual} but verifier references none",
            )
        # Normalize actual paths to compare. Many tasks reference figures
        actual_norm = {p.rsplit("/", 1)[-1] for p in actual}  # last dir component
        expected_norm = {p.rsplit("/", 1)[-1] for p in expected_dirs}
        if actual_norm & expected_norm:
            return CheckResult(
                name="pngs_in_expected_directory",
                passed=True,
                detail=f"PNGs in {sorted(actual_norm)} match verifier expectations",
            )
        return CheckResult(
            name="pngs_in_expected_directory",
            passed=False,
            detail=(
                f"PNGs in {sorted(actual_norm)} but verifier expects "
                f"{sorted(expected_norm)}"
            ),
            fix=(
                "Align the directory where solution/ PNGs are saved with the path referenced in tests/check_*.py. "
                "Either move the PNG file(s) so their parent directory matches what the verifier expects, "
                "or update the verifier to reference the actual directory. "
                "The agent writes PNGs to /home/agent/results/ at runtime, so the verifier path should be relative to --output."
            ),
        )

    def _answer_json_keys_match_verifier(self, inputs: TaskInputs) -> CheckResult:
        # Extract required keys from check_structural.py (string literals
        struct = inputs.tests_files.get("tests/check_structural.py", "")
        if not struct:
            return CheckResult(
                name="answer_json_keys_match_verifier",
                passed=True,
                detail="tests/check_structural.py absent (vacuous)",
            )
        # Pull required_keys = ["a", "b", ...] style literals.
        required: set[str] = set()
        for m in re.finditer(
            r"required_keys\s*=\s*\[([^\]]+)\]", struct, flags=re.IGNORECASE
        ):
            block = m.group(1)
            for s in re.findall(r'["\']([^"\']+)["\']', block):
                required.add(s)
        if not required:
            return CheckResult(
                name="answer_json_keys_match_verifier",
                passed=True,
                detail="no `required_keys` list found in check_structural.py",
            )
        # Read golden answer.json.
        answer_path = inputs.task_dir / "solution" / "answer.json"
        if not answer_path.is_file():
            return CheckResult(
                name="answer_json_keys_match_verifier",
                passed=False,
                detail="check_structural.py declares required_keys but solution/answer.json absent",
                fix=(
                    "Create solution/answer.json as a JSON object containing all keys listed in "
                    "tests/check_structural.py `required_keys`. "
                    "This is the expert reference answer the verifier compares agent output against."
                ),
            )
        try:
            answer = json.loads(answer_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return CheckResult(
                name="answer_json_keys_match_verifier",
                passed=False,
                detail=f"solution/answer.json parse error: {exc.msg}",
                fix=(
                    "Fix the JSON syntax error in solution/answer.json. "
                    "Run `python -m json.tool solution/answer.json` locally to pinpoint the exact line. "
                    "Common causes: trailing commas, unquoted keys, or mismatched brackets."
                ),
            )
        if not isinstance(answer, dict):
            return CheckResult(
                name="answer_json_keys_match_verifier",
                passed=False,
                detail="solution/answer.json is not a JSON object",
                fix=(
                    "Rewrite solution/answer.json so the top-level value is a JSON object `{}`, "
                    "not an array or primitive. "
                    "The verifier expects `answer[key]` look-ups against this object."
                ),
            )
        missing = sorted(required - set(answer.keys()))
        if missing:
            return CheckResult(
                name="answer_json_keys_match_verifier",
                passed=False,
                detail=f"{len(missing)} key(s) required by verifier missing from golden answer.json",
                expanded=", ".join(missing),
                fix=(
                    "Add the missing key(s) (listed above) to solution/answer.json. "
                    "Each key must exactly match the corresponding entry in `required_keys` inside "
                    "tests/check_structural.py (case-sensitive). "
                    "Fill in the correct expert values, not placeholder strings."
                ),
            )
        return CheckResult(
            name="answer_json_keys_match_verifier",
            passed=True,
            detail=f"{len(required)} required key(s) all present",
        )

    def _answer_json_keys_match_instruction(self, inputs: TaskInputs) -> CheckResult:
        eo = inputs.task_toml_data.get("expected_output") or {}
        schema = eo.get("schema") or {}
        toml_keys = schema.get("answer_json_keys") or []
        if not isinstance(toml_keys, list) or not toml_keys:
            return CheckResult(
                name="answer_json_keys_match_instruction",
                passed=True,
                detail="task.toml expected_output.schema.answer_json_keys not declared (vacuous)",
            )
        if inputs.instruction_text is None:
            return CheckResult(
                name="answer_json_keys_match_instruction",
                passed=True,
                detail="instruction.md absent (vacuous)",
            )
        # Quick proxy: each declared key should appear in instruction.md
        missing = [k for k in toml_keys if isinstance(k, str) and k not in inputs.instruction_text]
        if missing:
            return CheckResult(
                name="answer_json_keys_match_instruction",
                passed=False,
                detail=(
                    f"{len(missing)} task.toml answer_json_key(s) not mentioned "
                    f"in instruction.md: {missing[:5]}"
                ),
                fix=(
                    "Add each missing key (listed above) to instruction.md so the agent knows "
                    "what fields to include in answer.json. "
                    "The instruction must explicitly name every key the verifier will check — "
                    "agents can't infer output keys they haven't been told about."
                ),
            )
        return CheckResult(
            name="answer_json_keys_match_instruction",
            passed=True,
            detail=f"{len(toml_keys)} key(s) referenced in instruction",
        )

    def _report_wordcount(self, inputs: TaskInputs) -> CheckResult:
        # Pull minimum from task.toml expected_output OR from check_structural.py.
        eo = inputs.task_toml_data.get("expected_output") or {}
        min_words = eo.get("report_word_count_min")
        if min_words is None:
            struct = inputs.tests_files.get("tests/check_structural.py", "")
            m = re.search(r"(?:min[_\s]*words|word[_\s]*count)[^\d]+(\d{2,5})", struct)
            if m:
                min_words = int(m.group(1))
        if not (isinstance(min_words, int) and min_words > 0):
            return CheckResult(
                name="report_wordcount_meets_min",
                passed=True,
                detail="no min word count declared (vacuous)",
            )
        # Find the report file.
        report_path = None
        for cand in ("solution/report.md", "solution/results/report.md"):
            if (inputs.task_dir / cand).is_file():
                report_path = inputs.task_dir / cand
                break
        if report_path is None:
            return CheckResult(
                name="report_wordcount_meets_min",
                passed=False,
                detail=f"min word count {min_words} declared but no report.md found in solution/",
                fix=(
                    f"Create solution/report.md (or solution/results/report.md) with at least "
                    f"{min_words} words. "
                    "This is the expert reference report the agent is expected to replicate. "
                    "Its length sets the floor for what counts as a complete agent answer."
                ),
            )
        wc = len(report_path.read_text(encoding="utf-8").split())
        if wc < min_words:
            return CheckResult(
                name="report_wordcount_meets_min",
                passed=False,
                detail=f"{report_path.relative_to(inputs.task_dir)}: {wc} words (min {min_words})",
                fix=(
                    f"Expand the expert report at {report_path.name} to at least {min_words} words. "
                    "The minimum is set by `report_word_count_min` in task.toml or check_structural.py. "
                    "If the minimum is unrealistically high for this task, lower the declared threshold instead."
                ),
            )
        return CheckResult(
            name="report_wordcount_meets_min",
            passed=True,
            detail=f"{wc} words (min {min_words})",
        )

    def _weights_sum_to_one(self, inputs: TaskInputs) -> CheckResult:
        cfg = inputs.task_toml_data.get("eval_config") or {}
        pw = cfg.get("programmatic_weight")
        jw = cfg.get("llm_judge_weight")
        if pw is None and jw is None:
            return CheckResult(
                name="programmatic_plus_judge_weight_eq_one",
                passed=True,
                detail="eval_config weights not declared (vacuous)",
            )
        if pw is None or jw is None:
            return CheckResult(
                name="programmatic_plus_judge_weight_eq_one",
                passed=False,
                detail=f"only one of programmatic_weight/llm_judge_weight declared (pw={pw}, jw={jw})",
                fix=(
                    "Declare both `programmatic_weight` and `llm_judge_weight` in task.toml [eval_config]. "
                    "They must be present together and sum to 1.0. "
                    "Default split per project spec: `programmatic_weight = 0.30` / `llm_judge_weight = 0.70`. "
                    "Note: literature_synthesis tasks cap programmatic at 0.15 (split is 0.15 / 0.85) — "
                    "consult your task-type spec for any other overrides."
                ),
            )
        s = float(pw) + float(jw)
        if abs(s - 1.0) > 1e-9:
            return CheckResult(
                name="programmatic_plus_judge_weight_eq_one",
                passed=False,
                detail=f"weights sum to {s} (expected 1.0)",
                fix=(
                    f"Adjust `programmatic_weight` and `llm_judge_weight` in task.toml [eval_config] "
                    f"so they sum to exactly 1.0 (currently {s}). "
                    "Default split per project spec: `programmatic_weight = 0.30` / `llm_judge_weight = 0.70`. "
                    "Note: literature_synthesis tasks cap programmatic at 0.15 (split is 0.15 / 0.85)."
                ),
            )
        return CheckResult(
            name="programmatic_plus_judge_weight_eq_one",
            passed=True,
            detail=f"{pw} + {jw} = 1.0",
        )
