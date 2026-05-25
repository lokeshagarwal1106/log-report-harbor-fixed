from __future__ import annotations

import re
from pathlib import Path

from ...inputs import TaskInputs
from ..base import Applicability, Applies, CheckResult, ProgrammaticLayer

_RUNTIME_MOUNT_PATHS = (
    "/home/agent/data",
    "/home/agent/results",
    "/tests",
)

# Files that must remain reviewer-only. If a Dockerfile COPYs any of these
_REVIEWER_ONLY_FILES = (
    "golden_solution.md",
    "golden_trajectory.json",
    "golden_answer.json",
    "browsing_sources.md",
    "source_dataset.md",
)

# Browse-implying phrases in instruction.md. Coarse heuristic to flag the
_BROWSE_PHRASES = (
    "ncbi", "uniprot", "pdb", "materials project", "pubchem",
    "semantic scholar", "fetch", "download", "http://", "https://",
    "rest api", "api endpoint",
)

def _parse_dockerfile_copies(dockerfile_text: str) -> list[tuple[str, str]]:
    """Return list of (src, dest) pairs from COPY/ADD lines."""
    out: list[tuple[str, str]] = []
    # Stitch continuations
    lines: list[str] = []
    buf = ""
    for raw in dockerfile_text.splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        if buf:
            line = buf + line
            buf = ""
        lines.append(line)

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not re.match(r"^(COPY|ADD)\b", stripped, re.IGNORECASE):
            continue
        # Strip leading directive
        tail = re.sub(r"^(COPY|ADD)\b", "", stripped, flags=re.IGNORECASE).strip()
        # Strip flag args like --chown=...
        tokens = [t for t in tail.split() if not t.startswith("--")]
        if len(tokens) < 2:
            continue
        dest = tokens[-1]
        for src in tokens[:-1]:
            out.append((src, dest))
    return out

