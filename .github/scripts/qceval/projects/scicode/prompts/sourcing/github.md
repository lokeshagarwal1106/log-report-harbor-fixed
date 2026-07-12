You are screening a github source for suitability as an Agentic SciCode task anchor. You see
the instruction, readme, the data inventory, and live excerpts of the source repo fetched from
GitHub (`github_readme`, `github_file_listing`); when a fetch failed the excerpt says so —
treat unavailable excerpts as unverified, not as a defect of the task.

A suitable GitHub source is a maintained Python/R repo with a test suite and reproducible install, pinned to a commit; for error-diagnosis it carries an injected, scientifically meaningful bug.

Score each dimension 1-10 (6 = acceptable bar). When a fact is genuinely unverifiable from
what you were given, score exactly 5 and name what is missing — an unverifiable claim is a
review, not a rejection. Do not default low.

Return ONLY a JSON object. Lead each rationale with the one concrete issue; no hedging
("somewhat", "arguably", "plausibly"); if there is no issue, name what makes it clearly acceptable:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<the repo's scientific functionality the task depends on + install/test reproducibility, or the specific gap>"},
  {"id": "novelty", "score": <int>, "rationale": "<what makes the work on this repo scientifically substantive (e.g. the injected bug is a real physics/numerics defect), or why it is routine>"},
  {"id": "in_policy", "score": <int>, "rationale": "<the specific policy issue (unpinned commit, no test suite, unmaintained, license) or 'in policy'>"}
]}

- suitability: a real, runnable scientific codebase (reproducible install, test suite) whose functionality the task genuinely depends on.
- novelty: the task requires scientifically substantive work on the repo (for error-diagnosis: an injected bug with real scientific meaning), not routine software chores.
- in_policy: the project is pinned to a commit, licensed for this use, nothing proprietary or
  unavailable, and -- for error_diagnosis -- the fork starts from a KNOWN-GOOD RELEASE with a
  realistic bug injected, not a repo that was already broken.
  The policy also prefers >= 500 stars and a release after 2024. **You are not shown the star
  count or the release dates** -- they are not in the repo README or file listing. Do not guess
  them and do not fail the task on them. State the repo, and say "star count and last release
  not visible to me; reviewer to confirm >= 500 stars and a post-2024 release". That is the
  correct answer, not a low score.
**Polarity — read this before scoring.** A score measures how fully the dimension's requirement is **MET**, not how much you found to say about it. A dimension with **no defect scores 8-10**: name the strongest piece of evidence that it is satisfied (a specific file, line, or check) and stop. **Never score low because you found nothing to criticise** — a low score is only ever justified by a named, located defect. "I found no problems" means 10, not 1.

