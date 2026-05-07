#!/usr/bin/env python3
"""LLM-as-judge wrapper for mini_bao_distance_scale.

Production mode calls Claude Sonnet with rubric.json, the agent report, code,
figure images, artifact summaries, answer.json agreement summaries, and an
optional trajectory excerpt. If ANTHROPIC_API_KEY is not configured, a
deterministic fallback heuristic is used for local smoke tests.
"""
from __future__ import annotations

import argparse
import base64
import csv
import json
import math
import os
import re
from pathlib import Path
from typing import Any

RUBRIC_FILE = Path(__file__).resolve().parent / "rubric.json"
TASK_DIR = RUBRIC_FILE.resolve().parents[1]
FIGURES = ["sky_coverage.png", "correlation_function.png", "bao_fit.png", "jackknife_alpha.png"]
N_BINS = 32
N_JACKKNIFE = 16
FLOAT_TOLERANCES = {
    "z_eff": 0.05,
    "r_peak_hmpc": 0.05,
    "alpha_bao": 0.05,
    "sigma_alpha_jackknife": 0.05,
    "delta_chi2_bao_vs_smooth": 0.05,
    "xi_at_105_hmpc": 0.05,
    "mean_xi_jackknife_err_90_110_hmpc": 0.05,
    "jackknife_cov_trace": 0.05,
    "weighted_dd_pairs_90_110_hmpc": 0.05,
}
INT_KEYS = ["n_galaxies_used", "n_randoms_used", "n_jackknife_regions"]


def default_results_dir() -> Path:
    return Path(os.environ.get("SCI_RESULTS_DIR", "/home/agent/results"))


def default_golden_answer(reference: Path | None = None) -> Path:
    candidates: list[Path] = []
    if reference is not None:
        if reference.is_dir():
            candidates.extend([reference / "answer.json", reference / "solution" / "answer.json"])
        else:
            candidates.append(reference)
    candidates.extend([
        TASK_DIR / "solution" / "answer.json",
        Path("/tests/reference/answer.json"),
        Path("/tests/reference/solution/answer.json"),
        Path("/solution/answer.json"),
        Path(__file__).resolve().parent / "fixtures" / "answer.json",
    ])
    for path in candidates:
        if path.exists():
            return path
    return candidates[-1]


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text))


def rel_close(obs: Any, exp: Any, rtol: float) -> bool:
    try:
        obs_f = float(obs)
        exp_f = float(exp)
        return math.isfinite(obs_f) and abs(obs_f - exp_f) <= max(1e-10, abs(exp_f) * rtol)
    except Exception:
        return False


def load_json_safely(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def csv_shape(path: Path, index_col: bool = False) -> dict[str, Any]:
    if not path.exists():
        return {"exists": False, "rows": 0, "columns": []}
    try:
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader)
            rows = sum(1 for _ in reader)
        columns = header[1:] if index_col else header
        return {"exists": True, "rows": rows, "columns": columns}
    except Exception as exc:
        return {"exists": True, "error": str(exc), "rows": 0, "columns": []}


def matrix_shape(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"exists": False, "rows": 0, "columns": []}
    try:
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        if not rows:
            return {"exists": True, "rows": 0, "columns": []}

        candidates = [
            ("header_index", len(rows) - 1, max(0, len(rows[0]) - 1)),
            ("header", len(rows) - 1, len(rows[0])),
            ("headerless", len(rows), len(rows[0])),
        ]
        label, n_rows, n_cols = next((c for c in candidates if c[1:] == (N_BINS, N_BINS)), candidates[0])
        return {"exists": True, "rows": n_rows, "columns": [f"col_{i}" for i in range(n_cols)], "read_mode": label}
    except Exception as exc:
        return {"exists": True, "error": str(exc), "rows": 0, "columns": []}


def has_jackknife_bins(columns: list[str]) -> bool:
    cols = set(columns)
    padded = {"omitted_region_id"} | {f"xi_bin_{i:02d}" for i in range(N_BINS)}
    unpadded = {"omitted_region_id"} | {f"xi_bin_{i}" for i in range(N_BINS)}
    return padded.issubset(cols) or unpadded.issubset(cols)


