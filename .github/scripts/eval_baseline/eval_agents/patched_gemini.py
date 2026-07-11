"""Stock harbor gemini-cli agent plus a one-byte fix for the CLI's multimodal
functionResponse gate.

Upstream gemini-cli decides how to return binary tool output (e.g. a PDF read
via read_file) with `model.startsWith("gemini-3-")`, which misses the
gemini-3.1-* naming. Those models then receive PDFs as bare sibling inlineData
parts, deterministically answer with an empty candidate, and the CLI aborts
("Invalid stream"), zeroing the eval. Patching the gate to
`startsWith("gemini-3")` routes binary results through the nested
functionResponse.parts encoding and the run completes. The sed is a no-op once
upstream fixes the check.
"""
from typing_extensions import override

from harbor.agents.installed.gemini_cli import GeminiCli
from harbor.environments.base import BaseEnvironment


class PatchedGeminiCli(GeminiCli):
    @override
    async def install(self, environment: BaseEnvironment) -> None:
        await super().install(environment)
        await self.exec_as_agent(
            environment,
            command=(
                "set -uo pipefail; . ~/.nvm/nvm.sh && "
                'BUNDLE="$(npm root -g)/@google/gemini-cli/bundle" && '
                "FILES=$(grep -rl 'startsWith(\"gemini-3-\")' \"$BUNDLE\" || true) && "
                "if [ -n \"$FILES\" ]; then "
                "echo \"$FILES\" | xargs sed -i 's/startsWith(\"gemini-3-\")/startsWith(\"gemini-3\")/g' && "
                'echo "multimodal-FR patch applied: $(echo "$FILES" | wc -l) file(s)"; '
                "else echo 'multimodal-FR patch: nothing to patch (fixed upstream?)'; fi"
            ),
        )
