#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from validation_utils import (
    CROSS_CODE_RANGES,
    EXPECTED_ARXIV_IDS,
    EXPECTED_CROSS_KEYS,
    EXPECTED_PAPER_IDS,
    TEXT_FIELD_MIN_CHARS,
    code_in_range,
    evaluate_paper_code_validity,
    has_substantive_text,
)

REQUIRED_TOP = {"paper_count", "anchor_paper_id", "papers", "cross_source_summary"}
REQUIRED_ROW_KEYS = {
    "paper_id", "arxiv_id", "author_year", "title", "source_role", "model_family",
    "method_family", "compute_axis", "evidence_scope", "headline_result", "main_claim",
    "key_limitation", "method_code", "compute_axis_code", "bottleneck_code", "readiness_position_code",
}
TEXT_FIELDS = [
    "title", "source_role", "model_family", "method_family", "compute_axis",
    "evidence_scope", "headline_result", "main_claim", "key_limitation",
]


def load_json(path: Path):
    try:
        return json.loads(path.read_text()), None
    except Exception as exc:
        return None, str(exc)


def find_reference(reference_arg: str | None) -> Path | None:
    candidates: list[Path] = []
    if reference_arg:
        ref = Path(reference_arg)
        candidates.append(ref / "answer.json" if ref.is_dir() else ref)
    candidates.append(Path(__file__).resolve().parent / "reference" / "answer.json")
    candidates.append(Path(__file__).resolve().parent / "fixtures" / "answer.json")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def expected_from_reference(reference_arg: str | None):
    # Only the arXiv-id and paper-id order are referenced against a golden here;
    # the interpretive per-paper codes are graded as valid enums, not exact
    # values (see per_paper_codes_valid_enums), so no code table is returned.
    ref_path = find_reference(reference_arg)
    if ref_path is None:
        return EXPECTED_ARXIV_IDS, EXPECTED_PAPER_IDS
    ref, _ = load_json(ref_path)
    if not isinstance(ref, dict) or not isinstance(ref.get("papers"), list):
        return EXPECTED_ARXIV_IDS, EXPECTED_PAPER_IDS
    papers = ref["papers"]
    arxivs = [row.get("arxiv_id") for row in papers if isinstance(row, dict)]
    pids = [row.get("paper_id") for row in papers if isinstance(row, dict)]
    return arxivs or EXPECTED_ARXIV_IDS, pids or EXPECTED_PAPER_IDS


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", "--agent-output", dest="output", default="/home/agent/results")
    ap.add_argument("--reference", default=None)
    ap.add_argument("--tolerance", type=float, default=None, help="Accepted for canonical runner compatibility; categorical code checks are exact.")
    ap.add_argument("--result-file", default="/tmp/eval/programmatic.json")
    args = ap.parse_args()

    expected_arxivs, expected_paper_ids = expected_from_reference(args.reference)
    out = Path(args.output)
    details = {}
    score = 0.0
    total = 0.0

    def add(name: str, points: float, ok: bool, detail=None) -> None:
        nonlocal score, total
        total += points
        if ok:
            score += points
        details[name] = {"points": points, "passed": bool(ok), "detail": detail}

    ans, err = load_json(out / "answer.json")
    add("answer_json_parses", 1.0, isinstance(ans, dict), err)
    if not isinstance(ans, dict):
        result = {"score": 0.0, "details": details}
        Path(args.result_file).parent.mkdir(parents=True, exist_ok=True)
        Path(args.result_file).write_text(json.dumps(result, indent=2))
        print(json.dumps(result, indent=2))
        return

    add("top_level_keys_present", 1.0, REQUIRED_TOP.issubset(ans.keys()), sorted(ans.keys()))
    add("paper_count_is_9", 1.0, ans.get("paper_count") == 9, ans.get("paper_count"))
    add("anchor_paper_id_is_P1", 1.0, ans.get("anchor_paper_id") == "P1", ans.get("anchor_paper_id"))

    papers = ans.get("papers")
    add("papers_list_length", 2.0, isinstance(papers, list) and len(papers) == 9, None if not isinstance(papers, list) else len(papers))
    if isinstance(papers, list):
        pids = [row.get("paper_id") if isinstance(row, dict) else None for row in papers]
        arxivs = [row.get("arxiv_id") if isinstance(row, dict) else None for row in papers]
        add("paper_ids_match", 2.0, pids == expected_paper_ids, pids)
        add("arxiv_ids_match", 2.0, arxivs == expected_arxivs, arxivs)
        row_keys_ok = all(isinstance(row, dict) and REQUIRED_ROW_KEYS.issubset(row.keys()) for row in papers)
        add("row_keys_present", 2.0, row_keys_ok, [sorted(row.keys()) if isinstance(row, dict) else None for row in papers])
        text_ok = all(isinstance(row, dict) and all(has_substantive_text(row.get(k)) for k in TEXT_FIELDS) for row in papers)
        add("row_text_fields_nonempty", 2.0, text_ok, {"minimum_chars": TEXT_FIELD_MIN_CHARS})
        # Literature synthesis: per-paper codes are interpretive, so grade only that
        # each is present and a valid enum bin (structure). Whether the assignments
        # are correct / follow from the papers is graded by the rubric (LLM judge).
        code_validity = evaluate_paper_code_validity(papers)
        add("per_paper_codes_valid_enums", 6.0, code_validity["codes_valid"], code_validity["detail"])

    cross = ans.get("cross_source_summary")
    add("cross_summary_dict", 1.0, isinstance(cross, dict), None)
    if isinstance(cross, dict):
        add("cross_keys_present", 1.0, EXPECTED_CROSS_KEYS.issubset(cross.keys()), sorted(cross.keys()))
        # Cross-source summary codes are interpretive: check valid enum, not value.
        for field in ("dominant_scaling_axis_code", "dominant_bottleneck_code",
                      "dominant_resolution_status_code", "final_verdict_code"):
            add(f"{field}_valid_enum", 1.0,
                code_in_range(cross.get(field), field, CROSS_CODE_RANGES), cross.get(field))
        add("n_method_families", 1.0, isinstance(cross.get("n_method_families"), int) and cross.get("n_method_families") >= 7, cross.get("n_method_families"))
        add("n_disagreement_axes", 1.0, isinstance(cross.get("n_disagreement_axes"), int) and cross.get("n_disagreement_axes") >= 5, cross.get("n_disagreement_axes"))
        add("n_required_future_tests", 1.0, isinstance(cross.get("n_required_future_tests"), int) and cross.get("n_required_future_tests") >= 5, cross.get("n_required_future_tests"))

    result = {"score": score / total if total else 0.0, "raw_score": score, "total": total, "details": details}
    Path(args.result_file).parent.mkdir(parents=True, exist_ok=True)
    Path(args.result_file).write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
