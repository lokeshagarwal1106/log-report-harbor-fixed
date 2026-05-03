#!/usr/bin/env python3
"""
Open-source (GitHub) project screening for SciCode benchmark

Expects per task:
  - instruction.md at task root
  - data/source_url.md **or** data/source_url.txt containing a single GitHub repository URL

Fetches public repo metadata **and repository content excerpts** via the GitHub
API (README, root listing, key manifests, path sample, languages), then asks an
LLM whether the project + instruction.md can become an **agentic** SciCode
task (domains: physics, math, materials science, biology, chemistry).

Repo policy (prompt + light enforcement):
  - Actively maintained
  - Prefer >= 500 stars
  - Prefer at least one release published after 2024-12-31
  - Error Diagnosis tasks: fork a known-good release and inject a realistic bug

Usage:
    export OPENAI_API_KEY=...
    export GITHUB_TOKEN=...   # optional; higher rate limits

    python3 .github/scripts/screen_github_project.py --task-dir tasks/my_task
    python3 .github/scripts/screen_github_project.py --task-dir tasks/my_task --explore-budget 120000
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

try:
    from openai import OpenAI
except ImportError:
    print("Please install openai: pip install openai")
    sys.exit(1)


GITHUB_API = "https://api.github.com"
USER_AGENT = "scicode-template-screen-github-project/1.0"


def safe_read_text(path: Path, max_chars: int = 50000) -> str:
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if len(text) > max_chars:
        return text[:max_chars] + "\n\n[... truncated ...]"
    return text


def read_instruction(task_dir: Path) -> str:
    p = task_dir / "instruction.md"
    if not p.is_file():
        raise FileNotFoundError(f"No instruction.md found in {task_dir}")
    return safe_read_text(p, max_chars=40000)


def read_source_url(task_dir: Path) -> tuple[str, str]:
    """
    Read GitHub URL from data/source_url.md or data/source_url.txt.

    Returns:
        (url_line, relative_path) e.g. ("https://github.com/o/r", "data/source_url.md")
    """
    data_dir = task_dir / "data"
    candidates = [
        data_dir / "source_url.md",
        data_dir / "source_url.txt",
    ]
    p: Path | None = None
    for cand in candidates:
        if cand.is_file():
            p = cand
            break
    if p is None:
        raise FileNotFoundError(
            f"No data/source_url.md or data/source_url.txt found under {task_dir} "
            "(add one file with the GitHub repository URL)"
        )
    raw = safe_read_text(p, max_chars=8000)
    rel = p.relative_to(task_dir).as_posix()
    # First github.com owner/repo line or URL
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "github.com" in line.lower():
            return line, rel
    if raw:
        return raw.splitlines()[0].strip(), rel
    raise ValueError(f"{p} is empty; add a GitHub repository URL")


def parse_owner_repo(url_or_path: str) -> tuple[str, str]:
    """
    Accept https://github.com/owner/repo, owner/repo, or github.com/owner/repo.git
    """
    s = url_or_path.strip().rstrip("/")
    if s.startswith("git@github.com:"):
        s = s.replace("git@github.com:", "https://github.com/")
    if not s.startswith("http"):
        if re.match(r"^[\w.-]+/[\w.-]+$", s):
            parts = s.split("/")
            return parts[0], parts[1].replace(".git", "")
        s = "https://" + s.lstrip("/")
    parsed = urlparse(s)
    host = (parsed.netloc or "").lower()
    if "github.com" not in host:
        raise ValueError(f"Not a github.com URL: {url_or_path!r}")
    path = (parsed.path or "").strip("/")
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        raise ValueError(f"Could not parse owner/repo from: {url_or_path!r}")
    owner, repo = parts[0], parts[1].replace(".git", "")
    return owner, repo


def _github_request(path: str, token: str | None, *, accept: str | None = None) -> Any:
    url = f"{GITHUB_API}{path}"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": accept or "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    req = urllib.request.Request(url, headers=headers)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=45) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _github_request_raw(path: str, token: str | None) -> str | None:
    """GET body as UTF-8 text (for README / raw file Accept headers)."""
    url = f"{GITHUB_API}{path}"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github.raw",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    req = urllib.request.Request(url, headers=headers)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError:
        return None
    except Exception:
        return None


def _decode_github_file_content(item: dict[str, Any]) -> str | None:
    """Decode base64 `content` from a single-file contents API response."""
    if item.get("encoding") != "base64" or not item.get("content"):
        return None
    raw = base64.b64decode(item["content"].replace("\n", ""))
    return raw.decode("utf-8", errors="replace")


def fetch_repo_bundle(
    owner: str, repo: str, token: str | None, *, explore_budget: int = 90000
) -> dict[str, Any]:
    """Fetch repo object, releases, and content exploration (README, manifests, tree sample)."""
    out: dict[str, Any] = {"owner": owner, "repo": repo, "api_errors": []}
    try:
        repo_obj = _github_request(f"/repos/{owner}/{repo}", token)
    except urllib.error.HTTPError as e:
        out["api_errors"].append({"endpoint": "repo", "status": e.code, "reason": str(e.reason)})
        return out
    except Exception as e:
        out["api_errors"].append({"endpoint": "repo", "error": str(e)})
        return out

    out["repo"] = {
        "full_name": repo_obj.get("full_name"),
        "description": repo_obj.get("description"),
        "html_url": repo_obj.get("html_url"),
        "language": repo_obj.get("language"),
        "topics": repo_obj.get("topics", []),
        "stargazers_count": repo_obj.get("stargazers_count"),
        "forks_count": repo_obj.get("forks_count"),
        "open_issues_count": repo_obj.get("open_issues_count"),
        "archived": repo_obj.get("archived"),
        "disabled": repo_obj.get("disabled"),
        "default_branch": repo_obj.get("default_branch"),
        "created_at": repo_obj.get("created_at"),
        "updated_at": repo_obj.get("updated_at"),
        "pushed_at": repo_obj.get("pushed_at"),
        "license": (repo_obj.get("license") or {}).get("spdx_id"),
    }

    try:
        releases = _github_request(f"/repos/{owner}/{repo}/releases?per_page=15", token)
        if isinstance(releases, list):
            out["releases"] = [
                {
                    "tag_name": r.get("tag_name"),
                    "name": r.get("name"),
                    "published_at": r.get("published_at"),
                    "draft": r.get("draft"),
                    "prerelease": r.get("prerelease"),
                }
                for r in releases
                if not r.get("draft")
            ]
        else:
            out["releases"] = []
    except urllib.error.HTTPError as e:
        out["api_errors"].append({"endpoint": "releases", "status": e.code, "reason": str(e.reason)})
        out["releases"] = []
    except Exception as e:
        out["api_errors"].append({"endpoint": "releases", "error": str(e)})
        out["releases"] = []

    branch = (out.get("repo") or {}).get("default_branch") or "main"
    out["exploration"] = explore_repository(
        owner, repo, token, branch, max_total_chars=explore_budget
    )

    return out


# Files commonly informative for scientific / agentic coding tasks (root only).
ROOT_MANIFEST_CANDIDATES: tuple[str, ...] = (
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements.txt",
    "requirements-dev.txt",
    "Pipfile",
    "environment.yml",
    "conda.yml",
    "Cargo.toml",
    "go.mod",
    "package.json",
    "Makefile",
    "CMakeLists.txt",
    "Dockerfile",
    "tox.ini",
    "noxfile.py",
    "pytest.ini",
    "DESCRIPTION",  # R packages
    "dvc.yaml",
    "Snakefile",
)


def _infer_fence_lang(filename: str) -> str:
    low = filename.lower()
    if low.endswith((".toml",)):
        return "toml"
    if low.endswith((".yml", ".yaml")):
        return "yaml"
    if low.endswith((".json",)):
        return "json"
    if low.endswith((".py",)):
        return "python"
    if low.endswith((".rs",)):
        return "rust"
    if low.endswith((".js", ".ts", ".tsx", ".jsx")):
        return "javascript"
    if low.endswith((".R", ".r")):
        return "r"
    if low.endswith(("Makefile", "Snakefile")):
        return "makefile"
    return "text"


def explore_repository(
    owner: str,
    repo: str,
    token: str | None,
    default_branch: str,
    max_total_chars: int = 90000,
) -> dict[str, Any]:
    """
    Pull README, languages, root listing, small manifest excerpts, and a blob
    path sample so the model can judge domain + agentic SciCode fit from real
    repository content (not only numeric metadata).
    """
    exploration: dict[str, Any] = {
        "default_branch": default_branch,
        "readme_excerpt": None,
        "languages": None,
        "root_listing": [],
        "file_excerpts": {},
        "tree_path_sample": [],
        "errors": [],
    }
    ref_q = quote(default_branch, safe="")
    used = 0

    def budget_left() -> int:
        return max(0, max_total_chars - used)

    # --- README (prefer raw) ---
    readme_raw = _github_request_raw(f"/repos/{owner}/{repo}/readme?ref={ref_q}", token)
    if readme_raw:
        cap = min(28000, budget_left())
        excerpt = readme_raw[:cap] if cap else ""
        exploration["readme_excerpt"] = excerpt or None
        used += len(excerpt)
    else:
        try:
            rj = _github_request(f"/repos/{owner}/{repo}/readme?ref={ref_q}", token)
            if isinstance(rj, dict):
                dec = _decode_github_file_content(rj)
                if dec:
                    cap = min(28000, budget_left())
                    excerpt = dec[:cap] if cap else ""
                    exploration["readme_excerpt"] = excerpt or None
                    used += len(excerpt)
        except Exception as exc:
            exploration["errors"].append({"readme": str(exc)})

    # --- Languages ---
    try:
        langs = _github_request(f"/repos/{owner}/{repo}/languages", token)
        exploration["languages"] = langs if isinstance(langs, dict) else {}
        used += len(json.dumps(exploration["languages"]))
    except Exception as exc:
        exploration["errors"].append({"languages": str(exc)})
        exploration["languages"] = {}

    # --- Root contents + manifest excerpts ---
    try:
        root = _github_request(f"/repos/{owner}/{repo}/contents?ref={ref_q}", token)
        entries: list[dict[str, Any]] = []
        root_files: dict[str, dict[str, Any]] = {}
        if isinstance(root, list):
            for item in root[:250]:
                name = item.get("name")
                typ = item.get("type")
                if not name or not typ:
                    continue
                entries.append(
                    {
                        "name": name,
                        "type": typ,
                        "size": item.get("size"),
                    }
                )
                if typ == "file":
                    root_files[name] = item
        exploration["root_listing"] = entries
        used += len(json.dumps(entries))

        for fname in ROOT_MANIFEST_CANDIDATES:
            if budget_left() < 2500:
                break
            if fname not in root_files:
                continue
            try:
                data = _github_request(
                    f"/repos/{owner}/{repo}/contents/{quote(fname)}?ref={ref_q}",
                    token,
                )
                if not isinstance(data, dict) or data.get("type") != "file":
                    continue
                text = _decode_github_file_content(data)
                if not text:
                    if data.get("message"):
                        exploration["errors"].append({fname: data.get("message")})
                    continue
                cap = min(12000, budget_left() - 100)
                if cap <= 0:
                    break
                excerpt = text[:cap]
                exploration["file_excerpts"][fname] = excerpt
                used += len(excerpt) + 40
            except Exception as exc:
                exploration["errors"].append({fname: str(exc)})

    except Exception as exc:
        exploration["errors"].append({"root_contents": str(exc)})

    # --- Shallow tree: sample blob paths (domain / structure signal) ---
    if budget_left() > 4000:
        try:
            ref_path = f"/repos/{owner}/{repo}/git/ref/heads/{quote(default_branch, safe='')}"
            ref_data = _github_request(ref_path, token)
            tip = (ref_data.get("object") or {}).get("sha")
            if tip:
                commit = _github_request(f"/repos/{owner}/{repo}/git/commits/{tip}", token)
                tree_sha = (commit.get("tree") or {}).get("sha")
                if tree_sha:
                    tree = _github_request(
                        f"/repos/{owner}/{repo}/git/trees/{tree_sha}?recursive=1",
                        token,
                    )
                    blobs = [
                        t["path"]
                        for t in tree.get("tree", [])
                        if t.get("type") == "blob" and t.get("path")
                    ]
                    sample = blobs[:500]
                    exploration["tree_path_sample"] = sample
                    preview = "\n".join(sample)
                    cap = min(len(preview), budget_left() - 100)
                    if cap > 0:
                        exploration["tree_paths_blob_preview"] = preview[:cap]
                        used += cap
        except Exception as exc:
            exploration["errors"].append({"tree": str(exc)})

    return exploration


def build_screening_context(bundle: dict[str, Any]) -> str:
    """Human-readable context for the LLM: metadata signals + repo exploration."""
    parts: list[str] = []
    parts.append("## Part A — API summary + derived signals\n")
    parts.append(summarize_repo_for_prompt(bundle))

    exp = bundle.get("exploration") or {}
    if not exp:
        return "\n".join(parts)

    parts.append("\n## Part B — Repository exploration (content excerpts)\n")
    parts.append(
        "Base your assessment of **scientific domain**, **what the code does**, "
        "**testability / entrypoints**, and **agentic SciCode feasibility** primarily on "
        "this section (README, manifests, paths, languages). Numeric stars alone are insufficient.\n"
    )

    if exp.get("languages"):
        parts.append("\n### Languages (API: bytes of code per language)\n")
        parts.append("```json\n")
        parts.append(json.dumps(exp["languages"], indent=2))
        parts.append("\n```\n")

    if exp.get("readme_excerpt"):
        parts.append("\n### README excerpt\n")
        parts.append("```markdown\n")
        parts.append(exp["readme_excerpt"])
        parts.append("\n```\n")

    if exp.get("root_listing"):
        parts.append("\n### Root directory listing\n")
        parts.append("```json\n")
        parts.append(json.dumps(exp["root_listing"], indent=2))
        parts.append("\n```\n")

    for fname in sorted((exp.get("file_excerpts") or {}).keys()):
        text = exp["file_excerpts"][fname]
        lang = _infer_fence_lang(fname)
        parts.append(f"\n### Root file excerpt: `{fname}`\n")
        parts.append(f"```{lang}\n")
        parts.append(text)
        parts.append("\n```\n")

    if exp.get("tree_paths_blob_preview"):
        parts.append("\n### Sample of repository file paths (tree, first blobs)\n")
        parts.append("```text\n")
        parts.append(exp["tree_paths_blob_preview"])
        parts.append("\n```\n")

    if exp.get("errors"):
        parts.append("\n### Exploration warnings (non-fatal)\n")
        parts.append("```json\n")
        parts.append(json.dumps(exp["errors"], indent=2))
        parts.append("\n```\n")

    return "\n".join(parts)


def _has_release_published_after_2024(releases: list[dict[str, Any]]) -> bool:
    """True if any non-draft release has published_at strictly after 2024-12-31."""
    for r in releases:
        pub = (r.get("published_at") or "")[:10]
        if len(pub) >= 10 and pub > "2024-12-31":
            return True
    return False


def _actively_maintained_heuristic(repo: dict[str, Any]) -> bool | None:
    """Rough signal: pushed within ~18 months and not archived."""
    if repo.get("archived") or repo.get("disabled"):
        return False
    pushed = repo.get("pushed_at") or ""
    if len(pushed) < 10:
        return None
    try:
        dt = datetime.fromisoformat(pushed.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        days = (now - dt).days
        return days <= 550
    except Exception:
        return None


def summarize_repo_for_prompt(bundle: dict[str, Any]) -> str:
    if "repo" not in bundle:
        return json.dumps(bundle, indent=2)
    lines = [json.dumps(bundle, indent=2)]
    stars = bundle["repo"].get("stargazers_count")
    pushed = bundle["repo"].get("pushed_at")
    releases = bundle.get("releases") or []
    post_2024_tags: list[str] = []
    for r in releases:
        pub = r.get("published_at") or ""
        if len(pub) >= 10 and pub[:10] > "2024-12-31":
            post_2024_tags.append(r.get("tag_name") or r.get("name") or "?")
    lines.append(
        "\nDerived signals (API-derived; use in repo_health):\n"
        f"- stargazers_count: {stars}\n"
        f"- last push (pushed_at): {pushed}\n"
        f"- non-draft releases in sample: {len(releases)}\n"
        f"- has_release_published_after_2024: {_has_release_published_after_2024(releases)}\n"
        f"- example post-2024 tags: {post_2024_tags[:5]}\n"
        f"- actively_maintained_heuristic: {_actively_maintained_heuristic(bundle['repo'])}\n"
    )
    return "\n".join(lines)


def enrich_repo_health_from_api(result: dict[str, Any], bundle: dict[str, Any]) -> None:
    """Fill repo_health fields from GitHub API so enforcement matches ground truth."""
    repo = bundle.get("repo") or {}
    releases = bundle.get("releases") or []
    stars = repo.get("stargazers_count")
    rh = dict(result.get("repo_health") or {})
    rh["stargazers_count"] = stars
    if isinstance(stars, int):
        rh["meets_star_preference_500"] = stars >= 500
    rh["has_release_post_2024"] = _has_release_published_after_2024(releases)
    maint = _actively_maintained_heuristic(repo)
    if maint is not None:
        rh["actively_maintained"] = maint
    result["repo_health"] = rh


SCREENING_PROMPT = """You are helping curate tasks for the SciCode benchmark: realistic scientific programming problems for frontier models, with an emphasis on **agentic** workflows (multi-step coding, tool use where appropriate, verifiable outcomes).

