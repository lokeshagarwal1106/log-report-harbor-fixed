#!/usr/bin/env python3
"""
Paper Screening QC for SciCode Benchmark

Evaluates whether the literature (PDFs) in a task's data/ folder is suitable
for conversion into a SciCode task. All PDFs in data/ are combined into one
literature body and screened together as a single unit. One paper in the bundle
is treated as the PRIMARY paper (the source of the novel method); the rest are
supporting references.

Hard requirements enforced (all must hold for APPROVE):
    R1. Primary paper published after August 31, 2025
    R2. Primary paper contributes a novel computational method/process
    R3. Implementable in clean Python (or R for bioinformatics/data science)
    R4. Well-defined inputs and outputs
    R5. Not a survey, review, meta-analysis, pure theory, or "train a bigger NN" result

Usage:
    python screen_paper.py --task-dir tasks/my_task
    python screen_paper.py --task-dir "tasks/task1 tasks/task2"
"""

import argparse
import base64
import json
import sys
from pathlib import Path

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
# PDF EXTRACTION
# =============================================================================

def extract_pdf_metadata(pdf_path: Path) -> dict:
    """Extract metadata from PDF (title, authors, etc.)."""
    doc = fitz.open(pdf_path)
    metadata = dict(doc.metadata) if doc.metadata else {}
    metadata["page_count"] = len(doc)
    doc.close()
    return metadata


def _render_page_png_b64(page, dpi: int = 150) -> str:
    """Render a PDF page to base64-encoded PNG bytes for OpenAI vision input.
    Explicit RGB + alpha=False + annots=False keeps the bitmap deterministic
    across pymupdf patch versions and ignores reader annotations (highlights,
    comments) that aren't part of the paper's authored content."""
    zoom = dpi / 72.0
    pix = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom),
        colorspace=fitz.csRGB,
        alpha=False,
        annots=False,
    )
    return base64.b64encode(pix.tobytes("png")).decode("ascii")


def extract_pdf_parts(pdf_path: Path, max_pages: int = 25,
                       include_images: bool = True, dpi: int = 150) -> list[dict]:
    """Per-page text (always) + rendered page image (when include_images).
    Image rendering is skipped on the cheap text-only pass."""
    doc = fitz.open(pdf_path)
    n_total = len(doc)
    n_shown = min(n_total, max_pages)
    parts: list[dict] = [{
        "type": "text",
        "text": f"\n{'=' * 60}\nPAPER: {pdf_path.name} ({n_total} pages, showing first {n_shown})\n{'=' * 60}\n",
    }]
    for i, page in enumerate(doc):
        if i >= max_pages:
            parts.append({"type": "text",
                          "text": f"\n[... {n_total - max_pages} additional pages not shown ...]\n"})
            break
        parts.append({"type": "text",
                      "text": f"\n--- {pdf_path.name} PAGE {i + 1} (extracted text) ---\n{page.get_text()}\n"})
        if include_images:
            parts.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{_render_page_png_b64(page, dpi=dpi)}",
                    "detail": "high",
                },
            })
    doc.close()
    return parts


def extract_task_literature_parts(task_dir: Path, include_images: bool = True) -> tuple[list[dict], list[dict]]:
    """Build chat message content parts for all PDFs in data/."""
    data_dir = task_dir / "data"
    if not data_dir.is_dir():
        raise FileNotFoundError(f"No data/ directory found in {task_dir}")
    pdf_files = sorted(data_dir.glob("*.pdf"))
    if not pdf_files:
        raise FileNotFoundError(f"No PDF files found in {data_dir}")
    all_parts: list[dict] = []
    all_metadata: list[dict] = []
    for pdf_path in pdf_files:
        metadata = extract_pdf_metadata(pdf_path)
        all_metadata.append({"file": pdf_path.name, **metadata})
        all_parts.extend(extract_pdf_parts(pdf_path, include_images=include_images))
    return all_parts, all_metadata


# =============================================================================
# SCREENING PROMPT
# =============================================================================

