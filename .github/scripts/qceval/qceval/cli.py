"""qceval CLI.

  qceval run    --project <name> --task <task_dir>
  qceval post   --project <name> --runs <runs_root>
  qceval corpus --project <name> --tasks-root <tasks_root>
  qceval list   [--project <name>]

The engine ships no layers. A run loads the project's checks (manifest.layer_modules)
and the engine runs whatever they register.
"""
from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

from . import engine, report
from .config import load_manifest
from .context import Context, RunGrid, TaskBundle
from .registry import discover, registered

PROJECTS_DIR = Path(__file__).resolve().parent.parent / "projects"


def _project(name: str | None):
    if not name:
        from .config import Manifest
        return Manifest(), None, None, None
    pdir = PROJECTS_DIR / name
    if not pdir.is_dir():
        print(f"::warning:: project '{name}' not found at {pdir}; using default manifest",
              file=sys.stderr)
    manifest = load_manifest(pdir / "manifest.toml")
    adapter = None
    try:
        mod = importlib.import_module(f"projects.{name}.adapter")
        adapter = getattr(mod, "ADAPTER", None) or getattr(mod, "Adapter", lambda: None)()
    except Exception:
        adapter = None
    enabled = None
    et = pdir / "enabled.toml"
    if et.exists():
        try:
            import tomllib
        except ModuleNotFoundError:
            import tomli as tomllib  # type: ignore
        enabled = set(tomllib.loads(et.read_text()).get("enabled", [])) or None
    return manifest, pdir, adapter, enabled


def _compose_layers(manifest, name: str | None) -> None:
    """Load the project's checks. The project declares them in manifest.layer_modules;
    otherwise fall back to a conventionally-named projects.<name>.layers package."""
    if manifest.layer_modules:
        discover(manifest.layer_modules)            # explicit: fail loud on a bad module
    elif name:
        discover([f"projects.{name}.layers"], ignore_missing=True)


def _services(args, adapter):
    from .services import DockerService, HarnessService, LlmService
    llm = docker = harness = None
    model = getattr(args, "model", None)
    if not args.no_llm and LlmService.available(model):
        llm = LlmService(model=model, fallback_model=getattr(args, "fallback", None))
    if not args.no_docker and DockerService.available():
        docker = DockerService()
    if not args.no_harness and HarnessService.available(adapter):
        harness = HarnessService(adapter=adapter)
    return llm, docker, harness


def _emit(results, as_json: bool) -> int:
    decision = report.aggregate(results)
    print(report.to_json(decision) if as_json else report.to_markdown(decision))
    # NEEDS_REVIEW is deliberately advisory/human-routed. Only terminal blocking
    # rejection or infrastructure error fails the process contract.
    return 1 if decision.verdict in ("REJECT", "ERROR") else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog="qceval")
    sub = ap.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project")
    common.add_argument("--json", action="store_true")
    common.add_argument("--model", help="LLM judge model (default gpt-5.6-terra; claude* uses Anthropic)")
    common.add_argument("--fallback", help="fallback LLM model if the primary fails")
    common.add_argument("--phase", nargs="*",
                        help="run only these phases (static/llm/docker/harness/post/corpus)")
    common.add_argument("--no-llm", action="store_true")
    common.add_argument("--no-docker", action="store_true")
    common.add_argument("--no-harness", action="store_true")

    pr = sub.add_parser("run", parents=[common], help="pre-Harbor checks on a task dir")
    pr.add_argument("--task", required=True)
    pr.add_argument("--only", nargs="*")

    pp = sub.add_parser("post", parents=[common], help="post-Harbor checks on a runs root")
    pp.add_argument("--runs", required=True)
    pp.add_argument("--only", nargs="*")

    pc = sub.add_parser("corpus", parents=[common], help="corpus-wide checks over all task dirs")
    pc.add_argument("--tasks-root", required=True)
    pc.add_argument("--only", nargs="*")

    pl = sub.add_parser("list", help="list the composed layer set")
    pl.add_argument("--project")

    args = ap.parse_args(argv)
    manifest, pdir, adapter, enabled = _project(args.project)
    _compose_layers(manifest, args.project)

    if args.cmd == "list":
        for ld in registered():
            req = ",".join(sorted(ld.requires)) or "-"
            print(f"{ld.stage:4} {ld.phase:8} {'block' if ld.blocking else 'advis'} "
                  f"requires={req:18} {ld.name}")
        return 0

    llm, docker, harness = _services(args, adapter)
    common_ctx = dict(manifest=manifest, project_dir=pdir, adapter=adapter,
                      llm=llm, docker=docker, harness=harness)
    phases = set(args.phase) if getattr(args, "phase", None) else None

    if args.cmd == "run":
        ctx = Context(task=TaskBundle(args.task), **common_ctx)
        return _emit(engine.run(ctx, stage="pre", only=args.only, enabled=enabled,
                                only_phases=phases), args.json)

    if args.cmd == "post":
        runs = manifest.eval_run_subdirs or (
            [f"run-{i+1}" for i in range(manifest.runs_per_cell)] if manifest.target_models else None)
        grid = RunGrid(args.runs, expected_models=manifest.target_models or None, expected_runs=runs)
        ctx = Context(runs=grid, **common_ctx)
        return _emit(engine.run(ctx, stage="post", only=args.only, enabled=enabled,
                                only_phases=phases), args.json)

    if args.cmd == "corpus":
        root = Path(args.tasks_root)
        tasks = [TaskBundle(p) for p in sorted(root.iterdir()) if p.is_dir()] if root.is_dir() else []
        ctx = Context(corpus=tasks, **common_ctx)
        return _emit(engine.run(ctx, stage="corpus", only=args.only, enabled=enabled,
                                only_phases=phases), args.json)

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
