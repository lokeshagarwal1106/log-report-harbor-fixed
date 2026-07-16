from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from projects.scicode.layers import llm_judges
from qceval.context import TaskBundle
from qceval.helpers import _assemble


PROMPT = (
    Path(__file__).parents[1]
    / "projects/scicode/prompts/verifier/default.md"
)
INSTRUCTION_PROMPT = (
    Path(__file__).parents[1]
    / "projects/scicode/prompts/instruction/default.md"
)
RUBRIC_PROMPT = (
    Path(__file__).parents[1]
    / "projects/scicode/prompts/rubric/default.md"
)


class TaskTypeVerifierApplicabilityTests(unittest.TestCase):
    def _run_without_checker(self, task_type: str):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "task.toml").write_text(
                f'[metadata]\ntask_type = "{task_type}"\n', encoding="utf-8"
            )
            ctx = SimpleNamespace(task=TaskBundle(root))
            return llm_judges.tasktype_verifier(ctx)

    def test_non_literature_missing_checker_is_critical_failure(self) -> None:
        result = self._run_without_checker("code_generation")
        self.assertEqual("REJECT", result.verdict)
        self.assertEqual("check_programmatic_present", result.checks[0].name)
        self.assertEqual("critical", result.checks[0].severity)

    def test_literature_missing_checker_is_the_judge_only_exception(self) -> None:
        result = self._run_without_checker("literature_synthesis")
        self.assertEqual("SKIPPED", result.verdict)
        self.assertIn("judge-only", result.notes)

    def test_non_literature_missing_prompt_does_not_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/check_programmatic.py").write_text(
                "# checker\n", encoding="utf-8"
            )
            (root / "task.toml").write_text(
                '[metadata]\ntask_type = "code_generation"\n', encoding="utf-8"
            )

            def missing_prompt(_rel: str):
                raise FileNotFoundError

            ctx = SimpleNamespace(task=TaskBundle(root), prompt=missing_prompt)
            result = llm_judges.tasktype_verifier(ctx)

        self.assertEqual("REJECT", result.verdict)
        self.assertEqual("verifier_prompt_present", result.checks[0].name)

    def test_oversized_checker_fails_before_any_truncated_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/check_programmatic.py").write_bytes(
                b"x" * (llm_judges._MAX_PROGRAMMATIC_CHECKER_BYTES + 1)
            )
            (root / "task.toml").write_text(
                '[metadata]\ntask_type = "code_generation"\n', encoding="utf-8"
            )
            ctx = SimpleNamespace(
                task=TaskBundle(root),
                prompt=lambda _rel: PROMPT.read_text(encoding="utf-8"),
            )
            result = llm_judges.tasktype_verifier(ctx)

        self.assertEqual("REJECT", result.verdict)
        self.assertEqual("check_programmatic_fully_visible", result.checks[0].name)
        self.assertIn(
            f"{llm_judges._MAX_PROGRAMMATIC_CHECKER_BYTES + 1} bytes",
            result.checks[0].detail,
        )