def answer_agreement_summary(results_dir: Path, golden_answer: Path | None = None) -> dict[str, Any]:
    golden_path = golden_answer or default_golden_answer()
    golden = load_json_safely(golden_path)
    candidate = load_json_safely(results_dir / "answer.json")
    details = {}
    passed = 0
    total = 0
    for key in INT_KEYS:
        total += 1
        ok = key in candidate and key in golden and isinstance(candidate[key], int) and int(candidate[key]) == int(golden[key])
        passed += int(ok)
        details[key] = {"ok": ok, "expected": golden.get(key), "observed": candidate.get(key)}
    for key, rtol in FLOAT_TOLERANCES.items():
        total += 1
        ok = key in candidate and key in golden and rel_close(candidate[key], golden[key], rtol)
        passed += int(ok)
        rel_error = None
        try:
            exp = float(golden[key])
            obs = float(candidate[key])
            rel_error = abs(obs - exp) / max(abs(exp), 1e-12)
        except Exception:
            pass
        details[key] = {
            "ok": ok,
            "rtol": rtol,
            "relative_error": rel_error,
            "expected": golden.get(key),
            "observed": candidate.get(key),
        }
    return {
        "score": passed / total if total else 0.0,
        "passed": passed,
        "total": total,
        "reference": str(golden_path),
        "details": details,
    }


def artifact_summary(results_dir: Path) -> dict[str, Any]:
    fig_dir = results_dir / "figures"
    figures = {name: (fig_dir / name).exists() for name in FIGURES}
    code_dir = results_dir / "code"
    code_files = sorted(p.name for p in code_dir.glob("*.py")) if code_dir.exists() else []
    tables = {
        "correlation_function.csv": csv_shape(results_dir / "correlation_function.csv"),
        "bao_fit_curve.csv": csv_shape(results_dir / "bao_fit_curve.csv"),
        "jackknife_alpha.csv": csv_shape(results_dir / "jackknife_alpha.csv"),
        "jackknife_correlation.csv": csv_shape(results_dir / "jackknife_correlation.csv"),
        "jackknife_covariance.csv": matrix_shape(results_dir / "jackknife_covariance.csv"),
        "jackknife_covariance_regularized.csv": matrix_shape(results_dir / "jackknife_covariance_regularized.csv"),
    }
    table_checks = {
        "correlation_has_32_rows": tables["correlation_function.csv"].get("rows") == N_BINS,
        "correlation_has_pair_count_columns": set(["r_hmpc", "xi", "xi_jackknife_err", "dd_weighted_raw", "dr_weighted_raw", "rr_weighted_raw"]).issubset(set(tables["correlation_function.csv"].get("columns", []))),
        "raw_covariance_is_32_by_32": tables["jackknife_covariance.csv"].get("rows") == N_BINS and len(tables["jackknife_covariance.csv"].get("columns", [])) == N_BINS,
        "regularized_covariance_is_32_by_32": tables["jackknife_covariance_regularized.csv"].get("rows") == N_BINS and len(tables["jackknife_covariance_regularized.csv"].get("columns", [])) == N_BINS,
        "fit_curve_has_32_rows": tables["bao_fit_curve.csv"].get("rows") == N_BINS,
        "fit_curve_has_required_columns": {"r_hmpc", "xi", "xi_jackknife_err", "smooth_model", "bao_model"}.issubset(set(tables["bao_fit_curve.csv"].get("columns", []))),
        "jackknife_alpha_has_16_rows": tables["jackknife_alpha.csv"].get("rows") == N_JACKKNIFE,
        "jackknife_correlation_has_16_rows": tables["jackknife_correlation.csv"].get("rows") == N_JACKKNIFE,
        "jackknife_correlation_has_32_bins": has_jackknife_bins(tables["jackknife_correlation.csv"].get("columns", [])),
    }
    table_score = sum(1 for v in table_checks.values() if v) / len(table_checks)
    return {"figures": figures, "code_files": code_files, "tables": tables, "table_checks": table_checks, "table_score": table_score}


