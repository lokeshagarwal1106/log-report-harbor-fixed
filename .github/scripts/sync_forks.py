#!/usr/bin/env python3
"""
Fork Sync Utility — Agentic SciCode.

Finds all forks of the scicode-template repository and selectively syncs only
infrastructure files (workflows, scripts, tooling, etc.) while preserving
expert work in tasks/ and evaluation results in trajectories/.

Sync strategy per fork:
  1. Fetch the full Git trees of both template and fork.
  2. Build a target tree:
     - All non-tasks/, non-trajectories/ files come from the template (infra).
     - tasks/ files (except tasks/.gitkeep) are preserved from the fork.
     - trajectories/ files are preserved from the fork.
  3. Push the merged tree as a new commit via the Git tree API.

Usage:
    export GITHUB_TOKEN=ghp_...
    python sync_forks.py --template-repo mercor-code-envs/scicode-template
    python sync_forks.py --template-repo mercor-code-envs/scicode-template --dry-run
"""

import argparse
import base64
import os
import sys
import time
try:
    from github import Auth, Github, GithubException, InputGitTreeElement
except ImportError:
    print("ERROR: PyGithub not installed. Run: pip install PyGithub", file=sys.stderr)
    sys.exit(1)


def get_github_client() -> Github:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GITHUB_TOKEN is not set.")
    return Github(auth=Auth.Token(token), timeout=60, retry=3, per_page=100)


# Statuses we treat as transient gateway flakes worth retrying.
# PyGithub's built-in retry doesn't always catch these because GitHub
# returns an HTML error page (the "Unicorn!" template) instead of JSON,
# which slips past PyGithub's default retry filter.
_RETRYABLE_STATUSES = {502, 503, 504}


def _retry_gh(label: str, fn, *args, attempts: int = 3, backoff: float = 2.0, **kwargs):
    """Call a PyGithub method, retrying on transient 5xx responses.

    On a retryable failure, sleeps for `backoff * 2**(i-1)` seconds before
    the next attempt (so default 3 attempts wait 2s then 4s). Non-retryable
    GithubException statuses (4xx) re-raise immediately.
    """
    last_exc = None
    for i in range(1, attempts + 1):
        try:
            return fn(*args, **kwargs)
        except GithubException as exc:
            last_exc = exc
            if exc.status not in _RETRYABLE_STATUSES or i == attempts:
                raise
            wait = backoff * (2 ** (i - 1))
            print(
                "\n  retry {} after {} (attempt {}/{}, waiting {:.0f}s)...".format(
                    label, exc.status, i, attempts, wait,
                ),
                flush=True,
            )
            time.sleep(wait)
    # Unreachable, but keeps type-checkers happy.
    raise last_exc  # type: ignore[misc]


EXPERT_REPO_PREFIX = "agentic-scicode-"

# Repos that match the prefix but are NOT expert repos
EXCLUDED_REPOS = {
}


def find_expert_repos(gh: Github, template_repo) -> list:
    """
    Return all expert repos in the org that match the naming convention,
    excluding the template itself, known infra repos, and archived/disabled repos.
    Uses GitHub Search API for fast lookup instead of listing all org repos.
    """
    org_name = template_repo.full_name.split("/")[0]
    # Search for repos matching the expert repo naming convention
    query = "org:{} agentic-scicode- in:name".format(org_name)
    print("Search query: {}".format(query))
    repos = []
    seen = 0
    for repo in gh.search_repositories(query=query):
        seen += 1
        if seen % 50 == 0:
            print("  ...scanned {} search results so far".format(seen))
        if repo.full_name == template_repo.full_name:
            continue
        if repo.name in EXCLUDED_REPOS:
            continue
        if not repo.name.startswith(EXPERT_REPO_PREFIX):
            continue
        if repo.archived or repo.disabled:
            continue
        repos.append(repo)
    print("Scanned {} total results, found {} expert repos.".format(seen, len(repos)))
    return repos


