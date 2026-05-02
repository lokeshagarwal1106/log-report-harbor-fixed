#!/usr/bin/env python3
"""Quick check: how many repos in the org match the agentic-scicode- prefix."""
import os, sys
try:
    from github import Auth, Github
except ImportError:
    print("pip install PyGithub first"); sys.exit(1)

token = os.environ.get("GITHUB_TOKEN", "").strip()
if not token:
    print("Set GITHUB_TOKEN env var"); sys.exit(1)

gh = Github(auth=Auth.Token(token))
org = "mercor-code-envs"
prefix = "agentic-scicode-"
query = f"org:{org} {prefix} in:name"

print(f"Search: {query}\n")
matches = []
for repo in gh.search_repositories(query=query):
    if repo.name.startswith(prefix):
        matches.append(repo.full_name)

print(f"Found {len(matches)} repo(s) with prefix '{prefix}':\n")
for name in sorted(matches):
    print(f"  {name}")
