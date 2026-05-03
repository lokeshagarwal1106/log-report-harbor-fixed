#!/usr/bin/env python3
"""
Dataset Screening QC for SciCode Benchmark

Evaluates whether a task's dataset bundle in data/ plus instruction.md is suitable
for conversion into a SciCode-style task, with explicit task-type and recency checks.

Usage:
    python screen_dataset.py --task-dir tasks/my_task
    python screen_dataset.py --task-dir "tasks/task1 tasks/task2"
"""

import argparse
import csv
import json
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


# =============================================================================
# FILE EXTRACTION HELPERS
# =============================================================================

SUPPORTED_TASK_TYPES = [
    "End-to-end Analysis",
    "Tool Orchestration",
    "Hypothesis Validation",
    "Literature Synthesis",
    "Code Generation",
    "Result Interpretation",
    "Error Diagnosis",
]


def safe_read_text(path: Path, max_chars: int = 20000) -> str:
    """Read a text file safely with truncation."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if len(text) > max_chars:
        return text[:max_chars] + "\n\n[... truncated for length ...]"
    return text


def read_instruction(task_dir: Path) -> str:
    """Read instruction.md from task root."""
    instruction_path = task_dir / "instruction.md"
    if not instruction_path.is_file():
        raise FileNotFoundError(f"No instruction.md found in {task_dir}")
    return safe_read_text(instruction_path, max_chars=30000)


def extract_pdf_text(pdf_path: Path, max_pages: int = 10, max_chars: int = 25000) -> str:
    """Extract text from a PDF with page and length limits."""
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


def extract_csv_preview(csv_path: Path, max_rows: int = 20, max_chars: int = 12000) -> dict[str, Any]:
    """Extract a schema + row preview from CSV without heavy dependencies."""
    preview_rows = []
    columns = []
    row_count_previewed = 0

    with csv_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        columns = reader.fieldnames or []
        for row in reader:
            preview_rows.append({k: row.get(k, "") for k in columns[:40]})
            row_count_previewed += 1
            if row_count_previewed >= max_rows:
                break

    preview_payload = {
        "columns": columns,
        "preview_rows": preview_rows,
        "preview_row_count": row_count_previewed,
    }
    preview_json = json.dumps(preview_payload, ensure_ascii=True)
    if len(preview_json) > max_chars:
        preview_json = preview_json[:max_chars] + "\n[... truncated for length ...]"
    return {
        "file": csv_path.name,
        "size_bytes": csv_path.stat().st_size,
        "preview": preview_json,
    }


def collect_data_context(task_dir: Path, max_total_chars: int = 120000) -> tuple[str, dict[str, Any]]:
    """
    Collect mixed data context from data/:
      - CSV previews
      - PDF excerpts
      - key metadata/docs files if present
    """
    data_dir = task_dir / "data"
    if not data_dir.is_dir():
        raise FileNotFoundError(f"No data/ directory found in {task_dir}")

    csv_files = sorted(data_dir.rglob("*.csv"))
    pdf_files = sorted(data_dir.rglob("*.pdf"))
    metadata_candidates = []
    for rel in [
        "dataset-metadata.json",
        "metadata.json",
        "kaggle_metadata.json",
        "README.md",
        "readme.md",
        "data_dictionary.md",
        "schema.json",
    ]:
        p = data_dir / rel
        if p.is_file():
            metadata_candidates.append(p)

    if not csv_files and not pdf_files and not metadata_candidates:
        raise FileNotFoundError(
            f"No CSV/PDF/metadata files found in {data_dir}; expected Kaggle dataset assets"
        )

    context_parts = []
    total_chars = 0

    def append_part(title: str, content: str) -> None:
        nonlocal total_chars
        if total_chars >= max_total_chars:
            return
        remaining = max_total_chars - total_chars
        block = f"\n{'=' * 60}\n{title}\n{'=' * 60}\n{content}\n"
        if len(block) > remaining:
            block = block[:remaining] + "\n[... omitted due to overall length budget ...]"
        context_parts.append(block)
        total_chars += len(block)

    for meta_path in metadata_candidates:
        append_part(f"METADATA FILE: {meta_path.name}", safe_read_text(meta_path, max_chars=20000))

    for csv_path in csv_files[:15]:
        try:
            csv_info = extract_csv_preview(csv_path)
            append_part(
                f"CSV FILE: {csv_info['file']} ({csv_info['size_bytes']} bytes)",
                csv_info["preview"],
            )
        except Exception as exc:
            append_part(f"CSV FILE: {csv_path.name}", f"[error reading CSV preview: {exc}]")

    if len(csv_files) > 15:
        append_part("CSV FILES OMITTED", f"[... {len(csv_files) - 15} additional CSV files not shown ...]")

    for pdf_path in pdf_files[:5]:
        try:
            append_part(f"PDF FILE: {pdf_path.name}", extract_pdf_text(pdf_path))
        except Exception as exc:
            append_part(f"PDF FILE: {pdf_path.name}", f"[error reading PDF: {exc}]")

    if len(pdf_files) > 5:
        append_part("PDF FILES OMITTED", f"[... {len(pdf_files) - 5} additional PDFs not shown ...]")

    inventory = {
        "csv_files": [p.name for p in csv_files],
        "pdf_files": [p.name for p in pdf_files],
        "metadata_files": [p.name for p in metadata_candidates],
    }
    return "\n".join(context_parts), inventory


# =============================================================================
# SCREENING PROMPT
# =============================================================================

SCREENING_PROMPT = """You are helping curate tasks for the SciCode benchmark, which evaluates language models on realistic scientific programming problems.