SCREENING_PROMPT = '''You are helping curate tasks for the SciCode benchmark, which evaluates language models on realistic scientific programming problems across physics, math, materials science, biology, chemistry, bioinformatics, and data science. SciCode tasks are derived from real research problems, focus on numerical methods, simulation of systems, and scientific calculation, and are intended to be challenging even for current frontier models.

You will be given the combined literature (one or more research papers) for a proposed task. ONE paper is the PRIMARY paper — the source of the novel method this task is built on. Other papers (if any) are supporting/background references and are not subject to the publication-date cutoff. Identify the primary paper yourself: it is typically the paper that introduces the specific novel method being implemented (often the longest, most central, or most recent of the bundle). Your job is to decide whether this literature is suitable for conversion into a SciCode-style coding task.

## TASK: {task_name}

## THE LITERATURE

{pdf_content}

---

## HARD REQUIREMENTS (ALL MUST HOLD)

### R1. PRIMARY PAPER PUBLISHED AFTER AUGUST 31, 2025
The PRIMARY paper MUST have been FIRST published (or FIRST posted as a preprint) AFTER August 31, 2025. Use the ORIGINAL publication/submission date, NOT revision dates. For arXiv papers, the ID format YYMM.NNNNN encodes the original submission month (e.g., 2509.xxxxx = September 2025, 2510.xxxxx = October 2025) — use this as the definitive date even if the paper has later revisions (v2, v3, etc.). For journal papers, use the first online/received date. If the primary paper's original publication date is on or before August 31, 2025, REJECT immediately. Supporting/reference papers are NOT subject to this cutoff.

### R2. NOVEL COMPUTATIONAL METHOD / PROCESS
The primary paper MUST contribute a NOVEL computational method or process applicable to the task type (e.g., a new algorithm, a new numerical scheme, a new simulation procedure, a new pipeline, a new estimator). Pure applications of off-the-shelf methods, replications, or incremental tweaks of well-known methods do NOT qualify. The novelty test is operationalized by the BLIND IMPLEMENTATION TEST below.

### R3. IMPLEMENTABLE IN CLEAN PYTHON (OR R FOR BIOINFORMATICS / DATA SCIENCE)
The method MUST be implementable in clean, standard Python using common scientific libraries (numpy, scipy, pandas, scikit-learn, etc.). For Bioinformatics or Data Science tasks specifically, clean R is also acceptable. Reject if the method fundamentally requires:
- Specialized non-Python/non-R languages (C++/CUDA kernels, Julia, MATLAB-only toolboxes, Fortran)
- Specialized hardware (GPUs at scale, quantum hardware, custom ASICs, wet-lab instruments)
- Proprietary closed-source software/libraries with no open equivalent

### R4. WELL-DEFINED INPUTS AND OUTPUTS
The method MUST have clearly defined inputs (data types, shapes, units, domain) and outputs (return types, shapes, semantics) such that deterministic test cases can be written. Reject if inputs/outputs are vague, undefined, or only loosely described in prose without enough specification to write a function signature.

### R5. NOT AN EXCLUDED PAPER TYPE
The primary paper MUST NOT be any of the following — REJECT if it is:
- A SURVEY paper
- A REVIEW article
- A META-ANALYSIS
- PURE THEORY with no implementable computational procedure (e.g., proofs, conjectures, frameworks without algorithms)
- A "train a bigger neural net" / scale-up result whose contribution is primarily empirical model size, training data, compute, or hyperparameter tuning (rather than a novel algorithm/process)

---

## QUALITY CRITERIA (SCORED 1–5)

### Q1. CONCRETE COMPUTATIONAL PROBLEM
The literature (taken together) describes a concrete computational or numerical problem that can realistically be implemented and tested with deterministic or domain-specific test cases.

### Q2. NON-TRIVIAL COMPLEXITY
Solving it should require multiple steps of scientific reasoning and coding (e.g., designing or applying numerical methods, simulations, or scientific calculations), not just a short formula plug-in or textbook exercise.

### Q3. CORE ALGORITHM SPECIFIED
The literature should describe the core algorithm or method clearly enough that its key steps can be implemented. It does NOT need to be 100% self-contained — task authors will add background context and fill in standard details. Focus on whether the papers specify:
- The main algorithmic steps or mathematical procedure
- Key equations or formulas
- What makes this method distinct

External datasets, evaluation benchmarks, or missing implementation details are NOT blockers — only reject if the core method itself is too vague to implement.

---

## BLIND IMPLEMENTATION TEST (CRITICAL FOR R2)

Before carefully analyzing the literature, attempt to implement the primary paper's SPECIFIC NOVEL CONTRIBUTION from your existing knowledge alone. This tests whether the paper introduces something genuinely new.

IMPORTANT DISTINCTION:
- Knowing a GENERAL technique category (e.g., "iterative solvers", "variational inference", "finite element methods") does NOT count as being able to implement the paper.
- The test is whether you could reproduce the paper's SPECIFIC scientific contribution — the particular novelty, unique formulation, or key insight that distinguishes this work from prior art and makes it publishable.

<blind_implementation_attempt>
Based only on the titles and general topics, try to implement the paper's SPECIFIC NOVEL CONTRIBUTION (not just a generic version of the technique category). Be honest about what you actually know vs. what you'd be guessing.

Ask yourself: "Could I reproduce the KEY RESULT of this paper without reading it?" Not just "Do I know the general area?"

If you can only write generic/standard code that doesn't capture the paper's novelty, that counts as FAILURE (which is good — it means the paper is novel).
</blind_implementation_attempt>

---

## YOUR EVALUATION

Provide your assessment in the following JSON format:

```json
{{
  "task_name": "{task_name}",
  "papers": [
    {{
      "title": "extracted or inferred title",
      "file": "filename.pdf",
      "is_primary": true|false,
      "publication_date": "YYYY-MM-DD or best estimate, null if unknown",
      "published_after_aug_2025": true|false
    }}
  ],
  "literature_info": {{
    "domain": "physics|math|materials|biology|chemistry|bioinformatics|data_science|other",
    "primary_paper_file": "filename.pdf",
    "primary_paper_after_aug_2025": true|false,
    "summary": "2-3 sentence summary of what the combined literature describes"
  }},

  "blind_implementation": {{
    "attempted": true,
    "could_implement": true|false,
    "code_or_pseudocode": "what you wrote in the blind attempt",
    "confidence": 0.0-1.0,
    "explanation": "why you could or couldn't implement this"
  }},

  "hard_requirements": {{
    "primary_after_aug_2025": {{
      "satisfied": true|false,
      "reasoning": "..."
    }},
    "novel_computational_method": {{
      "satisfied": true|false,
      "reasoning": "..."
    }},
    "language_implementable": {{
      "satisfied": true|false,
      "language": "python|r",
      "reasoning": "why python (or r for bioinformatics/data science) is sufficient, or why not"
    }},
    "well_defined_io": {{
      "satisfied": true|false,
      "inputs": "brief description of inputs the method consumes",
      "outputs": "brief description of outputs the method produces",
      "reasoning": "..."
    }},
    "not_excluded_type": {{
      "satisfied": true|false,
      "paper_type": "research|survey|review|meta_analysis|pure_theory|scale_up_nn|other",
      "reasoning": "..."
    }}
  }},

  "criteria": {{
    "concrete_computational": {{
      "satisfied": true|false,
      "score": 1-5,
      "reasoning": "..."
    }},
    "nontrivial_complexity": {{
      "satisfied": true|false,
      "score": 1-5,
      "estimated_steps": 3-8,
      "reasoning": "..."
    }},
    "core_algorithm_specified": {{
      "satisfied": true|false,
      "score": 1-5,
      "has_equations": true|false,
      "has_algorithm": true|false,
      "reasoning": "..."
    }}
  }},

  "red_flags": [
    "list any concerns (requires special hardware, proprietary data, etc.)"
  ],

  "overall_verdict": "APPROVE|REJECT|NEEDS_REVIEW",
  "confidence": 0.0-1.0,
  "reasoning": "2-3 sentence justification for the verdict",

  "if_approved": {{
    "suggested_task_name": "snake_case_name",
    "suggested_domain": "physics|math|materials|biology|chemistry|bioinformatics|data_science",
    "suggested_steps": ["step 1 description", "step 2 description", "..."],
    "implementation_notes": "any helpful notes for the task author"
  }}
}}
```

## DECISION RULES

- **REJECT** if ANY of:
  - Primary paper published on or before August 31, 2025 (R1 fails)
  - Blind implementation reproduced the primary paper's SPECIFIC NOVEL CONTRIBUTION with high confidence (>0.85) (R2 fails)
  - Method cannot be cleanly implemented in Python (or R for bioinformatics/data science) (R3 fails)
  - Inputs/outputs not well-defined enough to write deterministic test cases (R4 fails)
  - Primary paper is a survey, review, meta-analysis, pure theory, or "train a bigger NN" scale-up result (R5 fails)
  - Any quality criterion (Q1–Q3) scores 1–2
  - Major red flags
- **NEEDS_REVIEW** if: blind implementation partially captured the novel contribution (confidence 0.6–0.85), OR primary paper publication date is unclear, OR any hard requirement is borderline but recoverable
- **APPROVE** if: all R1–R5 satisfied, AND all Q1–Q3 score 3+, AND blind implementation failed to capture the specific novelty (confidence <0.6), AND no major red flags

IMPORTANT: The blind test measures whether the SPECIFIC NOVEL CONTRIBUTION is already known — NOT whether the general technique category is familiar. Writing generic beam search / gradient descent / MCMC code that doesn't capture the paper's unique insight should be scored as confidence <0.3 (failed blind test = paper is novel = good).
'''


