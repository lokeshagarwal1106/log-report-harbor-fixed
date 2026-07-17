#!/usr/bin/env python3
"""Apply the fail-closed Harbor agent-phase network policy to a staged task."""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path
from typing import Any


_AGENT_HEADER_RE = re.compile(r"^\s*\[agent\]\s*(?:#.*)?$", re.MULTILINE)


def _fail(message: str) -> None:
    raise ValueError(f"cannot apply eval-baseline network policy: {message}")


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        _fail(f"{label} must be a TOML table")
    return value


def _require_public(config: dict[str, Any], label: str) -> None:
    mode = config.get("network_mode", "public")
    hosts = config.get("allowed_hosts")
    legacy_allow_internet = config.get("allow_internet")
    if (
        mode != "public"
        or hosts not in (None, [])
        or legacy_allow_internet not in (None, True)
    ):
        _fail(
            f"{label} must remain public so setup and verification can reach "
            "package registries and the LLM judge"
        )


def _require_empty_allowlist(config: dict[str, Any], label: str) -> None:
    mode = config.get("network_mode")
    hosts = config.get("allowed_hosts")
    if mode != "allowlist" or hosts not in (None, []):
        _fail(
            f'{label} must use network_mode="allowlist" with no task-defined '
            "hosts; run_baseline.sh supplies only the selected provider API"
        )


def _validate_step_overrides(document: dict[str, Any]) -> None:
    steps = document.get("steps", [])
    if not isinstance(steps, list):
        _fail("steps must be an array of tables")

    for index, raw_step in enumerate(steps):
        step = _mapping(raw_step, f"steps[{index}]")
        agent = _mapping(step.get("agent"), f"steps[{index}].agent")
        if "network_mode" in agent or "allowed_hosts" in agent:
            _require_empty_allowlist(agent, f"steps[{index}].agent")

        verifier = _mapping(step.get("verifier"), f"steps[{index}].verifier")
        if "network_mode" in verifier or "allowed_hosts" in verifier:
            _require_public(verifier, f"steps[{index}].verifier")
        verifier_environment = _mapping(
            verifier.get("environment"), f"steps[{index}].verifier.environment"
        )
        _require_public(
            verifier_environment, f"steps[{index}].verifier.environment"
        )


def configure(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    try:
        document = tomllib.loads(source)
    except tomllib.TOMLDecodeError as exc:
        _fail(f"{path} is not valid TOML: {exc}")

    environment = _mapping(document.get("environment"), "environment")
    verifier = _mapping(document.get("verifier"), "verifier")
    _require_public(environment, "environment")
    _require_public(verifier, "verifier")
    verifier_environment = _mapping(
        verifier.get("environment"), "verifier.environment"
    )
    _require_public(verifier_environment, "verifier.environment")
    _validate_step_overrides(document)

    raw_agent = document.get("agent")
    if raw_agent is not None:
        agent = _mapping(raw_agent, "agent")
        if "network_mode" in agent or "allowed_hosts" in agent:
            _require_empty_allowlist(agent, "agent")
            return

        header = _AGENT_HEADER_RE.search(source)
        if header is None:
            _fail("an implicit/dotted [agent] table cannot be patched safely")
        insertion = '\nnetwork_mode = "allowlist"\nallowed_hosts = []'
        source = source[: header.end()] + insertion + source[header.end() :]
    else:
        source = source.rstrip("\n") + (
            '\n\n[agent]\nnetwork_mode = "allowlist"\nallowed_hosts = []\n'
        )

    # Parse the result before replacing the staged file, so a bug in this helper
    # fails closed without leaving malformed task configuration behind — and
    # verify the policy landed on the REAL [agent] table, not on a lookalike
    # line inside a multiline string (where the header regex could match).
    patched = tomllib.loads(source)
    patched_agent = patched.get("agent")
    if (
        not isinstance(patched_agent, dict)
        or patched_agent.get("network_mode") != "allowlist"
        or patched_agent.get("allowed_hosts") != []
    ):
        _fail(
            "policy injection did not land on the real [agent] table "
            "(a '[agent]' line inside a string value can shadow the header)"
        )
    path.write_text(source, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("task_toml", type=Path)
    args = parser.parse_args()
    try:
        configure(args.task_toml)
    except (OSError, ValueError) as exc:
        print(f"configure_agent_network: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