You will be given:
1) The user-provided task instruction.md
2) Dataset artifacts from data/ (CSVs, PDFs, metadata files)

Your job is to decide whether this task package is suitable for a SciCode task.

## TASK: {task_name}

## instruction.md
{instruction_text}

## data/ context
{dataset_context}

---

## REQUIRED TASK TYPE CLASSIFICATION

The task MUST fit at least one of these types:
- End-to-end Analysis
- Tool Orchestration
- Hypothesis Validation
- Literature Synthesis
- Code Generation
- Result Interpretation
- Error Diagnosis

Use these exact labels in your output.

---

## DATASET RECENCY + LEAKAGE RULE

The dataset should satisfy:
1) Published in 2020 or later (hard requirement)
2) If it is a Kaggle competition, prefer competitions closed >= 12 months ago to reduce public-solution leakage risk

Interpretation:
- If publication year is clearly < 2020 => REJECT
- If publication date cannot be established => NEEDS_REVIEW
- If competition closed recently (< 12 months) => add a leakage-risk red flag and generally NEEDS_REVIEW unless strong mitigation is present

---

## EVALUATION CRITERIA

Assess:
1) Task type fit: maps cleanly to at least one required task type
2) Scientific coding depth: requires non-trivial scientific reasoning/coding (not simple EDA only)
3) Data adequacy: provided dataset assets appear sufficient for the requested task
4) Reproducibility: can a solver reasonably execute and validate outputs from available data/instructions
5) Leakage risk: chance that public solutions/leaderboards make the task trivial

---

## OUTPUT FORMAT (JSON ONLY)

