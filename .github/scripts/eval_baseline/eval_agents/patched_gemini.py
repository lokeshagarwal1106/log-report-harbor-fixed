"""Stock Harbor Gemini agent with eval-specific rendering and tool controls.

Upstream gemini-cli decides how to return binary tool output (e.g. a PDF read
via read_file) with `model.startsWith("gemini-3-")`, which misses the
gemini-3.1-* naming. Those models then receive PDFs as bare sibling inlineData
parts, deterministically answer with an empty candidate, and the CLI aborts
("Invalid stream"), zeroing the eval. Patching the gate to
`startsWith("gemini-3")` routes binary results through the nested
functionResponse.parts encoding and the run completes. The sed is a no-op once
upstream fixes the check. The adapter also disables Gemini's provider-side web
search and fetch tools, which container egress controls cannot intercept.

The web-tool exclusion MUST be enforced at run time, not only at install time:
harbor's GeminiCli.run() rebuilds ~/.gemini/settings.json via
_build_settings_command() whenever an auth type is resolved — always true in
this pipeline, because GEMINI_API_KEY is mandatory — and that rewrite would
otherwise drop the tools.exclude written during install. _build_settings_config
is therefore overridden to merge the exclusions (and telemetry opt-out) into
the run-time settings; the install-time write remains as defense in depth.
"""
from typing import Any

from typing_extensions import override

from harbor.agents.installed.gemini_cli import GeminiCli
from harbor.environments.base import BaseEnvironment

_EXCLUDED_WEB_TOOLS = ("google_web_search", "web_fetch")


class PatchedGeminiCli(GeminiCli):
    @override
    def _build_settings_config(
        self,
        model: str | None = None,
        auth_type: str | None = None,
    ) -> tuple[dict[str, Any] | None, str | None]:
        # Harbor's run() truncate-overwrites ~/.gemini/settings.json with this
        # config just before launching the CLI. Returning a non-None config
        # with tools.exclude guarantees the provider-side web tools stay
        # disabled during the agent phase regardless of what install() wrote.
        config, model_alias = super()._build_settings_config(model, auth_type)
        if config is None:
            config = {"experimental": {"skills": True}}
        tools = config.setdefault("tools", {})
        excluded = [str(t) for t in (tools.get("exclude") or [])]
        for tool in _EXCLUDED_WEB_TOOLS:
            if tool not in excluded:
                excluded.append(tool)
        tools["exclude"] = excluded
        telemetry = config.setdefault("telemetry", {})
        telemetry["enabled"] = False
        return config, model_alias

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
        await self.exec_as_agent(
            environment,
            command=(
                "set -euo pipefail; . ~/.nvm/nvm.sh; "
                'SETTINGS="$HOME/.gemini/settings.json"; '
                "node -e '"
                'const fs=require("fs");'
                "const p=process.argv[1];"
                "let c={};"
                'try{c=JSON.parse(fs.readFileSync(p,"utf8"));}catch(e){}'
                "c.experimental={...(c.experimental||{}),skills:true};"
                "const tools=c.tools||{};"
                "tools.exclude=[...new Set([...(tools.exclude||[]),"
                '"google_web_search","web_fetch"])];'
                "c.tools=tools;"
                "c.telemetry={...(c.telemetry||{}),enabled:false};"
                'fs.writeFileSync(p,JSON.stringify(c,null,2)+"\\n");'
                "' \"$SETTINGS\""
            ),
        )
