#!/usr/bin/env python3
"""
Dataset Screening QC for SciCode Benchmark

Evaluates whether a task's dataset bundle in data/ plus instruction.md is suitable
for conversion into a SciCode-style task.

Primary criteria (determine APPROVE/REJECT):
    - Task type fit: maps cleanly to at least one required task type
    - Scientific coding depth: requires non-trivial scientific reasoning/coding
    - Data adequacy: provided dataset assets appear sufficient for the requested task
    - Reproducibility: can a solver reasonably execute and validate outputs

Additional gates (D1-D6) provide extra clarity but do not directly reject:
    D1. Dataset is publicly accessible without auth (or via documented free-account API)
    D2. Schema is described on the source landing page
    D3. Public leaderboard and prior solutions exist for difficulty calibration
    D4. Dataset published 2020 or later
    D5. instruction.md includes a data dictionary with column semantics
    D6. Result Interpretation tasks have published academic papers analyzing the dataset

When additional gates fail or are uncertain, they trigger NEEDS_REVIEW for human
oversight but do not outright reject the task. Only primary criteria failures
cause rejection.

Soft preference (downgrades APPROVE → NEEDS_REVIEW when violated):
    - Top public solution is >=12 months old (stability / leakage hygiene)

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

## ADDITIONAL GATES (D1–D6) — FOR EXTRA CLARITY

These gates provide additional context and quality signals but do NOT directly cause rejection. When any gate fails or is uncertain, the task moves to NEEDS_REVIEW for human oversight. Only the primary criteria (task type fit, scientific coding depth, data adequacy, reproducibility) determine APPROVE vs REJECT.

Rely on instruction.md, dataset metadata files, README/data dictionary files, dataset URLs, and any leaderboard/citation hints in the supplied context. You do not have web access — when evidence is absent rather than negative, mark `satisfied: null`; only mark `satisfied: false` when there is positive evidence the requirement is violated.

### D1. PUBLIC ACCESSIBILITY
The dataset SHOULD be publicly available without authentication, OR available via a documented free-account API (e.g., Kaggle API with a free account, NCBI/ENA via free token, HuggingFace public datasets). Flag if access requires paid licenses, restricted credentials, institutional approval, application/IRB gates, or a closed-data agreement.

### D2. SCHEMA DESCRIBED ON SOURCE LANDING PAGE
The dataset's source landing page (Kaggle dataset/competition page, Zenodo record, HuggingFace dataset card, journal supplement, etc.) SHOULD describe the schema — column names with types/units/semantics, file layout, etc. Look for: a referenced data dictionary, a schema section in metadata files, or an explicit citation to the landing page in instruction.md asserting that columns are documented there.

### D3. PUBLIC LEADERBOARD + PRIOR SOLUTIONS EXIST
A public leaderboard or comparable benchmark of prior solutions SHOULD exist so task difficulty can be calibrated against what non-frontier methods achieve (Kaggle competition leaderboard, paperswithcode benchmark, OpenML run history, published baselines with reported metrics, etc.).

### D4. DATASET PUBLISHED 2020 OR LATER
Dataset's original publication/release date SHOULD be 2020 or later. Older datasets risk being in pretraining corpora and produce noisier evaluation signal. If unknown, mark `satisfied: null`.

### D5. DATA DICTIONARY + COLUMN SEMANTICS IN instruction.md
instruction.md (specifically its `input_data` / dataset description section, if structured) SHOULD include a data dictionary covering column names, types, units, allowed values, and what each column means semantically. A bare CSV path or a vague "dataset has features and a target" line is NOT sufficient.

### D6. RESULT INTERPRETATION TASKS REQUIRE ANALYTIC LITERATURE
This applies ONLY when the primary or secondary task type is "Result Interpretation". When it does apply, the dataset SHOULD have published academic papers that analyze it — providing ground-truth scientific interpretations to grade against. Look for citations, references in instruction.md, or PDFs in data/ that constitute prior analyses of this dataset. If the task is not Result Interpretation, mark `applicable: false` and `satisfied: true` (vacuously).

---

## SOFT PREFERENCE: TOP-SOLUTION RECENCY

For competitions or benchmarks: PREFER cases where the top public solution is ≥ 12 months old (stability / leakage hygiene). If the top public solution is < 12 months old, do NOT reject — instead push to NEEDS_REVIEW and add a leakage-risk red flag. This is about the age of the BEST PUBLISHED SOLUTION, not the competition close date — solutions can keep being published after a competition closes.

---

## PRIMARY CRITERIA (SCORED 1–5) — THESE DETERMINE APPROVE vs REJECT

These are the main criteria for decision-making. A score <= 2 on any of these (except leakage risk) causes REJECT.

1) Task type fit: maps cleanly to at least one required task type (satisfied: true/false)
2) Scientific coding depth: requires non-trivial scientific reasoning/coding (not simple EDA only) — score <= 2 = REJECT
3) Data adequacy: provided dataset assets appear sufficient for the requested task — score <= 2 = REJECT
4) Reproducibility: can a solver reasonably execute and validate outputs from available data/instructions — score <= 2 = REJECT
5) Leakage risk: chance that public solutions/leaderboards make the task trivial (level: low|medium|high) — "high" triggers NEEDS_REVIEW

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
    "source_platform": "kaggle|huggingface|zenodo|other|unknown",
    "source_url": "URL if found in instruction.md/metadata, else null",
    "publication_date": "YYYY-MM-DD or YYYY or null",
    "published_2020_or_later": true|false|null,
    "is_competition": true|false|null,
    "top_public_solution_date": "YYYY-MM-DD or null",
    "top_solution_12m_or_older": true|false|null,
    "reasoning": "how you inferred this"
  }},
  "hard_requirements": {{
    "_note": "These are ADDITIONAL GATES for context. Failures trigger NEEDS_REVIEW, not REJECT.",
    "public_access": {{
      "satisfied": true|false|null,
      "access_mode": "open|free_account_api|paid|restricted|unknown",
      "reasoning": "..."
    }},
    "schema_documented_on_source": {{
      "satisfied": true|false|null,
      "evidence": "where the schema is documented (e.g., 'Kaggle dataset card column descriptions', 'README.md in data/')",
      "reasoning": "..."
    }},
    "leaderboard_and_priors_exist": {{
      "satisfied": true|false|null,
      "leaderboard_url_or_reference": "URL or citation if any",
      "prior_solutions_evidence": "e.g., 'Kaggle public kernels', 'paperswithcode benchmark', 'baseline reported in instruction.md'",
      "reasoning": "..."
    }},
    "dataset_published_2020_or_later": {{
      "satisfied": true|false|null,
      "reasoning": "..."
    }},
    "data_dictionary_in_instruction": {{
      "satisfied": true|false|null,
      "covers_column_names": true|false,
      "covers_types": true|false,
      "covers_units_or_allowed_values": true|false,
      "covers_semantics": true|false,
      "reasoning": "..."
    }},
    "result_interp_has_analytic_literature": {{
      "applicable": true|false,
      "satisfied": true|false|null,
      "literature_evidence": "list of papers/PDFs/citations or null",
      "reasoning": "..."
    }}
  }},
  "soft_preferences": {{
    "top_solution_12m_or_older": {{
      "applicable": true|false,
      "satisfied": true|false|null,
      "reasoning": "..."
    }}
  }},
  "criteria": {{
    "_note": "PRIMARY CRITERIA - scores <= 2 cause REJECT (except leakage_risk which triggers NEEDS_REVIEW if high)",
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

Primary criteria determine APPROVE vs REJECT. Additional gates (D1-D6) provide context and may trigger NEEDS_REVIEW but do not directly reject.

- REJECT if any PRIMARY criterion fails:
  - Task does not fit any required task type (task_type_fit.satisfied = false)
  - Scientific coding depth score <= 2 (scientific_coding_depth.score <= 2)
  - Data adequacy score <= 2 (data_adequacy.score <= 2)
  - Reproducibility score <= 2 (reproducibility.score <= 2)

- NEEDS_REVIEW if:
  - Any additional gate (D1-D6) is `satisfied: false` or `satisfied: null`
  - Top public solution is < 12 months old (soft preference violated)
  - Leakage risk is "high"
  - Evidence is mixed and one key criterion is uncertain

- APPROVE if:
  - All primary criteria pass (scores >= 3, task type fits)
  - Leakage risk is low or medium
  - All additional gates are satisfied (or at least none are failed)
  - Top public solution is >= 12 months old (or not a competition)

Return JSON only.
"""