# =============================================================================
# SCREENING LOGIC
# =============================================================================

def screen_task_literature(task_dir: Path, client: OpenAI, model: str) -> dict:
    """
    Screen all PDFs in a task's data/ folder as combined literature.
    
    Args:
        task_dir: Path to task directory containing data/*.pdf
        client: OpenAI client
        model: Model to use for screening
    
    Returns:
        Screening result dictionary for the task
    """
    task_name = task_dir.name

    # Pass 1: cheap text-only.
    print(f"  Pass 1 (text-only) on {task_dir}/data/…")
    text_parts, pdf_metadata = extract_task_literature_parts(task_dir, include_images=False)
    text_result = _call_screener(client, model, task_name, text_parts)
    text_result = _apply_hard_requirements_safety_net(text_result, pdf_metadata)

    # Pass 2 only when text-only result is uncertain AND vision can reasonably help.
    promote, reason = _should_promote_to_vision(text_result)
    total_pages = sum(m.get("page_count", 0) for m in pdf_metadata)
    pdf_names = [m["file"] for m in pdf_metadata]
    base_meta = {
        "task_name": task_name,
        "task_dir": str(task_dir),
        "pdf_files": pdf_names,
        "total_pages": total_pages,
        "model_used": model,
    }

    if not promote:
        print(f"  Pass 2 skipped: {reason}")
        text_result["_meta"] = {**base_meta, "passes": ["text"], "vision_skipped_reason": reason}
        return text_result

    print(f"  Pass 2 (vision): {reason}")
    vision_parts, _ = extract_task_literature_parts(task_dir, include_images=True)
    vision_result = _call_screener(client, model, task_name, vision_parts)
    vision_result = _apply_hard_requirements_safety_net(vision_result, pdf_metadata)
    vision_result["_meta"] = {
        **base_meta,
        "passes": ["text", "vision"],
        "vision_triggered_because": reason,
        "text_pass_verdict": text_result.get("overall_verdict"),
        "image_count": sum(1 for p in vision_parts if p.get("type") == "image_url"),
    }
    return vision_result


