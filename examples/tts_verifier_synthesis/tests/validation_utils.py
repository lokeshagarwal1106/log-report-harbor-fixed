from __future__ import annotations

EXPECTED_PAPER_IDS = [f"P{i}" for i in range(1, 10)]
EXPECTED_ARXIV_IDS = [
    "2602.01842", "2604.06260", "2601.22230", "2601.22129", "2602.02443",
    "2603.03417", "2604.16535", "2605.10716", "2605.10991",
]
CODE_FIELDS = ["method_code", "compute_axis_code", "bottleneck_code", "readiness_position_code"]
TEXT_FIELD_MIN_CHARS = 25

EXPECTED_CROSS_KEYS = {
    "dominant_scaling_axis_code",
    "dominant_bottleneck_code",
    "dominant_resolution_status_code",
    "n_method_families",
    "n_disagreement_axes",
    "n_required_future_tests",
    "final_verdict_code",
}


def has_substantive_text(value) -> bool:
    return isinstance(value, str) and len(value.strip()) >= TEXT_FIELD_MIN_CHARS


# Valid enum ranges per the instruction codebook. Literature synthesis is
# interpretive: the programmatic checker verifies each code is present and a
# valid bin (structure), NOT that it equals the golden's assignment. The rubric
# (LLM judge) grades whether the assignments are correct / follow from the papers.
CODE_RANGES = {
    "method_code": range(0, 9),
    "compute_axis_code": range(0, 6),
    "bottleneck_code": range(0, 6),
    "readiness_position_code": range(0, 8),
}
CROSS_CODE_RANGES = {
    "dominant_scaling_axis_code": range(0, 6),
    "dominant_bottleneck_code": range(0, 6),
    "dominant_resolution_status_code": range(0, 4),
    "final_verdict_code": range(0, 4),
}


def code_in_range(value, field, ranges) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value in ranges.get(field, range(0))
    )


def evaluate_paper_code_validity(papers) -> dict:
    """Structural check: every paper row carries all four codes as integers in
    their valid enum range. Does not check the code VALUES against a reference."""
    all_ok = True
    detail = {}
    for row in papers:
        if not isinstance(row, dict):
            all_ok = False
            continue
        row_ok = all(code_in_range(row.get(f), f, CODE_RANGES) for f in CODE_FIELDS)
        detail[row.get("paper_id")] = {f: row.get(f) for f in CODE_FIELDS}
        if not row_ok:
            all_ok = False
    return {"codes_valid": all_ok, "detail": detail}
