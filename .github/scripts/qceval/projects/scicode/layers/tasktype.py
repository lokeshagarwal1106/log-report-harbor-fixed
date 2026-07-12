"""Deterministic per-task-type static layers.

One layer per task type, scoped with task_types={...} so the engine dispatches it only
to tasks of that type (others are reported SKIPPED / not-applicable). Each encodes the
per-task-type design contract from the SciCode task-type specs.

Per the "generator-owned" rule we do NOT re-validate task.toml schema here (its key set
is generator-assurance, checked once). What remains are the task-design checks a human
reviewer would make: the data the type needs, the artifacts the type mandates, and
whether the verifier actually grades the thing the type is about.

DELIBERATELY ABSENT: keyword/regex scans of instruction.md. This module used to decide
semantic questions -- "does the prompt contain harness boilerplate?", "does it require a
follow-up analysis?", "does it document the verdict vocabulary?", "does it call an
unapproved API?" -- by grepping prose. A keyword scan cannot answer a semantic question
at 100% precision, and each of these rejected correct tasks on phrasing alone:
`follow-up` missed "recommend additional analyses that would reduce the dominant
uncertainty"; the verdict check demanded the underscored tokens and failed prose; the API
scan flagged a docs URL sitting in a comment. graders.md forbids exactly this in task
checkers ("avoid grading broad scientific soundness through keyword greps") and the rule
applies to QC itself.

Every one of those questions is already a declared dimension on a judge that reads the
whole instruction:
  harness boilerplate / compliance noise -> science_dominates_compliance
  a design.md demand in the wrong type    -> task_type_fit
  raw-data pipeline in result_interp      -> task_type_fit
  follow-up + verdict vocabulary required -> deliverable_specifications,
                                             deliverable_completeness
  approved-API policy                     -> reviewer call (the spec's escape hatch is an
                                             out-of-band flagging process QC cannot see)

What stays here is only what is decidable exactly: files exist, counts, JSON enum values,
and AST facts about the shipped Python.
"""
from __future__ import annotations

import ast

from qceval import Context, LayerResult, checks, skip
from qceval.registry import layer
from qceval.result import CheckResult

# Spec basis: reference/task-types/literature-synthesis.md (3-10 source papers).
_MIN_SOURCE_PDFS = 3

# Canonical vocabularies from the type specs (reference/task-types/*.md).
_BUG_TYPES = frozenset({
    "indexing", "orientation", "unit_conversion", "statistical_formula", "parser",
    "sparse_access", "numerical_stability", "data_alignment", "other"})
_VERDICT_VOCAB = frozenset({
    "supported", "not_supported", "inconclusive", "partially_supported"})

# The benchmark's own private helpers. An agent must orchestrate PUBLIC tools; importing
# these would mean the task hands it the workflow. Matched from the AST (a real import),
# never from the source text -- the old substring scan also matched the name in a comment.
_PRIVATE_MCP = ("scicode_mcp", "benchmark_helper", "scicode_helpers", "agentic_scicode")


def _ck(name: str, passed: bool, *, critical: bool = False,
        detail: str = "", fix: str = "") -> CheckResult:
    return CheckResult(name=name, passed=passed,
                       severity="critical" if critical else "major",
                       detail=detail, fix="" if passed else fix)


# --------------------------------------------------------------------------- #
# AST facts about shipped Python. Answered from the parse tree, not by grepping source,
# so a mention inside a comment, a docstring or a string literal cannot satisfy a check.
# --------------------------------------------------------------------------- #

# code_generation and error_diagnosis both grade the agent's CODE: the verifier has to
# import/run it against held-out inputs, not just inspect the artifacts it wrote. A task
# of these types whose checker never executes the submission is grading the wrong thing.
# The semantic half -- is it the AGENT'S code, against HELD-OUT inputs? -- is put to the
# tasktype_verifier judge, which reads the checker in full (prompts/verifier/default.md).
_EXEC_CALLS = {
    "spec_from_file_location", "import_module", "__import__", "exec", "eval",
    "run", "check_output", "check_call", "call", "Popen",      # subprocess.*
    "run_path", "run_module",                                   # runpy.*
    "main",                                                     # pytest.main
}
_EXEC_ATTR_ROOTS = {"subprocess", "runpy", "pytest", "importlib"}


def _executes_agent_code(src: str) -> bool:
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return True  # unparseable: don't nag; grader_robustness reports it for real
    for node in ast.walk(tree):
        # sys.path.insert/append -> a later plain `import agent_module` runs agent code
        if isinstance(node, ast.Attribute) and node.attr in {"insert", "append"}:
            v = node.value
            if isinstance(v, ast.Attribute) and v.attr == "path" and \
                    isinstance(v.value, ast.Name) and v.value.id == "sys":
                return True
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id in {"exec", "eval", "__import__"}:
            return True
        if isinstance(f, ast.Attribute) and f.attr in _EXEC_CALLS:
            root = f.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in _EXEC_ATTR_ROOTS:
                return True
            if f.attr == "spec_from_file_location":       # importlib.util.spec_from_file_location
                return True
    return False