def _call_screener(client: OpenAI, model: str, task_name: str, pdf_parts: list[dict]) -> dict:
    """Single LLM round trip: assemble the message, call, parse JSON. No safety-net."""
    # Split SCREENING_PROMPT at {pdf_content} so we can interleave text + images.
    # .replace() not .format() — the footer has literal { } in JSON examples.
    prompt_header, prompt_footer = SCREENING_PROMPT.split("{pdf_content}", 1)
    prompt_header = prompt_header.replace("{task_name}", task_name)

    content_parts: list[dict] = [{"type": "text", "text": prompt_header}]
    content_parts.extend(pdf_parts)
    content_parts.append({"type": "text", "text": prompt_footer})

    response = client.chat.completions.create(
        model=model,
        max_completion_tokens=4096,
        messages=[{"role": "user", "content": content_parts}],
        response_format={"type": "json_object"},
        temperature=0,
    )
    response_text = response.choices[0].message.content

    try:
        start = response_text.find("{")
        end = response_text.rfind("}") + 1
        if start >= 0 and end > start:
            return json.loads(response_text[start:end])
        raise ValueError("No JSON found in response")
    except (json.JSONDecodeError, ValueError) as e:
        return {"error": f"Failed to parse response: {e}", "raw_response": response_text[:2000]}


