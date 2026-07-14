from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from qceval.helpers import llm_judge
from qceval.report import GateDecision, to_json, to_markdown
from qceval.result import CheckResult, Finding, LayerResult
from qceval.services.llm import DimensionScore, consensus, parse_dimensions


def finding(fid: str, location: str, summary: str) -> Finding:
    return Finding(
        finding_id=fid,
        summary=summary,
        locations=(location,),
        evidence=(f"evidence from {location}",),
        impact="can reject compliant work",
        fix="remove the unpinned gate",
    )


class FindingsParsingTests(unittest.TestCase):
    def test_parse_multiple_findings_and_legacy_schema(self):
        raw = json.dumps({"dimensions": [
            {
                "id": "dimension_a",
                "score": 5,
                "rationale": "three defects",
                "findings": [
                    {
                        "finding_id": "a.py::first::gate",
                        "summary": "first defect",
                        "locations": ["a.py:first"],
                        "evidence": ["x == 1"],
                        "impact": "rejects a valid representation",
                        "fix": "normalize x",
                    },
                    {
                        "finding_id": "b.py::second::gate",
                        "summary": "second defect",
                        "locations": ["b.py:second"],
                        "evidence": ["y == 2"],
                        "impact": "rejects another valid representation",
                        "fix": "normalize y",
                    },
                ],
            },
            {"id": "legacy", "score": 8, "rationale": "clean"},
        ]})
        parsed = parse_dimensions(raw)
        self.assertEqual(2, len(parsed[0].findings))
        self.assertEqual("a.py::first::gate", parsed[0].findings[0].finding_id)
        self.assertEqual((), parsed[1].findings)

    def test_malformed_findings_do_not_invalidate_score(self):
        parsed = parse_dimensions(json.dumps({"dimensions": [{
            "id": "dimension_a", "score": 5, "rationale": "defect",
            "findings": [None, 42, {}, {"summary": "kept"}],
        }]}))
        self.assertEqual(5, parsed[0].score)
        self.assertEqual(["kept"], [f.summary for f in parsed[0].findings])

    def test_malformed_score_does_not_discard_structured_findings(self):
        parsed = parse_dimensions(json.dumps({"dimensions": [{
            "id": "A", "score": "8/10", "rationale": "bad score format",
            "findings": [{
                "finding_id": "A::a.py::gate::rigid-type",
                "summary": "valid defect", "locations": ["a.py:gate"],
                "evidence": ["x == 1"], "impact": "rejects valid work",
                "fix": "remove the gate",
            }],
        }]}))
        self.assertIsNone(parsed[0].score)
        self.assertEqual("valid defect", parsed[0].findings[0].summary)

        result = consensus([
            parsed,
            [DimensionScore("A", 8, "valid second sample")],
            [DimensionScore("A", 8, "valid third sample")],
        ])[0]
        self.assertEqual(8, result.score)
        self.assertEqual((8, 8), result.samples)
        self.assertEqual(1, result.findings[0].support)
        self.assertEqual(3, result.findings[0].sample_count)

    def test_evidence_only_sample_does_not_raise_score_quorum(self):
        evidence_only = parse_dimensions(json.dumps({"dimensions": [{
            "id": "A", "score": "bad", "findings": [{
                "finding_id": "A::a.py::gate::rigid-type",
                "summary": "valid defect", "locations": ["a.py:gate"],
                "evidence": ["x == 1"], "impact": "rejects valid work",
                "fix": "remove the gate",
            }],
        }]}))
        results = {d.id: d for d in consensus([
            evidence_only,
            [DimensionScore("B", 8, "valid score-bearing sample")],
        ])}
        self.assertEqual(8, results["B"].score)
        self.assertIsNone(results["A"].score)
        self.assertEqual(1, len(results["A"].findings))
        self.assertEqual(2, results["A"].findings[0].sample_count)


