#!/usr/bin/env python3
"""
Expert-designed scenario screening for SciCode benchmark

Expects per task:
  - instruction.md at task root
  - browsing_sources.md at task root — documented real-science grounding / source reasoning
  - data/problem.md — authored scenario statement
  - data/* — reference material (CSV, MD, PDF, JSON, etc.; anything except problem.md at data/ root)

Evaluates domain alignment, agentic SciCode fit, and expert-scenario rules:
  fully synthetic but grounded in real science; self-authored problem + reference
  data; provenance and synthesis reasoning documented in browsing_sources.md.

Usage:
    export OPENAI_API_KEY=...
    python3 .github/scripts/screen_expert_scenario.py --task-dir tasks/my_expert_task
"""

from __future__ import annotations

import argparse
import csv
import json
import mimetypes
import sys
from pathlib import Path
from typing import Any

try:
    import fitz  # pymupdf
except ImportError:
    print("Please install pymupdf: pip install pymupdf")
    sys.exit(1)

try:
    from openai import OpenAI
except ImportError:
    print("Please install openai: pip install openai")
    sys.exit(1)

# Under data/, only problem.md is reserved (not reference). browsing_sources.md lives at task root.
CORE_DATA_FILES = frozenset({"problem.md"})

TEXT_SUFFIXES = frozenset({
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
    ".rst",
})


def safe_read_text(path: Path, max_chars: int = 35000) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    if len(text) > max_chars:
        return text[:max_chars] + "\n\n[... truncated for length ...]"
    return text


def read_instruction(task_dir: Path) -> str:
    p = task_dir / "instruction.md"
    if not p.is_file():
        raise FileNotFoundError(f"No instruction.md found in {task_dir}")
    return safe_read_text(p, max_chars=40000)


def read_required_scenario_files(task_dir: Path) -> tuple[str, str]:
    """Return (problem.md content, browsing_sources.md content)."""
    data_dir = task_dir / "data"
    if not data_dir.is_dir():
        raise FileNotFoundError(f"No data/ directory found in {task_dir}")

    prob = data_dir / "problem.md"
    if not prob.is_file():
        raise FileNotFoundError(f"No data/problem.md found in {task_dir}")

    browse = task_dir / "browsing_sources.md"
    if not browse.is_file():
        raise FileNotFoundError(
            f"No browsing_sources.md at task root in {task_dir} "
            "(expected next to instruction.md, not under data/)"
        )

    return safe_read_text(prob, max_chars=45000), safe_read_text(browse, max_chars=45000)


def extract_pdf_text(pdf_path: Path, max_pages: int = 12, max_chars: int = 22000) -> str:
    doc = fitz.open(pdf_path)
    text_parts = []
    for i, page in enumerate(doc):
        if i >= max_pages:
            remaining = len(doc) - max_pages
            text_parts.append(f"\n\n[... {remaining} additional pages not shown ...]")
            break
        text_parts.append(f"=== PAGE {i + 1} ===\n{page.get_text()}")
    doc.close()
    text = "\n\n".join(text_parts)
    if len(text) > max_chars:
        return text[:max_chars] + "\n\n[... truncated for length ...]"
    return text


def extract_delimited_preview(
    path: Path, *, delimiter: str, max_rows: int = 25, max_chars: int = 14000
) -> str:
    preview_rows: list[dict[str, str]] = []
    columns: list[str] = []
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        columns = reader.fieldnames or []
        for i, row in enumerate(reader):
            if i >= max_rows:
                break
            preview_rows.append({k: (row.get(k) or "") for k in columns[:50]})
    payload = {"columns": columns, "preview_rows": preview_rows}
    out = json.dumps(payload, ensure_ascii=True, indent=2)
    if len(out) > max_chars:
        return out[:max_chars] + "\n[... truncated ...]"
    return out


