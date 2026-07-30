from __future__ import annotations
import argparse, json
from pathlib import Path
from case_factory import PUBLIC_CASES, CONTROL, build_pair
from cp2k_cell_audit import audit_case


def evaluate(spec):
    ref, cand = build_pair(spec)
    result = audit_case(ref, cand, tolerance=1e-8, cutoff=float(spec["cutoff"]))
    return {"case": spec["name"], **result}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    cases = [evaluate(spec) for spec in PUBLIC_CASES]
    control = evaluate(CONTROL)
    payload = {
        "cases": cases,
        "control": control,
        "all_public_matched": all(
            row[direction]["matched"]
            and row[direction].get("coordination_preserved", False)
            for row in cases for direction in ("forward", "reverse")
        ),
        "control_matched": all(control[d]["matched"] for d in ("forward", "reverse")),
    }
    text = json.dumps(payload, indent=2, sort_keys=True)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    raise SystemExit(0 if payload["all_public_matched"] and payload["control_matched"] else 2)


if __name__ == "__main__":
    main()