You will receive, in order:
1) **instruction.md** (verbatim) — evaluate it thoroughly for agentic SciCode suitability.
2) **Part A — API summary** (stars, dates, releases, topics, description).
3) **Part B — Repository exploration** (README excerpt, languages, root listing, key manifest file excerpts, sample file paths from the git tree).

## How to use the evidence
- **Domain classification** and **scientific computing relevance** must be justified using **Part B** (cite README lines, path patterns like `src/`, `tests/`, notebooks, domain-specific folders, dependency manifests) — not guesswork from the repo name alone.
- **Agentic SciCode conversion** must be justified using **instruction.md + Part B**: e.g. clear entrypoints, runnable code, tests/benchmarks, modular structure, CLI/notebooks, data artifacts, or realistic bug-injection surfaces for Error Diagnosis.
- If Part B is missing or too thin, lean **NEEDS_REVIEW** and say what extra files or pinning would be needed.

## Domains (same as SciCode)
The scientific domain should map plausibly to one of: physics, math, materials science, biology, chemistry (or interdisciplinary but still scientific computing).

## Task types (classify; at least one should fit well)
- End-to-end Analysis
- Tool Orchestration
- Hypothesis Validation
- Literature Synthesis
- Code Generation
- Result Interpretation
- Error Diagnosis