def _reference_files(data_dir: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(data_dir.rglob("*")):
        if not p.is_file():
            continue
        try:
            rel = p.relative_to(data_dir)
        except ValueError:
            continue
        if rel.name in CORE_DATA_FILES and len(rel.parts) == 1:
            continue
        out.append(p)
    return out


def collect_reference_context(
    task_dir: Path,
    max_total_chars: int = 130000,
) -> tuple[str, dict[str, Any]]:
    """Load reference artifacts under data/ (excluding data/problem.md only)."""
    data_dir = task_dir / "data"
    ref_paths = _reference_files(data_dir)
    parts: list[str] = []
    used = 0
    inventory: dict[str, Any] = {
        "reference_files": [str(p.relative_to(data_dir)) for p in ref_paths],
        "reference_count": len(ref_paths),
    }

    def append_block(title: str, body: str) -> None:
        nonlocal used
        block = f"\n{'=' * 60}\n{title}\n{'=' * 60}\n{body}\n"
        if used + len(block) > max_total_chars:
            block = block[: max_total_chars - used] + "\n[... context budget exhausted ...]"
        parts.append(block)
        used += len(block)

    for i, path in enumerate(ref_paths[:40]):
        if used >= max_total_chars - 500:
            remaining = len(ref_paths) - i
            if remaining > 0:
                append_block(
                    "REFERENCE FILES OMITTED",
                    f"[... {remaining} file(s) not fully inlined due to context budget ...]",
                )
            break
        rel = path.relative_to(data_dir)
        title = f"REFERENCE: {rel.as_posix()} ({path.stat().st_size} bytes)"
        suf = path.suffix.lower()

        try:
            if suf == ".pdf":
                append_block(title, extract_pdf_text(path))
            elif suf == ".csv":
                append_block(title, extract_delimited_preview(path, delimiter=","))
            elif suf == ".tsv":
                append_block(title, extract_delimited_preview(path, delimiter="\t"))
            elif suf in TEXT_SUFFIXES or (suf == "" and path.name.endswith(".md")):
                append_block(title, safe_read_text(path, max_chars=28000))
            else:
                mime, _ = mimetypes.guess_type(str(path))
                append_block(
                    title,
                    f"[File not fully inlined: type {mime or suf or 'unknown'}; "
                    f"screening relies on filename + size; ask authors to add a .md summary if needed.]",
                )
        except Exception as exc:
            append_block(title, f"[Error reading file: {exc}]")

    return "\n".join(parts), inventory


SCREENING_PROMPT = """You are helping curate **expert-designed scenario** tasks for the SciCode benchmark: challenging, realistic **scientific programming** problems for frontier models, with emphasis on **agentic** workflows (multi-step reasoning, coding, verifiable outcomes).

You will receive, in order:
1) **instruction.md** — how the benchmark task is framed for the solver.
2) **data/problem.md** — the authored scenario / problem statement.
3) **browsing_sources.md** (task root, next to instruction.md) — how the author grounded the scenario in **real science** (sources, reasoning, what was synthesized).
4) **Reference material** under `data/` (CSVs, extra markdown, PDFs, etc.) — synthetic or constructed data and documents that support the scenario.

---

## Expert-designed scenario policy (MUST evaluate)

These tasks must be:
- **Fully synthetic** in the sense that the **scenario, numbers, tables, and narrative** are **authored for the task** (not a verbatim dump of a restricted real dataset or confidential records).
- **Grounded in real science**: correct units, plausible mechanisms, methods, and citations or paraphrased literature where appropriate — the science should be defensible.
- **Self-authored**: the **problem write-up** and **reference data** are produced by the task authors for SciCode; they are not merely repackaging an external benchmark without transformation.
- **Provenance documented**: **browsing_sources.md** must clearly explain **what real sources informed the design**, **what was invented or simplified**, and **why** — so reviewers can see the chain from real science to synthetic scenario.

Reject or flag if:
- Reference data or problem text look like **undisclosed real private data**, unreleased lab tables, or **copy-paste** from a single copyrighted source without transformation.
- **browsing_sources.md** is too thin to justify scientific grounding or does not separate **synthetic** vs **inspired-by** claims.
- The scenario is **not scientifically credible** or **not implementable/testable** as an agentic coding task.

---

## Domain alignment (SciCode)

Domains: **physics**, **math**, **materials science**, **biology**, **chemistry**, or defensible **interdisciplinary** scientific computing.

---

## Agentic SciCode alignment

Assess whether instruction.md + task-root browsing_sources.md + data/problem.md + reference material under `data/` support a task where a model can plausibly carry out **multi-step scientific coding** with **clear deliverables** and **checkable results** (tests, metrics, plots, numerical tolerances, etc.).

---

## OUTPUT (JSON only)

```json
{{
  "task_name": "{task_name}",
  "domain_fit": {{
    "primary_domain": "physics|math|materials|biology|chemistry|interdisciplinary|other",
    "fits_scicode_scientific_domain": true|false,
    "reasoning": "..."
  }},
  "agentic_scicode_fit": {{
    "fits": true|false,
    "score_1_5": 1,
    "reasoning": "..."
  }},
  "expert_scenario_checks": {{
    "synthetic_but_scientifically_grounded": {{
      "satisfied": true|false,
      "score_1_5": 1,
      "reasoning": "..."
    }},
    "browsing_sources_provenance_adequate": {{
      "satisfied": true|false,
      "score_1_5": 1,
      "reasoning": "..."
    }},
    "problem_and_reference_self_consistent": {{
      "satisfied": true|false,
      "score_1_5": 1,
      "reasoning": "..."
    }},
    "self_authored_evident": {{
      "satisfied": true|false,
      "score_1_5": 1,
      "reasoning": "..."
    }}
  }},
  "task_type_hint": {{
    "primary_type": "End-to-end Analysis|Tool Orchestration|Hypothesis Validation|Literature Synthesis|Code Generation|Result Interpretation|Error Diagnosis|other",
    "reasoning": "..."
  }},
  "red_flags": [],
  "overall_verdict": "APPROVE|REJECT|NEEDS_REVIEW",
  "confidence": 0.0-1.0,
  "reasoning": "3-6 sentences; cite problem.md, task-root browsing_sources.md, and reference files where relevant"
}}
```

Decision hints:
- **REJECT** if not scientifically in scope, not agentically viable, or expert-scenario policy is clearly violated (e.g. undisclosed real data, no provenance).
- **NEEDS_REVIEW** if grounding is plausible but browsing_sources.md is incomplete, or synthetic-vs-real boundary is unclear.
- **APPROVE** only if domain + agentic fit are strong and expert-scenario checks are largely satisfied with clear provenance.

Return JSON only.
"""


def enforce_rules(
    result: dict[str, Any],
    *,
    browsing_sources_text: str,
    problem_text: str,
    reference_count: int,
) -> dict[str, Any]:
    """Deterministic guardrails on top of model output."""
    if result.get("error"):
        return result

    verdict = result.get("overall_verdict")

    if len(problem_text.strip()) < 80:
        result["overall_verdict"] = "REJECT"
        result["reasoning"] = (
            "REJECTED: data/problem.md is too short or empty to define a scenario. "
            + str(result.get("reasoning", ""))
        )
        return result

    if len(browsing_sources_text.strip()) < 200:
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            "NEEDS_REVIEW: browsing_sources.md (task root) is very short; expand source reasoning "
            "and clarify what is synthetic vs science-informed. "
            + str(result.get("reasoning", ""))
        )
        return result

    if reference_count == 0 and verdict == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            "NEEDS_REVIEW: No reference files found under data/ besides problem.md and "
            "reference data under data/; expert scenarios normally include reference data or docs. "
            + str(result.get("reasoning", ""))
        )
        return result

    esc = result.get("expert_scenario_checks") or {}
    for key in (
        "synthetic_but_scientifically_grounded",
        "browsing_sources_provenance_adequate",
        "problem_and_reference_self_consistent",
        "self_authored_evident",
    ):
        block = esc.get(key) or {}
        if block.get("satisfied") is False and verdict == "APPROVE":
            result["overall_verdict"] = "NEEDS_REVIEW"
            result["reasoning"] = (
                f"NEEDS_REVIEW: expert scenario check '{key}' not satisfied while verdict was APPROVE. "
                + str(result.get("reasoning", ""))
            )
            return result

    df = result.get("domain_fit") or {}
    if df.get("fits_scicode_scientific_domain") is False and verdict == "APPROVE":
        result["overall_verdict"] = "REJECT"
        result["reasoning"] = (
            "REJECTED: domain does not fit SciCode scientific scope. "
            + str(result.get("reasoning", ""))
        )
        return result

    ag = result.get("agentic_scicode_fit") or {}
    score = ag.get("score_1_5")
    if isinstance(score, (int, float)) and score <= 2 and verdict == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            "NEEDS_REVIEW: agentic SciCode fit score is low (<=2). "
            + str(result.get("reasoning", ""))
        )
        return result

    return result