def ensure_webhook(fork_repo, webhook_url: str, webhook_secret: str, dry_run: bool = False) -> str:
    """
    Ensure the eval webhook is installed on the repo.
    Returns a status string: 'exists', 'installed', 'dry-run', or 'error: ...'.
    """
    if dry_run:
        return "dry-run"

    try:
        # Check if webhook already exists
        for hook in fork_repo.get_hooks():
            if hook.config.get("url") == webhook_url:
                return "exists"

        # Install new webhook
        fork_repo.create_hook(
            name="web",
            config={
                "url": webhook_url,
                "content_type": "json",
                "secret": webhook_secret,
                "insecure_ssl": "0",
            },
            events=["pull_request", "issue_comment"],
            active=True,
        )
        return "installed"
    except GithubException as exc:
        return "error: {} {}".format(exc.status, exc.data.get("message", str(exc)))


# Cache for template tree data (fetched once, reused for all repos)
_template_cache = {}


def get_template_data(template_repo, branch: str) -> tuple:
    """Fetch and cache template SHA and blob map."""
    cache_key = "{}:{}".format(template_repo.full_name, branch)
    if cache_key not in _template_cache:
        sha = template_repo.get_branch(branch).commit.sha
        tree = template_repo.get_git_tree(sha, recursive=True)
        blobs = {item.path: item for item in tree.tree if item.type == "blob"}
        _template_cache[cache_key] = (sha, blobs)
    return _template_cache[cache_key]