class EnvironmentStatic(ProgrammaticLayer):
    layer_name = "environment_static"
    stage = "environment"
    execution_phase = 1

    critical_checks: frozenset[str] = frozenset({
        "dockerfile_present",
        "reviewer_files_not_copied_to_agent",
    })

    def applicability(self, inputs: TaskInputs) -> Applies:
        if not inputs.environment_inventory:
            return Applies(
                Applicability.NOT_YET_AUTHORED,
                reason="environment/ absent or empty",
            )
        return Applies(Applicability.DISPATCHES)

    def check(self, inputs: TaskInputs) -> list[CheckResult]:
        dockerfile_path = inputs.task_dir / "environment" / "Dockerfile"
        if not dockerfile_path.is_file():
            return [CheckResult(
                name="dockerfile_present",
                passed=False,
                detail="environment/Dockerfile absent",
                fix="Create environment/Dockerfile (see tasks/_template/environment/Dockerfile for the canonical base image and layout).",
            )]

        text = dockerfile_path.read_text(encoding="utf-8", errors="replace")
        build_context = inputs.task_dir / "environment"
        copies = _parse_dockerfile_copies(text)

        return [
            CheckResult(name="dockerfile_present", passed=True),
            self._copy_sources_resolve(copies, build_context),
            self._copy_dest_not_shadowed(copies),
            self._data_reachable_static(inputs, copies),
            self._reviewer_files_not_copied(copies, build_context),
            self._internet_flag_matches_task(inputs),
            self._resource_limits_sane(inputs),
        ]

    def _copy_sources_resolve(
        self, copies: list[tuple[str, str]], build_context: Path
    ) -> CheckResult:
        bad: list[str] = []
        for src, _dest in copies:
            # Skip URL sources for ADD.
            if "://" in src:
                continue
            resolved = (build_context / src).resolve()
            # Must stay inside build context.
            try:
                resolved.relative_to(build_context.resolve())
            except ValueError:
                bad.append(f"{src} escapes build context")
                continue
            if not resolved.exists():
                bad.append(f"{src} (resolved to {resolved}) does not exist")
        if bad:
            return CheckResult(
                name="dockerfile_copy_sources_resolve",
                passed=False,
                detail=f"{len(bad)} COPY source(s) unresolved",
                expanded="\n".join(bad),
                fix="Make every COPY src exist inside environment/ (the docker build context). Move the source file under environment/ or drop the COPY line.",
            )
        return CheckResult(
            name="dockerfile_copy_sources_resolve",
            passed=True,
            detail=f"{len(copies)} COPY/ADD lines resolved",
        )

    def _copy_dest_not_shadowed(
        self, copies: list[tuple[str, str]]
    ) -> CheckResult:
        shadowed: list[str] = []
        for src, dest in copies:
            for mount in _RUNTIME_MOUNT_PATHS:
                # Normalize: trailing-slash insensitive prefix match.
                dest_norm = dest.rstrip("/") + "/"
                mount_norm = mount.rstrip("/") + "/"
                if dest_norm.startswith(mount_norm) or dest_norm == mount_norm:
                    shadowed.append(f"COPY {src} {dest} (shadowed by runtime mount at {mount})")
                    break
        if shadowed:
            return CheckResult(
                name="dockerfile_copy_dest_not_shadowed",
                passed=False,
                detail=f"{len(shadowed)} COPY dest(s) under a runtime mount path",
                expanded="\n".join(shadowed),
                fix=(
                    "At runtime the harness bind-mounts the task's data/ to /home/agent/data, "
                    "results/ to /home/agent/results, and the tests/ dir to /tests — any files "
                    "you COPY into those paths get overwritten and never seen by the agent. "
                    "Two-step fix: (1) delete the shadowed COPY line(s) in environment/Dockerfile; "
                    "(2) delete the tasks/<task>/environment/data/ directory entirely — it "
                    "duplicates the canonical tasks/<task>/data/ dir and must not exist per project spec."
                ),
            )
        return CheckResult(
            name="dockerfile_copy_dest_not_shadowed",
            passed=True,
        )

    def _data_reachable_static(
        self, inputs: TaskInputs, copies: list[tuple[str, str]]
    ) -> CheckResult:
        host_data_files = [p for p in inputs.data_inventory if p.startswith("data/")]
        if not host_data_files:
            return CheckResult(
                name="data_reachable_static",
                passed=True,
                detail="no host data/ files to route",
            )
        # If Dockerfile COPYs from environment/data/ (env-local), warn that
        env_local_data = [
            (src, dest) for src, dest in copies
            if src.startswith("data") or src.startswith("./data")
        ]
        if env_local_data and not any(
            (inputs.task_dir / "environment" / src).exists()
            for src, _ in env_local_data
        ):
            return CheckResult(
                name="data_reachable_static",
                passed=False,
                detail="Dockerfile COPYs `data/` but no environment/data/ exists",
                expanded="\n".join(f"COPY {s} {d}" for s, d in env_local_data),
                fix="Delete the COPY line. Per project spec, the canonical data location is tasks/<task>/data/ (bind-mounted at runtime to /home/agent/data); environment/data/ must not exist.",
            )
        return CheckResult(
            name="data_reachable_static",
            passed=True,
            detail=f"{len(host_data_files)} host data file(s) routed via runtime mount",
        )

    def _reviewer_files_not_copied(
        self, copies: list[tuple[str, str]], build_context: Path
    ) -> CheckResult:
        leaks: list[str] = []
        for src, dest in copies:
            src_name = Path(src).name
            if src_name in _REVIEWER_ONLY_FILES and dest.startswith("/home/agent"):
                leaks.append(f"COPY {src} {dest}")
        if leaks:
            return CheckResult(
                name="reviewer_files_not_copied_to_agent",
                passed=False,
                detail=f"{len(leaks)} reviewer-only file(s) COPYed into /home/agent/",
                expanded="\n".join(leaks),
                fix="Delete these COPY lines. Reviewer-only files (golden_solution.md, golden_trajectory.json, golden_answer.json, browsing_sources.md, source_dataset.md) must never be visible to the agent — they leak the answer.",
            )
        return CheckResult(name="reviewer_files_not_copied_to_agent", passed=True)

    def _internet_flag_matches_task(self, inputs: TaskInputs) -> CheckResult:
        env_section = inputs.task_toml_data.get("environment") or {}
        constraints = inputs.task_toml_data.get("constraints") or {}
        allow_internet = env_section.get("allow_internet", constraints.get("allow_internet"))
        if allow_internet is None:
            return CheckResult(
                name="internet_flag_matches_task",
                passed=True,
                detail="allow_internet unset (vacuous)",
            )
        instruction = (inputs.instruction_text or "").lower()
        browse_hits = [p for p in _BROWSE_PHRASES if p in instruction]
        if allow_internet is False and browse_hits:
            return CheckResult(
                name="internet_flag_matches_task",
                passed=False,
                detail=(
                    f"allow_internet=False but instruction mentions browse-implying "
                    f"phrase(s): {browse_hits[:3]}"
                ),
                fix="Either set allow_internet=true in task.toml [environment] (if the agent really needs to fetch external resources), or rewrite the instruction so it doesn't reference URLs / fetch / APIs / external databases.",
            )
        return CheckResult(
            name="internet_flag_matches_task",
            passed=True,
            detail=f"allow_internet={allow_internet}",
        )

    def _resource_limits_sane(self, inputs: TaskInputs) -> CheckResult:
        # Pull from environment or constraints section.
        env_section = inputs.task_toml_data.get("environment") or {}
        constraints = inputs.task_toml_data.get("constraints") or {}
        cpus = env_section.get("cpus", constraints.get("cpus"))
        memory_mb = env_section.get("memory_mb", constraints.get("memory_mb"))

        problems: list[str] = []
        if cpus is not None and not (isinstance(cpus, int) and cpus >= 1):
            problems.append(f"cpus={cpus!r} not a positive integer")
        if memory_mb is not None and not (isinstance(memory_mb, int) and memory_mb >= 128):
            problems.append(f"memory_mb={memory_mb!r} not a positive int >= 128")

        if problems:
            return CheckResult(
                name="resource_limits_sane",
                passed=False,
                detail="; ".join(problems),
                fix="In task.toml [environment], set cpus to a positive integer (typically 2) and memory_mb to a positive integer >= 128 (typically 4096 or 8192).",
            )
        return CheckResult(
            name="resource_limits_sane",
            passed=True,
            detail=f"cpus={cpus} memory_mb={memory_mb}",
        )