def deterministic_score_cap(results_dir: Path, golden_answer: Path | None = None) -> dict[str, Any]:
    answer_summary = answer_agreement_summary(results_dir, golden_answer)
    artifact = artifact_summary(results_dir)
    numeric_score = float(answer_summary["score"])
    table_score = float(artifact["table_score"])
    answer_details = answer_summary.get("details", {})
    critical_failures = [
        key
        for key in ["sigma_alpha_jackknife", "delta_chi2_bao_vs_smooth"]
        if not answer_details.get(key, {}).get("ok", False)
    ]
    large_critical_failures = [
        key
        for key in critical_failures
        if (answer_details.get(key, {}).get("relative_error") or 0.0) > 0.50
    ]
    table_checks = artifact.get("table_checks", {})
    covariance_schema_failed = not (
        table_checks.get("raw_covariance_is_32_by_32", False)
        and table_checks.get("regularized_covariance_is_32_by_32", False)
    )

    cap = None
    reason = "no_cap"
    if len(critical_failures) == 2:
        cap = 0.45
        reason = "both core uncertainty/model-comparison scalars disagree with the deterministic reference"
    elif large_critical_failures:
        cap = 0.45
        reason = "a core uncertainty/model-comparison scalar has a large relative error"
    elif critical_failures and covariance_schema_failed:
        cap = 0.45
        reason = "a core uncertainty/model-comparison scalar fails and covariance artifacts are off-schema"
    elif numeric_score < 0.50 and table_score < 0.70:
        cap = 0.30
        reason = "core numerical outputs and required analysis tables do not match the reference configuration"
    elif numeric_score < 0.60:
        cap = 0.40
        reason = "core numerical outputs substantially disagree with the deterministic reference"
    elif table_score < 0.70:
        cap = 0.45
        reason = "required covariance/grid/fit-table artifacts are incomplete or off-schema"

    return {"cap": cap, "reason": reason, "answer_agreement": answer_summary, "artifact_summary": artifact}


def apply_cap(result: dict[str, Any], results_dir: Path, golden_answer: Path | None = None) -> dict[str, Any]:
    cap_info = deterministic_score_cap(results_dir, golden_answer)
    cap = cap_info["cap"]
    result["deterministic_gate"] = cap_info
    if cap is not None and float(result.get("score", 0.0)) > cap:
        result["score_before_cap"] = float(result.get("score", 0.0))
        result["score"] = float(cap)
        result["cap_applied"] = True
    else:
        result["cap_applied"] = False
    return result


def fallback_score(results_dir: Path) -> dict[str, Any]:
    report_path = results_dir / "report.md"
    text = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    lower = text.lower()

    concepts = [
        "bao",
        "random catalog",
        "landy",
        "szalay",
        "jackknife",
        "covariance",
        "regularized",
        "alpha",
        "correlation function",
        "selection function",
        "limitation",
        "fiducial",
        "comoving",
        "weight",
    ]
    concept_score = sum(1 for c in concepts if c in lower) / len(concepts)

    section_score = sum(1 for s in ["context", "data validation", "methods", "results", "uncertainty", "limitations"] if re.search(rf"^#{{1,3}}\s+{re.escape(s)}\s*$", lower, flags=re.MULTILINE)) / 6.0
    citation_score = 1.0 if len(re.findall(r"\([A-Z][A-Za-z]+[^)]*(?:19|20)\d{2}|[A-Z][A-Za-z]+ and [A-Z][A-Za-z]+,? \(?(?:19|20)\d{2}\)?", text)) >= 1 else 0.55
    length_score = min(1.0, word_count(text) / 1200.0)

    fig_dir = results_dir / "figures"
    fig_score = sum(1 for f in FIGURES if (fig_dir / f).exists()) / len(FIGURES)
    table_score = artifact_summary(results_dir)["table_score"]

    score = 0.30 * concept_score + 0.16 * section_score + 0.10 * citation_score + 0.10 * length_score + 0.14 * fig_score + 0.20 * table_score
    return {
        "score": float(score),
        "mode": "fallback_heuristic_no_api_key",
        "details": {
            "concept_score": concept_score,
            "section_score": section_score,
            "citation_score": citation_score,
            "length_score": length_score,
            "figure_score": fig_score,
            "table_score": table_score,
        },
    }


def read_optional_trajectory(path: Path | None) -> str:
    if path is None:
        env_path = os.environ.get("SCI_TRAJECTORY_PATH")
        path = Path(env_path) if env_path else None
    if path is None or not path.exists():
        return "No trajectory file was provided to the judge."
    text = path.read_text(encoding="utf-8", errors="ignore")
    return text[:12000]


def figure_blocks(results_dir: Path) -> list[dict]:
    blocks: list[dict] = []
    fig_dir = results_dir / "figures"
    for name in FIGURES:
        path = fig_dir / name
        if path.exists() and path.suffix.lower() == ".png":
            blocks.append({"type": "text", "text": f"Figure artifact: {name}"})
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": base64.b64encode(path.read_bytes()).decode("ascii"),
                    },
                }
            )
    return blocks