## Open-source repo requirements (evaluate from Part A + Part B + instruction)
1) **Actively maintained**: recent `pushed_at`, not archived/disabled; corroborate with README/changelog signals if visible.
2) **Stars**: **prefer** >= 500 stars. Below that is not an automatic fail but must be flagged and usually NEEDS_REVIEW unless other signals are exceptional.
3) **Releases**: **prefer** at least one **non-draft** GitHub release with `published_at` **after 2024-12-31** (i.e. 2025+). If releases are missing or only old, flag risk and lean NEEDS_REVIEW unless stable tags are evident elsewhere in exploration.
4) **Error Diagnosis** tasks: the task design should **fork a known-good release (or pinned tag/commit)**, then **inject a realistic bug** so solvers debug real code — not random trivia. If instruction.md implies Error Diagnosis but this pattern is impossible given the repo layout, REJECT or NEEDS_REVIEW with reasoning.

## OUTPUT (JSON only)

```json
{{
  "task_name": "{task_name}",
  "github": {{
    "url": "{github_url}",
    "owner": "{owner}",
    "repo": "{repo}"
  }},
  "repository_evidence": {{
    "summary_what_project_does": "from README + manifests + paths",
    "scientific_computing_signals": "cite concrete paths or README phrases",
    "entrypoints_tests_cli_notebooks": "what you infer from tree/manifests",
    "basis_for_domain_classification": "explicit citations to README/path/manifest evidence"
  }},
  "domain_fit": {{
    "primary_domain": "physics|math|materials|biology|chemistry|interdisciplinary|other",
    "fits_scicode_scientific_domain": true|false,
    "reasoning": "must reference Part B evidence"
  }},
  "task_type_classification": {{
    "primary_type": "exact label from list above",
    "secondary_types": [],
    "fits_agentic_scicode_task": true|false,
    "reasoning": "tie instruction.md goals to repo structure and capabilities"
  }},
  "instruction_evaluation": {{
    "supports_agentic_workflow": true|false,
    "deliverables_clear_and_testable": true|false,
    "instruction_quality_score_1_5": 1,
    "alignment_with_repository": "does instruction match what the repo actually provides?",
    "gaps_or_ambiguities": ["..."],
    "suggested_task_author_fixes": ["..."]
  }},
  "repo_health": {{
    "actively_maintained": true|false|null,
    "stargazers_count": null,
    "meets_star_preference_500": true|false|null,
    "has_release_post_2024": true|false|null,
    "error_diagnosis_feasible": true|false|null,
    "reasoning": "..."
  }},
  "criteria": {{
    "scientific_depth": {{"score": 1-5, "satisfied": true|false, "reasoning": "..."}},
    "agentic_taskability": {{"score": 1-5, "satisfied": true|false, "reasoning": "..."}},
    "instruction_clarity": {{"score": 1-5, "satisfied": true|false, "reasoning": "..."}}
  }},
  "red_flags": [],
  "overall_verdict": "APPROVE|REJECT|NEEDS_REVIEW",
  "confidence": 0.0-1.0,
  "reasoning": "2-6 sentences; mention instruction.md + Part B explicitly"
}}
```

