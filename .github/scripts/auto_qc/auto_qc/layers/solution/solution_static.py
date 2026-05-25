from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer
from ...ast_utils import (
    ParsedPython,
    attribute_accesses,
    call_keywords,
    parse_python,
    references_args_attribute,
    top_level_assignments,
    write_target_strings,
)

try:
    import tomllib  # py>=3.11
except ImportError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[import-not-found, no-redef]

_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"})
_READONLY_MOUNT_PREFIXES = ("/home/agent/data",)
_CANONICAL_SOLVE_SH_PATTERNS = (
    re.compile(r'python3?\s+"\$\(dirname\s+"\$0"\)/solve\.py"'),
    re.compile(r'python3?\s+"\$\(dirname\s+"\$\{BASH_SOURCE\[0\]\}"\)/solve\.py"'),
)
_API_VERSIONS_PATH = Path(__file__).resolve().parents[2] / "data" / "api_versions.toml"

def _load_api_versions() -> dict[str, dict[str, str]]:
    if not _API_VERSIONS_PATH.is_file():
        return {}
    try:
        return tomllib.loads(_API_VERSIONS_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}

def _parse_dockerfile_pins(dockerfile_text: str) -> dict[str, str]:
    """Return {package: pinned_version} from `pip install pkg==X` patterns."""
    pins: dict[str, str] = {}
    pattern = re.compile(r"\b([A-Za-z0-9_\-]+)==([\d\.]+)")
    for m in pattern.finditer(dockerfile_text):
        pkg, ver = m.group(1).lower(), m.group(2)
        pins[pkg] = ver
    return pins

def _version_tuple(v: str) -> tuple[int, ...]:
    parts = []
    for chunk in v.split("."):
        try:
            parts.append(int(chunk))
        except ValueError:
            parts.append(0)
    return tuple(parts)

