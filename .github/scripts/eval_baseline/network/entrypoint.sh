#!/bin/bash
# Container entrypoint installed by the eval_baseline Dockerfile fragment.
# Redirects every blocked-domain pattern to 127.0.0.1, starts the local 403
# server, then execs whatever harbor was going to run.

set -euo pipefail

BLOCKLIST="${EVAL_BASELINE_BLOCKLIST:-/etc/eval-baseline-blocklist.txt}"

# Append redirects to /etc/hosts (one line per exact / wildcard pattern).
# Wildcards (*.foo.com) can't be expressed in /etc/hosts directly; we add the
# base domain alone so e.g. `*.google.com` becomes `google.com`. Subdomains
# still bypass this unless harbor's runtime uses something stricter. The
# block server itself accepts ANY Host header and applies the wildcard/regex
# rules, so traffic that DOES reach 127.0.0.1:80 is still inspected fully.
if [ -f "$BLOCKLIST" ]; then
  while IFS= read -r raw || [ -n "$raw" ]; do
    line="${raw%%#*}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [ -z "$line" ] && continue
    case "$line" in
      regex:*) continue ;;          # can't add a regex to /etc/hosts
      \**)     host="${line#\*.}"    ;;
      *)       host="$line"          ;;
    esac
    # Skip if already present (idempotent for re-runs).
    grep -qE "^127\.0\.0\.1[[:space:]]+${host//./\\.}\$" /etc/hosts 2>/dev/null \
      || echo "127.0.0.1 $host" >> /etc/hosts
  done < "$BLOCKLIST"
fi

# Start the block server in the background.
python3 /usr/local/bin/eval-baseline-block-server.py &

mkdir -p /logs/verifier
chmod 777 /logs /logs/verifier 2>/dev/null || true

# Hand off to harbor's command (or fall back to a shell).
if [ $# -gt 0 ]; then
  exec "$@"
else
  exec /bin/bash
fi