def _binds_name(src: str, name: str) -> bool:
    """True if the module actually BINDS `name` (assignment, annotated assignment, loop
    target, with-as, import-as). The old check was `"HIDDEN_CASES" in src`, which a
    comment ("# TODO: add HIDDEN_CASES") satisfied."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return True  # unparseable: don't nag; grader_robustness reports it for real
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == name:
            return True
        if isinstance(node, ast.alias) and (node.asname or node.name.split(".")[0]) == name:
            return True
    return False


def _imported_roots(src: str) -> set[str]:
    """Top-level module names the source really imports (AST, not text)."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return set()
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    return mods


def _checker_src(t) -> str:
    """The task-authored programmatic checker, or "" if it ships none."""
    return t.text("tests/check_programmatic.py") or ""


def _has_hidden_cases(src: str) -> bool:
    """HIDDEN_CASES is the canonical name the skill mandates (reference/task-types/
    code-generation.md) and that validate_task.py's own hidden-case checks key on."""
    return _binds_name(src, "HIDDEN_CASES")


def _pdfs(t) -> list:
    # Recursive: the spec fixes the COUNT of source papers, not the directory layout, so
    # environment/data/papers/*.pdf is legitimate. The old non-recursive glob saw 0 PDFs
    # for such a task and failed it -- while llm_judges._source_documents (recursive)
    # attached them happily, so the two disagreed about the same corpus.
    return t.files("environment/data/**/*.pdf")


def _has_data_subdir(t) -> bool:
    return t.has_dir("environment/data/*")


# --------------------------------------------------------------------------- #
@layer(phase="static", blocking=True, task_types={"code_generation"})
def code_generation_static(ctx: Context) -> LayerResult:
    """code_generation: the verifier must RUN the submitted code against held-out inputs,
    and the deterministic reference must exist."""
    t = ctx.task
    src = _checker_src(t)
    executes = _executes_agent_code(src)
    hidden = _has_hidden_cases(src)
    return checks([
        _ck("code_gen_solve_py_present", t.exists("solution/solve.py"),
            detail="" if t.exists("solution/solve.py") else "solution/solve.py absent",
            fix="add solution/solve.py: the deterministic reference for the hidden tests"),
        _ck("code_gen_verifier_executes_agent_code", executes,
            detail="" if executes else
                   "check_programmatic.py never imports or runs the agent's module",
            fix="import the agent's module (importlib.spec_from_file_location) and call its "
                "declared API — a code_generation task is graded by RUNNING the submitted code"),
        _ck("code_gen_verifier_has_hidden_cases", hidden,
            detail="" if hidden else "check_programmatic.py binds no HIDDEN_CASES",
            fix="add HIDDEN_CASES: held-out inputs, absent from the prompt, that the agent's code "
                "must handle — without them the task is passable by hardcoding the visible example"),
    ], notes="task_type=code_generation")


@layer(phase="static", blocking=True, task_types={"literature_synthesis"})
def literature_synthesis_static(ctx: Context) -> LayerResult:
    """literature_synthesis: real cross-source pressure needs several papers, and a
    README.md task record a reviewer can use to verify provenance."""
    t = ctx.task
    pdfs = _pdfs(t)
    readme = (t.text("README.md") or "").strip()
    return checks([
        _ck("lit_synth_min_source_papers", len(pdfs) >= _MIN_SOURCE_PDFS,
            detail=f"{len(pdfs)} PDF(s) under data/ (need >= {_MIN_SOURCE_PDFS})",
            fix=f"add source PDFs under data/ to reach >= {_MIN_SOURCE_PDFS}; fewer reduces to retrieval"),
        _ck("lit_synth_readme_present", len(readme) >= 50,
            detail=f"README.md {len(readme)} chars" if readme else "README.md absent",
            fix="ship README.md (task record) listing each paper (title, authors, DOI or URL)"),
    ], notes="task_type=literature_synthesis")