def _resolve_primary_paper(papers: list[dict], pdf_metadata: list[dict]) -> dict | None:
    """Deterministic primary-paper picker.

    1. If exactly one paper is marked is_primary → that paper.
    2. Else tie-break among primaries (or all papers if none marked):
       longest by page_count first, alphabetical by file as final tiebreaker.
       This makes the verdict independent of LLM-supplied papers[] order.
    """
    if not papers:
        return None
    primaries = [p for p in papers if p.get("is_primary")]
    candidates = primaries if primaries else papers
    if len(candidates) == 1:
        return candidates[0]

    def sort_key(p: dict) -> tuple[int, str]:
        file = p.get("file") or ""
        meta = next((m for m in pdf_metadata if m.get("file") == file), {})
        pages = meta.get("page_count") or 0
        return (-pages, file)  # most pages first, then alphabetical

    return sorted(candidates, key=sort_key)[0]


def _apply_hard_requirements_safety_net(result: dict, pdf_metadata: list[dict]) -> dict:
    """Promote model verdict to REJECT if any hard requirement is explicitly false."""
    if "error" in result:
        return result
    lit_info = result.get("literature_info", {})
    hard = result.get("hard_requirements", {})
    papers = result.get("papers", []) or []

    if len(papers) == 1:
        papers[0].setdefault("is_primary", True)
        lit_info.setdefault("primary_paper_file", papers[0].get("file"))

    rejection_reasons = []

    # R1: primary paper published after Aug 31, 2025 — fall back through sources.
    primary_after_aug = lit_info.get("primary_paper_after_aug_2025")
    if primary_after_aug is None:
        primary_after_aug = hard.get("primary_after_aug_2025", {}).get("satisfied")
    if primary_after_aug is None:
        primary_paper = _resolve_primary_paper(papers, pdf_metadata)
        if primary_paper is not None:
            primary_after_aug = primary_paper.get("published_after_aug_2025")
    if primary_after_aug is False:
        rejection_reasons.append("primary paper was published on or before August 31, 2025")

    if hard.get("novel_computational_method", {}).get("satisfied") is False:
        rejection_reasons.append("primary paper does not contribute a novel computational method")
    if hard.get("language_implementable", {}).get("satisfied") is False:
        rejection_reasons.append("method is not cleanly implementable in Python (or R for bioinformatics/data science)")
    if hard.get("well_defined_io", {}).get("satisfied") is False:
        rejection_reasons.append("inputs and outputs are not well-defined enough for deterministic tests")
    not_excluded = hard.get("not_excluded_type", {})
    if not_excluded.get("satisfied") is False:
        ptype = not_excluded.get("paper_type", "excluded type")
        rejection_reasons.append(f"primary paper is an excluded type ({ptype})")

    if rejection_reasons:
        result["overall_verdict"] = "REJECT"
        result["reasoning"] = (
            f"REJECTED: {'; '.join(rejection_reasons)}. "
            f"Original reasoning: {result.get('reasoning', '')}"
        )
    return result


