"""Deterministic per-task-type static layers.

One layer per task type, scoped with task_types={...} so the engine dispatches it only
to tasks of that type (others are reported SKIPPED / not-applicable). Each encodes the
per-task-type design contract from the SciCode task-type specs.

Per the "generator-owned" rule we do NOT re-validate task.toml schema here (its key set
is generator-assurance, checked once). What remains are the task-design checks a human
reviewer would make: the data the type needs, what the instruction must and must not say,
and the reference solution's presence.
"""
from __future__ import annotations

import re

from qceval import Context, LayerResult, checks, skip
from qceval.registry import layer
from qceval.result import CheckResult

# Spec basis: reference/task-specific/literature-synthesis.md. Tune here if the standard
# changes (the template uses 3; an earlier qceval pass used 2).
_MIN_SOURCE_PDFS = 3

_HARNESS_BOILERPLATE = (
    r"\bmkdir\s+-p\b",
    r"\bcat\s+>\s*/home/agent/results",
    r"\becho\s+.+>\s*/home/agent/results",
    r"\bcreate\s+the\s+results\s+directory\b",
    r"\bwrite\s+(?:your\s+)?(?:output|file)s?\s+to\s+/home/agent/results",
)
_FULL_PIPELINE = (
    r"\braw\s+data\s+(?:processing|ingestion|pipeline)\b",
    r"\bfull\s+(?:analysis\s+)?pipeline\b",
    r"\bfit\s+(?:the\s+)?model\s+from\s+scratch\b",
    r"\bfeature\s+engineering\s+pipeline\b",
    r"\bpreprocess\s+the\s+raw\b",
)
_FOLLOWUP = re.compile(
    r"\b(?:follow[\s-]?ups?|next\s+(?:checks?|steps?|experiments?|analy(?:sis|ses)))\b",
    re.IGNORECASE)
_VERDICT_SIGNALS = ("not_supported", "inconclusive", "partially_supported")
_BUG_TYPES = frozenset({
    "indexing", "orientation", "unit_conversion", "statistical_formula", "parser",
    "sparse_access", "numerical_stability", "data_alignment", "other"})
_RESULT_EXTS = (".csv", ".tsv", ".json", ".parquet", ".npz", ".png", ".jpg")
_APPROVED_APIS = (
    "ncbi", "uniprot", "pdb", "rcsb", "materials project", "materialsproject",
    "pubchem", "semantic scholar", "semanticscholar")
_INDUSTRY_MARKERS = ("industry standard", "industry-standard", "pre-flagged")
_PRIVATE_MCP = ("scicode_mcp", "benchmark_helper", "scicode_helpers", "agentic_scicode")


def _ck(name: str, passed: bool, *, critical: bool = False,
        detail: str = "", fix: str = "") -> CheckResult:
    return CheckResult(name=name, passed=passed,
                       severity="critical" if critical else "major",
                       detail=detail, fix="" if passed else fix)


def _pdfs(t) -> list:
    return t.files("environment/data/*.pdf")


def _has_data_subdir(t) -> bool:
    return t.has_dir("environment/data/*")


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True, task_types={"code_generation"})
def code_generation_static(ctx: Context) -> LayerResult:
    """code_generation: the difficulty is the implementation, not harness mechanics, and
    design.md belongs to hypothesis_validation, not here."""
    t = ctx.task
    instr = t.instruction or ""
    low = instr.lower()
    boiler = [p for p in _HARNESS_BOILERPLATE if re.search(p, low, re.IGNORECASE)]
    requires_design = bool(re.search(r"results/design\.md", low)) or (
        "design.md" in low and any(m in low for m in ("deliverable", "must produce", "must write", "required")))
    return checks([
        _ck("code_gen_no_harness_boilerplate", not boiler, critical=True,
            detail=f"{len(boiler)} harness/file-writing pattern(s)" if boiler else "none",
            fix="remove shell/file-writing boilerplate; describe the science and the code contract"),
        _ck("code_gen_no_design_md_requirement", not requires_design,
            detail="instruction requires design.md" if requires_design else "",
            fix="design.md belongs to hypothesis_validation; drop it or reclassify the task"),
        _ck("code_gen_solve_py_present", t.exists("solution/solve.py"),
            fix="add solution/solve.py: the deterministic reference for the hidden tests"),
    ], notes="task_type=code_generation")


