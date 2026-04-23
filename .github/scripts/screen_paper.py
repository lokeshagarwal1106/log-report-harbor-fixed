#!/usr/bin/env python3
"""
Paper Screening QC for SciCode Benchmark

Evaluates whether the literature (PDFs) in a task's data/ folder is suitable
for conversion into a SciCode task. All PDFs in data/ are combined into one
literature body and screened together as a single unit.

Usage:
    python screen_paper.py --task-dir tasks/my_task
    python screen_paper.py --task-dir "tasks/task1 tasks/task2"
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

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

def extract_pdf_text(pdf_path: Path, max_pages: int = 25) -> str:
    """
    Extract text content from a PDF file.
    
    Args:
        pdf_path: Path to PDF file
        max_pages: Maximum pages to extract (to manage context length)
    
    Returns:
        Extracted text with page markers
    """
    doc = fitz.open(pdf_path)
    text_parts = []
    
    for i, page in enumerate(doc):
        if i >= max_pages:
            remaining = len(doc) - max_pages
            text_parts.append(f"\n\n[... {remaining} additional pages not shown ...]")
            break
        text_parts.append(f"=== PAGE {i + 1} ===\n{page.get_text()}")
    
    doc.close()
    return "\n\n".join(text_parts)


def extract_pdf_metadata(pdf_path: Path) -> dict:
    """Extract metadata from PDF (title, authors, etc.)."""
    doc = fitz.open(pdf_path)
    metadata = dict(doc.metadata) if doc.metadata else {}
    metadata["page_count"] = len(doc)
    doc.close()
    return metadata


def extract_task_literature(task_dir: Path, max_total_chars: int = 120000) -> tuple[str, list[dict]]:
    """
    Extract and combine all PDFs from a task's data/ folder into one literature body.
    
    Args:
        task_dir: Path to task directory (must contain data/ subfolder with PDFs)
        max_total_chars: Maximum total characters across all PDFs
    
    Returns:
        Tuple of (combined_text, list_of_pdf_metadata)
    """
    data_dir = task_dir / "data"
    if not data_dir.is_dir():
        raise FileNotFoundError(f"No data/ directory found in {task_dir}")
    
    pdf_files = sorted(data_dir.glob("*.pdf"))
    if not pdf_files:
        raise FileNotFoundError(f"No PDF files found in {data_dir}")
    
    combined_parts = []
    all_metadata = []
    total_chars = 0
    
    for pdf_path in pdf_files:
        metadata = extract_pdf_metadata(pdf_path)
        all_metadata.append({"file": pdf_path.name, **metadata})
        
        header = f"\n{'=' * 60}\nPAPER: {pdf_path.name}\n{'=' * 60}\n"
        combined_parts.append(header)
        
        remaining_budget = max_total_chars - total_chars
        if remaining_budget <= 0:
            combined_parts.append("[... remaining papers omitted due to length ...]")
            break
        
        text = extract_pdf_text(pdf_path)
        if len(text) > remaining_budget:
            text = text[:remaining_budget] + "\n\n[... truncated for length ...]"
        
        combined_parts.append(text)
        total_chars += len(text)
    
    combined_text = "\n".join(combined_parts)
    return combined_text, all_metadata


# =============================================================================
# SCREENING PROMPT
# =============================================================================

SCREENING_PROMPT = '''You are helping curate tasks for the SciCode benchmark, which evaluates language models on realistic scientific programming problems across physics, math, materials science, biology, and chemistry. SciCode tasks are derived from real research problems, focus on numerical methods, simulation of systems, and scientific calculation, and are intended to be challenging even for current frontier models.

You will be given the combined literature (one or more research papers) for a proposed task. All papers together form the scientific basis for this task. Your job is to decide whether this literature is suitable for conversion into a SciCode-style coding task.

## TASK: {task_name}

## THE LITERATURE

{pdf_content}

---

## EVALUATION CRITERIA

The combined literature should satisfy ALL of the following:

### 0. PUBLICATION DATE
ALL papers in the literature MUST have been FIRST published (or FIRST posted as a preprint) AFTER December 31, 2020. Use the ORIGINAL publication/submission date, NOT revision dates. For arXiv papers, the ID format YYMM.NNNNN encodes the original submission month (e.g., 2101.xxxxx = January 2021) — use this as the definitive date even if the paper has later revisions (v2, v3, etc.). For journal papers, use the first online/received date. If ANY paper's original publication date is on or before December 31, 2020, REJECT immediately.

### 1. CONCRETE COMPUTATIONAL PROBLEM
The literature (taken together) describes a concrete computational or numerical problem that can realistically be implemented in code (preferably Python) and tested with deterministic or domain-specific test cases.

### 2. NON-TRIVIAL COMPLEXITY
Solving it should require multiple steps of scientific reasoning and coding (e.g., designing or applying numerical methods, simulations, or scientific calculations), not just a short formula plug-in or textbook exercise.

### 3. CORE ALGORITHM SPECIFIED
The literature should describe the core algorithm or method clearly enough that its key steps can be implemented. It does NOT need to be 100% self-contained — task authors will add background context and fill in standard details. Focus on whether the papers specify:
- The main algorithmic steps or mathematical procedure
- Key equations or formulas
- What makes this method distinct

External datasets, evaluation benchmarks, or missing implementation details are NOT blockers — only reject if the core method itself is too vague to implement.

---

## BLIND IMPLEMENTATION TEST (CRITICAL)

Before carefully analyzing the literature, attempt to implement the paper's SPECIFIC NOVEL CONTRIBUTION from your existing knowledge alone. This tests whether the paper introduces something genuinely new.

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
      "publication_date": "YYYY-MM-DD or best estimate, null if unknown",
      "published_after_dec_2020": true|false
    }}
  ],
  "literature_info": {{
    "domain": "physics|math|materials|biology|chemistry|other",
    "all_papers_after_dec_2020": true|false,
    "summary": "2-3 sentence summary of what the combined literature describes"
  }},
  
  "blind_implementation": {{
    "attempted": true,
    "could_implement": true|false,
    "code_or_pseudocode": "what you wrote in the blind attempt",
    "confidence": 0.0-1.0,
    "explanation": "why you could or couldn't implement this"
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
    "suggested_domain": "physics|math|materials|biology|chemistry",
    "suggested_steps": ["step 1 description", "step 2 description", "..."],
    "implementation_notes": "any helpful notes for the task author"
  }}
}}
```

## DECISION RULES

- **REJECT** if: ANY paper published on or before December 31, 2020, OR blind implementation reproduced the paper's SPECIFIC NOVEL CONTRIBUTION with high confidence (>0.85), OR any criterion scores 1-2, OR has major red flags
- **NEEDS_REVIEW** if: blind implementation partially captured the novel contribution (confidence 0.6-0.85), OR missing some details but recoverable, OR publication date is unclear for any paper
- **APPROVE** if: all papers published after December 31, 2020, AND all criteria score 3+, AND blind implementation failed to capture the specific novelty (confidence <0.6), AND no major red flags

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
    print(f"  Extracting literature from {task_dir}/data/...")
    
    combined_text, pdf_metadata_list = extract_task_literature(task_dir)
    total_pages = sum(m.get("page_count", 0) for m in pdf_metadata_list)
    pdf_names = [m["file"] for m in pdf_metadata_list]
    
    print(f"  Combined {len(pdf_names)} PDF(s): {', '.join(pdf_names)}")
    print(f"  Total: {len(combined_text):,} chars from {total_pages} pages")
    print(f"  Sending to {model} for evaluation...")
    
    prompt = SCREENING_PROMPT.format(
        task_name=task_name,
        pdf_content=combined_text
    )
    
    response = client.chat.completions.create(
        model=model,
        max_completion_tokens=4096,
        messages=[{"role": "user", "content": prompt}]
    )
    
    response_text = response.choices[0].message.content
    
    # Parse JSON from response
    try:
        start = response_text.find("{")
        end = response_text.rfind("}") + 1
        if start >= 0 and end > start:
            result = json.loads(response_text[start:end])
        else:
            raise ValueError("No JSON found in response")
    except (json.JSONDecodeError, ValueError) as e:
        result = {
            "error": f"Failed to parse response: {e}",
            "raw_response": response_text[:2000]
        }
    
    # Add metadata
    result["_meta"] = {
        "task_name": task_name,
        "task_dir": str(task_dir),
        "pdf_files": pdf_names,
        "total_pages": total_pages,
        "model_used": model
    }
    
    # Enforce publication date cutoff: all papers must be after Dec 31, 2020
    lit_info = result.get("literature_info", {})
    all_after_dec = lit_info.get("all_papers_after_dec_2020")
    if all_after_dec is False:
        result["overall_verdict"] = "REJECT"
        result["reasoning"] = (
            f"REJECTED: One or more papers published on or before December 31, 2020. "
            f"Only papers published after this date are eligible. "
            f"Original reasoning: {result.get('reasoning', '')}"
        )
    
    return result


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
        if papers:
            lines.append("#### 📅 Paper Dates")
            lines.append("")
            for p in papers:
                date_ok = "✓" if p.get("published_after_dec_2020") else "✗"
                lines.append(f"- `{p.get('file', '?')}`: {p.get('title', 'unknown')} — {p.get('publication_date', '?')} {date_ok}")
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

