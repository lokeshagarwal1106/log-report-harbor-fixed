#!/usr/bin/env python3
"""
Sync all forks of scicode-template with upstream changes.

This script directly pushes changes to all forks (requires admin access).
It merges upstream into forks to preserve expert work.

Defaults:
    Upstream: mercor-code-envs/scicode-template

Usage:
    # Sync all forks (uses GITHUB_TOKEN from environment)
    python3 sync_forks.py

    # Or specify token
    python3 sync_forks.py --token YOUR_TOKEN

    # Dry run to preview changes
    python3 sync_forks.py --dry-run

Requirements:
    pip install PyGithub requests
"""

import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Tuple

import requests

try:
    from github import Auth, Github, GithubException
except ImportError:
    print("Error: PyGithub is not installed")
    print("Install it with: pip install PyGithub")
    sys.exit(1)


def get_all_forks(repo) -> List:
    """Get all forks of a repository."""
    print(f"Fetching forks of {repo.full_name}...")
    forks = list(repo.get_forks())
    print(f"Found {len(forks)} fork(s)")
    return forks


def sync_fork_directly(
    fork, upstream_repo, base_branch="main", dry_run=False, merge=True, token=None
) -> Tuple[bool, str]:
    """
    Directly sync fork by merging upstream (requires admin access to fork).

    Args:
        fork: Fork repository to sync
        upstream_repo: Upstream repository to sync from
        base_branch: Branch to sync (default: main)
        dry_run: Preview changes without applying them
        merge: Merge upstream into fork, keeping both changes (default: True)

    Note:
        - This ONLY modifies the fork, NEVER the upstream repository
        - Upstream changes are pulled INTO the fork
        - Fork commits are NEVER pushed upstream
        - This will fail if you don't have push access to the fork
    """
    branch_protection = None
    fork_branch = None

    try:
        print(f"\n{'[DRY RUN] ' if dry_run else ''}Direct sync: {fork.full_name}")

        fork_branch = fork.get_branch(base_branch)
        upstream_branch = upstream_repo.get_branch(base_branch)

        fork_sha = fork_branch.commit.sha
        upstream_sha = upstream_branch.commit.sha

        print(f"  Fork HEAD: {fork_sha[:7]}")
        print(f"  Upstream HEAD: {upstream_sha[:7]}")

        if fork_sha == upstream_sha:
            return True, "✓ Fork is already up to date (same commit)"

        comparison = upstream_repo.compare(upstream_sha, fork_sha)
        behind_by = comparison.behind_by
        ahead_by = comparison.ahead_by

        print(f"  Fork is {behind_by} commit(s) behind, {ahead_by} commit(s) ahead")

        if behind_by == 0:
            return True, "✓ Fork is already up to date"

        if ahead_by > 0:
            print(
                f"  Note: Fork has {ahead_by} unique commit(s) - will create merge commit"
            )

        if dry_run:
            return (
                True,
                f"[DRY RUN] Would sync {behind_by} commit(s) via merge",
            )

        # Handle branch protection
        try:
            branch_protection = fork_branch.get_protection()
            print("  Branch protection detected - temporarily removing...")
            fork_branch.remove_protection()
        except GithubException as e:
            if e.status == 404:
                pass
            else:
                raise

        # Use GitHub's merge-upstream API
        # Reference: https://docs.github.com/en/rest/branches/branches#sync-a-fork-branch-with-the-upstream-repository
        print(f"  Syncing fork with upstream {upstream_sha[:7]}...")

        try:
            if not token:
                return False, "✗ Token required for sync"

            response = requests.post(
                f"https://api.github.com/repos/{fork.full_name}/merge-upstream",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                json={"branch": base_branch},
            )

            if response.status_code == 200:
                data = response.json()
                merge_type = data.get("merge_type", "unknown")
                if merge_type == "fast-forward":
                    result_msg = f"✓ Fast-forwarded to {upstream_sha[:7]}"
                elif merge_type == "merge":
                    result_msg = "✓ Merged upstream (merge commit created)"
                else:
                    result_msg = f"✓ Synced with upstream ({merge_type})"
            elif response.status_code == 409:
                return False, "✗ Merge conflict detected - manual resolution required"
            elif response.status_code == 422:
                error_msg = response.json().get("message", "Unknown error")
                if "already" in error_msg.lower():
                    result_msg = "✓ Already up to date"
                else:
                    return False, f"✗ Validation error: {error_msg}"
            else:
                return False, f"✗ API error ({response.status_code}): {response.text[:100]}"

        except Exception as e:
            return False, f"✗ Sync failed: {str(e)[:100]}"

        return True, result_msg

    except GithubException as e:
        if e.status == 403:
            return False, "✗ No push access (admin access required)"
        elif e.status == 409:
            return False, "✗ Merge conflict detected (manual resolution needed)"
        else:
            return False, f"✗ GitHub API error: {e}"
    except Exception as e:
        return False, f"✗ Error: {e}"
    finally:
        if branch_protection and fork_branch:
            try:
                print("  Restoring branch protection...")
                required_reviewers = 1
                if branch_protection.required_pull_request_reviews:
                    required_reviewers = branch_protection.required_pull_request_reviews.required_approving_review_count
                fork_branch.edit_protection(
                    required_approving_review_count=required_reviewers,
                )
                print("  ✓ Branch protection restored")
            except Exception as e:
                error_msg = str(e) if str(e) else repr(e)
                print(f"  WARNING: Failed to restore branch protection: {error_msg}")
                print(
                    f"  You may need to manually restore branch protection for: {fork_branch.name}"
                )


