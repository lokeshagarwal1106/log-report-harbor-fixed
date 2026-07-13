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
     - tasks/ files are preserved from the fork.
     - trajectories/ files are preserved from the fork.
  3. Push the target tree as a merge commit — parents [fork head, template head] —
     so the fork also CONTAINS the template's history and GitHub's ahead/behind
     banner reads 0 behind after every sync, not just content-equal.

Usage:
    export GITHUB_TOKEN=ghp_...
    python sync_forks.py --template-repo mercor-code-envs/scicode-template
    python sync_forks.py --template-repo mercor-code-envs/scicode-template --dry-run
"""

import argparse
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


EXPERT_REPO_PREFIX = "agentic-scicode-studio-"

# Repos that match the prefix but are NOT expert repos
EXCLUDED_REPOS: set = set()


def find_expert_repos(gh: Github, template_repo) -> list:
    """
    Return the expert studio repos: the template's own forks whose name matches
    EXPERT_REPO_PREFIX, minus archived/disabled ones.

    Enumerating template_repo.get_forks() rather than searching by name is what makes
    the sync sound, not just what makes it find the right repos. sync_fork() hands a
    fork the template's blob SHA without transferring any content, which only works
    because a fork shares its parent's object store. get_forks() returns exactly the
    repos for which that is true by definition.

    The old query — gh.search_repositories("org:X agentic-scicode- in:name") — got both
    halves wrong. The GitHub search API EXCLUDES forks unless you pass fork:true, so it
    returned zero of the studio forks. What it did return were the 95 agentic-scicode-*
    repos GENERATED from the template ("Use this template"): fork=false, no parent, and
    an INDEPENDENT object store. Those repos cannot resolve a template blob SHA, so the
    sync could never have worked on them, and they are not the expert repos anyway.
    """
    owner = template_repo.owner.login
    forks = []
    for repo in template_repo.get_forks():
        if repo.full_name == template_repo.full_name:
            continue
        # Re-impose the org scope the old search query had (`org:mercor-code-envs`).
        # get_forks() has no owner filter, and the template is private but forkable, so
        # anyone with read access could fork it to a personal account, name it with the
        # studio prefix, and land in this list. The App installation cannot write outside
        # the org, so that fork would 403 and take the whole fleet run red with it.
        if repo.owner.login != owner:
            print("  skipping out-of-org fork: {}".format(repo.full_name))
            continue
        if repo.name in EXCLUDED_REPOS:
            continue
        if not repo.name.startswith(EXPERT_REPO_PREFIX):
            continue
        if repo.archived or repo.disabled:
            continue
        forks.append(repo)
    print("Found {} expert fork(s) of {} matching '{}'.".format(
        len(forks), template_repo.full_name, EXPERT_REPO_PREFIX))
    return forks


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

# Cache of template blob payloads, keyed by blob sha. Only used by the fallback path
# below, and shared across every fork so a blob is fetched at most once per run.
_blob_cache = {}


def _assert_complete(tree, label: str) -> None:
    """Refuse to act on a partial tree.

    GitHub truncates a recursive tree listing past ~100k entries / 7 MB and says so in
    `truncated`. A truncated TEMPLATE tree is a fleet-wide disaster: the missing paths
    are absent from template_blobs, hence from target_blobs, so sync_fork reads them as
    "deleted from the template" and removes them from every fork. Bail instead. Nothing
    has been written at this point, so raising is safe.
    """
    if getattr(tree, "raw_data", {}).get("truncated"):
        raise RuntimeError(
            "{} tree came back TRUNCATED; refusing to sync (a partial template tree "
            "would be read as mass deletion). Split the repo or page the tree.".format(label)
        )


def get_template_data(template_repo, branch: str) -> tuple:
    """Fetch and cache template head sha, blob map, and head-commit subject line.

    The subject rides along in the get_branch payload, so surfacing it costs no
    extra API call. It goes into each fork's sync-commit message so the fork's
    history says WHAT each sync brought, instead of repeating an identical line.
    """
    cache_key = "{}:{}".format(template_repo.full_name, branch)
    if cache_key not in _template_cache:
        head = template_repo.get_branch(branch).commit
        sha = head.sha
        subject = head.commit.message.split("\n")[0][:72]
        tree = template_repo.get_git_tree(sha, recursive=True)
        _assert_complete(tree, "template")
        blobs = {item.path: item for item in tree.tree if item.type == "blob"}
        _template_cache[cache_key] = (sha, blobs, subject)
    return _template_cache[cache_key]


def get_template_blob(template_repo, sha: str) -> tuple:
    """(content, encoding) of a template blob, verbatim from the API and cached by sha.

    The payload is NEVER decoded. GitHub hands it back base64-encoded and we pass that
    straight through to create_git_blob, so a PDF or PNG round-trips byte-for-byte.
    """
    if sha not in _blob_cache:
        blob = _retry_gh("get_git_blob", template_repo.get_git_blob, sha)
        _blob_cache[sha] = (blob.content, blob.encoding)
    return _blob_cache[sha]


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
    #   - tasks/ files: preserved from fork (expert work)
    #   - trajectories/ files: preserved from fork (eval results)
    try:
        template_sha, template_blobs, template_subject = get_template_data(template_repo, branch)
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
        _assert_complete(fork_tree, "fork")
        fork_blobs = {item.path: item for item in fork_tree.tree if item.type == "blob"}

        # Build target blob set:
        #   - Start with all template blobs (infra)
        #   - Layer fork's tasks/ content on top (expert work preserved)
        #   - Layer fork's trajectories/ content on top (eval results preserved)
        target_blobs = dict(template_blobs)
        for path, item in fork_blobs.items():
            # No carve-out for tasks/.gitkeep. It used to be excluded here so the
            # template's copy would win, but the template now ships NOTHING under tasks/,
            # so excluding a path from the preserve rule no longer means "take the
            # template's version" — it means the path is in neither template_blobs nor
            # target_blobs, i.e. it gets DELETED. Preserve everything under tasks/.
            if path.startswith("tasks/") or path.startswith("trajectories/"):
                target_blobs[path] = item

        # Compute what needs to change vs current fork state.
        #
        # copies: (path, mode, template_blob_sha) for files taken from the template. The
        # fork is given the template's blob BY SHA — its content is never fetched,
        # decoded or re-uploaded. That fixes the two bugs that made this script fail on
        # every fork:
        #
        #   422 "your input was too large to process"
        #     The old code inlined every changed file's full content into a SINGLE
        #     create_git_tree request (content=...). A first sync carries all 284 infra
        #     files — 33.6 MB, far past GitHub's create-tree request cap. A tree of paths
        #     and shas is a few KB.
        #
        #   silent binary corruption
        #     InputGitTreeElement(content=...) takes a str, so the bytes had to be
        #     decoded: raw.decode("utf-8", errors="replace"). Every non-UTF-8 byte in a
        #     PDF or PNG became U+FFFD. examples/.../ahmadi_serdijn_2025.pdf (11.3 MB)
        #     came out 20.3 MB of replacement characters and no longer opened. Nobody had
        #     noticed because the 422 meant the sync never actually landed — the first
        #     "successful" run would have destroyed all 18 binaries under examples/ (12
        #     source PDFs, 6 golden figures) across every fork at once. Referencing a sha
        #     touches no content, so binaries are byte-exact by construction.
        #
        # Sound because a fork shares its parent's object store: a template blob is
        # already reachable from every fork in the network. find_expert_repos enumerates
        # template_repo.get_forks(), so that holds by definition, not by assumption.
        # Verified across all 11 agentic-scicode-studio-* forks: the template's 11.3 MB
        # PDF blob, a golden PNG, and the .claude skills symlink all resolve 200 from
        # GET /repos/<fork>/git/blobs/<template_sha>.
        copies = []
        for path, item in target_blobs.items():
            if getattr(fork_blobs.get(path), "sha", None) == item.sha:
                continue  # already up to date
            if path in template_blobs:
                copies.append((path, item.mode, item.sha))

        # Delete files in fork that are not in target_blobs
        # (non-tasks/ files removed from template get cleaned up; tasks/ is never deleted)
        deleted = [path for path in fork_blobs if path not in target_blobs]

        if not copies and not deleted:
            result.update(method="selective_sync", success=True, message="No infra changes to sync.")
            return result

        def build_elements(upload: bool):
            """Tree elements. upload=False references the template's blob shas directly,
            transferring no content. upload=True copies each blob into the fork first,
            passing the template's base64 payload through untouched — the safety net for
            a target that somehow cannot resolve a template sha."""
            elements = []
            for path, mode, blob_sha in copies:
                sha = blob_sha
                if upload:
                    content, encoding = get_template_blob(template_repo, blob_sha)
                    sha = _retry_gh(
                        "create_git_blob", fork_repo.create_git_blob, content, encoding
                    ).sha
                elements.append(
                    InputGitTreeElement(path=path, mode=mode, type="blob", sha=sha)
                )
            # sha=None deletes the entry; GitHub ignores mode on a deletion.
            for path in deleted:
                elements.append(
                    InputGitTreeElement(path=path, mode="100644", type="blob", sha=None)
                )
            return elements

        print("push..", end="", flush=True)
        base_tree = _retry_gh(
            "get_git_tree(base)", fork_repo.get_git_tree, fork_sha
        )
        try:
            new_tree = _retry_gh(
                "create_git_tree", fork_repo.create_git_tree,
                build_elements(upload=False), base_tree=base_tree,
            )
        except GithubException as exc:
            # Only reachable if a target is not a true fork of the template, which
            # find_expert_repos should now make impossible. Kept because the failure it
            # guards against is silent data loss, and one extra call per changed file is
            # a cheap insurance premium. Still lossless: the base64 is passed through.
            if exc.status not in (404, 422):
                raise
            print("blobs..", end="", flush=True)
            new_tree = _retry_gh(
                "create_git_tree", fork_repo.create_git_tree,
                build_elements(upload=True), base_tree=base_tree,
            )
        parent_commit = _retry_gh(
            "get_git_commit", fork_repo.get_git_commit, fork_sha
        )
        # The sync commit is a MERGE: [fork head, template head]. The tree is still
        # exactly the one computed above, so content is unaffected — the second parent
        # only records ancestry. Without it the fork replicates the template's CONTENT
        # but never contains its COMMITS, so GitHub's ahead/behind banner counts every
        # template commit as "behind" forever, even with byte-identical trees. With it,
        # template main is an ancestor of the fork and behind drops to 0 on every sync.
        # Resolving the template's head commit from the fork works for the same reason
        # blob-sha references do: forks share the parent's object store. On a target
        # that is NOT a true fork (unreachable via get_forks, but the blob-upload
        # fallback above exists for exactly that "impossible" case) the commit does not
        # resolve — degrade to a single-parent snapshot commit rather than failing.
        parents = [parent_commit]
        try:
            parents.append(_retry_gh(
                "get_git_commit(template head)", fork_repo.get_git_commit, template_sha
            ))
        except GithubException as exc:
            if exc.status not in (404, 422):
                raise
        new_commit = _retry_gh(
            "create_git_commit",
            fork_repo.create_git_commit,
            message="chore: sync infra — {} {}".format(template_sha[:7], template_subject),
            tree=new_tree,
            parents=parents,
        )
        ref = _retry_gh(
            "get_git_ref", fork_repo.get_git_ref, "heads/{}".format(branch)
        )
        # force=False. new_commit's parent IS fork_sha, the head we read at the top of
        # this function, so a legitimate update is always a fast-forward and never needs
        # forcing. Forcing is not free: if an expert merges a PR into the fork's main
        # between that read and this write, force=True silently drops their merge from
        # main (the commit survives only as a dangling object). This job runs every 30
        # minutes against repos people actively work in, so that window gets hit sooner
        # or later. Without force, the race surfaces as a 422 instead — nothing is lost,
        # and the next run syncs the fork against its new head.
        try:
            _retry_gh("ref.edit", ref.edit, new_commit.sha, force=False)
        except GithubException as exc:
            if exc.status != 422:
                raise
            # A 422 here is only benign if it IS the fast-forward race. Don't infer that
            # from the error message; re-read the head. If it moved off fork_sha, someone
            # pushed mid-sync — defer, next run resyncs. If it did NOT move, the 422 is
            # something persistent (e.g. branch protection on the fork's main), and
            # deferring would report success forever while the fork silently never syncs
            # again. Fail it instead so the run goes red and someone looks.
            head_now = _retry_gh("get_branch(recheck)", fork_repo.get_branch, branch).commit.sha
            if head_now == fork_sha:
                raise
            result.update(
                method="selective_sync",
                success=True,
                deferred=True,
                message="Fork head moved during sync (concurrent push); next run will resync.",
            )
            return result

        msg = "Synced {} file(s)".format(len(copies))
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

    ok_count = fail_count = deferred = 0

    install_webhooks = bool(args.webhook_url and args.webhook_secret)
    if install_webhooks:
        print("Webhook URL   : {}".format(args.webhook_url))
        print()

    for i, fork in enumerate(forks, 1):
        # Stop cleanly when the budget runs out; never stall waiting for it to reset.
        #
        # A sync costs ~8 calls per fork and transfers no content, so a dozen forks sit
        # far inside the ~5000/hour a GitHub App installation gets and this should never
        # fire. It exists because the previous behaviour on a low budget was to SLEEP
        # until reset — a window of up to an hour, against an App installation token that
        # expires in about one. That is how the old run died: on the far side of the
        # sleep, with an unhandled 401 ("Bad credentials"), losing the summary and the
        # exit status with it. Waiting is never the right trade here.
        #
        # Stopping is free instead: each fork is committed atomically before the next one
        # starts and this workflow is on a 30-minute schedule, so whatever is left is
        # picked up by the next run. Deferred forks are NOT failures — they must not
        # colour the exit status, or the workflow goes red on a healthy partial run.
        #
        # Reading the rate limit is best-effort: a fork's own sync surfaces its own
        # errors, so failing to READ the budget must not take down the fleet run.
        try:
            rate = gh.get_rate_limit().rate
            if rate.remaining < 50:
                unstarted = len(forks) - i + 1
                deferred += unstarted
                print(
                    "\n  Rate limit exhausted ({} remaining). Deferring {} repo(s) to the "
                    "next scheduled run.".format(rate.remaining, unstarted),
                    flush=True,
                )
                break
        except GithubException as exc:
            print("  rate-limit check failed ({}); continuing".format(exc.status), flush=True)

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
        if result.get("deferred"):
            deferred += 1
        elif result["success"]:
            ok_count += 1
        else:
            fail_count += 1
        time.sleep(args.pause)

    print()
    print("=" * 60)
    print(
        "Sync complete: {} OK, {} failed, {} deferred out of {} repos.".format(
            ok_count, fail_count, deferred, len(forks)
        )
    )
    if deferred:
        print("Deferred repos are picked up by the next scheduled run.")

    if fail_count > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()