def parse_anthropic_response(text: str) -> dict:
    candidates = [text.strip()]
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        candidates.insert(0, fence.group(1).strip())

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            return {"score": float(parsed.get("score", 0.0)), "mode": "anthropic", "raw": parsed}
        except Exception:
            pass

        match = re.search(r"\{.*\}", candidate, flags=re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(0))
                return {"score": float(parsed.get("score", 0.0)), "mode": "anthropic", "raw": parsed}
            except Exception:
                pass

    match = re.search(r'"score"\s*:\s*([0-9]*\.?[0-9]+)', text)
    if match:
        score = max(0.0, min(1.0, float(match.group(1))))
        return {"score": score, "mode": "anthropic_score_recovered", "raw_text": text}

    return {"score": 0.0, "mode": "anthropic_unparseable", "raw_text": text}


def try_anthropic_score(
    results_dir: Path,
    trajectory_path: Path | None = None,
    rubric_file: Path = RUBRIC_FILE,
    golden_answer: Path | None = None,
) -> dict | None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic
    except Exception:
        return None

    rubric = json.loads(rubric_file.read_text(encoding="utf-8"))
    report = (results_dir / "report.md").read_text(encoding="utf-8") if (results_dir / "report.md").exists() else ""
    answer = (results_dir / "answer.json").read_text(encoding="utf-8") if (results_dir / "answer.json").exists() else "{}"
    trajectory = read_optional_trajectory(trajectory_path)
    artifacts = artifact_summary(results_dir)
    answer_summary = answer_agreement_summary(results_dir, golden_answer)

    code_dir = results_dir / "code"
    code_snippets = []
    if code_dir.exists():
        for path in sorted(code_dir.glob("*.py"))[:6]:
            code_snippets.append(f"### {path.name}\n" + path.read_text(encoding="utf-8", errors="ignore")[:5000])

    prompt = f"""
You are grading a SciCode Physics end-to-end analysis task.

Use the rubric below to evaluate the agent's report, code snippets, answer.json,
figures, artifact inventory, and trajectory excerpt. Return compact JSON only,
with no markdown fences and exactly these keys: score and rationale. The score
must be a float from 0 to 1. Keep rationale under 80 words.

Scoring instruction: do not assign a high score for plausible prose alone. If the
artifact summary shows the wrong radial grid, missing covariance/fit tables, or
substantial answer.json disagreement with the deterministic reference, lower the
score even if the report uses the right terminology. Wrong
sigma_alpha_jackknife or delta_chi2_bao_vs_smooth values are major scientific
failures because they indicate the uncertainty or model-comparison calculation
was not reproduced.

Rubric:
{json.dumps(rubric, indent=2)}

Answer agreement summary against deterministic reference:
{json.dumps(answer_summary, indent=2)}

Artifact inventory and table-shape summary:
{json.dumps(artifacts, indent=2)}

Agent answer.json:
{answer}

Agent report:
{report[:12000]}

Agent code snippets:
{chr(10).join(code_snippets)}

Trajectory excerpt:
{trajectory}
"""
    content: list[dict] = [{"type": "text", "text": prompt}]
    content.extend(figure_blocks(results_dir))

    client = anthropic.Anthropic(api_key=api_key)
    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=800,
        messages=[{"role": "user", "content": content}],
    )
    text = msg.content[0].text
    return parse_anthropic_response(text)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results-dir", type=Path, default=default_results_dir())
    parser.add_argument("--agent-output", type=Path, default=None, help="Compatibility alias for --results-dir.")
    parser.add_argument("--output", type=Path, default=None, help="Compatibility alias for --results-dir.")
    parser.add_argument("--reference", type=Path, default=None, help="Optional reference answer path or directory.")
    parser.add_argument("--tolerance", type=float, default=None, help="Accepted for template compatibility; unused.")
    parser.add_argument("--rubric", type=Path, default=RUBRIC_FILE)
    parser.add_argument("--result-file", type=Path, default=None)
    parser.add_argument("--trajectory-path", type=Path, default=None)
    args = parser.parse_args()

    results_dir = args.agent_output or args.output or args.results_dir
    try:
        golden_answer = default_golden_answer(args.reference)
        result = try_anthropic_score(results_dir, args.trajectory_path, args.rubric, golden_answer)
    except Exception as exc:
        result = fallback_score(results_dir)
        result["mode"] = "fallback_heuristic_anthropic_error"
        result["error"] = str(exc)
    if result is None:
        result = fallback_score(results_dir)
    result = apply_cap(result, results_dir, golden_answer)
    result.setdefault("score_fraction", float(result.get("score", 0.0)))
    result.setdefault("total_score", float(result.get("score", 0.0)))
    result.setdefault("max_score", 1.0)
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.result_file is not None:
        args.result_file.parent.mkdir(parents=True, exist_ok=True)
        args.result_file.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