class SolutionStatic(ProgrammaticLayer):
    layer_name = "solution_static"
    stage = "solution"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "solve_py_present",
        "solve_sh_present",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if not inputs.solution_inventory:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="solution/ absent or empty",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        solve_py_text = inputs.solution_files.get("solution/solve.py")
        solve_sh_text = inputs.solution_files.get("solution/solve.sh")
        parsed = parse_python(solve_py_text) if solve_py_text else None

        return [
            self._present(solve_py_text, "solve_py_present", "solve.py"),
            self._present(solve_sh_text, "solve_sh_present", "solve.sh"),
            self._no_environment_data(solve_py_text),
            self._solve_sh_canonical(solve_sh_text),
            self._apis_match_pinned(inputs, parsed),
            self._no_readonly_writes(parsed),
            self._no_module_load_argv(parsed),
            self._json_parses(inputs.task_dir / "solution" / "answer.json",
                              "golden_answer_json_parses"),
            self._json_parses(inputs.task_dir / "golden_trajectory.json",
                              "golden_trajectory_json_parses"),
            self._images_openable(inputs),
        ]

    def _present(
        self, text: str | None, name: str, label: str
    ) -> CheckResult:
        if text is None:
            return CheckResult(
                name=name,
                passed=False,
                detail=f"solution/{label} absent",
                fix=f"Create solution/{label}. See tasks/_template/solution/ for the canonical layout.",
            )
        return CheckResult(name=name, passed=True)

    def _no_environment_data(self, solve_py_text: str | None) -> CheckResult:
        if solve_py_text is None:
            return CheckResult(
                name="solve_py_no_environment_data",
                passed=True,
                detail="solve.py absent (vacuous)",
            )
        hits = [
            (i + 1, line)
            for i, line in enumerate(solve_py_text.splitlines())
            if "environment/data" in line
        ]
        if hits:
            return CheckResult(
                name="solve_py_no_environment_data",
                passed=False,
                detail=f"solve.py references `environment/data/` on {len(hits)} line(s)",
                expanded="\n".join(f"  line {n}: {line.strip()}" for n, line in hits[:10]),
                fix="Replace `environment/data/` with `/home/agent/data/` (or a path relative to it). Per project spec the only canonical data location is tasks/<task>/data/, which is bind-mounted to /home/agent/data/ at runtime — the environment/data/ path must not exist.",
            )
        return CheckResult(name="solve_py_no_environment_data", passed=True)

    def _solve_sh_canonical(self, solve_sh_text: str | None) -> CheckResult:
        if solve_sh_text is None:
            return CheckResult(
                name="solve_sh_canonical",
                passed=True,
                detail="solve.sh absent (vacuous)",
            )
        for pat in _CANONICAL_SOLVE_SH_PATTERNS:
            if pat.search(solve_sh_text):
                return CheckResult(name="solve_sh_canonical", passed=True)
        # Common bad patterns to call out specifically.
        problems: list[str] = []
        if "/home/agent/solution/solve.py" in solve_sh_text:
            problems.append("hardcoded absolute path /home/agent/solution/solve.py")
        if re.search(r'cd\s+/home/agent/solution', solve_sh_text):
            problems.append("cd /home/agent/solution before invoking solve.py")
        if "/solution/solve.py" in solve_sh_text and "/home/agent" not in solve_sh_text:
            problems.append("non-canonical /solution/solve.py path")
        detail = "; ".join(problems) if problems else (
            'no canonical `python3 "$(dirname "$0")/solve.py"` pattern found'
        )
        return CheckResult(
            name="solve_sh_canonical",
            passed=False,
            detail=detail,
            expanded=solve_sh_text[:500],
            fix=(
                "Replace solve.sh body with the canonical CWD-independent invocation:\n"
                "    #!/usr/bin/env bash\n"
                "    set -euo pipefail\n"
                "    python3 \"$(dirname \"$0\")/solve.py\"\n"
                "This works whether the harness invokes solve.sh from /home/agent, /, or anywhere else. "
                "`cd /home/agent/solution` and hardcoded absolute paths both break the agent's container, "
                "which runs solve.sh from a different CWD."
            ),
        )

    def _apis_match_pinned(
        self, inputs: TaskInputs, parsed: ParsedPython | None
    ) -> CheckResult:
        if parsed is None or parsed.tree is None:
            return CheckResult(
                name="solve_py_apis_match_pinned",
                passed=True,
                detail="solve.py absent or unparseable (vacuous)",
            )
        api_versions = _load_api_versions()
        dockerfile_path = inputs.task_dir / "environment" / "Dockerfile"
        if not dockerfile_path.is_file() or not api_versions:
            return CheckResult(
                name="solve_py_apis_match_pinned",
                passed=True,
                detail="Dockerfile absent or api_versions.toml empty (vacuous)",
            )
        pins = _parse_dockerfile_pins(
            dockerfile_path.read_text(encoding="utf-8", errors="replace")
        )
        attrs = attribute_accesses(parsed.tree)
        kwargs = call_keywords(parsed.tree)
        problems: list[str] = []
        # Check attribute accesses like np.trapezoid against api_versions
        for attr in attrs:
            parts = attr.split(".")
            if len(parts) < 2:
                continue
            # Match the leaf attribute name against the api_versions entries.
            for pkg, api_map in api_versions.items():
                pin = pins.get(pkg.lower())
                if pin is None:
                    continue
                api_name = parts[-1]
                min_ver = api_map.get(api_name)
                if min_ver and _version_tuple(pin) < _version_tuple(min_ver):
                    problems.append(
                        f"{attr} requires {pkg} >= {min_ver} but Dockerfile pins {pkg}=={pin}"
                    )
        # Check kwargs (e.g. svds(rng=...)).
        for callee, kw in kwargs:
            for pkg, api_map in api_versions.items():
                pin = pins.get(pkg.lower())
                if pin is None:
                    continue
                key = f"{callee.split('.')[-1]}.{kw}"
                # Also try fully-qualified key (e.g. sparse.linalg.svds.rng).
                full_key_candidates = (key,)
                for entry, min_ver in api_map.items():
                    if entry.endswith(key) or entry == key:
                        if _version_tuple(pin) < _version_tuple(min_ver):
                            problems.append(
                                f"{callee}({kw}=...) requires {pkg} >= {min_ver} "
                                f"but Dockerfile pins {pkg}=={pin}"
                            )
        if problems:
            return CheckResult(
                name="solve_py_apis_match_pinned",
                passed=False,
                detail=f"{len(problems)} API/version mismatch(es)",
                expanded="\n".join(problems[:10]),
                fix="Either bump the pinned version in environment/Dockerfile (`pip install pkg==X`) to one that ships the API you call, OR rewrite solve.py to use the older API surface compatible with the pinned version.",
            )
        return CheckResult(name="solve_py_apis_match_pinned", passed=True)

    def _no_readonly_writes(self, parsed: ParsedPython | None) -> CheckResult:
        if parsed is None or parsed.tree is None:
            return CheckResult(
                name="solve_py_no_readonly_writes",
                passed=True,
                detail="solve.py absent or unparseable (vacuous)",
            )
        targets = write_target_strings(parsed.tree)
        bad = [t for t in targets if any(t.startswith(p) for p in _READONLY_MOUNT_PREFIXES)]
        if bad:
            return CheckResult(
                name="solve_py_no_readonly_writes",
                passed=False,
                detail=f"{len(bad)} write target(s) under read-only mount",
                expanded="\n".join(bad[:10]),
                fix="solve.py is trying to write under /home/agent/data/, which is bind-mounted read-only. Redirect outputs to /home/agent/results/ (writable) or a temp dir.",
            )
        return CheckResult(name="solve_py_no_readonly_writes", passed=True)

    def _no_module_load_argv(self, parsed: ParsedPython | None) -> CheckResult:
        if parsed is None or parsed.tree is None:
            return CheckResult(
                name="solve_py_no_module_load_argv",
                passed=True,
                detail="solve.py absent or unparseable (vacuous)",
            )
        bad: list[str] = []
        for assign in top_level_assignments(parsed.tree):
            if references_args_attribute(assign.value):
                # Skip if it's inside an if __name__ == "__main__": guard
                bad.append(f"line {assign.lineno}: assignment uses args.*")
        if bad:
            return CheckResult(
                name="solve_py_no_module_load_argv",
                passed=False,
                detail=f"{len(bad)} top-level statement(s) reference args.*",
                expanded="\n".join(bad[:5]),
                fix="Move the `args.*`-using code inside `def main(): ...` (or under `if __name__ == \"__main__\":`). Top-level args.* runs at import time, which the verifier triggers and which crashes when no CLI args are supplied.",
            )
        return CheckResult(name="solve_py_no_module_load_argv", passed=True)

    def _json_parses(self, path: Path, name: str) -> CheckResult:
        if not path.is_file():
            return CheckResult(
                name=name,
                passed=True,
                detail=f"{path.name} absent (vacuous)",
            )
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return CheckResult(
                name=name,
                passed=False,
                detail=f"{path.name} parse error at line {exc.lineno} col {exc.colno}: {exc.msg}",
                fix=f"Open {path.name} and fix the JSON at line {exc.lineno} col {exc.colno}. Common causes: trailing comma, unquoted keys, NaN/Infinity (use a sentinel string instead), single quotes.",
            )
        return CheckResult(name=name, passed=True, detail=f"{path.name} valid")

    def _images_openable(self, inputs: TaskInputs) -> CheckResult:
        images = [
            inputs.task_dir / p
            for p in inputs.solution_inventory
            if Path(p).suffix.lower() in _IMAGE_SUFFIXES
        ]
        if not images:
            return CheckResult(
                name="images_in_solution_openable_by_pil",
                passed=True,
                detail="no images under solution/",
            )
        try:
            from PIL import Image  # type: ignore
        except ImportError:
            return CheckResult(
                name="images_in_solution_openable_by_pil",
                passed=False,
                detail="Pillow not installed; cannot verify image openability",
                fix="This is an auto_qc environment problem, not a task problem. Install Pillow in the auto_qc poetry env (pyproject already lists it under [tool.poetry.dependencies]).",
            )
        errors: list[str] = []
        for img in images:
            try:
                with Image.open(img) as im:
                    im.verify()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{img.name}: {exc!r}")
        if errors:
            return CheckResult(
                name="images_in_solution_openable_by_pil",
                passed=False,
                detail=f"{len(errors)} of {len(images)} images unreadable",
                expanded="\n".join(errors),
                fix="Re-generate the listed images from solve.py (PIL/matplotlib defaults). Corrupt or truncated PNG files often come from `git add`-ing a partially-written file or from a crashed solve.sh run.",
            )
        return CheckResult(
            name="images_in_solution_openable_by_pil",
            passed=True,
            detail=f"{len(images)} images opened",
        )
