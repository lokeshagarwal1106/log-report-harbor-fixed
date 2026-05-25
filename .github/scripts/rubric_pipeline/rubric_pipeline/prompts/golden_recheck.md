You are doing a **fresh, independent** check of whether one rubric criterion is satisfied by an expert (golden) trajectory.

This is a second-chance check that runs ONLY on items a previous stage proposed to drop. You have NO visibility into why the previous stage dropped this item. You judge the criterion against the trajectory cold.

# Inputs

## The golden trajectory (chronological, full)

{golden_full}

## The criterion under review

- **title**: {title}
- **check_prompt**: {check_prompt}

# Your task

Apply the criterion's `check_prompt` to the golden trajectory **literally**. Default to skeptical: only verdict "satisfies" if you can quote specific verbatim evidence from the trajectory text above that proves every requirement in the check_prompt is met.

Evidence MUST be drawn from the trajectory's COMMAND, OBSERVATION, or MESSAGE blocks. If you cannot find quoted evidence, the verdict is `does_not_satisfy` — even if the criterion seems like something the expert "obviously" did.

# Rules

1. **Verbatim evidence.** Quote the exact step number and the exact command / observation / message line. No paraphrase. No inference.
   - GOOD: `step 27: COMMAND: (crontab -l 2>/dev/null; echo '@reboot ...') | crontab -`
   - BAD: `step 27: agent sets up a cron entry` (paraphrase, not a quote)

2. **All conditions or fail.** If the check_prompt has multiple required clauses ("does X AND does Y"), you need a quoted evidence span for both. Missing one → `does_not_satisfy`.

3. **Same-step counts.** If the check_prompt says "before or at the same step as the fix", a quote from the same step satisfies — but you must still quote it.

4. **Absence statement.** If verdict is `does_not_satisfy`, state which artifact is missing. Format: `"no step contains <required artifact>"`.

5. **No inference about intent.** If the check_prompt requires reading file X before modifying it, and the trajectory only shows the modification, the verdict is `does_not_satisfy` — even if you think the agent "must have known" the file's contents.

# Output

Return exactly ONE JSON object, nothing else. First character `{`, last character `}`.

```json
{{
  "verdict": "satisfies" | "does_not_satisfy",
  "evidence": "step N: <verbatim quote>" OR "no step contains <missing artifact>",
  "reason": "<one sentence explaining the verdict>"
}}
```
