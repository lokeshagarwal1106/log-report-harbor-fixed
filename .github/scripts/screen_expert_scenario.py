#!/usr/bin/env python3
"""
Expert-designed scenario screening for SciCode benchmark

Expects per task:
  - instruction.md at task root
  - browsing_sources.md at task root — documented real-science grounding / source reasoning
  - data/problem.md — authored scenario statement
  - data/* — reference material (CSV, MD, PDF, JSON, etc.; anything except problem.md at data/ root)

Primary criteria (determine APPROVE/REJECT):
    - Domain fit: must be within SciCode scientific scope
    - Agentic SciCode fit: score > 2 required
    - E1 score: realistic self-authored scenario score > 2
    - E2 score: browsing_sources completeness score > 2
    - E3 score: data grounding/consistency score > 2
    - E4 score: well-understood sub-discipline score > 2

Additional gates (E1-E4 satisfied checks) provide extra context but do not directly reject:
    E1. Realistic, self-authored scenario (not a textbook problem, not a copy-paste of
        a public benchmark; the expert IS the source).
    E2. browsing_sources.md documents: (a) the sub-discipline, (b) the real research
        workflow being emulated, (c) why this problem needs an AI agent (not just a
        clever spreadsheet).
    E3. Data is grounded in plausible physical / biological / chemical reality and
        any invented numbers are internally consistent with the claimed mechanism
        (e.g., a rate constant matches the reaction it describes; units, scales,
        and orders of magnitude all check out).
    E4. The scenario stays inside a well-understood sub-discipline a domain expert
        reviewer can fact-check — no novel inventions / speculative mechanisms /
        unverifiable claims.

When additional gates fail or are uncertain, they trigger NEEDS_REVIEW for human
oversight but do not outright reject the task. Only primary criteria failures
cause rejection.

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

## Domain alignment (SciCode)

Domains: **physics**, **math**, **materials science**, **biology**, **chemistry**, or defensible **interdisciplinary** scientific computing.

---

## Agentic SciCode alignment

Assess whether instruction.md + task-root browsing_sources.md + data/problem.md + reference material under `data/` support a task where a model can plausibly carry out **multi-step scientific coding** with **clear deliverables** and **checkable results** (tests, metrics, plots, numerical tolerances, etc.).

---

## PRIMARY CRITERIA — THESE DETERMINE APPROVE vs REJECT

The following criteria are scored 1-5. A score <= 2 on any of these causes REJECT.

1. **Domain fit**: Must be within SciCode scientific scope (physics, math, materials, biology, chemistry, interdisciplinary)
2. **Agentic SciCode fit**: Score 1-5, must be > 2
3. **E1 score**: Realistic self-authored scenario quality, must be > 2
4. **E2 score**: browsing_sources completeness quality, must be > 2
5. **E3 score**: Data grounding/consistency quality, must be > 2
6. **E4 score**: Well-understood sub-discipline quality, must be > 2

---

## ADDITIONAL GATES (E1–E4) — FOR EXTRA CLARITY

These gates provide additional context and quality signals but do NOT directly cause rejection. When any gate fails or is uncertain, the task moves to NEEDS_REVIEW for human oversight. Only the primary criteria (scores) determine APPROVE vs REJECT.

### E1. REALISTIC SELF-AUTHORED SCENARIO (NOT A TEXTBOOK PROBLEM)
The author IS the source. The scenario should read like a realistic research/engineering situation a practitioner could plausibly face — NOT a textbook exercise, NOT a homework problem, NOT a verbatim copy from a public benchmark, NOT a thinly disguised standard example. Look for: situational framing (a specific lab, instrument, study, hypothesis), realistic noise/messiness, decision points a practitioner would face.

### E2. browsing_sources.md DOCUMENTS SUB-DISCIPLINE + REAL WORKFLOW + AGENT NECESSITY
browsing_sources.md SHOULD explicitly cover all three:
  (a) **Sub-discipline** — the specific scientific sub-field is named (e.g., "single-molecule fluorescence spectroscopy", "homogeneous catalysis kinetics", "DFT for solid-state band-structure", "phylogenetic tree reconstruction"). Vague labels like "physics" or "ML" don't satisfy.
  (b) **Real research workflow being emulated** — names the actual workflow practitioners use (instruments, pipelines, common analysis stages) that the scenario emulates.
  (c) **Why an AI agent is needed** — explicitly justifies why this problem requires an AI agent (multi-step reasoning, code + numerical work + judgment), not just a clever spreadsheet, single SQL query, or off-the-shelf calculator.

### E3. DATA GROUNDED IN PHYSICAL REALITY + INTERNALLY CONSISTENT
All "data" — numbers in problem.md, reference CSVs/tables, parameters in equations — should be:
  (a) **Plausible** for the claimed physical / biological / chemical setting (units, orders of magnitude, dynamic ranges, signs match conventions in the sub-field).
  (b) **Internally consistent** if invented: a rate constant matches the mechanism it describes; equilibrium constants and concentrations agree; reported lifetimes/rates obey k*tau ~ 1; energies and temperatures imply reasonable Boltzmann factors; molecular weights and densities agree with reported volumes; signal-to-noise levels match instrument claims.
Cite at least one specific check you actually performed (e.g., "the Arrhenius pre-factor of 1e13 s^-1 is consistent with the unimolecular dissociation framing").

### E4. WELL-UNDERSTOOD SUB-DISCIPLINE — REVIEWER CAN FACT-CHECK
The scenario SHOULD sit inside a well-understood sub-discipline that a domain-expert reviewer can fact-check against established literature or textbooks. Flag if the task relies on:
  - Novel inventions (a made-up reaction mechanism, a fictional protein family, a hypothetical particle, a speculative material)
  - Frontier/contested topics where no consensus exists
  - Combinations of niches so obscure that no reviewer could verify without original research
Name the sub-discipline and confirm it is mature/well-understood.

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
    "E1_realistic_self_authored": {{
      "satisfied": true|false,
      "score_1_5": 1,
      "looks_like_textbook_problem": true|false,
      "looks_like_known_benchmark": true|false,
      "reasoning": "..."
    }},
    "E2_browsing_sources_complete": {{
      "satisfied": true|false,
      "score_1_5": 1,
      "sub_discipline_named": true|false,
      "sub_discipline_value": "specific sub-field stated, or null",
      "real_research_workflow_described": true|false,
      "ai_agent_necessity_justified": true|false,
      "reasoning": "..."
    }},
    "E3_data_grounded_and_consistent": {{
      "satisfied": true|false,
      "score_1_5": 1,
      "physically_plausible": true|false,
      "internally_consistent": true|false,
      "consistency_checks_performed": ["specific numerical checks you ran in your head"],
      "reasoning": "..."
    }},
    "E4_well_understood_sub_discipline": {{
      "satisfied": true|false,
      "score_1_5": 1,
      "sub_discipline": "named sub-discipline, or null",
      "is_well_understood_factcheckable": true|false,
      "uses_novel_inventions": true|false,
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
  "reasoning": "3-6 sentences; cite problem.md, task-root browsing_sources.md, and reference files where relevant; mention which of E1-E4 drove the verdict"
}}
```

Decision hints:

Primary criteria determine APPROVE vs REJECT. Additional gates (E1-E4 satisfied checks) provide context and may trigger NEEDS_REVIEW but do not directly reject.

- **REJECT** if any PRIMARY criterion fails:
  - Domain does not fit SciCode scientific scope (fits_scicode_scientific_domain = false)
  - Agentic SciCode fit score <= 2
  - E1 score <= 2 (realistic self-authored scenario)
  - E2 score <= 2 (browsing_sources completeness)
  - E3 score <= 2 (data grounding/consistency)
  - E4 score <= 2 (well-understood sub-discipline)

- **NEEDS_REVIEW** if:
  - Any additional gate (E1-E4 satisfied) is `false` or `null`
  - browsing_sources.md is incomplete on (a)/(b)/(c)
  - Numerical consistency could not be fully checked
  - Sub-discipline is uncertain
  - Evidence is mixed

- **APPROVE** if:
  - All primary criteria pass (domain fits, all scores > 2)
  - All additional gates are satisfied (or at least none are failed)

Return JSON only.
"""