def screen_expert_scenario(
    task_dir: Path,
    client: OpenAI,
    model: str,
    *,
    context_budget: int = 130000,
) -> dict[str, Any]:
    task_name = task_dir.name
    instruction = read_instruction(task_dir)
    problem_md, browsing_md = read_required_scenario_files(task_dir)
    ref_context, inventory = collect_reference_context(task_dir, max_total_chars=context_budget)

    prompt = SCREENING_PROMPT.format(task_name=task_name)
    user_content = (
        f"{prompt}\n\n## instruction.md\n\n{instruction}\n\n"
        f"## data/problem.md\n\n{problem_md}\n\n"
        f"## browsing_sources.md (task root)\n\n{browsing_md}\n\n"
        f"## Reference material (data/)\n\n{ref_context or '(no additional reference files)'}\n"
    )

    print(f"  Sending expert scenario package to {model}...")
    response = client.chat.completions.create(
        model=model,
        max_completion_tokens=4096,
        messages=[{"role": "user", "content": user_content}],
    )
    response_text = response.choices[0].message.content or ""

    try:
        start = response_text.find("{")
        end = response_text.rfind("}") + 1
        if start >= 0 and end > start:
            result = json.loads(response_text[start:end])
        else:
            raise ValueError("No JSON found in response")
    except (json.JSONDecodeError, ValueError) as exc:
        result = {
            "error": f"Failed to parse response: {exc}",
            "raw_response": response_text[:3500],
        }

    result["_meta"] = {
        "task_name": task_name,
        "task_dir": str(task_dir),
        "model_used": model,
        "inventory": inventory,
        "chars": {
            "instruction": len(instruction),
            "problem_md": len(problem_md),
            "browsing_sources_md": len(browsing_md),
            "reference_context": len(ref_context),
        },
    }

    if not result.get("error"):
        result = enforce_rules(
            result,
            browsing_sources_text=browsing_md,
            problem_text=problem_md,
            reference_count=inventory.get("reference_count", 0),
        )
    return result


