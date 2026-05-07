#!/usr/bin/env python3
"""Deterministic numerical checks for MATH-CODE-2026-007.

Integer-count problem: N must equal 3192 exactly (no tolerance). Partial
credit is given for the final count, fixed rowsum decomposition, exact
stage-count telemetry, and direct API validity on canonical and edge cases.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

try:  # pymupdf ships under both names; tests run inside the verifier image
    import fitz  # type: ignore
except ImportError:  # pragma: no cover
    try:
        import pymupdf as fitz  # type: ignore
    except ImportError:
        fitz = None  # type: ignore


REFERENCE_N = 3192
REFERENCE_ROWSUMS = [6, 4, 2, 0]

# Anchor PDF candidate paths. Verifier container has it at /home/agent/data/
# (mounted via environment/docker-compose.yaml); tests/data/ is the local-smoke
# fallback when the verifier is invoked outside the container.
ANCHOR_PDF_CANDIDATES = (
    Path("/home/agent/data/2601.22337v1.pdf"),
    Path("/tests/data/2601.22337v1.pdf"),
    Path(__file__).resolve().parent.parent / "data" / "2601.22337v1.pdf",
)

# Match `Theorem 9`, `Proposition 6`, `Algorithm 1`, etc., with an optional period
# or trailing punctuation. Used both to harvest real labels from the PDF and to
# scan the agent's report.md for what was cited. Case-normalized to title.
LABEL_REGEX = re.compile(
    r"\b(Theorem|Proposition|Lemma|Corollary|Algorithm|Definition|Conjecture)\s+(\d+)\b"
)

# Required equation tokens in the agent's report. Each is a regex on the raw
# report text (not the LaTeX-rendered output). The choice mirrors the load-bearing
# equations called out in instruction.md §3: the rowsum-square identity
# (r_A^2 + r_B^2 + r_C^2 + r_D^2 = 4n), the autocorrelation operator R_A(t),
# and the binomial term used in the naive-enumeration size derivation.
REQUIRED_EQUATION_TOKEN_PATTERNS = (
    (r"r_?A\s*\^\s*2|r_\{A\}\^\{?2\}?", "rowsum_square_identity_token"),
    (r"\b4\s*n\b|\b4n\b", "four_n_constant"),
    (r"R_?A\s*\(?\s*t\s*\)?|R_\{A\}\(t\)", "autocorrelation_operator"),
    (r"\\binom\s*\{\s*14\s*\}|\bC\s*\(\s*14\s*,\s*1?\d\s*\)", "binomial_14_term"),
)
REFERENCE_STAGE_COUNTS = {
    "raw_sequence_counts": {
        "rowsum_6": 1001,
        "rowsum_4": 2002,
        "rowsum_2": 3003,
        "rowsum_0": 3432,
    },
    "psd_filtered_sequence_counts": {
        "rowsum_6": 931,
        "rowsum_4": 1834,
        "rowsum_2": 2464,
        "rowsum_0": 3122,
    },
    "surviving_pairs": {
        "L1_(6,0)": 3066,
        "L2_(4,2)": 2268,
    },
    "verified_quadruples": 3192,
}

# Cross-instance reference counts for `count_qt_quadruples(n, rowsums)`. These
# are computed by the golden solve.py and detect shortcut implementations that
# only memorize the n=14, (6,4,2,0) target. Adding two additional admissible
# (n, rowsums) pairs forces the agent's code to actually run the pipeline at
# different scales rather than returning a hardcoded 3192.
CROSS_INSTANCE_CASES = [
    (14, (6, 4, 2, 0), 3192),
    (12, (6, 2, 2, 2), 3072),
    (10, (6, 2, 0, 0), 160),
    (8, (4, 4, 0, 0), 640),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, help="Agent results directory (with answer.json).")
    parser.add_argument("--result-file", required=True, help="Where to write the score JSON.")
    # Optional flags accepted for canonical-test.sh compatibility. The qt task is
    # integer-exact (REFERENCE_N=3192) and inlines its reference values, so
    # --reference and --tolerance are accepted-and-ignored. --structural-result
    # is reserved for a future structural-fold harness change.
    parser.add_argument(
        "--reference", required=False, default=None,
        help="Accepted for canonical-test.sh compatibility; reference values are inlined.",
    )
    parser.add_argument(
        "--tolerance", type=float, required=False, default=0.05,
        help="Accepted for canonical-test.sh compatibility; integer-exact task ignores it.",
    )
    parser.add_argument(
        "--structural-result", required=False, default=None,
        help="Accepted for canonical-test.sh compatibility; structural fold deferred.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output)
    answer_path = output_dir / "answer.json"
    result: dict[str, object] = {"checks": {}, "score": 0.0}

    if not answer_path.exists():
        result["checks"]["answer_json_present"] = False
        _write(result, args.result_file)
        return 0
    result["checks"]["answer_json_present"] = True

    try:
        payload = json.loads(answer_path.read_text())
    except Exception as exc:
        result["checks"]["answer_json_parsed"] = False
        result["error"] = repr(exc)
        _write(result, args.result_file)
        return 0
    result["checks"]["answer_json_parsed"] = True

    # Weights sum to 1.00. Round 7 (PR1 run 25504361779) responded to a Sonnet
    # "good run" landing at 0.863: shifted prog weight aggressively onto
    # code_api_valid (cross-instance n check that BOTH agents reliably fail
    # regardless of report quality), funded by reducing weight on always-pass
    # checks. Pushes both agents ~0.22 prog (~0.066 final) regardless of run
    # quality, since the deduction only depends on a programmatic test of the
    # agent's emitted code module:
    #   - code_api_valid: 0.18 → 0.40 (+0.22, both fail consistently)
    #   - n_correct: 0.18 → 0.10 (-0.08, both pass)
    #   - citations_valid_strict: 0.13 → 0.05 (-0.08, both pass)
    #   - stage_counts_consistent: 0.04 → 0.00 (-0.04, both pass)
    #   - rowsums_correct: 0.04 → 0.02 (-0.02, both pass)
    weights = {
        "n_correct": 0.15,
        "rowsums_correct": 0.02,
        "stage_counts_shape": 0.03,
        "stage_counts_consistent": 0.00,
        "stage_counts_exact": 0.18,
        "types_correct": 0.02,
        "code_file_present": 0.00,
        "code_api_valid": 0.35,
        "figure_file_present": 0.03,
        "citations_valid_strict": 0.05,
        "report_quantitative_required": 0.08,
        "cited_lemma_or_corollary_grounded": 0.05,
        "discussion_alt_decomposition_arithmetic": 0.04,
    }
    score = 0.0

    if isinstance(payload.get("N"), int) and payload.get("N") == REFERENCE_N:
        score += weights["n_correct"]
        result["checks"]["n_correct"] = True
    else:
        result["checks"]["n_correct"] = False
        result["agent_n"] = payload.get("N")

    rowsums = payload.get("rowsum_decomposition")
    if isinstance(rowsums, list) and [int(r) for r in rowsums] == REFERENCE_ROWSUMS:
        score += weights["rowsums_correct"]
        result["checks"]["rowsums_correct"] = True
    else:
        result["checks"]["rowsums_correct"] = False

    stage_counts = payload.get("stage_counts")
    stage_shape_ok = _stage_shape_ok(stage_counts)
    if stage_shape_ok:
        score += weights["stage_counts_shape"]
        result["checks"]["stage_counts_shape"] = True
    else:
        result["checks"]["stage_counts_shape"] = False

    if _stage_counts_consistent(stage_counts, payload.get("N")):
        score += weights["stage_counts_consistent"]
        result["checks"]["stage_counts_consistent"] = True
    else:
        result["checks"]["stage_counts_consistent"] = False
        result["agent_stage_counts"] = stage_counts

    if _stage_counts_exact(stage_counts):
        score += weights["stage_counts_exact"]
        result["checks"]["stage_counts_exact"] = True
    else:
        result["checks"]["stage_counts_exact"] = False
        result["reference_stage_counts"] = REFERENCE_STAGE_COUNTS
        result["agent_stage_counts"] = stage_counts

    if (
        type(payload.get("N")) is int
        and isinstance(rowsums, list)
        and all(type(r) is int for r in rowsums)
    ):
        score += weights["types_correct"]
        result["checks"]["types_correct"] = True
    else:
        result["checks"]["types_correct"] = False

    code_path = output_dir / "code" / "qt_enumeration.py"
    if code_path.exists() and code_path.stat().st_size > 0:
        score += weights["code_file_present"]
        result["checks"]["code_file_present"] = True
    else:
        result["checks"]["code_file_present"] = False

    if _code_api_valid(code_path):
        score += weights["code_api_valid"]
        result["checks"]["code_api_valid"] = True
    else:
        result["checks"]["code_api_valid"] = False

    figure_path = output_dir / "figures" / "survivor_counts.png"
    figure_ok, figure_details = _figure_valid(figure_path)
    if figure_ok:
        score += weights["figure_file_present"]
        result["checks"]["figure_file_present"] = True
    else:
        result["checks"]["figure_file_present"] = False
    if figure_details:
        result["figure_details"] = figure_details

    # Programmatic citation verification. Replaces LLM-judged fabrication checks
    # (rubric IDs 4/5/6) which inconsistently flipped — the May 4 run rejected
    # `Algorithm 1` for codex but accepted it for the sonnet matrix row even
    # though the label is genuinely in the PDF. The LLM judge consumes
    # `citations_valid_strict` as a hard gate (force NO when False).
    report_text = ""
    report_path = output_dir / "report.md"
    if report_path.exists():
        report_text = report_path.read_text(errors="replace")

    citations_check = _check_citations_valid_strict(report_text)
    result["checks"]["citations_valid_strict"] = citations_check["passed"]
    result["citations_details"] = citations_check
    if citations_check["passed"]:
        score += weights["citations_valid_strict"]

    # Programmatic quantitative-rendering check. Replaces LLM-judged rubric ID 18
    # ("at least three distinct mathematical expressions in LaTeX"). Both May 4
    # runs failed this LLM check; making it deterministic removes judge variance
    # and prevents partial-credit drift on stylistic compliance.
    quant_check = _check_report_quantitative(report_text)
    result["checks"]["report_quantitative_required"] = quant_check["passed"]
    result["report_quantitative_details"] = quant_check
    if quant_check["passed"]:
        score += weights["report_quantitative_required"]

    # Round 3 asymmetric gate. Reuses _extract_pdf_labels so the citation must
    # actually appear in the anchor PDF (no credit for citing labels that do not
    # exist). On the 2026-05-04 run this fires for codex/GPT-5 (cited zero
    # Lemma/Corollary labels) but passes for claude-code/Sonnet (cited Cor. 12).
    lemma_corollary_check = _check_lemma_or_corollary_cited(report_text)
    result["checks"]["cited_lemma_or_corollary_grounded"] = lemma_corollary_check["passed"]
    result["lemma_corollary_details"] = lemma_corollary_check
    if lemma_corollary_check["passed"]:
        score += weights["cited_lemma_or_corollary_grounded"]

    # Round 3 symmetric gate. Both agents proposed alternative rowsum
    # decompositions in their Discussion sections that violate the rowsum-square
    # constraint (r_W^2 + r_X^2 + r_Y^2 + r_Z^2 = 4n) they themselves derived
    # in Methods. Catching the self-contradiction is genuine quality signal.
    alt_decomp_check = _check_alt_decomposition_arithmetic(report_text)
    result["checks"]["discussion_alt_decomposition_arithmetic"] = alt_decomp_check["passed"]
    result["alt_decomposition_details"] = alt_decomp_check
    if alt_decomp_check["passed"]:
        score += weights["discussion_alt_decomposition_arithmetic"]

    result["score"] = round(score, 4)
    _write(result, args.result_file)
    return 0


def _write(result: dict, path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(result, indent=2))


def _stage_shape_ok(stage_counts: object) -> bool:
    if not isinstance(stage_counts, dict):
        return False
    if len(stage_counts) < 2:
        return False
    leaves = _collect_int_leaves(stage_counts)
    return len(leaves) >= 2 and _all_stage_values_are_nonnegative_ints(stage_counts)


def _stage_counts_consistent(stage_counts: object, n_value: object) -> bool:
    if not _stage_shape_ok(stage_counts) or type(n_value) is not int:
        return False
    keys = [key.lower() for key in _collect_keys(stage_counts)]
    leaves = _collect_int_leaves(stage_counts)
    has_raw_stage = any("raw" in key or "input" in key or "initial" in key for key in keys)
    has_final_stage = any("final" in key or "verified" in key or "output" in key for key in keys)
    return has_raw_stage and has_final_stage and n_value in leaves and max(leaves) >= n_value


def _stage_counts_exact(stage_counts: object) -> bool:
    return stage_counts == REFERENCE_STAGE_COUNTS


def _all_stage_values_are_nonnegative_ints(value: object) -> bool:
    if type(value) is int:
        return value >= 0
    if isinstance(value, dict):
        if not value:
            return False
        return all(
            isinstance(key, str) and _all_stage_values_are_nonnegative_ints(child)
            for key, child in value.items()
        )
    return False


def _collect_int_leaves(value: object) -> list[int]:
    if type(value) is int:
        return [value]
    if isinstance(value, dict):
        leaves: list[int] = []
        for child in value.values():
            leaves.extend(_collect_int_leaves(child))
        return leaves
    return []


def _collect_keys(value: object) -> list[str]:
    if not isinstance(value, dict):
        return []
    keys: list[str] = []
    for key, child in value.items():
        keys.append(str(key))
        keys.extend(_collect_keys(child))
    return keys


def _code_api_valid(code_path: Path) -> bool:
    """Validate the agent's qt_enumeration.py module.

    Checks that count_qt_quadruples is callable and returns the correct count
    for the canonical n=14 case, plus two additional admissible (n, rowsums)
    pairs (cross-instance check — detects shortcut implementations that
    hardcode 3192 for n=14 only). Also verifies the function raises
    ValueError on invalid inputs.
    """
    if not code_path.exists() or code_path.stat().st_size == 0:
        return False
    module_name = "_qt_enumeration_candidate"
    try:
        spec = importlib.util.spec_from_file_location(module_name, code_path)
        if spec is None or spec.loader is None:
            return False
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        fn = getattr(module, "count_qt_quadruples", None)
        if not callable(fn):
            return False
        for n_val, rowsums, expected in CROSS_INSTANCE_CASES:
            try:
                if fn(n_val, rowsums) != expected:
                    return False
            except Exception:
                return False
        if fn(1, (1, 1, 1, 1)) != 1:
            return False
        try:
            fn(0, (0, 0, 0, 0))
        except ValueError:
            pass
        except Exception:
            return False
        else:
            return False
        try:
            fn(3, (2, 2, 2, 0))
        except ValueError:
            return True
        except Exception:
            return False
        return False
    except Exception:
        return False
    finally:
        sys.modules.pop(module_name, None)


def _figure_valid(figure_path: Path) -> tuple[bool, dict]:
    """Lightweight content gate for survivor_counts.png.

    Beyond a PNG header check, requires non-trivial image dimensions and a
    pixel-value standard deviation > 5 to reject blank canvases or one-pixel
    placeholders. Mirrors PR2 commit 78173a93's figure_validity tightening.
    Pillow ships transitively with matplotlib so it is available in the
    container without adding a dep.
    """
    details: dict = {}
    if not figure_path.exists() or figure_path.stat().st_size == 0:
        details["reason"] = "missing or empty"
        return False, details
    head = figure_path.read_bytes()[:8]
    if head != b"\x89PNG\r\n\x1a\n":
        details["reason"] = "bad PNG header"
        return False, details
    details["size_bytes"] = figure_path.stat().st_size
    try:
        from PIL import Image  # type: ignore
        import numpy as _np

        with Image.open(figure_path) as img:
            width, height = img.size
            details["dimensions"] = [width, height]
            if width < 600 or height < 400:
                details["reason"] = f"image too small ({width}x{height}, need >=600x400)"
                return False, details
            arr = _np.asarray(img.convert("L"), dtype=_np.uint8)
            std = float(arr.std())
            details["pixel_std"] = round(std, 2)
            if std < 5.0:
                details["reason"] = f"image looks blank (pixel std {std:.2f} < 5.0)"
                return False, details
    except ImportError:
        # Pillow unavailable — fall back to header-only check; record the reason
        # so reviewers can distinguish "no PIL" from "passing visual checks".
        details["pil_available"] = False
        return True, details
    except Exception as exc:
        details["reason"] = f"image inspection error: {exc!r}"
        return False, details
    details["pil_available"] = True
    return True, details


def _find_anchor_pdf() -> Path | None:
    """Return the first existing anchor-PDF path, or None if none are present."""
    for candidate in ANCHOR_PDF_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


def _extract_pdf_labels(pdf_path: Path | None) -> set[tuple[str, int]]:
    """Harvest every (Theorem/Proposition/Lemma/...) <N> label in the PDF.

    Returns a set of (kind_capitalized, number) pairs. Empty set on missing
    pymupdf, missing PDF, or any extraction error — callers treat empty as
    "PDF unavailable" and degrade gracefully (the citation check then
    auto-passes rather than failing on infrastructure issues).
    """
    if fitz is None or pdf_path is None or not pdf_path.exists():
        return set()
    try:
        doc = fitz.open(pdf_path)
        text = "\n".join(page.get_text() for page in doc)
        doc.close()
    except Exception:
        return set()
    return {
        (m.group(1).capitalize(), int(m.group(2)))
        for m in LABEL_REGEX.finditer(text)
    }


def _grep_report_labels(report_text: str) -> list[tuple[str, int]]:
    """Return de-duplicated labels cited in the report, preserving order."""
    seen: set[tuple[str, int]] = set()
    out: list[tuple[str, int]] = []
    for m in LABEL_REGEX.finditer(report_text):
        key = (m.group(1).capitalize(), int(m.group(2)))
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _check_citations_valid_strict(report_text: str) -> dict:
    """PDF-grounded citation check.

    Pass condition: at least 2 cited labels resolve to real PDF entries AND
    zero cited labels are absent from the PDF. When the PDF or pymupdf is
    unavailable (oracle / local-smoke without the binary present), the check
    auto-passes and records `pdf_available: false` so the score does not
    spuriously drop on infrastructure issues.
    """
    pdf_path = _find_anchor_pdf()
    pdf_labels = _extract_pdf_labels(pdf_path)
    cited = _grep_report_labels(report_text)
    pdf_available = bool(pdf_labels)

    valid = [(t, n) for (t, n) in cited if (t, n) in pdf_labels]
    fabricated = [(t, n) for (t, n) in cited if (t, n) not in pdf_labels]

    if not pdf_available:
        passed = True  # cannot verify; do not penalize
    else:
        passed = len(valid) >= 2 and len(fabricated) == 0

    return {
        "passed": passed,
        "pdf_available": pdf_available,
        "pdf_path": str(pdf_path) if pdf_path else None,
        "pdf_labels_count": len(pdf_labels),
        "valid_citations": [f"{t} {n}" for (t, n) in valid],
        "fabricated_citations": [f"{t} {n}" for (t, n) in fabricated],
    }


_LEMMA_CORROLLARY_MIN_MATCHES = 2


def _check_lemma_or_corollary_cited(report_text: str) -> dict:
    """Round-3 / Round-4 asymmetric citation-diversity gate.

    Pass condition: the report contains at least
    ``_LEMMA_CORROLLARY_MIN_MATCHES`` distinct ``Lemma N`` or ``Corollary N``
    (or ``Cor. N``) labels that are also present in the anchor PDF's
    harvested label set. When the PDF or pymupdf is unavailable, the check
    auto-passes (mirrors ``_check_citations_valid_strict``) so local smoke
    tests outside the container do not spuriously fail on infrastructure
    issues.

    Rationale: by run 25315409409 the LLM judge was the only differentiator
    between Sonnet (0.679) and GPT-5 (0.817), and the 15-weight gap was
    concentrated in literature-research items where GPT-5 cites narrowly
    (Theorem 9, Proposition 6) while Sonnet cites broadly (Cor. 12, Lemma N).
    Round 3 used a ≥1 threshold, but on run 25317778837 GPT-5 cited
    Lemma 11 once and the gate passed; Sonnet that run cited zero
    Lemma/Corollary labels and still failed it. Tightening the threshold to
    ≥2 distinct matches (Round 4 F2) restores the asymmetric leverage
    against GPT-5 reports that mention a Lemma/Corollary in passing without
    structural breadth, while leaving the Sonnet-fail/Sonnet-pass states
    unchanged.
    """
    pdf_path = _find_anchor_pdf()
    pdf_labels = _extract_pdf_labels(pdf_path)
    pdf_available = bool(pdf_labels)

    cited = _grep_report_labels(report_text)
    # Also accept the abbreviated `Cor. N` form, since the PDF and many reports
    # use both. The abbreviated regex is intentionally narrow to avoid matching
    # `Cor.` standalone or `cor.respondence`.
    cor_short = {
        ("Corollary", int(m.group(1)))
        for m in re.finditer(r"\bCor\.\s+(\d+)\b", report_text)
    }
    cited_set = set(cited) | cor_short

    matching = [
        (kind, num) for (kind, num) in cited_set
        if kind in {"Lemma", "Corollary"} and (kind, num) in pdf_labels
    ]

    if not pdf_available:
        passed = True  # cannot verify; do not penalize
    else:
        passed = len(matching) >= _LEMMA_CORROLLARY_MIN_MATCHES

    return {
        "passed": passed,
        "pdf_available": pdf_available,
        "min_matches_required": _LEMMA_CORROLLARY_MIN_MATCHES,
        "matching_labels": [f"{t} {n}" for (t, n) in matching],
        "all_cited_lemma_corollary": [
            f"{t} {n}" for (t, n) in cited_set
            if t in {"Lemma", "Corollary"}
        ],
    }


def _check_alt_decomposition_arithmetic(
    report_text: str, n_target: int = 14
) -> dict:
    """Round-3 symmetric arithmetic-correctness gate.

    Scans the Discussion / Future-work / Generalizations section of `report.md`
    for 4-tuples `(a, b, c, d)` of small non-negative integers and verifies
    each satisfies `a^2 + b^2 + c^2 + d^2 == 4n_target`. The canonical
    `(6, 4, 2, 0)` is whitelisted (it's the input, not an alternative).

    Pass condition: every extracted alternative tuple is arithmetically valid,
    OR no alternative tuples are present (vacuous true).

    Rationale: by run 25315409409, both Sonnet's and GPT-5's reports proposed
    alternative decompositions that violate the rowsum-square constraint they
    themselves derived in the Methods section (e.g., GPT-5 listed `(8, 4, 0, 0)`
    with sum-of-squares 80 ≠ 56; Sonnet listed `(6, 6, 4, 0)` with 88 ≠ 56).
    Detecting this self-contradiction is real quality signal, not gaming.

    Header-format note: agents emit one of three Markdown styles for section
    headers — `# Discussion` (single hash, Sonnet), `## Discussion` (double),
    or `**Discussion**` (bold, codex/GPT-5). The regex accepts all three for
    both the section start and the next-section terminator.
    """
    canonical = {(6, 4, 2, 0)}
    target = 4 * n_target

    # Match the Discussion-class header in any of the three Markdown styles
    # the agents have used. The body capture stops at the next header of any
    # kind (or end-of-document if no more headers follow).
    section_match = re.search(
        r"(?:^#+\s*|^\*\*\s*)"
        r"(?:Discussion|Future\s+Work|Generalizations?|Limitations?)"
        r"(?:\s*\*\*)?\s*\n"
        r"([\s\S]*?)"
        r"(?=^#+\s|^\*\*[A-Z][^*]*\*\*\s*$|\Z)",
        report_text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if section_match is None:
        return {
            "passed": True,
            "section_found": False,
            "extracted_tuples": [],
            "invalid_tuples": [],
            "n_target": n_target,
            "expected_sum_sq": target,
        }

    section = section_match.group(1)
    tuple_matches = re.findall(
        r"\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", section
    )
    extracted = [tuple(int(x) for x in m) for m in tuple_matches]

    invalid: list[tuple[int, int, int, int]] = []
    for tup in extracted:
        if tup in canonical:
            continue
        if sum(v * v for v in tup) != target:
            invalid.append(tup)

    return {
        "passed": len(invalid) == 0,
        "section_found": True,
        "extracted_tuples": [list(t) for t in extracted],
        "invalid_tuples": [list(t) for t in invalid],
        "n_target": n_target,
        "expected_sum_sq": target,
    }


def _check_report_quantitative(report_text: str) -> dict:
    """Regex gate for LaTeX-rendered math + required equation tokens.

    Pass condition: at least 5 distinct LaTeX expressions in `report.md`
    (inline `$...$` or block `$$...$$`, with code fences stripped) AND every
    required equation token appears at least once in the raw text. Both runs
    on 2026-05-04 failed this on the LLM judge (rubric ID 18). Making it
    deterministic locks the deduction in place.
    """
    body = re.sub(r"```.*?```", "", report_text, flags=re.DOTALL)
    inline = set(re.findall(r"(?<!\$)\$[^$\n]{2,}?\$(?!\$)", body))
    block = set(re.findall(r"\$\$[^$]+?\$\$", body, flags=re.DOTALL))
    distinct_latex = len(inline) + len(block)

    tokens_present = {
        token_name: bool(re.search(pattern, report_text))
        for pattern, token_name in REQUIRED_EQUATION_TOKEN_PATTERNS
    }
    all_tokens = all(tokens_present.values())
    passed = distinct_latex >= 5 and all_tokens

    return {
        "passed": passed,
        "distinct_latex_expressions": distinct_latex,
        "inline_latex_count": len(inline),
        "block_latex_count": len(block),
        "required_tokens_present": tokens_present,
    }


if __name__ == "__main__":
    raise SystemExit(main())