@layer(phase="static", blocking=True, task_types={"literature_synthesis"})
def literature_synthesis_static(ctx: Context) -> LayerResult:
    """literature_synthesis: real cross-source pressure needs several papers and a
    README.md task record a reviewer can use to verify provenance."""
    t = ctx.task
    pdfs = _pdfs(t)
    readme = (t.text("README.md") or "").strip()
    return checks([
        _ck("lit_synth_min_source_papers", len(pdfs) >= _MIN_SOURCE_PDFS,
            detail=f"{len(pdfs)} PDF(s) in data/ (need >= {_MIN_SOURCE_PDFS})",
            fix=f"add source PDFs to data/ to reach >= {_MIN_SOURCE_PDFS}; fewer reduces to retrieval"),
        _ck("lit_synth_readme_present", len(readme) >= 50,
            detail=f"README.md {len(readme)} chars" if readme else "README.md absent",
            fix="ship README.md (task record) listing each paper (title, authors, DOI or URL)"),
    ], notes="task_type=literature_synthesis")


@layer(phase="static", blocking=True, task_types={"error_diagnosis"})
def error_diagnosis_static(ctx: Context) -> LayerResult:
    """error_diagnosis: the agent needs a broken project to debug, and the golden's
    bug_type must use the canonical vocabulary."""
    t = ctx.task
    has_broken = _has_data_subdir(t) or t.has_dir("environment/broken_project")
    items = [
        _ck("error_diag_data_has_subdirectory", has_broken, critical=True,
            detail="" if has_broken else "no subdirectory under data/ to debug",
            fix="ship the broken project under data/<dir>/ (canonical: data/broken_project/)"),
    ]
    ans = t.json("solution/answer.json")
    if isinstance(ans, dict) and "bug_type" in ans:
        bt = ans["bug_type"]
        items.append(_ck("error_diag_bug_type_enum_valid", bt in _BUG_TYPES,
                         detail=f"bug_type={bt!r}",
                         fix=f"set bug_type to one of {sorted(_BUG_TYPES)}"))
    return checks(items, notes="task_type=error_diagnosis")


@layer(phase="static", blocking=True, task_types={"result_interpretation"})
def result_interpretation_static(ctx: Context) -> LayerResult:
    """result_interpretation: start from precomputed artifacts (not a raw-data pipeline)
    and require concrete, evidence-tied follow-up."""
    t = ctx.task
    artifacts = t.files(*[f"environment/data/*{e}" for e in _RESULT_EXTS])
    instr = t.instruction or ""
    low = instr.lower()
    pipeline = [p for p in _FULL_PIPELINE if re.search(p, low, re.IGNORECASE)]
    return checks([
        _ck("result_interp_data_has_result_artifacts", len(artifacts) > 0, critical=True,
            detail=f"{len(artifacts)} result artifact(s) in data/",
            fix="add precomputed results (CSV/JSON/PNG/...); raw-data-only means it is mis-typed"),
        _ck("result_interp_no_full_pipeline_required", not pipeline,
            detail=f"{len(pipeline)} raw-data/full-pipeline phrase(s)" if pipeline else "",
            fix="remove raw-data/full-pipeline language; reclassify as end_to_end if it is needed"),
        _ck("result_interp_followup_required", bool(_FOLLOWUP.search(instr)),
            detail="" if _FOLLOWUP.search(instr) else "no follow-up / next-step requirement",
            fix="require concrete follow-up analyses tied to the observed results and uncertainty"),
    ], notes="task_type=result_interpretation")