class VerifierPromptOwnershipTests(unittest.TestCase):
    def test_prompt_says_the_checker_is_attached_in_full(self) -> None:
        prompt = PROMPT.read_text(encoding="utf-8")
        self.assertIn("attached in full (maximum 128,000 bytes)", prompt)
        self.assertNotIn("truncated to its first 50,000 chars", prompt)

    def test_checker_limit_fits_targeted_plain_text_budget(self) -> None:
        limit = llm_judges._MAX_PROGRAMMATIC_CHECKER_BYTES
        marker = "END-OF-CHECKER"
        payload = "x" * (limit - len(marker)) + marker
        for name in ("check_programmatic", "tests"):
            with self.subTest(name=name):
                assembled = _assemble(
                    {name: payload}, text_limits={name: limit},
                )
                self.assertIn(marker, assembled)
                self.assertNotIn("...[truncated", assembled)

    def test_default_plain_text_budget_remains_bounded(self) -> None:
        assembled = _assemble({"other": "x" * 60_001})
        self.assertIn("...[truncated 1 chars]", assembled)

    def test_dimension_a_excludes_the_required_file_contract(self) -> None:
        prompt = PROMPT.read_text(encoding="utf-8")
        dimension_a = prompt.split("### A.", 1)[1].split("### B.", 1)[0]
        self.assertIn("Coverage of Deterministically Gradable Requirements", dimension_a)
        self.assertIn("required numerical/scientific values", dimension_a)
        self.assertIn("required mathematical, physical, logical, or cross-field invariants", dimension_a)
        self.assertIn("declared reusable API's behavior", dimension_a)
        self.assertIn("A does not own the required-file contract", dimension_a)
        self.assertIn("bounded size", dimension_a)
        self.assertIn("strict required-JSON parseability", dimension_a)
        self.assertRegex(dimension_a, r"required\s+PNG decodability")
        self.assertIn("deterministic judge preflight", dimension_a)
        self.assertIn("not rubric points", dimension_a)
        self.assertNotIn("Every required output / schema key / file / section is checked", dimension_a)

    def test_prompt_does_not_invent_task_level_or_configured_tolerances(self) -> None:
        prompt = PROMPT.read_text(encoding="utf-8")
        self.assertNotIn("[metadata].level", prompt)
        self.assertNotIn("`[metadata].level`", prompt)
        self.assertNotIn("[eval_config] tolerances", prompt)
        self.assertIn("It does **not** declare a difficulty level or grading tolerances", prompt)
        self.assertIn(
            "read tolerances from the checker and judge their scientific basis "
            "against the instruction/data",
            prompt,
        )
        self.assertIn("read `[metadata].task_type`", prompt)

    def test_instruction_qc_owns_complete_unambiguous_output_schema(self) -> None:
        prompt = INSTRUCTION_PROMPT.read_text(encoding="utf-8")
        sc8 = prompt.split("## SC8 deliverable_specifications", 1)[1].split(
            "## SC9 prompt_grader_alignment", 1
        )[0]
        normalized = " ".join(sc8.split())

        self.assertIn("reconstruct the complete output contract from `instruction.md` and any complete", normalized)
        self.assertIn("every required field at every nesting level", normalized)
        self.assertIn("both a literal dotted key and a nested object", normalized)
        self.assertIn("complete contents appear in `<agent_visible_files>`", normalized)
        self.assertIn("score 6 and request human review", normalized)

    def test_instruction_qc_owns_hidden_checker_schema_requirements(self) -> None:
        prompt = INSTRUCTION_PROMPT.read_text(encoding="utf-8")
        sc9 = prompt.split("## SC9 prompt_grader_alignment", 1)[1].split(
            "## SC10 determinism", 1
        )[0]
        normalized = " ".join(sc9.split())

        self.assertIn("prompt_grader_alignment  [CRITICAL]", prompt)
        self.assertIn("Required enforcement-to-disclosure audit", sc9)
        self.assertIn("every exact nested path, type, shape", normalized)
        self.assertIn("Use grader files only to prove enforcement", normalized)
        self.assertIn("agent-visible files only to prove disclosure", normalized)
        self.assertIn("score 6 and request human review", normalized)
        self.assertNotIn("infer it from the deliverables block or task.toml schema", normalized)
        self.assertIn("prompt_grader_alignment", llm_judges._INSTRUCTION_CRITICAL)

    def test_verifier_j_owns_exhaustive_checker_to_prompt_schema_mapping(self) -> None:
        prompt = PROMPT.read_text(encoding="utf-8")
        dimension_j = prompt.split("### J.", 1)[1].split("### L.", 1)[0]
        normalized = " ".join(dimension_j.split())

        self.assertIn("Required field-by-field audit", dimension_j)
        self.assertIn("Enumerate every acceptance-bearing output access", normalized)
        self.assertIn("quote the exact agent-visible contract text", normalized)
        self.assertIn("does not define all of its children", normalized)
        self.assertIn("does not uniquely require a nested object", normalized)
        self.assertIn("The golden answer and checker demonstrate one encoding; neither creates a requirement", normalized)
        self.assertIn("score J 6 and request human review", normalized)

        dimension_k = prompt.split("### K.", 1)[1].split("### J.", 1)[0]
        self.assertIn("Score K 6 and request human review", dimension_k)

    def test_verifier_d_owns_semantic_score_cliffs_without_pattern_matching(self) -> None:
        prompt = PROMPT.read_text(encoding="utf-8")
        dimension_d = prompt.split("### D.", 1)[1].split("### E.", 1)[0]
        normalized = " ".join(dimension_d.split())

        self.assertIn("each cliff-triggering condition failing alone", normalized)
        self.assertIn("calculate the emitted score", normalized)
        self.assertIn("The mere presence of `min`, `max`, `if`, an early `return`", normalized)
        self.assertIn("a finding requires the demonstrated score path", normalized)
        self.assertIn("name which otherwise-earned credit it removes", normalized)
        self.assertIn("D_critical_checks_load_bearing", llm_judges._VERIFIER_CRITICAL)

    def test_agent_visible_contract_files_are_whole_and_attached_to_both_judges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "environment/data").mkdir(parents=True)
            (root / "tests").mkdir()
            marker = "END_OF_SCHEMA"
            schema = "x" * 5000 + marker
            (root / "environment/data/schema.txt").write_text(schema, encoding="utf-8")
            (root / "tests/check_programmatic.py").write_text("# checker\n", encoding="utf-8")
            (root / "instruction.md").write_text("Read schema.txt.\n", encoding="utf-8")
            (root / "task.toml").write_text(
                '[metadata]\ntask_type = "code_generation"\n', encoding="utf-8"
            )
            task = TaskBundle(root)
            attached = task.agent_visible_text_files()
            self.assertTrue(attached["files"]["schema.txt"].endswith(marker))

            ctx = SimpleNamespace(
                task=task,
                prompt=lambda rel: (
                    INSTRUCTION_PROMPT if rel.startswith("instruction/") else PROMPT
                ).read_text(encoding="utf-8"),
            )
            sentinel = SimpleNamespace(verdict="APPROVE")
            with mock.patch.object(llm_judges, "llm_judge", return_value=sentinel) as judge:
                llm_judges.instruction_quality(ctx)
                instruction_targets = judge.call_args.kwargs["targets"]
                self.assertTrue(
                    instruction_targets["agent_visible_files"]["files"]["schema.txt"].endswith(marker)
                )
                self.assertEqual("# checker\n", instruction_targets["check_programmatic"])

                llm_judges.tasktype_verifier(ctx)
                verifier_targets = judge.call_args.kwargs["targets"]
                self.assertTrue(
                    verifier_targets["agent_visible_files"]["files"]["schema.txt"].endswith(marker)
                )

    def test_agent_visible_contract_never_reaches_llm_as_a_truncated_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "environment/data").mkdir(parents=True)
            # Valid UTF-8 control characters expand substantially under JSON encoding.
            # A raw character budget would fit this and then _assemble would truncate it.
            (root / "environment/data/schema.txt").write_text(
                "\x01" * 20_000, encoding="utf-8"
            )

            attached = TaskBundle(root).agent_visible_text_files()
            user_message = _assemble({"agent_visible_files": attached})

            self.assertNotIn("schema.txt", attached["files"])
            self.assertTrue(any(
                item["path"] == "schema.txt" and "evidence budget" in item["reason"]
                for item in attached["omitted"]
            ))
            self.assertNotIn("...[truncated", user_message)

    def test_task_toml_does_not_define_report_structure(self) -> None:
        verifier_prompt = PROMPT.read_text(encoding="utf-8")
        rubric_prompt = RUBRIC_PROMPT.read_text(encoding="utf-8")
        normalized_rubric_prompt = " ".join(rubric_prompt.split())
        self.assertIn("It also does not declare report structure", verifier_prompt)
        self.assertIn("report headings only from the instruction", verifier_prompt)
        self.assertIn("task.toml` cannot authorize report content or headings", verifier_prompt)
        self.assertIn("It does not declare report structure", normalized_rubric_prompt)
        self.assertIn("the rubric may not invent them", normalized_rubric_prompt)
        self.assertIn("repeats required headings", normalized_rubric_prompt)
        self.assertIn("do not recreate that gate with rubric weight", normalized_rubric_prompt)

    def test_required_preflight_or_checker_attachment_is_not_dead(self) -> None:
        rubric_prompt = RUBRIC_PROMPT.read_text(encoding="utf-8")
        no_dead = rubric_prompt.split("### no_dead_deliverables", 1)[1].split(
            "### no_checker_duplication", 1
        )[0]
        normalized = " ".join(no_dead.split())

        self.assertIn(
            "independently required by the agent-visible instruction or `task.toml` expected-output contract",
            normalized,
        )
        self.assertIn(
            "or `check_programmatic.py` may substantively consume it",
            normalized,
        )
        self.assertIn("awards no packaging or duplicate programmatic credit", normalized)
        self.assertIn(
            "rather than treating `judge_config.json` as self-authorizing",
            normalized,
        )
        self.assertIn(
            "independent instruction/schema requirement enforced by preflight",
            normalized,
        )
        self.assertNotIn("Every attached deliverable must be used by some criterion", normalized)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