# =============================================================================
# SCREENING LOGIC
# =============================================================================

def enforce_rules(result: dict[str, Any]) -> dict[str, Any]:
    """
    Apply deterministic guardrails on top of model output.
    
    Primary criteria (cause REJECT when failed):
        - Task type fit
        - Scientific coding depth (score > 2)
        - Data adequacy (score > 2)
        - Reproducibility (score > 2)
    
    Additional gates D1-D6 (cause NEEDS_REVIEW when failed/uncertain, provide context):
        - D1: Public accessibility
        - D2: Schema documented on source
        - D3: Leaderboard/prior solutions exist
        - D4: Dataset published 2020+
        - D5: Data dictionary in instruction.md
        - D6: Result Interpretation has analytic literature
    """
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

    criteria = result.get("criteria", {}) or {}
    hard = result.get("hard_requirements", {}) or {}
    soft = result.get("soft_preferences", {}) or {}
    recency_info = result.get("dataset_recency", {}) or {}

    rejection_reasons: list[str] = []
    review_reasons: list[str] = []
    additional_gate_notes: list[str] = []

    # ==========================================================================
    # PRIMARY CRITERIA — These determine APPROVE vs REJECT
    # ==========================================================================

    # Task-type fit (primary criterion).
    if inferred_task_fit is False:
        rejection_reasons.append("task does not fit any required SciCode task type")

    # Scientific coding depth (primary criterion).
    sci_depth = criteria.get("scientific_coding_depth", {})
    sci_depth_score = sci_depth.get("score")
    if sci_depth_score is not None and sci_depth_score <= 2:
        rejection_reasons.append(
            f"scientific coding depth is too low (score={sci_depth_score}/5, need >2)"
        )

    # Data adequacy (primary criterion).
    data_adequacy = criteria.get("data_adequacy", {})
    data_adequacy_score = data_adequacy.get("score")
    if data_adequacy_score is not None and data_adequacy_score <= 2:
        rejection_reasons.append(
            f"data adequacy is insufficient (score={data_adequacy_score}/5, need >2)"
        )

    # Reproducibility (primary criterion).
    reproducibility = criteria.get("reproducibility", {})
    reproducibility_score = reproducibility.get("score")
    if reproducibility_score is not None and reproducibility_score <= 2:
        rejection_reasons.append(
            f"reproducibility is too low (score={reproducibility_score}/5, need >2)"
        )

    # ==========================================================================
    # ADDITIONAL GATES (D1-D6) — Provide context, trigger NEEDS_REVIEW if failed
    # ==========================================================================

    # D1: public accessibility.
    d1 = hard.get("public_access", {})
    if d1.get("satisfied") is False:
        additional_gate_notes.append(
            f"[D1] dataset may not be publicly accessible (access_mode={d1.get('access_mode', 'unknown')})"
        )
    elif d1.get("satisfied") is None:
        additional_gate_notes.append("[D1] public accessibility could not be verified")

    # D2: schema documented on source landing page.
    d2 = hard.get("schema_documented_on_source", {})
    if d2.get("satisfied") is False:
        additional_gate_notes.append("[D2] schema may not be documented on the source landing page")
    elif d2.get("satisfied") is None:
        additional_gate_notes.append("[D2] source-page schema documentation could not be verified")

    # D3: leaderboard / prior solutions exist for calibration.
    d3 = hard.get("leaderboard_and_priors_exist", {})
    if d3.get("satisfied") is False:
        additional_gate_notes.append("[D3] no public leaderboard or prior solutions found for difficulty calibration")
    elif d3.get("satisfied") is None:
        additional_gate_notes.append("[D3] existence of public leaderboard / prior solutions could not be verified")

    # D4: dataset published 2020 or later.
    d4 = hard.get("dataset_published_2020_or_later", {})
    pub_2020 = d4.get("satisfied")
    if pub_2020 is None:
        pub_2020 = recency_info.get("published_2020_or_later")
    if pub_2020 is False:
        additional_gate_notes.append("[D4] dataset appears published before 2020")
    elif pub_2020 is None:
        additional_gate_notes.append("[D4] dataset publication date could not be verified")

    # D5: data dictionary present in instruction.md.
    d5 = hard.get("data_dictionary_in_instruction", {})
    if d5.get("satisfied") is False:
        additional_gate_notes.append("[D5] instruction.md lacks a data dictionary with column semantics")
    elif d5.get("satisfied") is None:
        additional_gate_notes.append("[D5] data dictionary completeness in instruction.md could not be verified")

    # D6: Result Interpretation tasks need analytic literature.
    d6 = hard.get("result_interp_has_analytic_literature", {})
    is_result_interp = (
        primary_type == "Result Interpretation"
        or "Result Interpretation" in secondary_types
    )
    d6_applicable = d6.get("applicable")
    if d6_applicable is None:
        d6_applicable = is_result_interp
    if d6_applicable:
        if d6.get("satisfied") is False:
            additional_gate_notes.append(
                "[D6] Result Interpretation task has no published academic papers analyzing the dataset"
            )
        elif d6.get("satisfied") is None:
            additional_gate_notes.append(
                "[D6] analytic literature for Result Interpretation task could not be verified"
            )

    # ==========================================================================
    # SOFT PREFERENCES
    # ==========================================================================

    # Soft preference: top public solution >= 12 months old.
    top_pref = soft.get("top_solution_12m_or_older", {})
    is_competition = recency_info.get("is_competition")
    if top_pref.get("applicable") or is_competition is True:
        if top_pref.get("satisfied") is False:
            review_reasons.append(
                "top public solution appears <12 months old (leakage hygiene preference)"
            )

    # Leakage risk check.
    leakage = criteria.get("leakage_risk", {})
    if leakage.get("level") == "high":
        review_reasons.append("leakage risk is high")

    # ==========================================================================
    # APPLY VERDICT
    # ==========================================================================

    # If any additional gate failed or is uncertain, add to review reasons
    if additional_gate_notes:
        review_reasons.extend(additional_gate_notes)

    # Primary criteria failures → REJECT
    if rejection_reasons:
        result["overall_verdict"] = "REJECT"
        result["reasoning"] = (
            f"REJECTED (primary criteria failed): {'; '.join(rejection_reasons)}. "
            + result.get("reasoning", "")
        )
        if additional_gate_notes:
            result["reasoning"] += f" Additional gate notes: {'; '.join(additional_gate_notes)}."

    # Additional gates or soft preferences trigger NEEDS_REVIEW (only if not already rejected)
    elif review_reasons and result.get("overall_verdict") == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            f"NEEDS_REVIEW (additional gates/preferences need attention): {'; '.join(review_reasons)}. "
            + result.get("reasoning", "")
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
        lines.append(f"- **Source platform:** {recency.get('source_platform', 'unknown')}")
        if recency.get("source_url"):
            lines.append(f"- **Source URL:** {recency.get('source_url')}")
        lines.append(f"- **Publication date:** {recency.get('publication_date')}")
        lines.append(f"- **Competition:** {recency.get('is_competition')}")
        lines.append(f"- **Top public solution date:** {recency.get('top_public_solution_date')}")
        lines.append(f"- **Top solution >=12m old:** {recency.get('top_solution_12m_or_older')}")
        lines.append("")

        lines.append("#### Data Inventory")
        lines.append("")
        lines.append(f"- CSV files: {', '.join(inventory.get('csv_files', [])) or 'none'}")
        lines.append(f"- PDF files: {', '.join(inventory.get('pdf_files', [])) or 'none'}")
        lines.append(f"- Metadata files: {', '.join(inventory.get('metadata_files', [])) or 'none'}")
        lines.append("")

        # Additional gates D1–D6 (provide context, do not directly reject)
        hard = r.get("hard_requirements", {}) or {}
        lines.append("#### Additional Gates (D1-D6)")
        lines.append("")
        lines.append("*These gates provide additional context. Failures trigger NEEDS_REVIEW but do not directly reject.*")
        lines.append("")

        def _mark(val: Any) -> str:
            return {True: "✓", False: "✗", None: "?"}.get(val, "?")

        d1 = hard.get("public_access", {})
        lines.append(
            f"- **D1 Public access:** {_mark(d1.get('satisfied'))} "
            f"(mode: `{d1.get('access_mode', 'unknown')}`)"
        )
        if d1.get("reasoning"):
            lines.append(f"  - {d1['reasoning']}")

        d2 = hard.get("schema_documented_on_source", {})
        lines.append(f"- **D2 Schema on source page:** {_mark(d2.get('satisfied'))}")
        if d2.get("evidence"):
            lines.append(f"  - evidence: {d2['evidence']}")
        if d2.get("reasoning"):
            lines.append(f"  - {d2['reasoning']}")

        d3 = hard.get("leaderboard_and_priors_exist", {})
        lines.append(f"- **D3 Leaderboard + prior solutions:** {_mark(d3.get('satisfied'))}")
        if d3.get("leaderboard_url_or_reference"):
            lines.append(f"  - leaderboard: {d3['leaderboard_url_or_reference']}")
        if d3.get("prior_solutions_evidence"):
            lines.append(f"  - prior solutions: {d3['prior_solutions_evidence']}")
        if d3.get("reasoning"):
            lines.append(f"  - {d3['reasoning']}")

        d4 = hard.get("dataset_published_2020_or_later", {})
        d4_status = d4.get("satisfied", recency.get("published_2020_or_later"))
        lines.append(f"- **D4 Published 2020+:** {_mark(d4_status)}")
        if d4.get("reasoning"):
            lines.append(f"  - {d4['reasoning']}")

        d5 = hard.get("data_dictionary_in_instruction", {})
        lines.append(f"- **D5 Data dictionary in instruction.md:** {_mark(d5.get('satisfied'))}")
        coverage = []
        if d5.get("covers_column_names"): coverage.append("names")
        if d5.get("covers_types"): coverage.append("types")
        if d5.get("covers_units_or_allowed_values"): coverage.append("units/values")
        if d5.get("covers_semantics"): coverage.append("semantics")
        if coverage:
            lines.append(f"  - covers: {', '.join(coverage)}")
        if d5.get("reasoning"):
            lines.append(f"  - {d5['reasoning']}")

        d6 = hard.get("result_interp_has_analytic_literature", {})
        if d6.get("applicable"):
            lines.append(f"- **D6 Result-Interp analytic literature:** {_mark(d6.get('satisfied'))}")
            if d6.get("literature_evidence"):
                lines.append(f"  - evidence: {d6['literature_evidence']}")
            if d6.get("reasoning"):
                lines.append(f"  - {d6['reasoning']}")
        else:
            lines.append("- **D6 Result-Interp analytic literature:** n/a (not a Result Interpretation task)")
        lines.append("")

        # Soft preferences
        soft = r.get("soft_preferences", {}) or {}
        top_pref = soft.get("top_solution_12m_or_older", {})
        if top_pref:
            lines.append("#### Soft Preferences")
            lines.append("")
            applicable = top_pref.get("applicable", recency.get("is_competition") is True)
            if applicable:
                lines.append(
                    f"- **Top public solution >=12m old:** {_mark(top_pref.get('satisfied'))}"
                )
                if top_pref.get("reasoning"):
                    lines.append(f"  - {top_pref['reasoning']}")
            else:
                lines.append("- Top-solution age preference not applicable.")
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

