from __future__ import annotations

import json
from typing import Any

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_CANONICAL_CATEGORIES = frozenset({
    "Scientific Correctness",
    "Source Grounding",
    "Execution & Validation",
    "Communication",
    "Completeness",
})
_MIN_ITEMS = 15
_MAX_ITEMS = 25
_MIN_CATEGORIES = 3
_VALID_WEIGHTS = frozenset({1, 2, 3, 4, 5})

def _load_rubric(text: str) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Returns (items, error). Items is a list of rubric item dicts."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"JSON parse error: {exc.msg} at line {exc.lineno} col {exc.colno}"
    if isinstance(data, list):
        return data, None
    if isinstance(data, dict):
        for key in ("rubrics", "rubric", "items", "criteria"):
            if isinstance(data.get(key), list):
                return data[key], None
    return None, f"rubric.json shape unrecognised (top-level {type(data).__name__})"

class RubricStructure(ProgrammaticLayer):
    layer_name = "rubric_structure"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({"rubric_id_types_consistent"})

    def applicability(self, inputs: TaskInputs) -> Applies:
        if "tests/rubric.json" not in inputs.tests_files:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="tests/rubric.json absent",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        text = inputs.tests_files["tests/rubric.json"]
        items, err = _load_rubric(text)
        if items is None:
            fail = CheckResult(
                name="rubric_categories_canonical",
                passed=False,
                detail=err or "rubric.json unparseable",
                fix=(
                    "Fix the JSON in tests/rubric.json. "
                    "The file must be a JSON array of rubric item objects, or a JSON object with "
                    "a top-level key `rubric`, `rubrics`, `items`, or `criteria` whose value is an array. "
                    "Run `python -m json.tool tests/rubric.json` locally to find the syntax error."
                ),
            )
            return [
                fail,
                CheckResult(
                    name="rubric_id_types_consistent",
                    passed=False,
                    detail=err or "n/a",
                    fix="Fix the JSON parse error in tests/rubric.json reported by `rubric_categories_canonical` above; this check will re-run once the file is valid JSON.",
                ),
                CheckResult(
                    name="rubric_shape_sanity",
                    passed=False,
                    detail=err or "n/a",
                    fix="Fix the JSON parse error in tests/rubric.json reported by `rubric_categories_canonical` above; this check will re-run once the file is valid JSON.",
                ),
            ]
        return [
            self._categories(items),
            self._id_types(items),
            self._shape(items),
        ]

    def _categories(self, items: list[dict[str, Any]]) -> CheckResult:
        bad: list[str] = []
        seen: set[str] = set()
        for i, item in enumerate(items):
            cat = item.get("category")
            if cat is None:
                bad.append(f"item[{i}]: missing category")
                continue
            seen.add(cat)
            if cat not in _CANONICAL_CATEGORIES:
                bad.append(f"item[{i}]: category {cat!r} not in canonical 5")
        if bad:
            return CheckResult(
                name="rubric_categories_canonical",
                passed=False,
                detail=f"{len(bad)} item(s) with non-canonical category",
                expanded="\n".join(bad[:10]),
                fix=(
                    f"Update the `category` field on each flagged rubric item in tests/rubric.json "
                    f"to one of the five canonical values: {sorted(_CANONICAL_CATEGORIES)}. "
                    "The value must match exactly (including capitalisation and spaces). "
                    "Choose whichever category best describes what the item is measuring."
                ),
            )
        return CheckResult(
            name="rubric_categories_canonical",
            passed=True,
            detail=f"{len(items)} items across {len(seen)} canonical categories",
        )

    def _id_types(self, items: list[dict[str, Any]]) -> CheckResult:
        types: set[str] = set()
        missing = 0
        for item in items:
            if "id" not in item:
                missing += 1
                continue
            types.add(type(item["id"]).__name__)
        if missing:
            return CheckResult(
                name="rubric_id_types_consistent",
                passed=False,
                detail=f"{missing} item(s) missing `id`",
                fix=(
                    "Add an `id` field to every rubric item in tests/rubric.json. "
                    "Use a consistent type throughout — either all integers (e.g. 1, 2, 3) "
                    "or all strings (e.g. \"R01\", \"R02\"). "
                    "The id is used to correlate rubric items across scoring runs."
                ),
            )
        if len(types) > 1:
            return CheckResult(
                name="rubric_id_types_consistent",
                passed=False,
                detail=f"rubric `id` types mixed: {sorted(types)}",
                fix=(
                    "Make all `id` values in tests/rubric.json the same type — either all integers "
                    "or all strings. Mixed types (e.g. some items with `\"id\": 1` and others with "
                    "`\"id\": \"R01\"`) cause keying ambiguity during scoring. "
                    "Pick one convention and update every item consistently."
                ),
            )
        if not types:
            return CheckResult(
                name="rubric_id_types_consistent",
                passed=True,
                detail="rubric empty (vacuous)",
            )
        return CheckResult(
            name="rubric_id_types_consistent",
            passed=True,
            detail=f"all `id` values are {next(iter(types))}",
        )

    def _shape(self, items: list[dict[str, Any]]) -> CheckResult:
        problems: list[str] = []
        n = len(items)
        if n < _MIN_ITEMS:
            problems.append(f"{n} items (min {_MIN_ITEMS})")
        if n > _MAX_ITEMS:
            problems.append(f"{n} items (max {_MAX_ITEMS})")
        cats = {item.get("category") for item in items if item.get("category")}
        if len(cats) < _MIN_CATEGORIES:
            problems.append(f"only {len(cats)} category/-ies (min {_MIN_CATEGORIES})")
        weights = [item.get("weight") for item in items if "weight" in item]
        bad_w = [w for w in weights if not (isinstance(w, int) and w in _VALID_WEIGHTS)]
        if bad_w:
            problems.append(f"{len(bad_w)} weight(s) not int in {sorted(_VALID_WEIGHTS)}: {bad_w[:5]}")
        if weights and len(set(weights)) == 1:
            problems.append(f"all weights identical ({weights[0]}); should vary")
        if problems:
            return CheckResult(
                name="rubric_shape_sanity",
                passed=False,
                detail="; ".join(problems),
                fix=(
                    f"Fix the rubric shape issues listed above in tests/rubric.json. "
                    f"Required: {_MIN_ITEMS}–{_MAX_ITEMS} items total, at least {_MIN_CATEGORIES} distinct categories, "
                    f"all `weight` values integers in {sorted(_VALID_WEIGHTS)}, and weights must not all be identical. "
                    "Vary weights to reflect relative importance of each rubric item; identical weights signal the rubric wasn't calibrated."
                ),
            )
        return CheckResult(
            name="rubric_shape_sanity",
            passed=True,
            detail=(
                f"{n} items, {len(cats)} categories, weights range "
                f"{min(weights) if weights else 0}–{max(weights) if weights else 0}"
            ),
        )
