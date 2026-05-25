from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .dispatcher import plan, run
from .inputs import load_task_inputs
from .layers import LAYERS

def _all_layer_names() -> list[str]:
    return sorted({cls().layer_name for cls in LAYERS})

def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="auto_qc",
        description="Per-task SciCode QC layers.",
    )
    sub = parser.add_subparsers(dest="cmd")

    plan_p = sub.add_parser("plan", help="Emit applicability manifest only")
    plan_p.add_argument("--task-dir", required=True)
    plan_p.add_argument("--out", default=None)

    run_p = sub.add_parser("run", help="Run all applicable layers")
    run_p.add_argument("--task-dir", required=True)
    run_p.add_argument("--out", default=None)
    run_p.add_argument(
        "--layer",
        action="append",
        choices=_all_layer_names(),
        default=None,
        help="Restrict to a specific layer (repeatable).",
    )
    run_p.add_argument(
        "--phase",
        default=None,
        help=(
            "Restrict to execution phases: '1' / '4' / '2,3'. "
            "Default = all phases. Phase 1 = static (sub-second), "
            "Phase 2 = docker probe, Phase 3 = docker run, Phase 4 = LLM. "
            "Used by CI to fan out per-phase jobs in parallel."
        ),
    )

    # Backward-compat: python -m auto_qc --task-dir X -> run
    parser.add_argument("--task-dir", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument(
        "--layer",
        action="append",
        choices=_all_layer_names(),
        default=None,
    )
    parser.add_argument("--phase", default=None)

    return parser.parse_args(argv)

def _parse_phase_arg(phase: str | None) -> set[int] | None:
    """Parse --phase value into a set of phase ints, or None for all."""
    if not phase:
        return None
    out: set[int] = set()
    for chunk in phase.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            n = int(chunk)
        except ValueError:
            raise SystemExit(f"--phase value {chunk!r} is not an integer")
        if n not in (1, 2, 3, 4):
            raise SystemExit(f"--phase {n} out of range; valid phases are 1, 2, 3, 4")
        out.add(n)
    return out or None

def _emit(payload, out: str | None) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True)
    if out is None:
        print(text)
    else:
        Path(out).write_text(text, encoding="utf-8")

def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    cmd = args.cmd or ("run" if args.task_dir else None)
    if cmd is None:
        print("usage: python -m auto_qc {plan|run} --task-dir <path>", file=sys.stderr)
        return 2

    task_dir = Path(args.task_dir).resolve()
    inputs = load_task_inputs(task_dir)

    if cmd == "plan":
        manifest = plan(inputs)
        payload = {
            "task_dir": str(task_dir),
            "task_type": inputs.task_type,
            "planned": [p.to_dict() for p in manifest],
        }
        _emit(payload, args.out)
        return 0

    if cmd == "run":
        phases = _parse_phase_arg(args.phase)
        results = run(inputs, force_layers=args.layer, phases=phases)
        payload = {
            "task_dir": str(task_dir),
            "task_type": inputs.task_type,
            "phases": sorted(phases) if phases else None,
            "results": [r.to_dict() for r in results],
        }
        _emit(payload, args.out)
        # Exit code policy:
        if any(r.verdict == "REJECT" for r in results):
            return 2
        if any(r.verdict == "ERROR" for r in results):
            return 1
        return 0

    print(f"unknown command: {cmd!r}", file=sys.stderr)
    return 2

if __name__ == "__main__":
    sys.exit(main())