@layer(phase="static", blocking=True, task_types={"error_diagnosis"})
def error_diagnosis_static(ctx: Context) -> LayerResult:
    """error_diagnosis: the agent needs a broken project to debug, the verifier must run
    the PATCHED code on held-out cases, and the golden's bug_type must use the canonical
    vocabulary."""
    t = ctx.task
    has_broken = _has_data_subdir(t) or t.has_dir("environment/broken_project")
    src = _checker_src(t)
    executes = _executes_agent_code(src)
    hidden = _has_hidden_cases(src)
    items = [
        _ck("error_diag_data_has_subdirectory", has_broken, critical=True,
            detail="" if has_broken else "no subdirectory under data/ to debug",
            fix="ship the broken project under data/<dir>/ (canonical: data/broken_project/)"),
        _ck("error_diag_verifier_executes_patched_code", executes,
            detail="" if executes else
                   "check_programmatic.py never imports or runs the agent's patched module",
            fix="import and run the agent's patched module — the product of an "
                "error_diagnosis task is a WORKING fix, so the verifier must execute it"),
        _ck("error_diag_verifier_has_hidden_cases", hidden,
            detail="" if hidden else "check_programmatic.py binds no HIDDEN_CASES",
            fix="add HIDDEN_CASES: held-out inputs with the same root cause, so a patch "
                "that special-cases the visible test cannot pass"),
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
    """result_interpretation: the agent must start from precomputed artifacts.

    Format-agnostic and recursive: the spec says "result artifacts (tables, figures,
    outputs)" with no format list and no flat-layout rule, so data/results/t.csv and an
    .xlsx/.h5/.dat table are all legitimate.
    """
    t = ctx.task
    artifacts = [p for p in t.files("environment/data/**/*")
                 if p.is_file() and not p.name.startswith(".")]
    return checks([
        _ck("result_interp_data_has_result_artifacts", len(artifacts) > 0, critical=True,
            detail=f"{len(artifacts)} result artifact(s) under data/",
            fix="add precomputed results (CSV/JSON/PNG/...); raw-data-only means it is mis-typed"),
    ], notes="task_type=result_interpretation")


@layer(phase="static", blocking=True, task_types={"hypothesis_validation"})
def hypothesis_validation_static(ctx: Context) -> LayerResult:
    """hypothesis_validation: design.md is the type's defining artifact, and the golden's
    verdict must use the controlled vocabulary.

    Both checks are made against the SHIPPED GOLDEN, not against the prose of the prompt.
    The old versions grepped instruction.md for the string "design.md" and for two of the
    underscored verdict tokens — which proved only that the strings appeared, failed a task
    that documented the vocabulary in prose, and said nothing about whether the golden
    actually pre-registers a design. Whether the INSTRUCTION mandates them is the judge's
    call (deliverable_specifications).
    """
    t = ctx.task
    has_design = t.exists("solution/design.md")
    items = [
        _ck("hyp_val_golden_design_md_present", has_design, critical=True,
            detail="" if has_design else "solution/design.md absent",
            fix="ship solution/design.md: the golden pre-registration (hypothesis, variables, "
                "method, primary metric, decision rule, uncertainty plan, limitations). It is "
                "the artifact that distinguishes this type"),
        _ck("hyp_val_solve_py_present", t.exists("solution/solve.py"),
            detail="" if t.exists("solution/solve.py") else "solution/solve.py absent",
            fix="add solution/solve.py: the deterministic reference validation pipeline"),
    ]
    ans = t.json("solution/answer.json")
    if isinstance(ans, dict) and "hypothesis_verdict" in ans:
        v = ans["hypothesis_verdict"]
        items.append(_ck("hyp_val_verdict_enum_valid", v in _VERDICT_VOCAB,
                         detail=f"hypothesis_verdict={v!r}",
                         fix=f"set hypothesis_verdict to one of {sorted(_VERDICT_VOCAB)}"))
    return checks(items, notes="task_type=hypothesis_validation")


@layer(phase="static", blocking=True, task_types={"tool_orchestration"})
def tool_orchestration_static(ctx: Context) -> LayerResult:
    """tool_orchestration: the agent must orchestrate PUBLIC tools, so the reference
    workflow must not import the benchmark's own private helpers.

    The approved-API check is gone: it regex-extracted every URL from solve.py and the
    instruction — including ones inside comments and docstrings — and flagged anything
    outside a 6-entry allowlist, so a numpy docs link or a provenance URL read as an
    "unapproved API host". The spec's escape hatch for a new API is an out-of-band
    flagging process QC cannot observe, which makes this a reviewer call, not a
    text scan.
    """
    t = ctx.task
    imported = _imported_roots(t.text("solution/solve.py") or "")
    private = sorted(imported & set(_PRIVATE_MCP))
    return checks([
        _ck("tool_orch_no_benchmark_mcp_imports", not private, critical=True,
            detail=f"solve.py imports private benchmark module(s): {private}" if private else "",
            fix="the agent must orchestrate public tools, not the benchmark's own helpers"),
    ], notes="task_type=tool_orchestration")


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