@layer(phase="static", blocking=True, task_types={"hypothesis_validation"})
def hypothesis_validation_static(ctx: Context) -> LayerResult:
    """hypothesis_validation: instruction must mandate the design.md pre-registration and
    document the controlled verdict vocabulary, with a reference pipeline present."""
    t = ctx.task
    instr = t.instruction or ""
    low = instr.lower()
    vocab = [v for v in _VERDICT_SIGNALS if v in low]
    return checks([
        _ck("hyp_val_design_md_required", bool(re.search(r"\bdesign\.md\b", low)), critical=True,
            detail="" if "design.md" in low else "instruction does not mandate design.md",
            fix="require results/design.md (hypothesis, variables, method, metric, decision rule, limits)"),
        _ck("hyp_val_controlled_vocab_documented", len(vocab) >= 2,
            detail=f"verdict values present: {sorted(vocab)}",
            fix="document the verdict vocabulary: supported/not_supported/inconclusive/partially_supported"),
        _ck("hyp_val_solve_py_present", t.exists("solution/solve.py"),
            fix="add solution/solve.py: the deterministic reference validation pipeline"),
    ], notes="task_type=hypothesis_validation")


@layer(phase="static", blocking=True, task_types={"tool_orchestration"})
def tool_orchestration_static(ctx: Context) -> LayerResult:
    """tool_orchestration: API hosts named in README.md must be approved (or flagged
    industry-standard), and the reference must not import benchmark-private helpers."""
    t = ctx.task
    bs = (t.text("README.md") or "")
    low = bs.lower()
    hosts = {h.lower() for h in re.findall(r"https?://([\w.\-]+)", low)}
    has_marker = any(m in low for m in _INDUSTRY_MARKERS)
    unapproved = sorted(h for h in hosts
                        if not any(a in h for a in _APPROVED_APIS)) if not has_marker else []
    solve = t.text("solution/solve.py") or ""
    bad_imports = [m for m in _PRIVATE_MCP if m in solve]
    items = [
        _ck("tool_orch_approved_apis_only", not unapproved, critical=True,
            detail=f"{len(unapproved)} unapproved host(s): {unapproved[:4]}" if unapproved else "all approved or flagged",
            fix="use an approved API (NCBI/UniProt/PDB/Materials Project/PubChem/Semantic Scholar) or flag it industry-standard"),
        _ck("tool_orch_no_benchmark_mcp_imports", not bad_imports,
            detail=f"solve.py imports {bad_imports}" if bad_imports else "",
            fix="solve.py must use only public packages; the agent cannot reach benchmark-internal helpers"),
    ]
    return checks(items, notes="task_type=tool_orchestration")


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=False)
def golden_figures_present(ctx: Context) -> LayerResult:
    """Advisory figure checks (never blocking). Warn if a type whose spec expects
    figures (hypothesis_validation, literature_synthesis) ships none, and warn if
    any task ships more than the soft cap; the per-type specs put figures at 1-3
    and say more than that needs a clear scientific reason."""
    t = ctx.task
    tt = t.task_type
    if not tt:
        return skip("no task_type")
    figs = t.files("solution/figures/*.png", "solution/*.png")
    n = len(figs)
    expected = ctx.manifest.extra.get(
        "figures_expected", ["hypothesis_validation", "literature_synthesis"])
    soft_max = int(ctx.manifest.extra.get("figures_soft_max", 3))
    items: list[CheckResult] = []
    if tt in expected:
        items.append(_ck("golden_figures_present", n > 0,
            detail=f"{n} golden figure(s)",
            fix=f"{tt} normally ships 1-{soft_max} evidence figures; none found"))
    items.append(_ck("golden_figures_within_soft_cap", n <= soft_max,
        detail=f"{n} golden figure(s)",
        fix=f"the per-type specs cap figures at 1-{soft_max}; more than {soft_max} "
            "needs a clear scientific reason"))
    return checks(items, notes=f"task_type={tt}")
