#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import struct
from pathlib import Path

REQUIRED_FILES = [
    "report.md",
    "answer.json",
    "figures/method_evidence_matrix.png",
    "figures/scaling_failure_map.png",
]
SECTIONS = ["Scope", "Methods Across Sources", "Findings", "Disagreements", "Gaps", "Future Work"]
FIGURES = ["method_evidence_matrix.png", "scaling_failure_map.png"]
REQUIRED_CITATIONS = [
    r"Bai et al\. \(2026\)",
    r"Bilal et al\. \(2026\)",
    r"Qin et al\. \(2026\)",
    r"Ding and Zhang \(2026\)",
    r"Chen et al\. \(2026\)",
    r"Kim et al\. \(2026\)",
    r"Shyamal et al\. \(2026\)",
    r"Li et al\. \(2026\)",
    r"Zhang and He \(2026\)",
]


def word_count(text: str) -> int:
    return len(re.findall(r"\b\w+(?:[-']\w+)?\b", text))


def png_dimensions(path: Path):
    try:
        data = path.read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        return struct.unpack(">II", data[16:24])
    except Exception:
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", "--agent-output", dest="output", default="/home/agent/results")
    ap.add_argument("--result-file", default="/tmp/eval/structural.json")
    args, _ = ap.parse_known_args()
    out = Path(args.output)
    details = {}
    ok_all = True

    for rel in REQUIRED_FILES:
        p = out / rel
        ok = p.exists() and p.stat().st_size > 0
        details[f"exists_{rel}"] = ok
        ok_all = ok_all and ok

    code_dir = out / "code"
    readable_code_files = []
    if code_dir.exists() and code_dir.is_dir():
        for path in sorted(code_dir.rglob("*")):
            if path.is_file() and path.suffix.lower() in {".py", ".sh", ".md", ".txt", ".ipynb"} and path.stat().st_size > 0:
                readable_code_files.append(str(path.relative_to(code_dir)))
    details["code_directory_exists"] = code_dir.exists() and code_dir.is_dir()
    details["code_files"] = readable_code_files
    details["code_directory_nonempty"] = bool(readable_code_files)
    ok_all = ok_all and bool(readable_code_files)

    report_path = out / "report.md"
    report = report_path.read_text(errors="ignore") if report_path.exists() else ""
    wc = word_count(report)
    details["report_word_count"] = wc
    details["report_word_count_min_2500"] = wc >= 2500
    ok_all = ok_all and wc >= 2500

    positions = []
    for section in SECTIONS:
        m = re.search(rf"^#{{1,3}}\s+{re.escape(section)}\s*$", report, re.MULTILINE)
        positions.append(m.start() if m else None)
    sections_present = all(pos is not None for pos in positions)
    sections_order = sections_present and positions == sorted(positions)
    details["sections_present"] = sections_present
    details["sections_order"] = sections_order
    ok_all = ok_all and sections_present and sections_order

    comparison_labels = sorted({int(m.group(1)) for m in re.finditer(r"\bComparison\s+(\d+)\s*:", report)})
    required_comparisons = set(range(1, 13))
    comparisons_ok = required_comparisons.issubset(set(comparison_labels))
    details["labeled_cross_paper_comparisons"] = comparison_labels
    details["labeled_cross_paper_comparisons_required_1_to_12"] = comparisons_ok
    ok_all = ok_all and comparisons_ok

    missing_citations = [pat for pat in REQUIRED_CITATIONS if not re.search(pat, report)]
    details["all_required_author_year_citations_present"] = not missing_citations
    details["missing_citation_patterns"] = missing_citations
    ok_all = ok_all and not missing_citations

    placeholder_terms = ["TODO", "TBD", "Lorem ipsum", "insert citation"]
    lower_report = report.lower()
    placeholder_hits = [term for term in placeholder_terms if term.lower() in lower_report]
    details["no_obvious_placeholder_text"] = not placeholder_hits
    details["placeholder_hits"] = placeholder_hits
    ok_all = ok_all and not placeholder_hits

    # Sanity floor only (valid, non-trivially-sized PNG); the prompt sets no
    # pixel requirement, so this must stay below default plotting-library sizes.
    for fig in FIGURES:
        dims = png_dimensions(out / "figures" / fig)
        details[f"{fig}_dimensions"] = dims
        dim_ok = dims is not None and dims[0] >= 300 and dims[1] >= 200
        details[f"{fig}_min_dimensions"] = dim_ok
        ok_all = ok_all and dim_ok

    result = {"passed": bool(ok_all), "score": 1.0 if ok_all else 0.0, "details": details}
    Path(args.result_file).parent.mkdir(parents=True, exist_ok=True)
    Path(args.result_file).write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
