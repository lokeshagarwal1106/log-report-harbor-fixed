from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from projects.scicode.layers import llm_judges
from qceval.context import TaskBundle
from qceval.helpers import _assemble
from qceval.result import CheckResult, LayerResult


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
    def test_agent_module_loading_is_an_advisory_verifier_dimension(self) -> None:
        prompt = PROMPT.read_text(encoding="utf-8")

        self.assertIn("M_agent_module_loading", llm_judges._VERIFIER_DIMS)
        self.assertNotIn("M_agent_module_loading", llm_judges._VERIFIER_CRITICAL)
        self.assertIn("### M. Safe Agent Module Loading", prompt)
        self.assertIn("primarily to **code_generation**", prompt)
        self.assertIn("**before**", prompt)
        self.assertIn("registration dominates execution", prompt)
        self.assertIn("not an unrelated object's `.modules`", prompt)
        self.assertIn("ordinary `import`, `importlib.import_module`", prompt)
        self.assertIn("intentionally not in the critical", prompt)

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

    def test_literature_missing_checker_is_critical_failure(self) -> None:
        result = self._run_without_checker("literature_synthesis")
        self.assertEqual("REJECT", result.verdict)
        self.assertEqual("check_programmatic_present", result.checks[0].name)
        self.assertEqual("critical", result.checks[0].severity)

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


class VerifierSourceFidelityTests(unittest.TestCase):
    def test_skips_without_a_mounted_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/check_programmatic.py").write_text(
                "# checker\n", encoding="utf-8"
            )
            (root / "task.toml").write_text(
                '[metadata]\ntask_type = "code_generation"\n', encoding="utf-8"
            )
            ctx = SimpleNamespace(task=TaskBundle(root))
            result = llm_judges.verifier_source_fidelity(ctx)

        self.assertEqual("SKIPPED", result.verdict)
        self.assertIn("no source PDFs", result.notes)

    def test_attaches_each_pdf_once_with_the_complete_checker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "environment/data"
            data.mkdir(parents=True)
            (data / "a.pdf").write_bytes(b"%PDF-a")
            (data / "b.pdf").write_bytes(b"%PDF-b")
            (root / "tests").mkdir()
            checker = "# complete checker\nEND_OF_CHECKER = True\n"
            (root / "tests/check_programmatic.py").write_text(
                checker, encoding="utf-8"
            )
            (root / "solution/code").mkdir(parents=True)
            solve = "# fixture generator\n"
            golden = "def expected_value():\n    return 17\n"
            (root / "solution/solve.py").write_text(solve, encoding="utf-8")
            (root / "solution/code/model.py").write_text(golden, encoding="utf-8")
            (root / "task.toml").write_text(
                '[metadata]\ntask_type = "result_interpretation"\n',
                encoding="utf-8",
            )
            child = LayerResult(
                verdict="APPROVE",
                checks=[CheckResult("checker_matches_source", True)],
            )
            ctx = SimpleNamespace(
                task=TaskBundle(root),
                prompt=lambda rel: f"prompt:{rel}",
            )
            with mock.patch.object(
                llm_judges, "llm_judge", return_value=child
            ) as judge:
                result = llm_judges.verifier_source_fidelity(ctx)

        self.assertEqual(2, judge.call_count)
        seen = set()
        for call in judge.call_args_list:
            documents = call.kwargs["documents"]
            self.assertEqual(1, len(documents))
            seen.add(documents[0]["name"])
            self.assertEqual(checker, call.kwargs["targets"]["tests"])
            self.assertEqual(solve, call.kwargs["targets"]["solve_py"])
            self.assertEqual(
                golden, call.kwargs["targets"]["solution/code/model.py"]
            )
            self.assertEqual(
                documents[0]["name"],
                call.kwargs["targets"]["paper_under_review"],
            )
        self.assertEqual({"a.pdf", "b.pdf"}, seen)
        self.assertEqual(
            {"checker_matches_source[a.pdf]", "checker_matches_source[b.pdf]"},
            {item.name for item in result.checks},
        )

    def test_prompt_uses_golden_only_to_trace_opaque_checker_constants(self) -> None:
        prompt = (
            Path(__file__).parents[1]
            / "projects/scicode/prompts/verifier_source/default.md"
        ).read_text(encoding="utf-8")
        self.assertIn("derivation evidence for opaque expected constants", prompt)
        self.assertIn("do not assume a numeric fixture is faithful", prompt)
        self.assertIn("Do not fail a mismatch found only in the golden", prompt)