class FindingsPromptContractTests(unittest.TestCase):
    def test_every_dimension_prompt_requests_exhaustive_findings(self):
        prompts = Path(__file__).parents[1] / "projects" / "scicode" / "prompts"
        dimension_prompts = [
            path for path in prompts.rglob("*.md")
            if '"dimensions"' in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(15, len(dimension_prompts))
        for path in dimension_prompts:
            text = path.read_text(encoding="utf-8")
            self.assertIn('"findings"', text, path)
            self.assertNotRegex(text, r'"evidence"\s*:\s*"', path)
            self.assertNotIn("single most important", text.lower(), path)
            self.assertNotIn("one concrete issue", text.lower(), path)


class FindingsConsensusTests(unittest.TestCase):
    def test_union_keeps_similar_defects_at_three_locations(self):
        samples = [
            [DimensionScore("K", score, rationale,
                            findings=(finding("same_failure_class", location, rationale),))]
            for score, rationale, location in (
                (4, "first", "a.py:value_error_checks"),
                (5, "second", "b.py:run_submitted_tests"),
                (5, "third", "c.py:image_dimensions"),
            )
        ]
        result = consensus(samples)[0]
        self.assertEqual(5, result.score)
        self.assertEqual("second", result.rationale)
        self.assertEqual(3, len(result.findings))
        self.assertEqual(
            ["b.py:run_submitted_tests", "c.py:image_dimensions", "a.py:value_error_checks"],
            [f.locations[0] for f in result.findings],
        )

    def test_duplicate_anchor_is_one_finding_with_support(self):
        samples = [[DimensionScore(
            "A", 5, f"sample {index}",
            findings=(finding("a.py::gate::rigid_type", "a.py:gate", f"wording {index}"),),
        )] for index in range(3)]
        result = consensus(samples)[0]
        self.assertEqual(1, len(result.findings))
        self.assertEqual(3, result.findings[0].support)
        self.assertEqual(3, result.findings[0].sample_count)

    def test_unanchored_partial_findings_are_not_deduplicated(self):
        partial = Finding(summary="same broad wording", evidence=("x == 1",))
        result = consensus([
            [DimensionScore("A", 5, "first", findings=(partial,))],
            [DimensionScore("A", 5, "second", findings=(partial,))],
        ])[0]
        self.assertEqual(2, len(result.findings))
        self.assertEqual([1, 1], [f.support for f in result.findings])
        self.assertEqual([2, 2], [f.sample_count for f in result.findings])

    def test_same_source_expression_does_not_merge_distinct_defects(self):
        lower = Finding(
            summary="lower-bound defect", locations=("a.py:gate",),
            evidence=("x == 1",), impact="rejects x below one", fix="relax lower bound",
        )
        upper = Finding(
            summary="upper-bound defect", locations=("a.py:gate",),
            evidence=("x == 1",), impact="rejects x above one", fix="relax upper bound",
        )
        result = consensus([
            [DimensionScore("A", 5, "lower", findings=(lower,))],
            [DimensionScore("A", 5, "upper", findings=(upper,))],
        ])[0]
        self.assertEqual(2, len(result.findings))
        self.assertEqual(
            ["lower-bound defect", "upper-bound defect"],
            [f.summary for f in result.findings],
        )

    def test_reordered_fallback_anchors_deduplicate(self):
        first = Finding(
            summary="cross-artifact contradiction", locations=("a.py:one", "b.py:two"),
            evidence=("x == 1", "y == 2"), impact="values conflict", fix="align values",
        )
        reordered = Finding(
            summary="cross-artifact contradiction", locations=("b.py:two", "a.py:one"),
            evidence=("y == 2", "x == 1"), impact="values conflict", fix="align values",
        )
        result = consensus([
            [DimensionScore("A", 5, "first", findings=(first,))],
            [DimensionScore("A", 5, "second", findings=(reordered,))],
        ])[0]
        self.assertEqual(1, len(result.findings))
        self.assertEqual(2, result.findings[0].support)

    def test_duplicate_within_one_sample_does_not_inflate_support(self):
        duplicate = finding("a.py::gate::rigid_type", "a.py:gate", "wording")
        result = consensus([
            [DimensionScore("A", 5, "one", findings=(duplicate, duplicate))],
            [DimensionScore("A", 5, "two", findings=(duplicate,))],
        ])[0]
        self.assertEqual(1, len(result.findings))
        self.assertEqual(2, result.findings[0].support)

    def test_duplicate_dimension_objects_count_finding_support_once(self):
        duplicate = finding("A::a.py::gate::rigid-type", "a.py:gate", "wording")
        result = consensus([
            [
                DimensionScore("A", 1, "first object", findings=(duplicate,)),
                DimensionScore("A", 10, "duplicate object", findings=(duplicate,)),
            ],
            [DimensionScore("A", 10, "second sample")],
            [DimensionScore("A", 10, "third sample")],
        ])[0]
        self.assertEqual(10, result.score)
        self.assertEqual((1, 10, 10, 10), result.samples)
        self.assertEqual(3, result.sample_count)
        self.assertEqual(1, result.findings[0].support)
        self.assertEqual(3, result.findings[0].sample_count)

    def test_duplicate_dimension_objects_preserve_legacy_median(self):
        result = consensus([
            [DimensionScore("A", 1, "first"), DimensionScore("A", 1, "duplicate")],
            [DimensionScore("A", 10, "second sample")],
            [DimensionScore("A", 10, "third sample")],
        ])[0]
        self.assertEqual(6, result.score)
        self.assertEqual((1, 1, 10, 10), result.samples)

    def test_duplicate_dimension_objects_preserve_contested_input(self):
        aggregated = consensus([
            [DimensionScore("A", 1, "first"), DimensionScore("A", 10, "duplicate")],
            [DimensionScore("A", 1, "second sample")],
            [DimensionScore("A", 1, "third sample")],
        ])
        result = llm_judge(
            _FakeContext(aggregated), prompt="Return dimensions", targets={},
            dimensions=["A"], critical={"A"}, pass_at=7,
        )
        self.assertEqual("NEEDS_REVIEW", result.verdict)
        self.assertIn("contested", result.checks[0].detail)

    def test_one_sample_can_return_multiple_findings(self):
        sample = [DimensionScore(
            "A", 5, "two defects",
            findings=(
                finding("a.py::one", "a.py:one", "one"),
                finding("a.py::two", "a.py:two", "two"),
            ),
        )]
        self.assertEqual(2, len(consensus([sample])[0].findings))

    def test_two_defects_in_one_function_remain_separate(self):
        sample = [DimensionScore(
            "A", 5, "two gates in one function",
            findings=(
                finding("a.py::gate::x<y", "a.py:gate", "lower bound"),
                finding("a.py::gate::x>y", "a.py:gate", "upper bound"),
            ),
        )]
        result = consensus([sample])[0]
        self.assertEqual(2, len(result.findings))
        self.assertEqual(
            ["a.py::gate::x<y", "a.py::gate::x>y"],
            [f.finding_id for f in result.findings],
        )

    def test_case_sensitive_source_symbols_remain_separate(self):
        sample = [DimensionScore(
            "A", 5, "case-sensitive symbols",
            findings=(
                finding("A::mod.py::Foo::wrong-type", "mod.py:Foo", "Foo defect"),
                finding("A::mod.py::foo::wrong-type", "mod.py:foo", "foo defect"),
            ),
        )]
        result = consensus([sample])[0]
        self.assertEqual(2, len(result.findings))

    def test_no_quorum_retains_findings_without_failing_closed(self):
        samples = [
            [DimensionScore("A", 5, "found", findings=(finding("a", "a.py", "a"),))],
            [DimensionScore("B", 8, "other")],
            [DimensionScore("B", 8, "other")],
        ]
        a = {d.id: d for d in consensus(samples)}["A"]
        self.assertIsNone(a.score)
        self.assertEqual(1, len(a.findings))
        self.assertEqual(3, a.findings[0].sample_count)


class _FakeLlm:
    def __init__(self, scores):
        self.scores = scores
        self.prompt = ""

    def judge(self, prompt, user, documents=None):
        self.prompt = prompt
        return self.scores


class _FakeContext:
    def __init__(self, scores):
        self.llm = _FakeLlm(scores)


class FindingsPropagationTests(unittest.TestCase):
    def test_legacy_failing_sample_rationales_are_not_discarded(self):
        aggregated = consensus([
            [DimensionScore("K", 4, "first file")],
            [DimensionScore("K", 5, "selected second file")],
            [DimensionScore("K", 5, "third file")],
        ])
        ctx = _FakeContext(aggregated)
        result = llm_judge(
            ctx, prompt="Return dimensions", targets={}, dimensions=["K"],
            critical={"K"}, pass_at=7,
        )
        check = result.checks[0]
        self.assertEqual("REJECT", result.verdict)
        self.assertIn("selected second file", check.detail)
        self.assertEqual(["third file", "first file"], [f.summary for f in check.findings])
        self.assertIn("Exhaustive findings contract", ctx.llm.prompt)
        self.assertIn(
            "dimension::artifact::precise-locator::defect-class", ctx.llm.prompt
        )

    def test_legacy_finding_support_uses_all_sample_denominator(self):
        aggregated = consensus([
            [DimensionScore("K", 5, "selected")],
            [DimensionScore("K", 5, "another defect")],
            [DimensionScore("other", 8, "unrelated")],
        ])
        check = llm_judge(
            _FakeContext(aggregated), prompt="Return dimensions", targets={},
            dimensions=["K"], critical={"K"}, pass_at=7,
        ).checks[0]
        self.assertEqual(1, len(check.findings))
        self.assertEqual(1, check.findings[0].support)
        self.assertEqual(3, check.findings[0].sample_count)

    def test_findings_do_not_change_passing_verdict(self):
        ctx = _FakeContext([DimensionScore(
            "A", 8, "passes", samples=(5, 8, 9),
            findings=(finding("candidate", "a.py", "minor candidate"),),
        )])
        result = llm_judge(ctx, prompt="x", targets={}, dimensions=["A"], pass_at=7)
        self.assertEqual("APPROVE", result.verdict)
        self.assertTrue(result.checks[0].passed)
        self.assertEqual(1, len(result.checks[0].findings))

    def test_per_paper_copy_retains_findings(self):
        from projects.scicode.layers import llm_judges

        with tempfile.TemporaryDirectory() as tmp:
            paper = Path(tmp) / "paper.pdf"
            paper.write_bytes(b"%PDF")

            class Task:
                @staticmethod
                def files(*_globs):
                    return [paper]

            class Ctx:
                task = Task()

            child = LayerResult(
                verdict="NEEDS_REVIEW",
                checks=[CheckResult(
                    "dimension", False, findings=(finding("id", "paper", "issue"),)
                )],
            )
            with mock.patch.object(llm_judges, "llm_judge", return_value=child):
                result = llm_judges._per_paper_judge(
                    Ctx(), prompt="p", targets={}, dimensions=["dimension"],
                    critical=set(), pass_at=7,
                )
            self.assertEqual(1, len(result.checks[0].findings))


class FindingsRenderingTests(unittest.TestCase):
    @staticmethod
    def _renderer_module():
        script = Path(__file__).parents[1] / "render_report.py"
        spec = importlib.util.spec_from_file_location("render_report", script)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        return module

    def test_cli_markdown_and_json_retain_all_findings(self):
        check = CheckResult(
            "K", False, severity="critical",
            detail="score 5/10 (pass>=7). defects",
            findings=(
                finding("a", "a.py", "first"),
                finding("b", "b.py", "second"),
            ),
        )
        layer = LayerResult(layer_name="judge", phase="llm", verdict="REJECT", checks=[check])
        decision = GateDecision(verdict="REJECT", results=[layer])
        markdown = to_markdown(decision)
        self.assertIn("first", markdown)
        self.assertIn("second", markdown)
        payload = json.loads(to_json(decision))
        self.assertEqual(2, len(payload["results"][0]["checks"][0]["findings"]))

    def test_cli_markdown_renders_passing_findings_as_advisory(self):
        check = CheckResult(
            "A", True, detail="score 8/10 (pass>=7). minor issue",
            findings=(finding("a", "a.py", "advisory defect"),),
        )
        decision = GateDecision(
            verdict="APPROVE",
            results=[LayerResult(
                layer_name="judge", phase="llm", verdict="APPROVE", checks=[check]
            )],
        )
        markdown = to_markdown(decision)
        self.assertIn("passing dimension; advisory findings", markdown)
        self.assertIn("advisory defect", markdown)
        self.assertIn("(1/1 samples)", markdown)

    def test_sticky_renderer_prints_nested_findings(self):
        module = self._renderer_module()
        rendered = module._findings_block({
            "checks": [{
                "name": "K", "passed": False, "severity": "critical",
                "detail": "score 5/10 (pass>=7; samples 4, 5, 5). defects",
                "findings": [
                    {
                        "finding_id": "a", "summary": "first", "locations": ["a.py"],
                        "evidence": ["x < y"], "fix": "fix a", "support": 1,
                        "sample_count": 3,
                    },
                    {
                        "finding_id": "b", "summary": "second", "locations": ["b.py"],
                        "evidence": ["x > y"], "fix": "fix b", "support": 2,
                        "sample_count": 3,
                    },
                ],
            }]
        })
        self.assertIn("`a`", rendered)
        self.assertIn("`b`", rendered)
        self.assertIn("reported by 1/3 samples", rendered)
        self.assertIn("reported by 2/3 samples", rendered)

    def test_sticky_renderer_includes_passing_findings(self):
        module = self._renderer_module()
        rendered = module._findings_block({
            "checks": [{
                "name": "A", "passed": True, "severity": "major",
                "detail": "score 8/10 (pass>=7). minor issue",
                "findings": [{
                    "finding_id": "a", "summary": "advisory defect",
                    "locations": ["a.py"], "support": 1, "sample_count": 3,
                }],
            }]
        })
        self.assertIn("[PASS / ADVISORY]", rendered)
        self.assertIn("advisory defect", rendered)

    def test_sticky_renderer_shows_one_of_one_support(self):
        module = self._renderer_module()
        rendered = module._nested_findings({
            "findings": [{
                "finding_id": "a", "summary": "single-sample finding",
                "support": 1, "sample_count": 1,
            }]
        })
        self.assertIn("reported by 1/1 samples", rendered[0])

    def test_hard_truncate_preserves_gate_marker(self):
        module = self._renderer_module()
        rendered = module._hard_truncate(
            "x" * 60_000 + "\n<!-- worst:REJECT -->\n", 55_000
        )
        self.assertLessEqual(len(rendered.encode("utf-8")), 55_000)
        self.assertTrue(rendered.rstrip().endswith("<!-- worst:REJECT -->"))


if __name__ == "__main__":
    unittest.main()