def sync_fork(template_repo, fork_repo, branch: str = "main", dry_run: bool = False) -> dict:
    result = {"fork": fork_repo.full_name, "method": None, "success": False, "message": ""}

    if dry_run:
        result.update(
            method="dry-run",
            success=True,
            message="[dry-run] Would sync {}:{}".format(fork_repo.full_name, branch),
        )
        return result

    # Selective sync via Git tree API:
    #   - All non-tasks/, non-trajectories/ files: taken from template (infra, workflows, etc.)
    #   - tasks/ files (except tasks/.gitkeep): preserved from fork (expert work)
    #   - trajectories/ files: preserved from fork (eval results)
    try:
        template_sha, template_blobs = get_template_data(template_repo, branch)
        print("branch..", end="", flush=True)
        fork_sha = _retry_gh(
            "get_branch", fork_repo.get_branch, branch
        ).commit.sha

        if template_sha == fork_sha:
            result.update(method="selective_sync", success=True, message="Already up to date.")
            return result

        print("tree..", end="", flush=True)
        fork_tree = _retry_gh(
            "get_git_tree(recursive)", fork_repo.get_git_tree, fork_sha, recursive=True
        )
        fork_blobs = {item.path: item for item in fork_tree.tree if item.type == "blob"}

        # Build target blob set:
        #   - Start with all template blobs (infra + tasks/.gitkeep)
        #   - Layer fork's tasks/ content on top (expert work preserved)
        #   - Layer fork's trajectories/ content on top (eval results preserved)
        target_blobs = dict(template_blobs)
        for path, item in fork_blobs.items():
            if (path.startswith("tasks/") and path != "tasks/.gitkeep") or path.startswith("trajectories/"):
                target_blobs[path] = item

        # Compute what needs to change vs current fork state
        new_items = []
        for path, item in target_blobs.items():
            if getattr(fork_blobs.get(path), "sha", None) == item.sha:
                continue  # already up to date
            if path in template_blobs:
                # Fetch content from template repo
                blob = template_repo.get_git_blob(item.sha)
                raw = (
                    base64.b64decode(blob.content)
                    if blob.encoding == "base64"
                    else blob.content.encode()
                )
                content = raw.decode("utf-8", errors="replace")
                new_items.append(
                    InputGitTreeElement(path=path, mode=item.mode, type="blob", content=content)
                )

        # Delete files in fork that are not in target_blobs
        # (non-tasks/ files removed from template get cleaned up; tasks/ is never deleted)
        deleted = []
        for path in fork_blobs:
            if path not in target_blobs:
                new_items.append(
                    InputGitTreeElement(path=path, mode="100644", type="blob", sha=None)
                )
                deleted.append(path)

        if not new_items:
            result.update(method="selective_sync", success=True, message="No infra changes to sync.")
            return result

        print("push..", end="", flush=True)
        base_tree = _retry_gh(
            "get_git_tree(base)", fork_repo.get_git_tree, fork_sha
        )
        new_tree = _retry_gh(
            "create_git_tree", fork_repo.create_git_tree, new_items, base_tree=base_tree
        )
        parent_commit = _retry_gh(
            "get_git_commit", fork_repo.get_git_commit, fork_sha
        )
        new_commit = _retry_gh(
            "create_git_commit",
            fork_repo.create_git_commit,
            message="chore: sync infra from {}".format(template_repo.full_name),
            tree=new_tree,
            parents=[parent_commit],
        )
        ref = _retry_gh(
            "get_git_ref", fork_repo.get_git_ref, "heads/{}".format(branch)
        )
        _retry_gh("ref.edit", ref.edit, new_commit.sha, force=True)

        msg = "Synced {} file(s)".format(len(new_items))
        if deleted:
            msg += ", deleted {} stale infra file(s)".format(len(deleted))
        result.update(method="selective_sync", success=True, message=msg)
        return result

    except GithubException as exc:
        result.update(
            method="selective_sync",
            success=False,
            message="Sync failed ({}): {}".format(exc.status, exc.data),
        )
        return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Selectively sync infra files to all forks of the scicode-template repository.",
    )
    parser.add_argument("--template-repo", required=True, metavar="OWNER/REPO")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--pause", type=float, default=2.0,
                        help="Pause between forks to avoid rate limits (seconds)")
    parser.add_argument("--webhook-url", default="",
                        help="Webhook URL to install on expert repos for eval dispatch")
    parser.add_argument("--webhook-secret", default="",
                        help="Webhook secret for HMAC verification")
    args = parser.parse_args()

    try:
        gh = get_github_client()
    except RuntimeError as exc:
        print("ERROR: {}".format(exc), file=sys.stderr)
        sys.exit(1)

    try:
        template_repo = gh.get_repo(args.template_repo)
    except GithubException as exc:
        print("ERROR: Could not fetch {}: {}".format(args.template_repo, exc), file=sys.stderr)
        sys.exit(1)

    print("Template repo : {}".format(template_repo.full_name))
    print("Branch        : {}".format(args.branch))
    print("Dry run       : {}".format(args.dry_run))
    print()

    forks = find_expert_repos(gh, template_repo)

    if not forks:
        print("No expert repos (prefix '{}') found in org.".format(EXPERT_REPO_PREFIX))
        sys.exit(0)

    print("Found {} expert repo(s) to sync...\n".format(len(forks)))

    ok_count = fail_count = 0

    install_webhooks = bool(args.webhook_url and args.webhook_secret)
    if install_webhooks:
        print("Webhook URL   : {}".format(args.webhook_url))
        print()

    for i, fork in enumerate(forks, 1):
        # Check rate limit before each repo
        rate = gh.get_rate_limit().rate
        if rate.remaining < 50:
            wait = max(0, (rate.reset - __import__('datetime').datetime.now(rate.reset.tzinfo)).total_seconds()) + 5
            print("  Rate limit low ({} remaining), waiting {:.0f}s...".format(rate.remaining, wait), flush=True)
            time.sleep(wait)

        print("  [{}/{}] Syncing {}...".format(i, len(forks), fork.full_name), end=" ", flush=True)
        try:
            result = sync_fork(template_repo, fork, branch=args.branch, dry_run=args.dry_run)
        except Exception as exc:
            result = {"fork": fork.full_name, "method": "error", "success": False, "message": str(exc)}
        icon = "OK " if result["success"] else "ERR"
        line = "[{}] ({}) {}".format(icon, result["method"], result["message"])

        if install_webhooks:
            try:
                wh_status = ensure_webhook(fork, args.webhook_url, args.webhook_secret, dry_run=args.dry_run)
            except Exception as exc:
                wh_status = "error: {}".format(exc)
            line += "  [webhook: {}]".format(wh_status)

        print(line, flush=True)
        if result["success"]:
            ok_count += 1
        else:
            fail_count += 1
        time.sleep(args.pause)

    print()
    print("=" * 60)
    print("Sync complete: {} OK, {} failed out of {} repos.".format(ok_count, fail_count, len(forks)))

    if fail_count > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()