Decision hints:
- REJECT if domain is not scientific (per evidence), or project is archived/disabled, or agentic task is not credible, or instruction.md cannot be executed/graded against this repo, or Error Diagnosis is requested but infeasible.
- NEEDS_REVIEW if exploration is incomplete, stars/release preferences not met, or instruction/repo alignment is uncertain.
- APPROVE only if domain + agentic fit are strong **with explicit evidence citations**, instruction.md is strong, and repo health meets or closely approximates preferences.

Return JSON only.
"""


def enforce_rules(result: dict[str, Any], bundle: dict[str, Any]) -> dict[str, Any]:
    """Light guardrails; do not override explicit REJECT without cause."""
    verdict = result.get("overall_verdict")
    repo_meta = bundle.get("repo") or {}
    archived = repo_meta.get("archived") is True
    disabled = repo_meta.get("disabled") is True

    if archived or disabled:
        result["overall_verdict"] = "REJECT"
        result["reasoning"] = (
            "REJECTED: Repository is archived or disabled. "
            + str(result.get("reasoning", ""))
        )
        return result

    stars = repo_meta.get("stargazers_count")
    if isinstance(stars, int) and stars < 500 and verdict == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            "NEEDS_REVIEW: Star count is below the >=500 preference. "
            + str(result.get("reasoning", ""))
        )
        return result

    rh = result.get("repo_health", {})
    if rh.get("has_release_post_2024") is False and verdict == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            "NEEDS_REVIEW: No release after 2024-12-31 detected in sampled GitHub releases; "
            "confirm tagging policy or add an exception rationale. "
            + str(result.get("reasoning", ""))
        )
        return result

    if rh.get("actively_maintained") is False and verdict == "APPROVE":
        result["overall_verdict"] = "NEEDS_REVIEW"
        result["reasoning"] = (
            "NEEDS_REVIEW: Repo does not appear actively maintained from metadata. "
            + str(result.get("reasoning", ""))
        )

    return result


def screen_task_github(
    task_dir: Path, client: OpenAI, model: str, *, explore_budget: int = 90000
) -> dict[str, Any]:
    task_name = task_dir.name
    instruction = read_instruction(task_dir)
    github_url, source_url_relpath = read_source_url(task_dir)
    owner, repo = parse_owner_repo(github_url)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

    print(f"  Fetching GitHub metadata + repository exploration for {owner}/{repo}...")
    bundle = fetch_repo_bundle(owner, repo, token, explore_budget=explore_budget)
    repo_context = build_screening_context(bundle)

    prompt = SCREENING_PROMPT.format(
        task_name=task_name,
        github_url=github_url,
        owner=owner,
        repo=repo,
    )
    user_content = (
        f"{prompt}\n\n## instruction.md (verbatim)\n\n{instruction}\n\n"
        f"## Repository material for screening\n\n{repo_context}"
    )

    print(f"  Sending to {model} for evaluation...")
    response = client.chat.completions.create(
        model=model,
        max_completion_tokens=4096,
        messages=[{"role": "user", "content": user_content}],
    )
    response_text = response.choices[0].message.content or ""

    try:
        start = response_text.find("{")
        end = response_text.rfind("}") + 1
        if start >= 0 and end > start:
            result = json.loads(response_text[start:end])
        else:
            raise ValueError("No JSON found in response")
    except (json.JSONDecodeError, ValueError) as exc:
        result = {
            "error": f"Failed to parse response: {exc}",
            "raw_response": response_text[:3000],
        }

    exp = bundle.get("exploration") or {}
    result["_meta"] = {
        "task_name": task_name,
        "task_dir": str(task_dir),
        "source_url_file": source_url_relpath,
        "github_url": github_url,
        "owner": owner,
        "repo": repo,
        "model_used": model,
        "github_api_summary": bundle,
        "exploration_stats": {
            "readme_chars": len(exp.get("readme_excerpt") or ""),
            "manifest_excerpts": sorted((exp.get("file_excerpts") or {}).keys()),
            "tree_paths_sampled": len(exp.get("tree_path_sample") or []),
            "root_entries": len(exp.get("root_listing") or []),
        },
    }

    if not result.get("error"):
        enrich_repo_health_from_api(result, bundle)
        result = enforce_rules(result, bundle)
    return result


def _md_table_cell(value: Any, max_len: int = 72) -> str:
    """Single-line table cell safe for GitHub-flavored markdown."""
    if value is None:
        return "—"
    s = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    s = s.replace("|", "·").replace("\n", " ")
    if len(s) > max_len:
        s = s[: max_len - 1] + "…"
    return s or "—"


def _yes_no_unknown(value: Any) -> str:
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return "Unknown"


def _bullets(items: Any) -> list[str]:
    out: list[str] = []
    if not items:
        return out
    if isinstance(items, str):
        items = [items]
    if not isinstance(items, list):
        return out
    for item in items:
        t = str(item).strip()
        if t:
            out.append(f"- {t}")
    return out


def _section_paragraph(title: str, body: Any) -> list[str]:
    lines: list[str] = []
    if body is None:
        return lines
    text = str(body).strip()
    if not text:
        return lines
    lines.append(f"#### {title}")
    lines.append("")
    lines.append(text)
    lines.append("")
    return lines


def generate_markdown_report(results: list[dict[str, Any]]) -> str:
    lines = [
        "# Open-source (GitHub) screening report",
        "",
        "Automated check: **instruction.md** plus **`data/source_url.md`** or **`data/source_url.txt`**, "
        "then **live GitHub exploration** (README, manifests, path sample) for agentic SciCode fit.",
        "",
        "## Summary",
        "",
        "| Task | Repository | Domain | Primary task type | Stars | Verdict |",
        "|------|------------|--------|-------------------|-------|---------|",
    ]
    for r in results:
        meta = r.get("_meta", {})
        name = meta.get("task_name", "unknown")
        if r.get("error"):
            lines.append(
                f"| `{_md_table_cell(name)}` | — | — | — | — | **Error** |"
            )
            continue
        gh = r.get("github", {})
        full = f"{gh.get('owner', '')}/{gh.get('repo', '')}"
        stars = (r.get("repo_health") or {}).get("stargazers_count")
        if stars is None and meta.get("github_api_summary", {}).get("repo"):
            stars = meta["github_api_summary"]["repo"].get("stargazers_count")
        v = r.get("overall_verdict", "?")
        emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(v, "❓")
        df = r.get("domain_fit") or {}
        tt = r.get("task_type_classification") or {}
        lines.append(
            "| `{task}` | `{repo}` | {dom} | {ptype} | {stars} | {verdict} |".format(
                task=_md_table_cell(name, 24),
                repo=_md_table_cell(full, 28),
                dom=_md_table_cell(df.get("primary_domain"), 16),
                ptype=_md_table_cell(tt.get("primary_type"), 22),
                stars=_md_table_cell(stars, 8),
                verdict=_md_table_cell(f"{emoji} {v}", 20),
            )
        )

    lines.extend(["", "## Detailed results", ""])

    for r in results:
        meta = r.get("_meta", {})
        name = meta.get("task_name", "unknown")
        if r.get("error"):
            lines.append(f"### Error — `{name}`")
            lines.append("")
            lines.append(f"**Message:** {r['error']}")
            lines.append("")
            if r.get("raw_response"):
                lines.append("<details>")
                lines.append("<summary>Raw model output (truncated)</summary>")
                lines.append("")
                lines.append("```text")
                lines.append(r["raw_response"])
                lines.append("```")
                lines.append("</details>")
                lines.append("")
            lines.append("---")
            lines.append("")
            continue

        v = r.get("overall_verdict", "?")
        emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(v, "❓")
        conf = r.get("confidence")
        conf_s = f"{conf:.2f}" if isinstance(conf, (int, float)) else str(conf or "—")

        lines.append(f"### {emoji} `{name}` — **{v}**")
        lines.append("")

        # At-a-glance
        url = meta.get("github_url") or "—"
        model_used = meta.get("model_used") or "—"
        lines.append("| Field | Value |")
        lines.append("|-------|-------|")
        lines.append(f"| **Repository** | [{url}]({url}) |")
        suf = meta.get("source_url_file")
        if suf:
            lines.append(f"| **Source URL file** | `{suf}` |")
        lines.append(f"| **Verdict** | {emoji} **{v}** |")
        lines.append(f"| **Confidence** | {conf_s} |")
        lines.append(f"| **Model** | `{model_used}` |")
        lines.append("")

        stats = meta.get("exploration_stats") or {}
        if stats:
            mans = stats.get("manifest_excerpts") or []
            mans_s = ", ".join(f"`{m}`" for m in mans) if mans else "—"
            lines.append("**Exploration pulled for screening:** ")
            lines.append(
                f"README ~**{stats.get('readme_chars', 0)}** chars · "
                f"manifests {mans_s} · "
                f"**{stats.get('tree_paths_sampled', 0)}** paths in tree sample · "
                f"**{stats.get('root_entries', 0)}** root entries."
            )
            lines.append("")

        # Repository evidence (prose, not JSON)
        rev = r.get("repository_evidence")
        if isinstance(rev, dict) and any(rev.get(k) for k in rev):
            lines.append("#### What the repository appears to be")
            lines.append("")
            order = [
                ("What it does", "summary_what_project_does"),
                ("Scientific / computing signals", "scientific_computing_signals"),
                ("Entrypoints, tests, CLI, notebooks", "entrypoints_tests_cli_notebooks"),
                ("Evidence used for domain", "basis_for_domain_classification"),
            ]
            for label, key in order:
                val = rev.get(key)
                if val:
                    lines.append(f"- **{label}:** {str(val).strip()}")
            lines.append("")

        # Domain
        df = r.get("domain_fit") or {}
        lines.append("#### Domain fit (SciCode scientific scope)")
        lines.append("")
        lines.append(
            f"| Primary domain | Fits SciCode domains? |"
        )
        lines.append(f"|----------------|----------------------|")
        lines.append(
            f"| **{df.get('primary_domain', '—')}** | **{_yes_no_unknown(df.get('fits_scicode_scientific_domain'))}** |"
        )
        lines.append("")
        if df.get("reasoning"):
            lines.append(str(df["reasoning"]).strip())
            lines.append("")

        # Task type
        tt = r.get("task_type_classification") or {}
        sec = tt.get("secondary_types") or []
        sec_s = ", ".join(str(x) for x in sec) if isinstance(sec, list) and sec else "—"
        lines.append("#### Task type (agentic SciCode)")
        lines.append("")
        lines.append(f"- **Primary:** {tt.get('primary_type', '—')}")
        lines.append(f"- **Secondary:** {sec_s}")
        lines.append(
            f"- **Fits agentic SciCode task:** **{_yes_no_unknown(tt.get('fits_agentic_scicode_task'))}**"
        )
        lines.append("")
        if tt.get("reasoning"):
            lines.append(str(tt["reasoning"]).strip())
            lines.append("")

        # Instruction evaluation
        ie = r.get("instruction_evaluation")
        if isinstance(ie, dict) and ie:
            lines.append("#### Instruction.md review")
            lines.append("")
            iqs = ie.get("instruction_quality_score_1_5", "—")
            lines.append(
                f"| Agentic workflow? | Deliverables testable? | Instruction quality (1–5) |"
            )
            lines.append(f"|-------------------|-------------------------|---------------------------|")
            lines.append(
                f"| {_yes_no_unknown(ie.get('supports_agentic_workflow'))} | "
                f"{_yes_no_unknown(ie.get('deliverables_clear_and_testable'))} | **{iqs}** |"
            )
            lines.append("")
            if ie.get("alignment_with_repository"):
                lines.append("**Alignment with this repository**")
                lines.append("")
                lines.append(str(ie["alignment_with_repository"]).strip())
                lines.append("")
            gaps = _bullets(ie.get("gaps_or_ambiguities"))
            if gaps:
                lines.append("**Gaps or ambiguities**")
                lines.append("")
                lines.extend(gaps)
                lines.append("")
            fixes = _bullets(ie.get("suggested_task_author_fixes"))
            if fixes:
                lines.append("**Suggested fixes for task authors**")
                lines.append("")
                lines.extend(fixes)
                lines.append("")

        # Repo health table
        rh = r.get("repo_health") or {}
        lines.append("#### Repository health (policy signals)")
        lines.append("")
        lines.append(
            "| Maintained? | Stars | >=500 stars? | Release post-2024? | Error-diagnosis feasible? |"
        )
        lines.append("|--------------|-------|-------------|----------------------|---------------------------|")
        lines.append(
            f"| {_yes_no_unknown(rh.get('actively_maintained'))} | "
            f"{rh.get('stargazers_count', '—')} | "
            f"{_yes_no_unknown(rh.get('meets_star_preference_500'))} | "
            f"{_yes_no_unknown(rh.get('has_release_post_2024'))} | "
            f"{_yes_no_unknown(rh.get('error_diagnosis_feasible'))} |"
        )
        lines.append("")
        if rh.get("reasoning"):
            lines.append(str(rh["reasoning"]).strip())
            lines.append("")

        # Criteria scores
        crit = r.get("criteria") or {}
        if crit:
            lines.append("#### Scores (1–5)")
            lines.append("")
            lines.append("| Criterion | Score | Met? | Notes |")
            lines.append("|-----------|-------|------|-------|")
            for key, label in [
                ("scientific_depth", "Scientific depth"),
                ("agentic_taskability", "Agentic taskability"),
                ("instruction_clarity", "Instruction clarity"),
            ]:
                c = crit.get(key) or {}
                lines.append(
                    f"| {label} | {c.get('score', '—')} | "
                    f"{_yes_no_unknown(c.get('satisfied'))} | "
                    f"{_md_table_cell(c.get('reasoning'), 56)} |"
                )
            lines.append("")

        red = r.get("red_flags")
        if isinstance(red, list) and red:
            lines.append("#### Red flags")
            lines.append("")
            lines.extend(_bullets(red))
            lines.append("")

        lines.extend(_section_paragraph("Overall verdict", r.get("reasoning")))

        api_err = (meta.get("github_api_summary") or {}).get("api_errors")
        if api_err:
            lines.append("#### GitHub API warnings")
            lines.append("")
            for err in api_err:
                if isinstance(err, dict):
                    lines.append(f"- `{err.get('endpoint', '?')}`: {err.get('status', err.get('error', ''))}")
                else:
                    lines.append(f"- {err}")
            lines.append("")

        lines.append("---")
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Screen GitHub OSS projects for agentic SciCode tasks (instruction.md + data/source_url.md or .txt)"
    )
    parser.add_argument(
        "--task-dir",
        required=True,
        help="Task directory path(s), space-separated. Each needs instruction.md and data/source_url.md or data/source_url.txt",
    )
    parser.add_argument("--output", default="oss_screening_report.md", help="Markdown report path")
    parser.add_argument("--json-output", default="oss_screening_report.json", help="JSON report path")
    parser.add_argument("--model", default="gpt-5.2-2025-12-11", help="OpenAI model id")
    parser.add_argument(
        "--explore-budget",
        type=int,
        default=90000,
        help="Max characters of README + manifests + tree sample to include for the LLM",
    )
    args = parser.parse_args()

    client = OpenAI()
    task_dirs: list[Path] = []
    for part in args.task_dir.split():
        p = Path(part.strip())
        if not part.strip():
            continue
        if p.is_dir():
            task_dirs.append(p)
        else:
            print(f"Warning: {p} is not a directory, skipping")

    if not task_dirs:
        print("No valid task directories found")
        sys.exit(0)

    results: list[dict[str, Any]] = []
    for td in task_dirs:
        print(f"Task: {td.name}")
        try:
            r = screen_task_github(
                td, client, args.model, explore_budget=args.explore_budget
            )
            v = r.get("overall_verdict", "UNKNOWN")
            emoji = {"APPROVE": "✅", "REJECT": "❌", "NEEDS_REVIEW": "⚠️"}.get(v, "❓")
            print(f"  Result: {emoji} {v}")
        except (FileNotFoundError, ValueError) as e:
            r = {"_meta": {"task_name": td.name, "task_dir": str(td)}, "error": str(e)}
            print(f"  Result: ERROR - {e}")
        except Exception as e:
            r = {"_meta": {"task_name": td.name, "task_dir": str(td)}, "error": str(e)}
            print(f"  Result: ERROR - {e}")
        results.append(r)
        print()

    Path(args.output).write_text(generate_markdown_report(results), encoding="utf-8")
    Path(args.json_output).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Reports written to {args.output} and {args.json_output}")


if __name__ == "__main__":
    main()
