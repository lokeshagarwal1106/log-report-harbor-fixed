#!/usr/bin/env python3
"""Backfill Sci Agent Studio qc_gate for tasks whose PRs already passed QC.

Runs from mercor-code-envs/scicode-template via workflow_dispatch. Reads
Studio for tasks in the Sci Agent world with qc_gate=null, checks each
associated PR's `QC Aggregate` status on GitHub, and PATCHes qc_gate="passed"
for tasks where the aggregate succeeded. Non-destructive by default.

Env vars (set by the workflow, never printed):
  RLS_API_KEY  Studio API bearer token (repo secret on scicode-template)
  GH_PAT       Org-scoped installation token minted by actions/create-github-app-token
  DRY_RUN      "true" (default) or "false"

Exit code: 0 on success, 1 on any PATCH error, 2 on missing env vars.
"""
from __future__ import annotations

import os
import sys
import time

import requests

STUDIO_API = "https://api.studio.mercor.com"
WORLD_ID = "world_307adc7d20f04e9491639a7bdd339faf"
CAMPAIGN_ID = "camp_e11400a3f7f04e70b726303013a6000e"
COMPANY_ID = "comp_2fa4115109d741cd94a3c409ed89e61f"
QC_CONTEXT = "QC Aggregate"
QUERY_LIMIT = 500
GH_SLEEP_S = 0.2


def studio_headers(key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {key}",
        "X-Campaign-Id": CAMPAIGN_ID,
        "X-Company-Id": COMPANY_ID,
        "Content-Type": "application/json",
    }


def gh_headers(pat: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {pat}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "sci-agent-qc-gate-backfill",
    }


def query_tasks(studio_key: str) -> list[dict]:
    sql = (
        "SELECT task_id, "
        "custom_fields->>'gh_repo' AS gh_repo, "
        "custom_fields->>'gh_head_sha' AS sha "
        "FROM tasks "
        f"WHERE world_id = '{WORLD_ID}' "
        "AND (custom_fields->>'qc_gate') IS NULL "
        "AND custom_fields->>'gh_repo' IS NOT NULL "
        "AND custom_fields->>'gh_head_sha' IS NOT NULL "
        f"LIMIT {QUERY_LIMIT}"
    )
    r = requests.post(
        f"{STUDIO_API}/querier/unstructured",
        headers=studio_headers(studio_key),
        json={"query": sql},
        timeout=30,
    )
    r.raise_for_status()
    return r.json().get("rows", [])


def qc_aggregate_state(gh_pat: str, gh_repo: str, sha: str) -> str:
    url = f"https://api.github.com/repos/{gh_repo}/commits/{sha}/status"
    r = requests.get(url, headers=gh_headers(gh_pat), timeout=15)
    if r.status_code != 200:
        return f"http-{r.status_code}"
    for s in r.json().get("statuses", []):
        if s.get("context") == QC_CONTEXT:
            return str(s.get("state") or "empty")
    return "no-status"


def patch_task(studio_key: str, task_id: str) -> tuple[int, str]:
    body = {"custom_fields": {"qc_gate": "passed"}}
    r = requests.patch(
        f"{STUDIO_API}/tasks/{task_id}",
        headers=studio_headers(studio_key),
        json=body,
        timeout=15,
    )
    return r.status_code, r.text


def main() -> int:
    studio_key = os.environ.get("RLS_API_KEY", "")
    gh_pat = os.environ.get("GH_PAT", "")
    if not studio_key or not gh_pat:
        print("::error::missing RLS_API_KEY or GH_PAT env var", file=sys.stderr)
        return 2

    dry_run = os.environ.get("DRY_RUN", "true").strip().lower() != "false"
    mode = "DRY-RUN" if dry_run else "WRITE"
    print(f"::group::Starting backfill mode={mode} world={WORLD_ID}")

    tasks = query_tasks(studio_key)
    print(f"Scanned {len(tasks)} tasks with missing qc_gate")
    if len(tasks) >= QUERY_LIMIT:
        print(
            f"::warning::hit query limit of {QUERY_LIMIT} — "
            f"more tasks may need backfill; re-run after this one completes"
        )
    print("::endgroup::")

    passed = 0
    patched = 0
    errors = 0
    skipped: dict[str, int] = {}

    print(f"::group::Per-task results")
    for row in tasks:
        state = qc_aggregate_state(gh_pat, row["gh_repo"], row["sha"])
        time.sleep(GH_SLEEP_S)
        if state == "success":
            passed += 1
            if dry_run:
                print(f"  [dry-run] would PATCH task={row['task_id']} repo={row['gh_repo']}")
                continue
            code, body = patch_task(studio_key, row["task_id"])
            if code == 200:
                patched += 1
                print(f"  PATCHED task={row['task_id']} repo={row['gh_repo']}")
            else:
                errors += 1
                print(
                    f"::error::PATCH failed task={row['task_id']} "
                    f"code={code} body={body[:200]}"
                )
        else:
            skipped[state] = skipped.get(state, 0) + 1
    print("::endgroup::")

    print(f"::group::Summary ({mode})")
    print(f"scanned:            {len(tasks)}")
    print(f"qc_aggregate=success: {passed}")
    print(f"patched:            {patched}")
    print(f"errors:             {errors}")
    print(f"skipped_by_state:   {skipped}")
    print("::endgroup::")

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
