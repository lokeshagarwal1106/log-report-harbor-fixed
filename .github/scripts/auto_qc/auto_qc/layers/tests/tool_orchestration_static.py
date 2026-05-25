from __future__ import annotations

import re

from ...ast_utils import parse_python, top_level_imports
from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_APPROVED_API_NAMES = (
    "ncbi", "uniprot", "pdb", "rcsb",
    "materials project", "materialsproject",
    "pubchem", "semantic scholar", "semanticscholar",
)
_INDUSTRY_STANDARD_MARKERS = (
    "industry standard", "industry-standard", "pre-flagged", "flagged in #scicode-faq",
)
_WORKFLOW_AUDIT_FIELDS = ("tools_used", "workflow_steps", "fallback_status")

# Heuristic: imports that suggest a benchmark-private MCP or helper.
_PRIVATE_MCP_IMPORT_HINTS = (
    "scicode_mcp",
    "benchmark_helper",
    "scicode_helpers",
    "agentic_scicode",
)

class ToolOrchestrationStatic(ProgrammaticLayer):
    layer_name = "tool_orchestration_static"
    stage = "tests"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "tool_orch_approved_apis_only",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if inputs.task_type != "tool_orchestration":
            return Applies(
                Applicability.HIDDEN,
                reason=(
                    f"task_type is {inputs.task_type!r}, not "
                    "'tool_orchestration'"
                ),
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        return [
            self._approved_apis_only(inputs),
            self._answer_json_workflow_fields(inputs),
            self._no_benchmark_mcp_imports(inputs),
        ]

    def _approved_apis_only(self, inputs: TaskInputs) -> CheckResult:
        bs = (inputs.browsing_sources_text or "").lower()
        if not bs:
            return CheckResult(
                name="tool_orch_approved_apis_only",
                passed=False,
                detail="browsing_sources.md absent — can't verify API surface",
                fix=(
                    "Create browsing_sources.md at the task root and list every API or web source "
                    "the agent is expected to call. "
                    "tool_orchestration tasks must document their API surface so reviewers can "
                    "confirm only approved endpoints are used. "
                    "Include the full URL for each endpoint, one per line or section."
                ),
            )
        # Find any API names that look like they're being USED (vs just
        url_hosts = set(
            host.lower()
            for host in re.findall(r"https?://([\w\.\-]+)", bs)
        )
        if not url_hosts:
            return CheckResult(
                name="tool_orch_approved_apis_only",
                passed=True,
                detail="no API URLs found in browsing_sources.md (vacuous)",
            )
        unapproved: list[str] = []
        for host in sorted(url_hosts):
            ok = any(name in host for name in _APPROVED_API_NAMES)
            if not ok:
                pattern = re.compile(
                    rf"^.*{re.escape(host)}.*$.*?\n(.*?)(?:^[\w]+\:|\Z)",
                    re.MULTILINE | re.DOTALL | re.IGNORECASE,
                )
                m = pattern.search(bs)
                context = m.group(1) if m else ""
                if not any(marker in context for marker in _INDUSTRY_STANDARD_MARKERS):
                    unapproved.append(host)
        if unapproved:
            return CheckResult(
                name="tool_orch_approved_apis_only",
                passed=False,
                detail=(
                    f"{len(unapproved)} unapproved API host(s) in browsing_sources.md "
                    "(not in approved list, not flagged as industry-standard exception)"
                ),
                expanded="\n".join(unapproved),
                fix=(
                    "For each unapproved host listed above, do one of the following in browsing_sources.md:\n"
                    "  (a) Replace it with an approved API (NCBI, UniProt, PDB/RCSB, Materials Project, "
                    "PubChem, Semantic Scholar), or\n"
                    "  (b) Add the phrase `industry standard` or `industry-standard` in the same line or "
                    "following paragraph to flag it as a recognised exception.\n"
                    "Unapproved endpoints risk rate-limit or availability issues in CI and must be pre-cleared."
                ),
            )
        return CheckResult(
            name="tool_orch_approved_apis_only",
            passed=True,
            detail=f"{len(url_hosts)} API host(s), all approved or flagged",
        )

    def _answer_json_workflow_fields(self, inputs: TaskInputs) -> CheckResult:
        eo = inputs.task_toml_data.get("expected_output") or {}
        schema = eo.get("schema") or {}
        declared_keys = set(schema.get("answer_json_keys") or [])
        schema_text = repr(schema)
        missing = [
            f for f in _WORKFLOW_AUDIT_FIELDS
            if f not in declared_keys and f not in schema_text
        ]
        if missing:
            return CheckResult(
                name="tool_orch_answer_json_workflow_fields",
                passed=False,
                detail=(
                    f"task.toml [expected_output] schema missing workflow-audit "
                    f"field(s): {', '.join(missing)}"
                ),
                fix=(
                    "Add the missing field(s) to `answer_json_keys` under [expected_output.schema] in task.toml. "
                    f"All tool_orchestration tasks must declare: {', '.join(_WORKFLOW_AUDIT_FIELDS)}. "
                    "These fields let evaluators audit the agent's API call sequence. "
                    "Also mention them in instruction.md so the agent knows to populate them in answer.json."
                ),
            )
        return CheckResult(
            name="tool_orch_answer_json_workflow_fields",
            passed=True,
            detail=f"all {len(_WORKFLOW_AUDIT_FIELDS)} workflow-audit fields declared",
        )

    def _no_benchmark_mcp_imports(self, inputs: TaskInputs) -> CheckResult:
        solve_py = inputs.solution_files.get("solution/solve.py")
        if solve_py is None:
            return CheckResult(
                name="tool_orch_no_benchmark_mcp_imports",
                passed=True,
                detail="solution/solve.py absent (vacuous)",
            )
        parsed = parse_python(solve_py)
        if parsed.tree is None:
            return CheckResult(
                name="tool_orch_no_benchmark_mcp_imports",
                passed=True,
                detail=f"solve.py parse error: {parsed.parse_error}",
            )
        imports = top_level_imports(parsed.tree)
        suspect = [
            imp for imp in imports
            if any(hint in imp.lower() for hint in _PRIVATE_MCP_IMPORT_HINTS)
        ]
        if suspect:
            return CheckResult(
                name="tool_orch_no_benchmark_mcp_imports",
                passed=False,
                detail=(
                    f"solve.py imports suspect private-MCP / benchmark-helper "
                    f"package(s): {', '.join(suspect)}"
                ),
                fix=(
                    "Remove the import(s) of private benchmark-helper or MCP packages from solution/solve.py. "
                    "The expert solve.py must use only publicly available packages, because the agent "
                    "cannot access benchmark-internal helpers at evaluation time. "
                    "Rewrite the logic using standard library or publicly installable packages instead."
                ),
            )
        return CheckResult(
            name="tool_orch_no_benchmark_mcp_imports",
            passed=True,
            detail=f"{len(imports)} top-level imports, none look like private MCPs",
        )