# Hard requirements vision CAN reasonably help with (method details often live in
# equations, algorithm boxes, figures). The others are textual facts.
_VISION_HELPS_REQS = frozenset({
    "novel_computational_method",   # R2 — algorithm boxes / figures often define novelty
    "language_implementable",       # R3 — pseudocode + numerical detail often in figures
    "well_defined_io",              # R4 — figure axes, schematics define IO contracts
})
_TEXTUAL_ONLY_REQS = frozenset({
    "primary_after_aug_2025",   # R1 — date is text
    "not_excluded_type",        # R5 — paper type (survey/review) is identifiable from text
})


def _should_promote_to_vision(result: dict) -> tuple[bool, str]:
    """Decide whether to re-screen with images. Returns (promote, reason)."""
    if "error" in result:
        return True, "text pass had parse/API error"
    verdict = (result.get("overall_verdict") or "").upper()
    if verdict == "APPROVE":
        return False, "text APPROVE — vision adds no information"
    if verdict == "NEEDS_REVIEW":
        return True, "text NEEDS_REVIEW — vision may clarify"
    if verdict == "REJECT":
        hard = result.get("hard_requirements", {})
        failing = {
            k for k, v in hard.items()
            if isinstance(v, dict) and v.get("satisfied") is False
        }
        if failing & _VISION_HELPS_REQS:
            return True, f"text REJECT on {sorted(failing & _VISION_HELPS_REQS)} — vision may revise"
        if failing and failing <= _TEXTUAL_ONLY_REQS:
            return False, f"text REJECT on {sorted(failing)} (textual-only fact) — vision can't change verdict"
        # REJECT with no hard-req signal (model's own subjective call) — promote to vision.
        return True, "text REJECT without clear hard-req cause — vision may clarify"
    return True, f"unknown verdict {verdict!r} — trying vision"


# =============================================================================
# REPORT GENERATION
# =============================================================================