```json
{{
  "task_name": "{task_name}",
  "task_type_classification": {{
    "primary_type": "one exact label from allowed list",
    "secondary_types": ["zero or more exact labels"],
    "fits_required_type": true,
    "reasoning": "short explanation"
  }},
  "dataset_recency": {{
    "dataset_name": "best inferred name",
    "source_platform": "kaggle|other|unknown",
    "publication_date": "YYYY-MM-DD or YYYY or null",
    "published_2020_or_later": true|false|null,
    "is_competition": true|false|null,
    "competition_close_date": "YYYY-MM-DD or null",
    "closed_12m_or_more": true|false|null,
    "reasoning": "how you inferred this"
  }},
  "criteria": {{
    "task_type_fit": {{"satisfied": true|false, "score": 1-5, "reasoning": "..."}},
    "scientific_coding_depth": {{"satisfied": true|false, "score": 1-5, "reasoning": "..."}},
    "data_adequacy": {{"satisfied": true|false, "score": 1-5, "reasoning": "..."}},
    "reproducibility": {{"satisfied": true|false, "score": 1-5, "reasoning": "..."}},
    "leakage_risk": {{"level": "low|medium|high", "reasoning": "..."}}
  }},
  "red_flags": [
    "list concrete concerns; empty array if none"
  ],
  "overall_verdict": "APPROVE|REJECT|NEEDS_REVIEW",
  "confidence": 0.0-1.0,
  "reasoning": "2-4 sentence final justification",
  "if_approved": {{
    "suggested_task_name": "snake_case_name",
    "suggested_steps": ["step 1", "step 2", "step 3"],
    "implementation_notes": "notes for task author"
  }}
}}
```

---

## DECISION RULES

- REJECT if:
  - task does not fit any required task type, OR
  - dataset publication is clearly before 2020, OR
  - scientific coding depth is weak (score <= 2), OR
  - data adequacy is poor (score <= 2)
- NEEDS_REVIEW if:
  - publication date is unknown/ambiguous, OR
  - competition appears closed < 12 months, OR
  - evidence is mixed and one key criterion is uncertain
- APPROVE if:
  - fits at least one required task type,
  - publication is 2020+,
  - key criteria scores are >= 3,
  - leakage risk is low or mitigated