def main():
    parser = argparse.ArgumentParser(
        description="Sync all forks of scicode-template with upstream",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Sync all forks (uses GITHUB_TOKEN env var)
  python3 sync_forks.py

  # Dry run to see what would happen
  python3 sync_forks.py --dry-run

  # Sync specific forks only
  python3 sync_forks.py --forks user1,user2

Note:
  - This script automatically handles branch protection
  - Requires admin access to the forks
  - Always merges to preserve fork commits
  - Only modifies forks, NEVER modifies the upstream repository
        """,
    )

    parser.add_argument(
        "--upstream-owner",
        default="mercor-code-envs",
        help="Owner of the upstream repository (default: mercor-code-envs)",
    )
    parser.add_argument(
        "--upstream-repo",
        default="scicode-template",
        help="Name of the upstream repository (default: scicode-template)",
    )
    parser.add_argument(
        "--token", help="GitHub personal access token (or use GITHUB_TOKEN env var)"
    )
    parser.add_argument(
        "--base-branch", default="main", help="Base branch to sync (default: main)"
    )
    parser.add_argument(
        "--forks",
        help="Comma-separated list of fork owners to sync (default: all forks)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without making changes",
    )
    parser.add_argument(
        "--skip-errors",
        action="store_true",
        help="Continue even if some forks fail to sync",
    )

    args = parser.parse_args()

    token = args.token or os.getenv("GITHUB_TOKEN")
    if not token:
        print("Error: GitHub token required")
        print("Provide via --token or GITHUB_TOKEN environment variable")
        print("\nTo create a token:")
        print("  1. Go to https://github.com/settings/tokens")
        print("  2. Generate new token (classic)")
        print("  3. Select scopes: repo, workflow")
        sys.exit(1)

    try:
        auth = Auth.Token(token)
        g = Github(auth=auth)
        user = g.get_user()
        print(f"Authenticated as: {user.login}")
    except Exception as e:
        print(f"Error: Failed to authenticate with GitHub: {e}")
        sys.exit(1)

    try:
        upstream_repo = g.get_repo(f"{args.upstream_owner}/{args.upstream_repo}")
        print(f"Upstream repository: {upstream_repo.full_name}")
    except Exception as e:
        print(f"Error: Could not access upstream repository: {e}")
        sys.exit(1)

    forks = get_all_forks(upstream_repo)
    if not forks:
        print("No forks found!")
        return

    if args.forks:
        fork_owners = [f.strip() for f in args.forks.split(",")]
        forks = [f for f in forks if f.owner.login in fork_owners]
        print(f"Filtered to {len(forks)} specified fork(s)")

    if args.dry_run:
        print("\n" + "=" * 60)
        print("DRY RUN MODE - No changes will be made")
        print("=" * 60)

    results = {"success": [], "failed": [], "skipped": []}
    print(f"\nUsing 32 parallel workers to sync {len(forks)} fork(s)...")

    with ThreadPoolExecutor(max_workers=32) as executor:
        future_to_fork = {
            executor.submit(
                sync_fork_directly,
                fork,
                upstream_repo,
                args.base_branch,
                args.dry_run,
                merge=True,
                token=token,
            ): fork
            for fork in forks
        }

        for future in as_completed(future_to_fork):
            fork = future_to_fork[future]
            try:
                success, message = future.result()
                print(f"  {message}")
                if success:
                    results["success"].append((fork.full_name, message))
                else:
                    results["failed"].append((fork.full_name, message))
                    if not args.skip_errors:
                        print("\nError encountered. Use --skip-errors to continue.")
                        for f in future_to_fork:
                            f.cancel()
                        break
            except Exception as e:
                error_msg = f"✗ Exception during sync: {e}"
                print(f"  {error_msg}")
                results["failed"].append((fork.full_name, error_msg))
                if not args.skip_errors:
                    print("\nStopping due to error. Use --skip-errors to continue.")
                    for f in future_to_fork:
                        f.cancel()
                    break

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"Total forks: {len(forks)}")
    print(f"✓ Successful: {len(results['success'])}")
    print(f"✗ Failed: {len(results['failed'])}")

    if results["failed"]:
        print("\nFailed forks:")
        for fork_name, message in results["failed"]:
            print(f"  - {fork_name}: {message}")

    if results["success"]:
        print("\nSuccessful forks:")
        for fork_name, message in results["success"]:
            print(f"  - {fork_name}: {message}")

    sys.exit(0 if not results["failed"] else 1)


if __name__ == "__main__":
    main()