def generate_markdown_report(results: list[dict]) -> str:
    """Generate a markdown report from screening results."""
    lines = [
        "# 📄 Literature Screening Report",
        "",
        "> Automated screening for SciCode benchmark suitability",
        ""
    ]
    
    # Summary table
    lines.append("## Summary")
    lines.append("")
    lines.append("| Task | PDFs | Verdict | Complexity | Algorithm Clear | Blind Test |")
    lines.append("|------|------|---------|------------|-----------------|------------|")
    
    for r in results:
        meta = r.get("_meta", {})
        task_name = meta.get("task_name", "unknown")
        pdf_count = len(meta.get("pdf_files", []))
        
        if r.get("error"):
            lines.append(f"| {task_name} | {pdf_count} | ❌ ERROR | - | - | - |")
            continue
        
        verdict = r.get("overall_verdict", "?")
        emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(verdict, "❓")
        complexity = r.get("criteria", {}).get("nontrivial_complexity", {}).get("score", "?")
        algo_clear = r.get("criteria", {}).get("core_algorithm_specified", {}).get("score", "?")
        blind_conf = r.get("blind_implementation", {}).get("confidence", "?")
        if isinstance(blind_conf, float):
            blind_conf = f"{blind_conf:.0%}"
        
        lines.append(f"| `{task_name}` | {pdf_count} | {emoji} {verdict} | {complexity}/5 | {algo_clear}/5 | {blind_conf} |")
    
    lines.append("")
    
    # Detailed results
    lines.append("## Detailed Results")
    lines.append("")
    
    for r in results:
        meta = r.get("_meta", {})
        task_name = meta.get("task_name", "unknown")
        pdf_files = meta.get("pdf_files", [])
        
        if r.get("error"):
            lines.append(f"### ❌ `{task_name}`")
            lines.append("")
            lines.append(f"**Error:** {r['error']}")
            lines.append("")
            if r.get("raw_response"):
                lines.append("<details>")
                lines.append("<summary>Raw response</summary>")
                lines.append("")
                lines.append("```")
                lines.append(r["raw_response"])
                lines.append("```")
                lines.append("</details>")
            lines.append("")
            continue
        
        # Header
        verdict = r.get("overall_verdict", "UNKNOWN")
        emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(verdict, "❓")
        lit_info = r.get("literature_info", {})
        
        lines.append(f"### {emoji} `{task_name}`")
        lines.append("")
        lines.append(f"**Papers:** {', '.join(f'`{f}`' for f in pdf_files)}")
        lines.append(f"**Domain:** {lit_info.get('domain', 'unknown')}")
        lines.append(f"**Verdict:** {verdict} (confidence: {r.get('confidence', '?')})")
        lines.append("")
        lines.append(f"**Summary:** {lit_info.get('summary', 'N/A')}")
        lines.append("")
        
        # Per-paper dates
        papers = r.get("papers", [])
        primary_file = lit_info.get("primary_paper_file")
        if papers:
            lines.append("#### 📅 Paper Dates")
            lines.append("")
            for p in papers:
                # If only one paper is in the bundle, it is the primary by definition.
                is_primary = (
                    p.get("is_primary")
                    or (primary_file and p.get("file") == primary_file)
                    or len(papers) == 1
                )
                primary_tag = " **(primary)**" if is_primary else ""
                # Only the primary paper has the Aug 31, 2025 cutoff requirement.
                if is_primary:
                    date_ok = "✓" if p.get("published_after_aug_2025") else "✗"
                else:
                    date_ok = "—"
                lines.append(
                    f"- `{p.get('file', '?')}`{primary_tag}: {p.get('title', 'unknown')} "
                    f"— {p.get('publication_date', '?')} {date_ok}"
                )
            lines.append("")

        # Hard requirements (R1–R5)
        hard = r.get("hard_requirements", {})
        if hard:
            lines.append("#### 🔒 Hard Requirements")
            lines.append("")
            hard_rows = [
                ("R1: Primary paper after Aug 31, 2025", "primary_after_aug_2025"),
                ("R2: Novel computational method", "novel_computational_method"),
                ("R3: Implementable in clean Python (or R for bio/DS)", "language_implementable"),
                ("R4: Well-defined inputs and outputs", "well_defined_io"),
                ("R5: Not a survey/review/meta-analysis/pure theory/scale-up NN", "not_excluded_type"),
            ]
            for label, key in hard_rows:
                req = hard.get(key, {})
                mark = "✓" if req.get("satisfied") else ("✗" if req.get("satisfied") is False else "?")
                lines.append(f"- **{label}:** {mark}")
                if req.get("reasoning"):
                    lines.append(f"  - {req['reasoning']}")
                if key == "language_implementable" and req.get("language"):
                    lines.append(f"  - language: `{req['language']}`")
                if key == "well_defined_io":
                    if req.get("inputs"):
                        lines.append(f"  - inputs: {req['inputs']}")
                    if req.get("outputs"):
                        lines.append(f"  - outputs: {req['outputs']}")
                if key == "not_excluded_type" and req.get("paper_type"):
                    lines.append(f"  - paper_type: `{req['paper_type']}`")
            lines.append("")
        
        # Blind implementation (the key test)
        blind = r.get("blind_implementation", {})
        lines.append("#### 🧪 Blind Implementation Test")
        lines.append("")
        could_impl = blind.get("could_implement", False)
        impl_emoji = "⚠️ YES (concerning)" if could_impl else "✅ NO (good)"
        lines.append(f"- **Could implement from memory:** {impl_emoji}")
        lines.append(f"- **Confidence:** {blind.get('confidence', '?')}")
        lines.append(f"- **Explanation:** {blind.get('explanation', 'N/A')}")
        lines.append("")
        
        if blind.get("code_or_pseudocode"):
            lines.append("<details>")
            lines.append("<summary>Blind attempt code</summary>")
            lines.append("")
            lines.append("```python")
            lines.append(blind["code_or_pseudocode"])
            lines.append("```")
            lines.append("</details>")
            lines.append("")
        
        # Criteria scores
        criteria = r.get("criteria", {})
        lines.append("#### 📊 Criteria Scores")
        lines.append("")
        
        for crit_name, crit_key in [
            ("Concrete Computational", "concrete_computational"),
            ("Non-trivial Complexity", "nontrivial_complexity"),
            ("Core Algorithm Specified", "core_algorithm_specified")
        ]:
            crit = criteria.get(crit_key, {})
            score = crit.get("score", "?")
            satisfied = "✓" if crit.get("satisfied") else "✗"
            lines.append(f"- **{crit_name}:** {score}/5 {satisfied}")
            if crit.get("reasoning"):
                lines.append(f"  - {crit['reasoning']}")
        
        lines.append("")
        
        # Red flags
        red_flags = r.get("red_flags", [])
        if red_flags:
            lines.append("#### 🚩 Red Flags")
            lines.append("")
            for flag in red_flags:
                lines.append(f"- {flag}")
            lines.append("")
        
        # If approved, show suggestions
        if verdict == "APPROVE" and r.get("if_approved"):
            approved = r["if_approved"]
            lines.append("#### 💡 Implementation Suggestions")
            lines.append("")
            lines.append(f"- **Suggested task name:** `{approved.get('suggested_task_name', 'N/A')}`")
            lines.append(f"- **Domain:** {approved.get('suggested_domain', 'N/A')}")
            if approved.get("suggested_steps"):
                lines.append("- **Suggested steps:**")
                for i, step in enumerate(approved["suggested_steps"], 1):
                    lines.append(f"  {i}. {step}")
            if approved.get("implementation_notes"):
                lines.append(f"- **Notes:** {approved['implementation_notes']}")
            lines.append("")
        
        # Final reasoning
        lines.append("#### 📝 Verdict Reasoning")
        lines.append("")
        lines.append(r.get("reasoning", "N/A"))
        lines.append("")
        lines.append("---")
        lines.append("")
    
    return "\n".join(lines)


