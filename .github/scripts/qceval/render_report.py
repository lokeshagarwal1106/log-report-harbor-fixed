#!/usr/bin/env python3
"""Render qceval phase outputs into a single PR comment, folding in eval + rubric status.

Usage: render_report.py <qc_json_dir> <task_path> [--pending eval,rubric] [--expect static,llm,docker]

Reads every phase artifact JSON under <qc_json_dir> (recursively, so both a flat dir and
`gh run download`'s per-artifact subdirs work), renders a grouped markdown report
(per-dimension rationale for each non-passing check), appends the eval/rubric status read
from <task_path>, and prints it to stdout. --pending marks sections whose re-run is
expected to follow this change (callers: auto-qc.yml report, qc-aggregate.yml). --expect
names the phases that MUST be present; a missing/unparseable one renders as ERROR so a
crashed phase command cannot silently pass the gate. The output carries two HTML markers:
`<!-- qc-aggregate-sticky -->` (identifies the sticky comment to update in place) and
`<!-- worst:VERDICT -->` (parsed by the Auto QC gate).
"""
from __future__ import annotations

import glob
import json
import os
import sys
from pathlib import Path

RANK = {"REJECT": 3, "ERROR": 2, "NEEDS_REVIEW": 1, "APPROVE": 0, "SKIPPED": 0}
BADGE = {"APPROVE": "✅ APPROVE", "NEEDS_REVIEW": "🟡 NEEDS_REVIEW",
         "REJECT": "❌ REJECT", "ERROR": "⚠️ ERROR", "SKIPPED": "➖ SKIPPED"}
STICKY_MARKER = "<!-- qc-aggregate-sticky -->"


def _load(qc_dir: str):
    out = []
    for f in sorted(glob.glob(os.path.join(qc_dir, "**", "*.json"), recursive=True)):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if not isinstance(d, dict) or "results" not in d:
            continue  # not a qceval phase artifact
        # name the phase from the file (static.json) or its artifact dir (qceval-static/)
        name = Path(f).stem.replace("qceval-", "")
        out.append((name, d))
    return out


def _find_reward(d: Path):
    for rel in ("reward.txt", "verifier/reward.txt", "run/reward.txt"):
        p = d / rel
        if p.is_file():
            try:
                return round(float(p.read_text().strip()), 3)
            except Exception:
                pass
    # eval-baseline's store_run.py commits eval/<combo>/run/reward.json + meta.json
    # with a final_reward key; the others are older/alternate layouts.
    for rel in ("run/reward.json", "meta.json", "reward_details.json", "result.json"):
        p = d / rel
        if p.is_file():
            try:
                o = json.loads(p.read_text())
                for k in ("final_reward", "reward", "score"):
                    if isinstance(o.get(k), (int, float)):
                        return round(float(o[k]), 3)
            except Exception:
                pass
    return None


def _eval_rubric(task: str, pending: set[str]):
    if not task or not Path(task).is_dir():
        return []
    s = ["### Eval & rubric status", ""]
    evald = Path(task) / "eval"
    line = None
    if evald.is_dir():
        models = [p.name for p in sorted(evald.iterdir()) if p.is_dir()]
        if models:
            parts = []
            for m in models:
                rw = _find_reward(evald / m)
                parts.append(f"`{m}`={rw}" if rw is not None else f"`{m}`")
            line = f"- **Eval Baseline**: {', '.join(parts)}"
            if "eval" in pending:
                line += " — ⏳ re-run pending for this change (showing last committed results)"
        else:
            line = "- **Eval Baseline**: `eval/` present but empty"
    if line is None:
        line = ("- **Eval Baseline**: ⏳ run pending (chains after Auto QC)"
                if "eval" in pending else "- **Eval Baseline**: not yet run")
    s.append(line)
    tests = Path(task) / "tests"
    expert = (tests / "rubric.json").is_file()
    synth = (tests / "synth" / "rubric.json").is_file() or (tests / "rubric.refined.json").is_file()
    rline = (f"- **Rubric**: expert={'present' if expert else 'missing'}, "
             f"synth={'present' if synth else 'not yet generated'}")
    if "rubric" in pending:
        rline += " — ⏳ synth re-run pending (chains after Eval Baseline)"
    s.append(rline)
    return s


def _flag(args: list[str], name: str) -> set[str]:
    if name not in args:
        return set()
    i = args.index(name)
    vals = set()
    if i + 1 < len(args):
        vals = {p.strip() for p in args[i + 1].split(",") if p.strip()}
    del args[i:i + 2]
    return vals


def main():
    args = list(sys.argv[1:])
    pending = _flag(args, "--pending")
    expect = _flag(args, "--expect")
    qc_dir = args[0] if args else "."
    task = args[1] if len(args) > 1 else ""
    phases = _load(qc_dir)

    worst = "APPROVE"
    rows, blocking, advisory = [], [], []

    # A phase whose artifact is missing or unparseable must fail the gate loudly,
    # not silently drop out of the aggregation (its command may have crashed).
    missing = sorted(expect - {n for n, _ in phases})
    for name in missing:
        worst = "ERROR"
        blocking.append((name, name, "ERROR", [],
                         "phase artifact missing or unparseable (command crashed?)"))
    for _name, d in phases:
        v = d.get("verdict", "")
        if RANK.get(v, 0) > RANK.get(worst, 0):
            worst = v
        for r in d.get("results", []):
            rv = r.get("verdict")
            rows.append(rv)
            if rv in ("REJECT", "ERROR", "NEEDS_REVIEW"):
                fails = [c for c in r.get("checks", []) if not c.get("passed")]
                entry = (r.get("layer_name"), r.get("phase"), rv, fails,
                         (r.get("notes") or r.get("error") or ""))
                (blocking if rv in ("REJECT", "ERROR") else advisory).append(entry)

    out = [f"## qceval QC: {BADGE.get(worst, worst)}"]
    if task:
        out.append(f"Task: `{task}`")
    out.append("")
    if phases or missing:
        out += ["| phase | verdict |", "|---|---|"]
        out += [f"| {n} | {BADGE.get(d.get('verdict',''), d.get('verdict',''))} |" for n, d in phases]
        out += [f"| {n} | ⚠️ MISSING |" for n in missing]
        out.append("")

    def group(title: str, items: list):
        if not items:
            return
        out.append(f"### {title}")
        for layer, phase, rv, fails, note in items:
            out.append(f"- **`{layer}`** [{phase}] — {rv}" + (f" ({note})" if note else ""))
            for c in fails:
                mark = "🔴" if c.get("severity") == "critical" else "🟠"
                detail = (c.get("detail") or "").strip()
                out.append(f"  - {mark} `{c.get('name')}`: {detail}")
                if c.get("fix"):
                    out.append(f"    - _fix:_ {c['fix']}")
        out.append("")

    group("Blocking failures", blocking)
    group("Advisory findings", advisory)

    passed = sum(1 for v in rows if v == "APPROVE")
    skipped = sum(1 for v in rows if v == "SKIPPED")
    out.append(f"_{passed} checks passed, {skipped} not applicable, "
               f"{len(blocking)} blocking, {len(advisory)} advisory._")
    out.append("")
    out += _eval_rubric(task, pending)
    out.append("")
    out.append(STICKY_MARKER)
    out.append(f"<!-- worst:{worst} -->")
    print("\n".join(out))


if __name__ == "__main__":
    main()