def _yes_no(v: Any) -> str:
    if v is True:
        return "Yes"
    if v is False:
        return "No"
    return "—"


def _md_cell(s: Any, max_len: int = 64) -> str:
    if s is None:
        return "—"
    t = str(s).replace("|", "·").replace("\n", " ").strip()
    return (t[: max_len - 1] + "…") if len(t) > max_len else t


def generate_markdown_report(results: list[dict[str, Any]]) -> str:
    lines = [
        "# Expert-designed scenario screening report",
        "",
        "Checks **domain fit**, **agentic SciCode fit**, and policy: **synthetic-but-grounded** "
        "scenarios with **provenance** in task-root `browsing_sources.md`, plus `data/problem.md` and reference `data/`.",
        "",
        "## Summary",
        "",
        "| Task | Domain | Agentic fit | Verdict |",
        "|------|--------|-------------|---------|",
    ]
    for r in results:
        meta = r.get("_meta", {})
        name = meta.get("task_name", "unknown")
        if r.get("error"):
            lines.append(f"| `{_md_cell(name, 20)}` | — | — | **Error** |")
            continue
        df = r.get("domain_fit") or {}
        ag = r.get("agentic_scicode_fit") or {}
        v = r.get("overall_verdict", "?")
        emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(v, "❓")
        lines.append(
            "| `{t}` | {d} | {score}/5 | {e} {v} |".format(
                t=_md_cell(name, 18),
                d=_md_cell(df.get("primary_domain"), 14),
                score=ag.get("score_1_5", "—"),
                e=emoji,
                v=_md_cell(v, 14),
            )
        )

    lines.extend(["", "## Detailed results", ""])

    for r in results:
        meta = r.get("_meta", {})
        name = meta.get("task_name", "unknown")
        if r.get("error"):
            lines.append(f"### Error — `{name}`")
            lines.append("")
            lines.append(r.get("error", ""))
            if r.get("raw_response"):
                lines.append("")
                lines.append("<details><summary>Raw model output (truncated)</summary>")
                lines.append("")
                lines.append("```text")
                lines.append(r["raw_response"])
                lines.append("```")
                lines.append("</details>")
            lines.append("")
            lines.append("---")
            lines.append("")
            continue

        v = r.get("overall_verdict", "?")
        emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(v, "❓")
        lines.append(f"### {emoji} `{name}` — **{v}**")
        lines.append("")

        inv = meta.get("inventory") or {}
        refs = inv.get("reference_files") or []
        lines.append("| Field | Value |")
        lines.append("|-------|-------|")
        lines.append(f"| **Reference files** | {len(refs)} under `data/` |")
        if refs:
            preview = ", ".join(f"`{f}`" for f in refs[:12])
            if len(refs) > 12:
                preview += f", … (+{len(refs) - 12} more)"
            lines.append(f"| **Files** | {preview} |")
        ch = meta.get("chars") or {}
        if ch:
            lines.append(
                "| **Payload sizes (chars)** | "
                f"instruction {ch.get('instruction', 0)}, problem {ch.get('problem_md', 0)}, "
                f"browsing_sources {ch.get('browsing_sources_md', 0)}, ref context {ch.get('reference_context', 0)} |"
            )
        lines.append(f"| **Model** | `{meta.get('model_used', '—')}` |")
        lines.append("")

        df = r.get("domain_fit") or {}
        lines.append("#### Domain (SciCode scientific scope)")
        lines.append("")
        lines.append("| Primary | Fits scope? |")
        lines.append("|--------|-------------|")
        lines.append(
            f"| **{df.get('primary_domain', '—')}** | **{_yes_no(df.get('fits_scicode_scientific_domain'))}** |"
        )
        lines.append("")
        if df.get("reasoning"):
            lines.append(str(df["reasoning"]).strip())
            lines.append("")

        ag = r.get("agentic_scicode_fit") or {}
        lines.append("#### Agentic SciCode fit")
        lines.append("")
        lines.append("| Fits | Score (1–5) |")
        lines.append("|------|---------------|")
        lines.append(
            f"| **{_yes_no(ag.get('fits'))}** | **{ag.get('score_1_5', '—')}** |"
        )
        lines.append("")
        if ag.get("reasoning"):
            lines.append(str(ag["reasoning"]).strip())
            lines.append("")

        esc = r.get("expert_scenario_checks") or {}
        if esc:
            lines.append("#### Expert scenario policy")
            lines.append("")
            lines.append("| Check | OK? | Score |")
            lines.append("|-------|-----|-------|")
            labels = [
                ("synthetic_but_scientifically_grounded", "Synthetic + grounded"),
                ("browsing_sources_provenance_adequate", "browsing_sources provenance"),
                ("problem_and_reference_self_consistent", "problem ↔ reference consistency"),
                ("self_authored_evident", "Self-authored evident"),
            ]
            for key, label in labels:
                b = esc.get(key) or {}
                lines.append(
                    f"| {label} | {_yes_no(b.get('satisfied'))} | {b.get('score_1_5', '—')} |"
                )
            lines.append("")
            for key, label in labels:
                b = esc.get(key) or {}
                if b.get("reasoning"):
                    lines.append(f"**{label}** — {str(b['reasoning']).strip()}")
                    lines.append("")

        hint = r.get("task_type_hint") or {}
        if hint.get("primary_type"):
            lines.append("#### Task type hint")
            lines.append("")
            lines.append(f"- **{hint.get('primary_type')}**")
            if hint.get("reasoning"):
                lines.append(f"- {str(hint['reasoning']).strip()}")
            lines.append("")

        reds = r.get("red_flags")
        if isinstance(reds, list) and reds:
            lines.append("#### Red flags")
            lines.append("")
            for x in reds:
                lines.append(f"- {x}")
            lines.append("")

        lines.append("#### Overall verdict")
        lines.append("")
        lines.append(r.get("reasoning", "N/A").strip())
        lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Screen expert-designed scenario tasks (instruction.md + browsing_sources.md at task root + "
        "data/problem.md + reference under data/)"
    )
    parser.add_argument(
        "--task-dir",
        required=True,
        help="Task directory path(s), space-separated.",
    )
    parser.add_argument(
        "--output",
        default="expert_scenario_screening_report.md",
        help="Markdown report path",
    )
    parser.add_argument(
        "--json-output",
        default="expert_scenario_screening_report.json",
        help="JSON report path",
    )
    parser.add_argument("--model", default="gpt-5.2-2025-12-11", help="OpenAI model id")
    parser.add_argument(
        "--context-budget",
        type=int,
        default=130000,
        help="Max characters for inlined reference material sent to the model",
    )
    args = parser.parse_args()

    client = OpenAI()
    task_dirs: list[Path] = []
    for part in args.task_dir.split():
        p = Path(part.strip())
        if not part.strip():
            continue
        if p.is_dir():
            task_dirs.append(p)
        else:
            print(f"Warning: {p} is not a directory, skipping")

    if not task_dirs:
        print("No valid task directories found")
        sys.exit(0)

    results: list[dict[str, Any]] = []
    for td in task_dirs:
        print(f"Task: {td.name}")
        try:
            r = screen_expert_scenario(
                td, client, args.model, context_budget=args.context_budget
            )
            v = r.get("overall_verdict", "UNKNOWN")
            emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(v, "❓")
            print(f"  Result: {emoji} {v}")
        except (FileNotFoundError, ValueError) as e:
            r = {"_meta": {"task_name": td.name, "task_dir": str(td)}, "error": str(e)}
            print(f"  Result: ERROR - {e}")
        except Exception as e:
            r = {"_meta": {"task_name": td.name, "task_dir": str(td)}, "error": str(e)}
            print(f"  Result: ERROR - {e}")
        results.append(r)
        print()

    Path(args.output).write_text(generate_markdown_report(results), encoding="utf-8")
    Path(args.json_output).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Reports written to {args.output} and {args.json_output}")


if __name__ == "__main__":
    main()