# =============================================================================
# MAIN
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Screen task literature (PDFs in data/ folders) for SciCode benchmark suitability"
    )
    parser.add_argument(
        "--task-dir",
        required=True,
        help="Task directory path(s), space-separated. Each must contain a data/ folder with PDFs."
    )
    parser.add_argument(
        "--output",
        default="screening_report.md",
        help="Output markdown report file"
    )
    parser.add_argument(
        "--model",
        default="gpt-5.2-2025-12-11",
        help="OpenAI model to use"
    )
    parser.add_argument(
        "--json-output",
        default="screening_report.json",
        help="Output JSON file with raw results"
    )
    
    args = parser.parse_args()
    
    # Initialize client
    client = OpenAI()
    
    # Collect task directories
    task_dirs = []
    for path_str in args.task_dir.split():
        path = Path(path_str.strip())
        if not path_str.strip():
            continue
        if path.is_dir() and (path / "data").is_dir():
            task_dirs.append(path)
        elif path.is_dir():
            print(f"Warning: {path} has no data/ subdirectory with PDFs, skipping")
        else:
            print(f"Warning: {path} is not a directory, skipping")
    
    if not task_dirs:
        print("No task directories with data/ folders found to screen")
        sys.exit(0)
    
    print(f"Screening literature for {len(task_dirs)} task(s)...")
    print()
    
    # Screen each task's combined literature
    results = []
    for task_dir in task_dirs:
        task_name = task_dir.name
        print(f"� Task: {task_name}")
        try:
            result = screen_task_literature(task_dir, client, args.model)
            verdict = result.get("overall_verdict", "UNKNOWN")
            emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(verdict, "❓")
            print(f"  Result: {emoji} {verdict}")
        except FileNotFoundError as e:
            result = {
                "_meta": {"task_name": task_name, "task_dir": str(task_dir), "pdf_files": []},
                "error": str(e)
            }
            print(f"  Result: ❌ ERROR - {e}")
        except Exception as e:
            result = {
                "_meta": {"task_name": task_name, "task_dir": str(task_dir), "pdf_files": []},
                "error": str(e)
            }
            print(f"  Result: ❌ ERROR - {e}")
        results.append(result)
        print()
    
    # Generate reports
    markdown_report = generate_markdown_report(results)
    
    Path(args.output).write_text(markdown_report)
    Path(args.json_output).write_text(json.dumps(results, indent=2))
    
    print(f"Reports written to {args.output} and {args.json_output}")
    print()
    print("=" * 60)
    print(markdown_report)


if __name__ == "__main__":
    main()