class VerifierPromptOwnershipTests(unittest.TestCase):
    def test_prompt_says_the_checker_is_attached_in_full(self) -> None:
        prompt = PROMPT.read_text(encoding="utf-8")
        self.assertIn("attached in full (maximum 128,000 bytes)", prompt)
        self.assertNotIn("truncated to its first 50,000 chars", prompt)

    def test_verifier_k_delegates_pdf_source_truth_without_hiding_schemas(self) -> None:
        prompt = PROMPT.read_text(encoding="utf-8")
        dimension_k = prompt.split("### K.", 1)[1].split("### J.", 1)[0]
        normalized = " ".join(dimension_k.split())

        self.assertIn("Mounted-PDF scientific-convention exception", dimension_k)
        self.assertIn("`verifier_source_fidelity` layer reads each shipped PDF", normalized)
        self.assertIn("one paper per call", normalized)
        self.assertIn("Do not score K 6 merely because a PDF", normalized)
        self.assertIn("does not let a PDF hide a mechanical output schema", normalized)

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

    def test_instruction_qc_task_type_fit_is_conservative_blocking_gate(self) -> None:
        prompt = INSTRUCTION_PROMPT.read_text(encoding="utf-8")
        sc4 = prompt.split("## SC4 task_type_fit", 1)[1].split(
            "## SC5 scientific_framing", 1
        )[0]
        normalized = " ".join(sc4.split())

        self.assertIn("task_type_fit", llm_judges._INSTRUCTION_CRITICAL)
        self.assertIn("[CRITICAL]", sc4)
        for task_type in (
            "End-to-end Analysis",
            "Tool Orchestration",
            "Hypothesis Validation",
            "Literature Synthesis",
            "Code Generation",
            "Result Interpretation",
            "Error Diagnosis",
        ):
            with self.subTest(task_type=task_type):
                self.assertIn(f"**{task_type}:**", sc4)

        for classification_feature in (
            "starting evidence",
            "dominant capability and hard part",
            "primary product",
            "observable success condition",
        ):
            with self.subTest(classification_feature=classification_feature):
                self.assertIn(classification_feature, normalized)

        self.assertIn("completeness issue, not a task-type mismatch", normalized)
        self.assertIn("scores 1–6 require an unambiguous mismatch", normalized)
        self.assertIn("not reasonably defensible", normalized)
        self.assertIn("score 7 or higher", normalized)
        for completeness_detail in (
            "design.md",
            "answer.json",
            "hidden execution tests",
            "three to ten",
            "held-out cases",
        ):
            with self.subTest(completeness_detail=completeness_detail):
                self.assertNotIn(completeness_detail, sc4)

    def test_instruction_qc_owns_hidden_checker_schema_requirements(self) -> None:
        prompt = INSTRUCTION_PROMPT.read_text(encoding="utf-8")
        sc9 = prompt.split("## SC9 prompt_grader_alignment", 1)[1].split(
            "## SC10 determinism", 1
        )[0]
        normalized = " ".join(sc9.split())

        self.assertIn("prompt_grader_alignment  [CRITICAL]", prompt)
        self.assertIn("Required contract-and-externalization audit", sc9)
        self.assertIn("Strict one-to-one disclosure for mechanical contracts", sc9)
        self.assertIn(
            "each acceptance-bearing nested path, container/type, shape or cardinality",
            normalized,
        )
        self.assertIn(
            "enum, ordering rule, unit, required value meaning, and filename rule",
            normalized,
        )
        self.assertIn(
            "every exact `answer.json` path, type, shape, enum, ordering rule, and value meaning",
            normalized,
        )
        self.assertIn("Use grader files only to prove enforcement", normalized)
        self.assertIn("agent-visible files only to prove disclosure", normalized)
        self.assertIn("score 6 and request human review", normalized)
        self.assertIn("Mounted-PDF Source Grounding exception", sc9)
        self.assertIn("one-paper-per-call path", normalized)
        self.assertIn("Do not score 6 merely because the binary PDF is absent", normalized)
        self.assertIn("The exception does NOT apply to `source: corpus`", normalized)
        self.assertIn("schemas or output contracts", normalized)
        self.assertIn("keep the score-6 rule above", normalized)
        self.assertNotIn("infer it from the deliverables block or task.toml schema", normalized)
        self.assertIn("prompt_grader_alignment", llm_judges._INSTRUCTION_CRITICAL)

        global_rules = prompt.split("# Scoring model", 1)[0]
        normalized_global_rules = " ".join(global_rules.split())
        self.assertIn("Binary PDFs are intentionally absent", global_rules)
        self.assertIn(
            "Never emit a finding or lower SC2, SC3, or SC17",
            normalized_global_rules,
        )
        self.assertIn("`rubric_source_fidelity` gate owns criterion-vs-PDF truth", global_rules)

    def test_instruction_qc_defers_binary_pdf_evidence_to_pdf_aware_layers(self) -> None:
        prompt = INSTRUCTION_PROMPT.read_text(encoding="utf-8")
        normalized = " ".join(prompt.split())

        self.assertIn(
            "Never emit a finding or lower SC2, SC3, or SC17 merely because this call cannot see a PDF's binary contents",
            normalized,
        )
        self.assertIn("PDF evidence boundary", prompt)
        self.assertIn("QC-view versus agent access", prompt)
        self.assertIn("Dedicated per-paper native checks fail", normalized)
        self.assertIn("Provider-native source checks own whether", normalized)
        self.assertIn("not whether this generic judge call received the binary", normalized)

    def test_instruction_qc_does_not_require_rubric_checklist_in_prompt(self) -> None:
        prompt = INSTRUCTION_PROMPT.read_text(encoding="utf-8")
        sc9 = prompt.split("## SC9 prompt_grader_alignment", 1)[1].split(
            "## SC10 determinism", 1
        )[0]
        normalized = " ".join(sc9.split())

        self.assertIn("Scientific reasoning is not a one-to-one disclosure contract", sc9)
        self.assertIn(
            "A prompt that asks only for a bare answer or number cannot silently grade an absent derivation",
            normalized,
        )
        self.assertIn(
            "the rubric may decompose the correctness, validity, completeness, and evidentiary quality",
            normalized,
        )
        self.assertIn(
            "Do not compare rubric sentences to the prompt sentence-by-sentence",
            normalized,
        )
        self.assertIn(
            "Do NOT require one prompt sentence per scientific reasoning criterion",
            normalized,
        )
        self.assertIn(
            "quotation or verbatim paragraph from a particular source location",
            normalized,
        )
        self.assertIn("telegraph the correct conclusion", normalized)
        self.assertIn(
            "Rubric criteria are expected to state correct scientific reasoning more precisely",
            normalized,
        )
        self.assertIn(
            "Do not manufacture a separate hidden-criterion finding for each atomic reasoning criterion",
            normalized,
        )
        self.assertNotIn("Every correctness criterion the agent will be graded on", sc9)
        self.assertNotIn("Every grader-visible criterion is stated explicitly", sc9)
        self.assertNotIn("For each, locate the same requirement", sc9)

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

    def test_atomicity_count_controls_critical_rubric_gate(self) -> None:
        rubric_prompt = RUBRIC_PROMPT.read_text(encoding="utf-8")
        atomicity = rubric_prompt.split("### atomicity", 1)[1].split(
            "### golden_passes", 1
        )[0]
        normalized = " ".join(atomicity.split())

        self.assertIn("atomicity  *(critical)*", rubric_prompt)
        self.assertIn("one independently correct **scientific proposition**", atomicity)
        self.assertIn("Count unique criteria with a real independent-conclusion defect", atomicity)
        self.assertIn("linked method → evidence → interpretation chain", atomicity)
        self.assertIn("1–3 stacked criteria — NEEDS_REVIEW", normalized)
        self.assertIn("4–6 stacked criteria — REJECT", normalized)
        self.assertIn("7–9 stacked criteria — REJECT", normalized)
        self.assertIn("10 or more stacked criteria", normalized)
        self.assertIn("atomicity", llm_judges._RUBRIC_QUALITY_CRITICAL)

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