Return JSON only.
"""


# =============================================================================
# SCREENING LOGIC
# =============================================================================

def enforce_rules(result: dict[str, Any]) -> dict[str, Any]:
    """Apply deterministic guardrails on top of model output."""
    type_info = result.get("task_type_classification", {})
    primary_type = type_info.get("primary_type")
    secondary_types = type_info.get("secondary_types") or []
    if not isinstance(secondary_types, list):
        secondary_types = []
    valid_primary = primary_type in SUPPORTED_TASK_TYPES
    valid_secondary = all(t in SUPPORTED_TASK_TYPES for t in secondary_types)
    inferred_task_fit = bool(valid_primary or valid_secondary)

    # Normalize/repair task-type fields if model output is inconsistent.
    if type_info.get("fits_required_type") != inferred_task_fit:
        type_info["fits_required_type"] = inferred_task_fit
        if type_info.get("reasoning"):
            type_info["reasoning"] += " (normalized by deterministic validation)"
        else:
            type_info["reasoning"] = "Normalized by deterministic validation of task type labels."
    result["task_type_classification"] = type_info

    task_fit = inferred_task_fit
    recency = result.get("dataset_recency", {}).get("published_2020_or_later")
    leak_recent = result.get("dataset_recency", {}).get("closed_12m_or_more")
    is_comp = result.get("dataset_recency", {}).get("is_competition")

    # Must map to required type.
    if task_fit is False:
        result["overall_verdict"] = "REJECT"
        result["reasoning"] = (
            "REJECTED: Task does not fit any required SciCode task type. "
            + result.get("reasoning", "")
        )

    # Hard requirement: published in 2020 or later.
    if recency is False:
        result["overall_verdict"] = "REJECT"
        result["reasoning"] = (
            "REJECTED: Dataset appears published before 2020, violating recency policy. "
            + result.get("reasoning", "")
        )

    # If unknown recency, force review.
    if recency is None and result.get("overall_verdict") == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            "NEEDS_REVIEW: Dataset publication date could not be verified. "
            + result.get("reasoning", "")
        )

    # Leakage preference for competitions newer than 12 months.
    if is_comp is True and leak_recent is False and result.get("overall_verdict") == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            "NEEDS_REVIEW: Competition seems closed less than 12 months ago; "
            "check leakage-risk mitigations. " + result.get("reasoning", "")
        )

    return result


def screen_task_dataset(task_dir: Path, client: OpenAI, model: str) -> dict[str, Any]:
    """Screen dataset + instructions for one task directory."""
    task_name = task_dir.name
    print(f"  Collecting instruction + dataset context for {task_name}...")
    instruction_text = read_instruction(task_dir)
    dataset_context, inventory = collect_data_context(task_dir)

    prompt = SCREENING_PROMPT.format(
        task_name=task_name,
        instruction_text=instruction_text,
        dataset_context=dataset_context,
    )

    print(f"  Sending context to {model} for evaluation...")
    response = client.chat.completions.create(
        model=model,
        max_completion_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )
    response_text = response.choices[0].message.content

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
            "raw_response": response_text[:3000],
        }

    result["_meta"] = {
        "task_name": task_name,
        "task_dir": str(task_dir),
        "inventory": inventory,
        "model_used": model,
    }

    if not result.get("error"):
        result = enforce_rules(result)
    return result


# =============================================================================
# REPORT GENERATION
# =============================================================================

def generate_markdown_report(results: list[dict[str, Any]]) -> str:
    """Generate a markdown report from dataset screening results."""
    lines = [
        "# Dataset Screening Report",
        "",
        "> Automated screening for SciCode dataset-based task suitability",
        "",
        "## Summary",
        "",
        "| Task | Primary Type | Recency | Verdict | Leakage Risk |",
        "|------|--------------|---------|---------|--------------|",
    ]

    for r in results:
        meta = r.get("_meta", {})
        task_name = meta.get("task_name", "unknown")
        if r.get("error"):
            lines.append(f"| `{task_name}` | - | - | ❌ ERROR | - |")
            continue

        task_type = r.get("task_type_classification", {}).get("primary_type", "?")
        recency_ok = r.get("dataset_recency", {}).get("published_2020_or_later")
        recency_text = {True: ">=2020", False: "<2020", None: "unknown"}.get(recency_ok, "unknown")
        verdict = r.get("overall_verdict", "?")
        verdict_emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(verdict, "❓")
        leakage = r.get("criteria", {}).get("leakage_risk", {}).get("level", "?")
        lines.append(f"| `{task_name}` | {task_type} | {recency_text} | {verdict_emoji} {verdict} | {leakage} |")

    lines.extend(["", "## Detailed Results", ""])

    for r in results:
        meta = r.get("_meta", {})
        task_name = meta.get("task_name", "unknown")
        inventory = meta.get("inventory", {})

        if r.get("error"):
            lines.append(f"### ❌ `{task_name}`")
            lines.append("")
            lines.append(f"**Error:** {r['error']}")
            if r.get("raw_response"):
                lines.append("")
                lines.append("<details>")
                lines.append("<summary>Raw response</summary>")
                lines.append("")
                lines.append("```")
                lines.append(r["raw_response"])
                lines.append("```")
                lines.append("</details>")
            lines.append("")
            continue

        verdict = r.get("overall_verdict", "UNKNOWN")
        verdict_emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(verdict, "❓")
        type_info = r.get("task_type_classification", {})
        recency = r.get("dataset_recency", {})

        lines.append(f"### {verdict_emoji} `{task_name}`")
        lines.append("")
        lines.append(f"- **Primary type:** {type_info.get('primary_type', 'unknown')}")
        lines.append(f"- **Secondary types:** {', '.join(type_info.get('secondary_types', [])) or 'none'}")
        lines.append(f"- **Fits required type:** {type_info.get('fits_required_type')}")
        lines.append(f"- **Publication date:** {recency.get('publication_date')}")
        lines.append(f"- **Published 2020+:** {recency.get('published_2020_or_later')}")
        lines.append(f"- **Competition:** {recency.get('is_competition')}")
        lines.append(f"- **Closed >=12m:** {recency.get('closed_12m_or_more')}")
        lines.append("")

        lines.append("#### Data Inventory")
        lines.append("")
        lines.append(f"- CSV files: {', '.join(inventory.get('csv_files', [])) or 'none'}")
        lines.append(f"- PDF files: {', '.join(inventory.get('pdf_files', [])) or 'none'}")
        lines.append(f"- Metadata files: {', '.join(inventory.get('metadata_files', [])) or 'none'}")
        lines.append("")

        lines.append("#### Criteria")
        lines.append("")
        criteria = r.get("criteria", {})
        for key, label in [
            ("task_type_fit", "Task Type Fit"),
            ("scientific_coding_depth", "Scientific Coding Depth"),
            ("data_adequacy", "Data Adequacy"),
            ("reproducibility", "Reproducibility"),
        ]:
            crit = criteria.get(key, {})
            lines.append(f"- **{label}:** {crit.get('score', '?')}/5 ({crit.get('satisfied')})")
            if crit.get("reasoning"):
                lines.append(f"  - {crit.get('reasoning')}")
        leak = criteria.get("leakage_risk", {})
        lines.append(f"- **Leakage risk:** {leak.get('level', '?')} ({leak.get('reasoning', 'N/A')})")
        lines.append("")

        red_flags = r.get("red_flags", [])
        if red_flags:
            lines.append("#### Red Flags")
            lines.append("")
            for flag in red_flags:
                lines.append(f"- {flag}")
            lines.append("")

        lines.append("#### Verdict Reasoning")
        lines.append("")
        lines.append(r.get("reasoning", "N/A"))
        lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines)


# =============================================================================
# MAIN
# =============================================================================

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Screen dataset-based SciCode task suitability from data/ + instruction.md"
    )
    parser.add_argument(
        "--task-dir",
        required=True,
        help="Task directory path(s), space-separated. Each should contain instruction.md and data/.",
    )
    parser.add_argument(
        "--output",
        default="dataset_screening_report.md",
        help="Output markdown report file",
    )
    parser.add_argument(
        "--json-output",
        default="dataset_screening_report.json",
        help="Output JSON file with raw results",
    )
    parser.add_argument(
        "--model",
        default="gpt-5.2-2025-12-11",
        help="OpenAI model to use",
    )
    args = parser.parse_args()

    client = OpenAI()

    task_dirs = []
    for path_str in args.task_dir.split():
        candidate = Path(path_str.strip())
        if not path_str.strip():
            continue
        if candidate.is_dir():
            task_dirs.append(candidate)
        else:
            print(f"Warning: {candidate} is not a directory, skipping")

    if not task_dirs:
        print("No valid task directories found to screen")
        sys.exit(0)

    print(f"Screening dataset suitability for {len(task_dirs)} task(s)...")
    print()
    results = []

    for task_dir in task_dirs:
        print(f"Task: {task_dir.name}")
        try:
            result = screen_task_dataset(task_dir, client, args.model)
            verdict = result.get("overall_verdict", "UNKNOWN")
            emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(verdict, "❓")
            print(f"  Result: {emoji} {verdict}")
        except FileNotFoundError as exc:
            result = {
                "_meta": {"task_name": task_dir.name, "task_dir": str(task_dir), "inventory": {}},
                "error": str(exc),
            }
            print(f"  Result: ❌ ERROR - {exc}")
        except Exception as exc:
            result = {
                "_meta": {"task_name": task_dir.name, "task_dir": str(task_dir), "inventory": {}},
                "error": str(exc),
            }
            print(f"  Result: ❌ ERROR - {exc}")
        results.append(result)
        print()

    markdown_report = generate_markdown_report(results)
    Path(args.output).write_text(markdown_report, encoding="utf-8")
    Path(args.json_output).write_text(json.dumps(results, indent=2), encoding="utf-8")

    print(f"Reports written to {args.output} and {args.json_output}")


if __name__ == "__main__":
    main()