def enforce_rules(
    result: dict[str, Any],
    *,
    browsing_sources_text: str,
    problem_text: str,
    reference_count: int,
) -> dict[str, Any]:
    """
    Apply deterministic guardrails on top of model output.
    
    Primary criteria (cause REJECT when failed):
        - Domain fit (must be within SciCode scope)
        - Agentic SciCode fit score > 2
        - E1 score > 2 (realistic self-authored scenario)
        - E2 score > 2 (browsing_sources completeness)
        - E3 score > 2 (data grounding/consistency)
        - E4 score > 2 (well-understood sub-discipline)
    
    Additional gates E1-E4 (cause NEEDS_REVIEW when failed/uncertain, provide context):
        - E1: Realistic self-authored scenario (satisfied check)
        - E2: browsing_sources completeness (satisfied check + sub-checks)
        - E3: Data grounded and consistent (satisfied check + sub-checks)
        - E4: Well-understood sub-discipline (satisfied check + sub-checks)
    """
    if result.get("error"):
        return result

    rejection_reasons: list[str] = []
    review_reasons: list[str] = []
    additional_gate_notes: list[str] = []

    # ==========================================================================
    # STRUCTURAL MINIMUMS
    # ==========================================================================
    if len(problem_text.strip()) < 80:
        rejection_reasons.append("data/problem.md is too short or empty to define a scenario")
    if len(browsing_sources_text.strip()) < 200:
        review_reasons.append("browsing_sources.md is very short; expand sub-discipline / workflow / agent-need reasoning")

    # ==========================================================================
    # PRIMARY CRITERIA — These determine APPROVE vs REJECT
    # ==========================================================================

    # Domain must fit SciCode scope (primary criterion).
    df = result.get("domain_fit") or {}
    if df.get("fits_scicode_scientific_domain") is False:
        rejection_reasons.append("domain does not fit SciCode scientific scope")

    # Agentic fit score (primary criterion).
    ag = result.get("agentic_scicode_fit") or {}
    ag_score = ag.get("score_1_5")
    if isinstance(ag_score, (int, float)) and ag_score <= 2:
        rejection_reasons.append(f"agentic SciCode fit score is too low (score={ag_score}/5, need >2)")

    # E1-E4 SCORES are primary criteria.
    esc = result.get("expert_scenario_checks") or {}

    e1 = esc.get("E1_realistic_self_authored", {})
    e1_score = e1.get("score_1_5")
    if isinstance(e1_score, (int, float)) and e1_score <= 2:
        rejection_reasons.append(f"E1 realistic self-authored scenario score is too low (score={e1_score}/5, need >2)")

    e2 = esc.get("E2_browsing_sources_complete", {})
    e2_score = e2.get("score_1_5")
    if isinstance(e2_score, (int, float)) and e2_score <= 2:
        rejection_reasons.append(f"E2 browsing_sources completeness score is too low (score={e2_score}/5, need >2)")

    e3 = esc.get("E3_data_grounded_and_consistent", {})
    e3_score = e3.get("score_1_5")
    if isinstance(e3_score, (int, float)) and e3_score <= 2:
        rejection_reasons.append(f"E3 data grounding/consistency score is too low (score={e3_score}/5, need >2)")

    e4 = esc.get("E4_well_understood_sub_discipline", {})
    e4_score = e4.get("score_1_5")
    if isinstance(e4_score, (int, float)) and e4_score <= 2:
        rejection_reasons.append(f"E4 well-understood sub-discipline score is too low (score={e4_score}/5, need >2)")

    # ==========================================================================
    # ADDITIONAL GATES (E1-E4 satisfied checks) — Provide context, trigger NEEDS_REVIEW
    # ==========================================================================

    # E1 additional gate checks
    if e1.get("satisfied") is False:
        additional_gate_notes.append("[E1] scenario may not be realistic / looks like a textbook problem")
    elif e1.get("looks_like_textbook_problem") is True or e1.get("looks_like_known_benchmark") is True:
        additional_gate_notes.append("[E1] scenario looks like a textbook or known-benchmark problem")
    elif e1.get("satisfied") is None:
        additional_gate_notes.append("[E1] realistic self-authored scenario could not be confirmed")

    # E2 additional gate checks
    if e2.get("satisfied") is False:
        additional_gate_notes.append("[E2] browsing_sources.md may be incomplete")
    elif e2.get("satisfied") is None:
        additional_gate_notes.append("[E2] browsing_sources completeness could not be confirmed")
    # Sub-checks for E2
    if e2.get("sub_discipline_named") is False:
        additional_gate_notes.append("[E2a] sub-discipline not named in browsing_sources.md")
    if e2.get("real_research_workflow_described") is False:
        additional_gate_notes.append("[E2b] no real research workflow described in browsing_sources.md")
    if e2.get("ai_agent_necessity_justified") is False:
        additional_gate_notes.append("[E2c] browsing_sources.md doesn't justify why an AI agent is needed")

    # E3 additional gate checks
    if e3.get("satisfied") is False:
        additional_gate_notes.append("[E3] data may not be grounded in physical reality or internally consistent")
    elif e3.get("satisfied") is None:
        additional_gate_notes.append("[E3] numerical consistency could not be fully verified")
    # Sub-checks for E3
    if e3.get("physically_plausible") is False:
        additional_gate_notes.append("[E3] data may not be physically plausible for the claimed setting")
    if e3.get("internally_consistent") is False:
        additional_gate_notes.append("[E3] invented numbers may not be internally consistent with the claimed mechanism")

    # E4 additional gate checks
    if e4.get("satisfied") is False:
        additional_gate_notes.append("[E4] scenario may be outside a well-understood, fact-checkable sub-discipline")
    elif e4.get("satisfied") is None:
        additional_gate_notes.append("[E4] fact-checkability could not be confirmed")
    # Sub-checks for E4
    if e4.get("uses_novel_inventions") is True:
        additional_gate_notes.append("[E4] scenario uses novel inventions a reviewer may not be able to fact-check")
    if e4.get("is_well_understood_factcheckable") is False:
        additional_gate_notes.append("[E4] sub-discipline may not be well-understood enough for expert fact-checking")

    # Empty-reference-set advisory.
    if reference_count == 0:
        additional_gate_notes.append(
            "no reference files found under data/ besides problem.md; expert scenarios normally include reference data or docs"
        )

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
            + str(result.get("reasoning", ""))
        )
        if additional_gate_notes:
            result["reasoning"] += f" Additional gate notes: {'; '.join(additional_gate_notes)}."
        return result

    # Additional gates or other issues trigger NEEDS_REVIEW (only if not already rejected)
    if review_reasons and result.get("overall_verdict") == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            f"NEEDS_REVIEW (additional gates/checks need attention): {'; '.join(review_reasons)}. "
            + str(result.get("reasoning", ""))
        )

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
            lines.append("#### Expert scenario checks (E1-E4)")
            lines.append("")
            lines.append("*Scores are primary criteria (<=2 = REJECT). Satisfied checks are additional gates (failures trigger NEEDS_REVIEW).*")
            lines.append("")
            lines.append("| Check | OK? | Score | Notes |")
            lines.append("|-------|-----|-------|-------|")
            labels = [
                ("E1_realistic_self_authored", "E1 Realistic, self-authored (not textbook)"),
                ("E2_browsing_sources_complete", "E2 browsing_sources covers sub-discipline + workflow + agent-need"),
                ("E3_data_grounded_and_consistent", "E3 Data grounded + internally consistent"),
                ("E4_well_understood_sub_discipline", "E4 Well-understood, fact-checkable sub-discipline"),
            ]
            for key, label in labels:
                b = esc.get(key) or {}
                # Per-check notes pull out the most important sub-fields.
                if key == "E1_realistic_self_authored":
                    note = (
                        f"textbook? {_yes_no(b.get('looks_like_textbook_problem'))}, "
                        f"known benchmark? {_yes_no(b.get('looks_like_known_benchmark'))}"
                    )
                elif key == "E2_browsing_sources_complete":
                    sub = b.get("sub_discipline_value") or "—"
                    note = (
                        f"sub-discipline named: {_yes_no(b.get('sub_discipline_named'))} "
                        f"(`{_md_cell(sub, 28)}`), "
                        f"workflow: {_yes_no(b.get('real_research_workflow_described'))}, "
                        f"agent need: {_yes_no(b.get('ai_agent_necessity_justified'))}"
                    )
                elif key == "E3_data_grounded_and_consistent":
                    checks = b.get("consistency_checks_performed") or []
                    chk_str = "; ".join(str(c) for c in checks[:2]) if checks else "—"
                    note = (
                        f"plausible: {_yes_no(b.get('physically_plausible'))}, "
                        f"consistent: {_yes_no(b.get('internally_consistent'))} — "
                        f"{_md_cell(chk_str, 50)}"
                    )
                elif key == "E4_well_understood_sub_discipline":
                    note = (
                        f"sub-discipline: `{_md_cell(b.get('sub_discipline'), 28)}`, "
                        f"factcheckable: {_yes_no(b.get('is_well_understood_factcheckable'))}, "
                        f"novel inventions: {_yes_no(b.get('uses_novel_inventions'))}"
                    )
                else:
                    note = "—"
                lines.append(
                    f"| {label} | {_yes_no(b.get('satisfied'))} | {b.get('score_1_5', '—')} | {note} |"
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
