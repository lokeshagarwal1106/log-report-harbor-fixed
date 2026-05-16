#!/usr/bin/env python3
"""Evaluate SciCode rubrics against completed eval runs with Codex CLI."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
RUN_DIR = ROOT / "runs"

DEFAULT_MODEL = "gpt-5.5"
DEFAULT_REASONING_EFFORT = "medium"
DEFAULT_SERVICE_TIER = "fast"

SKIP_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "node_modules",
}

SKIP_FILE_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".tmp",
}


@dataclass(frozen=True)
class EvalRun:
    run_id: str
    root: Path
    trajectory: Path
    results_dir: Path


@dataclass(frozen=True)
class TaskPaths:
    root: Path
    name: str
    instruction: Path
    data_dir: Path
    eval_dir: Path
    rubric_json: Path
    output_json: Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate tests/rubric.json against all completed eval runs under "
            "a SciCode task directory and write rubric_eval.json."
        )
    )
    parser.add_argument(
        "task_dir",
        type=Path,
        help="Path to a SciCode task directory containing instruction.md, data/, and eval/.",
    )
    parser.add_argument(
        "--rubric",
        type=Path,
        default=None,
        help="Rubric JSON path. Defaults to <task_dir>/tests/rubric.json.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output JSON path. Defaults to the rubric directory as rubric_eval.json.",
    )
    parser.add_argument(
        "--run",
        action="append",
        default=[],
        help=(
            "Evaluate only matching run ids or eval-relative run paths. "
            "May be passed multiple times."
        ),
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="Codex model used as rubric judge.",
    )
    parser.add_argument(
        "--reasoning-effort",
        default=DEFAULT_REASONING_EFFORT,
        help="Codex model_reasoning_effort value.",
    )
    parser.add_argument(
        "--service-tier",
        default=DEFAULT_SERVICE_TIER,
        help="Codex service_tier value.",
    )
    parser.add_argument(
        "--key",
        action="store_true",
        help=(
            "Force authentication with the API key in .env. Fail if no "
            "openai-key/openai-api-key entry is present; do not use an existing "
            "Codex login."
        ),
    )
    parser.add_argument(
        "--keep-artifacts",
        action="store_true",
        help="Keep per-run prompts, raw judge outputs, and copied contexts under runs/.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print progress messages to stderr. Stdout is always reserved for final JSON.",
    )
    return parser.parse_args()


def read_text(path: Path, limit: int | None = None) -> str:
    data = path.read_bytes()
    if limit is not None:
        data = data[:limit]
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_json(path: Path, data: dict[str, Any]) -> None:
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def require_file(path: Path, label: str) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"{label} is required and must be a file: {path}")
    return path


def require_dir(path: Path, label: str) -> Path:
    if not path.is_dir():
        raise NotADirectoryError(f"{label} is required and must be a directory: {path}")
    return path


def safe_slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip())
    slug = slug.strip(".-")
    return slug or "task"


def discover_task(args: argparse.Namespace) -> TaskPaths:
    root = args.task_dir.expanduser().resolve(strict=True)
    require_dir(root, "task directory")

    rubric_json = (
        args.rubric.expanduser().resolve(strict=True)
        if args.rubric is not None
        else root / "tests" / "rubric.json"
    )
    output_json = (
        args.output.expanduser().resolve()
        if args.output is not None
        else rubric_json.parent / "rubric_eval.json"
    )

    return TaskPaths(
        root=root,
        name=root.name,
        instruction=require_file(root / "instruction.md", "instruction.md"),
        data_dir=require_dir(root / "data", "data/"),
        eval_dir=require_dir(root / "eval", "eval/"),
        rubric_json=require_file(rubric_json, "rubric JSON"),
        output_json=output_json,
    )


def normalize_run_filter(value: str) -> str:
    return value.replace("\\", "/").strip("/")


def discover_eval_runs(task: TaskPaths, requested_runs: list[str]) -> list[EvalRun]:
    requested = {normalize_run_filter(value) for value in requested_runs}
    discovered: dict[str, EvalRun] = {}

    for trajectory in sorted(task.eval_dir.rglob("trajectory.json")):
        if trajectory.parent.name != "run":
            continue

        run_root = trajectory.parent.parent
        results_candidates = [
            run_root / "results",
            run_root / "run" / "results",
        ]
        results_dir = next((path for path in results_candidates if path.is_dir()), None)
        if results_dir is None:
            continue

        run_id = run_root.relative_to(task.eval_dir).as_posix()
        if requested and run_id not in requested and run_root.name not in requested:
            continue

        discovered[run_id] = EvalRun(
            run_id=run_id,
            root=run_root,
            trajectory=trajectory,
            results_dir=results_dir,
        )

    if requested:
        found = set(discovered)
        found.update(run.root.name for run in discovered.values())
        missing = sorted(requested - found)
        if missing:
            raise FileNotFoundError(
                "Requested eval run(s) not found or missing trajectory/results: "
                + ", ".join(missing)
            )

    runs = [discovered[key] for key in sorted(discovered)]
    if not runs:
        raise FileNotFoundError(
            f"No eval runs with run/trajectory.json and results/ were found under {task.eval_dir}"
        )
    return runs


def load_rubrics(path: Path) -> list[dict[str, Any]]:
    data = json.loads(read_text(path))
    rubrics = data.get("rubrics")
    if not isinstance(rubrics, list) or not rubrics:
        raise ValueError("rubric JSON must contain a non-empty top-level rubrics array")

    seen_ids: set[int] = set()
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(rubrics, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"rubric item {index} must be a JSON object")
        missing = [
            key
            for key in ("id", "category", "weight", "criterion", "description")
            if key not in item
        ]
        if missing:
            raise ValueError(f"rubric item {index} is missing {missing}")
        item_id = item["id"]
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            raise ValueError(f"rubric item {index} id must be an integer")
        if item_id in seen_ids:
            raise ValueError(f"duplicate rubric id: {item_id}")
        seen_ids.add(item_id)
        weight = item["weight"]
        if isinstance(weight, bool) or not isinstance(weight, int) or weight <= 0:
            raise ValueError(f"rubric item {item_id} weight must be a positive integer")
        for key in ("category", "criterion", "description"):
            if not isinstance(item[key], str) or not item[key].strip():
                raise ValueError(f"rubric item {item_id} {key} must be a non-empty string")
        if "source" in item and (
            not isinstance(item["source"], str) or not item["source"].strip()
        ):
            raise ValueError(f"rubric item {item_id} source must be a non-empty string")
        if "process_evaluation" in item and not isinstance(
            item["process_evaluation"], bool
        ):
            raise ValueError(f"rubric item {item_id} process_evaluation must be boolean")
        normalized.append(item)

    return sorted(normalized, key=lambda item: item["id"])


def should_skip_dir(name: str) -> bool:
    return name in SKIP_DIR_NAMES


def should_skip_file(path: Path) -> bool:
    return path.suffix.lower() in SKIP_FILE_SUFFIXES


def detect_file_kind(path: Path) -> str:
    try:
        sample = path.read_bytes()[:4096]
    except OSError:
        return "unknown"
    if b"\x00" in sample:
        return "binary"
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        return "binary"
    return "text"


def copy_file_with_manifest(
    src: Path,
    dst: Path,
    rel_path: Path,
    manifest: list[dict[str, Any]],
) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    manifest.append(
        {
            "path": rel_path.as_posix(),
            "bytes": src.stat().st_size,
            "kind": detect_file_kind(src),
        }
    )


def copy_tree_with_manifest(
    src: Path,
    dst: Path,
    rel_prefix: Path,
    manifest: list[dict[str, Any]],
) -> None:
    if src.is_file():
        if not should_skip_file(src):
            copy_file_with_manifest(src, dst, rel_prefix, manifest)
        return

    for current_root, dir_names, file_names in os.walk(src):
        current = Path(current_root)
        dir_names[:] = sorted(name for name in dir_names if not should_skip_dir(name))
        rel_current = current.relative_to(src)
        (dst / rel_current).mkdir(parents=True, exist_ok=True)
        for file_name in sorted(file_names):
            file_path = current / file_name
            if should_skip_file(file_path):
                continue
            rel = rel_current / file_name
            copy_file_with_manifest(
                file_path,
                dst / rel,
                rel_prefix / rel,
                manifest,
            )


def render_manifest(manifest: list[dict[str, Any]]) -> str:
    rows = sorted(manifest, key=lambda item: item["path"])
    lines = [
        "# Context Manifest",
        "",
        "| Path | Bytes | Kind |",
        "|---|---:|---|",
    ]
    for item in rows:
        lines.append(f"| `{item['path']}` | {item['bytes']} | {item['kind']} |")
    lines.append("")
    return "\n".join(lines)


def build_context(
    task: TaskPaths,
    run: EvalRun,
    rubrics: list[dict[str, Any]],
    context_root: Path,
    artifact_dir: Path,
) -> None:
    manifest: list[dict[str, Any]] = []

    copy_file_with_manifest(
        task.instruction,
        context_root / "instruction.md",
        Path("instruction.md"),
        manifest,
    )
    copy_tree_with_manifest(
        task.data_dir,
        context_root / "data",
        Path("data"),
        manifest,
    )

    eval_run_root = context_root / "eval" / run.run_id
    copy_file_with_manifest(
        run.trajectory,
        eval_run_root / "run" / "trajectory.json",
        Path("eval") / run.run_id / "run" / "trajectory.json",
        manifest,
    )
    results_rel = (
        Path("eval")
        / run.run_id
        / (
            "run/results"
            if run.results_dir.parent.name == "run"
            else "results"
        )
    )
    copy_tree_with_manifest(
        run.results_dir,
        eval_run_root / ("run/results" if run.results_dir.parent.name == "run" else "results"),
        results_rel,
        manifest,
    )

    write_json(context_root / "rubrics_under_evaluation.json", {"rubrics": rubrics})
    manifest.append(
        {
            "path": "rubrics_under_evaluation.json",
            "bytes": (context_root / "rubrics_under_evaluation.json").stat().st_size,
            "kind": "text",
        }
    )

    manifest_text = render_manifest(manifest)
    write_text(context_root / "CONTEXT_MANIFEST.md", manifest_text)
    write_text(artifact_dir / "context-manifest.md", manifest_text)


def xml_block(tag: str, content: str, **attrs: str) -> str:
    attr_text = "".join(f' {key}="{value}"' for key, value in attrs.items())
    return f"<{tag}{attr_text}>\n{content.rstrip()}\n</{tag}>"


def compact_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def build_prompt(task: TaskPaths, run: EvalRun, rubrics: list[dict[str, Any]]) -> str:
    results_rel = (
        f"eval/{run.run_id}/run/results"
        if run.results_dir.parent.name == "run"
        else f"eval/{run.run_id}/results"
    )
    parts = [
        "# Task",
        (
            "Evaluate whether a completed SciCode eval run satisfies each rubric "
            "criterion. Use strict binary PASS/FAIL judgments."
        ),
        "",
        "# Visible Context",
        "You are in a read-only context with only these task materials:",
        "- instruction.md",
        "- data/",
        f"- eval/{run.run_id}/run/trajectory.json",
        f"- {results_rel}/",
        "- rubrics_under_evaluation.json",
        "",
        "Do not assume access to golden_solution.md, solution/, hidden tests, or any other eval run.",
        "Use instruction.md and data/ to understand the requested work.",
        f"Use {results_rel}/ for the submitted final artifacts.",
        (
            f"Use eval/{run.run_id}/run/trajectory.json for process-evaluation "
            "criteria and claims about what the agent did before final submission."
        ),
        "If evidence is absent, ambiguous, or only implied, the criterion fails.",
        "",
        "# Rubrics",
        xml_block("rubrics_under_evaluation", compact_json({"rubrics": rubrics})),
        "",
        "# Output Contract",
        "Return only one raw JSON object. Do not wrap it in a markdown fence.",
        "Do not include commentary outside the JSON.",
        "The JSON object must have exactly this shape:",
        "{",
        '  "criteria": [',
        '    {"id": 1, "verdict": "PASS", "reasoning": "Brief evidence-based explanation."}',
        "  ]",
        "}",
        "Return exactly one criteria item for every rubric id in rubrics_under_evaluation.json.",
        'Each verdict must be exactly "PASS" or "FAIL".',
        "Reasoning must be concise and must cite the artifact or trajectory evidence used.",
    ]
    return "\n".join(parts).rstrip() + "\n"


def find_codex() -> str:
    codex = shutil.which("codex")
    if not codex:
        raise FileNotFoundError("Could not find 'codex' on PATH")
    return codex


def is_codex_logged_in(codex: str) -> bool:
    result = subprocess.run(
        [codex, "login", "status"],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    status_text = result.stdout + result.stderr
    return result.returncode == 0 and "Logged in" in status_text


def load_env_api_key() -> str | None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return None

    for raw_line in read_text(env_path).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue

        normalized = key.strip().lower().replace("-", "_")
        if normalized in {"openai_key", "openai_api_key"}:
            value = value.strip().strip('"').strip("'")
            return value or None
    return None


def login_with_temp_api_key(
    codex: str, api_key: str
) -> tuple[dict[str, str], tempfile.TemporaryDirectory[str]]:
    temp_home = tempfile.TemporaryDirectory(prefix=".codex-rubric-eval-auth-", dir=ROOT)
    env = os.environ.copy()
    env["CODEX_HOME"] = temp_home.name

    result = subprocess.run(
        [codex, "login", "--with-api-key"],
        cwd=ROOT,
        env=env,
        input=api_key + "\n",
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        temp_home.cleanup()
        raise RuntimeError(
            "Codex API-key login failed. stdout:\n"
            f"{result.stdout}\n\nstderr:\n{result.stderr}"
        )
    return env, temp_home


def codex_env(
    codex: str,
    force_api_key: bool = False,
) -> tuple[dict[str, str], tempfile.TemporaryDirectory[str] | None, str]:
    if not force_api_key and is_codex_logged_in(codex):
        return os.environ.copy(), None, "existing Codex login"

    api_key = load_env_api_key()
    if not api_key:
        raise RuntimeError(
            "No openai-key/openai-api-key entry was found in .env"
            + ("; --key requires .env API-key authentication" if force_api_key else "")
        )

    env, temp_home = login_with_temp_api_key(codex, api_key)
    return env, temp_home, ".env API key via temporary Codex login"


def run_codex(
    prompt: str,
    context_root: Path,
    output_path: Path,
    args: argparse.Namespace,
) -> str:
    codex = find_codex()
    env, temp_home, auth_mode = codex_env(codex, force_api_key=args.key)
    if args.verbose:
        print(f"Using {auth_mode}.", file=sys.stderr)
        print(
            "Running Codex CLI with "
            f"model={args.model}, service_tier={args.service_tier}, "
            f"model_reasoning_effort={args.reasoning_effort}.",
            file=sys.stderr,
        )

    cmd = [
        codex,
        "-a",
        "never",
        "exec",
        "--skip-git-repo-check",
        "-C",
        str(context_root),
        "-m",
        args.model,
        "-c",
        f'model_reasoning_effort="{args.reasoning_effort}"',
        "-c",
        f'service_tier="{args.service_tier}"',
        "-s",
        "read-only",
        "-o",
        str(output_path),
        "-",
    ]

    try:
        result = subprocess.run(
            cmd,
            cwd=context_root,
            env=env,
            input=prompt,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
    finally:
        if temp_home is not None:
            temp_home.cleanup()

    if result.returncode != 0:
        raise RuntimeError(
            "Codex rubric evaluation failed. stdout:\n"
            f"{result.stdout}\n\nstderr:\n{result.stderr}"
        )

    if output_path.is_file():
        return read_text(output_path).strip()
    return result.stdout.strip()


def parse_json_output(raw: str, label: str) -> dict[str, Any]:
    text = raw.strip()
    if not text:
        raise ValueError(f"{label} output is empty")
    if text.startswith("```") or text.endswith("```"):
        raise ValueError(f"{label} output must be raw JSON, not a markdown code fence")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} output is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} output must be a JSON object")
    return data


def normalize_verdict(value: Any, item_id: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"criterion {item_id} verdict must be a string")
    verdict = value.strip().upper()
    if verdict not in {"PASS", "FAIL"}:
        raise ValueError(f"criterion {item_id} verdict must be PASS or FAIL, got {value!r}")
    return verdict


def validate_judgement(
    data: dict[str, Any],
    rubrics: list[dict[str, Any]],
    label: str,
) -> list[dict[str, Any]]:
    criteria = data.get("criteria")
    if not isinstance(criteria, list):
        raise ValueError(f"{label} JSON must contain a criteria array")

    expected_ids = [item["id"] for item in rubrics]
    by_id: dict[int, dict[str, Any]] = {}
    for entry in criteria:
        if not isinstance(entry, dict):
            raise ValueError(f"{label} criteria entries must be JSON objects")
        item_id = entry.get("id")
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            raise ValueError(f"{label} criteria entry has invalid id: {item_id!r}")
        if item_id in by_id:
            raise ValueError(f"{label} has duplicate criterion id: {item_id}")
        by_id[item_id] = entry

    got_ids = sorted(by_id)
    if got_ids != expected_ids:
        raise ValueError(f"{label} criterion ids must be {expected_ids}, got {got_ids}")

    judged: list[dict[str, Any]] = []
    for rubric in rubrics:
        item_id = rubric["id"]
        entry = by_id[item_id]
        verdict = normalize_verdict(entry.get("verdict"), item_id)
        reasoning = entry.get("reasoning")
        if not isinstance(reasoning, str) or not reasoning.strip():
            raise ValueError(f"criterion {item_id} reasoning must be a non-empty string")
        judged.append(
            {
                "id": item_id,
                "category": rubric["category"],
                "weight": rubric["weight"],
                "criterion": rubric["criterion"],
                "verdict": verdict,
                "reasoning": reasoning.strip(),
            }
        )
    return judged


def score_run(
    run: EvalRun,
    task: TaskPaths,
    criteria: list[dict[str, Any]],
) -> dict[str, Any]:
    total_weight = sum(item["weight"] for item in criteria)
    awarded_weight = sum(
        item["weight"] for item in criteria if item["verdict"] == "PASS"
    )
    score_fraction = awarded_weight / total_weight if total_weight else 0.0
    return {
        "run": run.run_id,
        "trajectory_path": run.trajectory.relative_to(task.root).as_posix(),
        "results_path": run.results_dir.relative_to(task.root).as_posix(),
        "score_fraction": round(score_fraction, 4),
        "awarded_weight": awarded_weight,
        "total_weight": total_weight,
        "criteria": criteria,
    }


def evaluate_run(
    task: TaskPaths,
    run: EvalRun,
    rubrics: list[dict[str, Any]],
    outer_artifact_dir: Path,
    args: argparse.Namespace,
) -> dict[str, Any]:
    run_artifact_dir = outer_artifact_dir / safe_slug(run.run_id)
    run_artifact_dir.mkdir(parents=True, exist_ok=True)

    context_manager: tempfile.TemporaryDirectory[str] | None = None
    if args.keep_artifacts:
        context_root = run_artifact_dir / "context"
        if context_root.exists():
            shutil.rmtree(context_root)
        context_root.mkdir(parents=True)
    else:
        context_manager = tempfile.TemporaryDirectory(
            prefix=f"context-{safe_slug(run.run_id)}-", dir=outer_artifact_dir
        )
        context_root = Path(context_manager.name)

    try:
        build_context(task, run, rubrics, context_root, run_artifact_dir)
        prompt = build_prompt(task, run, rubrics)
        prompt_path = run_artifact_dir / "judge-prompt.md"
        raw_path = run_artifact_dir / "judge-raw.txt"
        write_text(prompt_path, prompt)
        raw = run_codex(prompt, context_root, raw_path, args)
        if not raw_path.exists():
            write_text(raw_path, raw + "\n")
        try:
            criteria = validate_judgement(
                parse_json_output(raw, f"run {run.run_id} judgement"),
                rubrics,
                f"run {run.run_id} judgement",
            )
        except Exception as exc:
            write_text(run_artifact_dir / "judge-invalid.txt", raw + "\n")
            write_text(
                run_artifact_dir / "judge-error.txt",
                f"{type(exc).__name__}: {exc}\n",
            )
            raise
        scored = score_run(run, task, criteria)
        write_json(run_artifact_dir / "rubric-eval-run.json", scored)
        return scored
    finally:
        if context_manager is not None:
            context_manager.cleanup()


def main() -> int:
    args = parse_args()
    timestamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")

    try:
        task = discover_task(args)
        rubrics = load_rubrics(task.rubric_json)
        runs = discover_eval_runs(task, args.run)

        artifact_dir = RUN_DIR / f"{safe_slug(task.name)}-rubric-eval-{timestamp}"
        artifact_dir.mkdir(parents=True, exist_ok=False)
        if args.verbose:
            print(f"Run artifacts: {artifact_dir}", file=sys.stderr)
            print(f"Discovered {len(runs)} eval run(s).", file=sys.stderr)

        evaluated_runs = [
            evaluate_run(task, run, rubrics, artifact_dir, args) for run in runs
        ]

        output = {
            "task": task.name,
            "task_dir": str(task.root),
            "rubric_path": str(task.rubric_json),
            "generated_at": dt.datetime.now(dt.timezone.utc)
            .replace(microsecond=0)
            .isoformat(),
            "runs": evaluated_runs,
            "summary": {
                "run_count": len(evaluated_runs),
                "average_score_fraction": round(
                    sum(run["score_fraction"] for run in evaluated_runs)
                    / len(evaluated_runs),
                    4,
                )
                if evaluated_runs
                else 0.0,
            },
        }

        write_json(task.output_json, output)
        write_json(artifact_dir / "rubric_eval.json", output)
        print(json.dumps(output, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
