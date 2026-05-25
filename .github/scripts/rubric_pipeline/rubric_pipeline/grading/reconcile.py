"""Merge first-pass + recheck verdicts.

Rules (first-pass -> recheck -> result):
  PASS     -> *        -> first-pass
  FAIL     -> PASS     -> recheck (revised)
  FAIL     -> FAIL     -> first-pass (confirmed)
  FAIL     -> error    -> first-pass (safe default)
  MISSING  -> *        -> placeholder fail
"""
from __future__ import annotations


def is_pass(verdict: dict) -> bool:
    if not verdict:
        return False
    p = verdict.get("pass")
    if isinstance(p, bool):
        return p
    score = verdict.get("score")
    try:
        return float(score) >= 7
    except (TypeError, ValueError):
        return False


def _placeholder_fail(cid: str, reason: str) -> dict:
    return {
        "id": cid, "score": 1, "pass": False,
        "evidence": f"(no verdict — {reason})",
    }


def reconcile(first_pass: dict, recheck: dict, criteria_ids: list[str]) -> dict:
    """Return {id: {score, pass, evidence, first_pass, recheck?, confirmed_fail?,
                     revised_from_fail?, recheck_error?}} for every id requested.
    """
    out: dict[str, dict] = {}
    fp = first_pass.get("verdicts", {})
    rc = recheck.get("verdicts", {})
    for cid in criteria_ids:
        first = fp.get(cid)
        re_v = rc.get(cid)
        # No first-pass verdict: placeholder fail, no recheck.
        if not first:
            ph = _placeholder_fail(cid, "first-pass missing")
            ph["first_pass"] = None
            out[cid] = ph
            continue
        # First-pass passed: no recheck.
        if is_pass(first):
            out[cid] = {
                "id": cid,
                "score": first.get("score"),
                "pass": True,
                "evidence": first.get("evidence", "")[:320],
                "first_pass": first,
            }
            continue
        # First-pass failed: examine recheck.
        if re_v is None:
            # Recheck didn't run (shouldn't happen, but be safe).
            out[cid] = {
                "id": cid,
                "score": first.get("score"),
                "pass": False,
                "evidence": first.get("evidence", "")[:320],
                "first_pass": first,
                "confirmed_fail": True,
            }
            continue
        if "parse_error" in re_v:
            out[cid] = {
                "id": cid,
                "score": first.get("score"),
                "pass": False,
                "evidence": first.get("evidence", "")[:320],
                "first_pass": first,
                "recheck": re_v,
                "recheck_error": True,
            }
            continue
        if is_pass(re_v):
            out[cid] = {
                "id": cid,
                "score": re_v.get("score"),
                "pass": True,
                "evidence": re_v.get("evidence", "")[:320],
                "first_pass": first,
                "recheck": re_v,
                "revised_from_fail": True,
            }
            continue
        # Both passes agree on fail -> confirmed.
        out[cid] = {
            "id": cid,
            "score": min(first.get("score", 1), re_v.get("score", 1)),
            "pass": False,
            "evidence": first.get("evidence", "")[:320],
            "first_pass": first,
            "recheck": re_v,
            "confirmed_fail": True,
        }
    return out


def summarize(reconciled: dict) -> dict:
    """Per-trajectory rollup."""
    total = len(reconciled)
    passes = sum(1 for v in reconciled.values() if v.get("pass"))
    revised = sum(1 for v in reconciled.values() if v.get("revised_from_fail"))
    confirmed_fail = sum(1 for v in reconciled.values() if v.get("confirmed_fail"))
    errors = sum(1 for v in reconciled.values() if v.get("recheck_error"))
    return {
        "criteria": total,
        "pass": passes,
        "fail": total - passes,
        "pass_rate": (passes / total) if total else 0.0,
        "revised_from_fail": revised,
        "confirmed_fail": confirmed_fail,
        "recheck_errors": errors,
    }
