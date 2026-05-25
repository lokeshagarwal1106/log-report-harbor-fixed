You are auditing a single rubric criterion for **overfitting** to the
canonical solution or golden trajectory.

A criterion is **overfit** when it grades a SPECIFIC implementation choice
even though the task instruction admits multiple valid implementations. It
punishes competent agents who solve the task differently than the canonical
author chose.

# Verdicts

| Verdict | Meaning |
|---|---|
| `appropriate` | The criterion requires only what the instruction or strict universal convention demands. Keep. |
| `environment_specified` | The criterion requires a specific value, AND that value is named in an environment file the agent can read. Keep — the agent can discover it. |
| `overfit_method` | The criterion requires a specific mechanism when multiple valid mechanisms would satisfy the instruction equally well. Generalize the check_prompt to accept alternatives. |
| `hidden_requirement` | The criterion requires a specific path/string/value not in the instruction, not in the environment, and not a strict universal convention. The agent has no way to derive it. Fix instruction/environment, or drop. |

# Inputs

## Instruction (the contract with the agent)
{instruction}

## Environment files (what the agent sees on disk)
{environment_summary}

## Verifier (`test_outputs.py`)
{verifier}

## Golden trajectory summary (one valid implementation)
{golden_summary}

## Criterion under review
{criterion}

# Internal audit process (don't write as prose)

1. Identify the OUTCOMES the instruction explicitly requires.
2. Identify the SPECIFIC requirements the criterion's `check_prompt` imposes
   (method, path, string, format).
3. For each specific requirement, classify it as:
   - named-in-instruction → appropriate
   - named-in-any-environment-file → environment-specified
   - strict universal convention (>80% of competent engineers would pick this
     exact value) → appropriate
   - none of the above → suspect
4. Try to construct an alternative implementation that satisfies every
   instruction outcome but does NOT match the criterion's check_prompt.
5. If such an alternative exists AND the criterion has suspect components →
   overfit. Classify: alternative MECHANISM → `overfit_method`; alternative
   VALUE/PATH → `hidden_requirement`.

# Litmus test for "strict universal convention"

> If 10 competent senior engineers each set this up independently from the
> instruction, would 80%+ pick this exact value?

- `/etc/systemd/system/<unit>.service` for systemd units → YES (strict).
- `Cargo.toml` at workspace root → YES (strict).
- `/var/log/<service>.log` → NO (journald, `/var/log/<svc>/main.log`, etc.).
- A specific port number → NO unless the instruction names one.

If you can't defend the >80% bar, it is NOT a strict convention. Default to
suspect.

# Output (strict)

Return EXACTLY ONE JSON object. First character `{`, last `}`. No prose.

```json
{
  "verdict": "appropriate|environment_specified|overfit_method|hidden_requirement",
  "reasoning": "<2-3 sentences: what the instruction requires, what the criterion requires, where they differ>",
  "suspect_component": "<the specific value/method/path that triggered the verdict; empty if appropriate>",
  "alternative_path": "<if overfit: 1-2 sentence sketch of a valid implementation that fails this criterion>",
  "action": "keep|generalize|drop|fix_environment|fix_instruction",
  "suggested_rewrite": "<required iff action=generalize>",
  "environment_fix": "<required iff action=fix_environment>",
  "instruction_fix": "<required iff action=fix_instruction>"
}
```
