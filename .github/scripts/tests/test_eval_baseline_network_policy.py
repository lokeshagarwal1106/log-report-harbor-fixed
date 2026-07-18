from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
BASELINE = ROOT / ".github/scripts/eval_baseline"
WRAP = BASELINE / "wrap_task.sh"
RUN = BASELINE / "run_baseline.sh"


def _make_task(root: Path, *, task_toml_suffix: str = "", compose_only: bool = False) -> Path:
    task = root / "task"
    (task / "environment/data").mkdir(parents=True)
    (task / "tests").mkdir()
    (task / "eval/old-model").mkdir(parents=True)
    (task / "instruction.md").write_text(
        ("This scientific task instruction contains enough detail to run safely. " * 12),
        encoding="utf-8",
    )
    (task / "task.toml").write_text(
        'artifacts = ["/home/agent/results"]\n\n'
        '[task]\nname = "sciagent/network-policy-test"\n\n'
        '[verifier.env]\nANTHROPIC_API_KEY = "${ANTHROPIC_API_KEY}"\n'
        + task_toml_suffix,
        encoding="utf-8",
    )
    (task / "environment/data/input.txt").write_text("data\n", encoding="utf-8")
    (task / "tests/test.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (task / "eval/old-model/meta.json").write_text("{}\n", encoding="utf-8")
    if compose_only:
        (task / "environment/docker-compose.yaml").write_text(
            "services:\n  task:\n    image: python:3.11-slim\n", encoding="utf-8"
        )
    else:
        (task / "environment/Dockerfile").write_text(
            "FROM python:3.11-slim\nENTRYPOINT [\"/bin/sh\"]\n",
            encoding="utf-8",
        )
    return task


def _wrap(task: Path, staging: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["EVAL_BASELINE_PYTHON"] = sys.executable
    return subprocess.run(
        ["bash", str(WRAP), str(task), str(staging)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


class StagedTaskPolicyTests(unittest.TestCase):
    def test_wrap_adds_agent_policy_without_modifying_the_image(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            task = _make_task(root)
            staging = root / "staging"
            dockerfile = (task / "environment/Dockerfile").read_text(encoding="utf-8")

            proc = _wrap(task, staging)

            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            config = tomllib.loads((staging / "task.toml").read_text(encoding="utf-8"))
            self.assertEqual(config["agent"]["network_mode"], "allowlist")
            self.assertEqual(config["agent"]["allowed_hosts"], [])
            self.assertEqual(config["verifier"]["env"]["ANTHROPIC_API_KEY"], "${ANTHROPIC_API_KEY}")
            self.assertEqual(
                (staging / "environment/Dockerfile").read_text(encoding="utf-8"),
                dockerfile,
            )
            self.assertFalse((staging / "environment/.eval_baseline_block").exists())
            self.assertFalse((staging / "eval").exists())

    def test_existing_agent_table_is_extended_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            task = _make_task(root, task_toml_suffix="\n[agent]\ntimeout_sec = 900\n")
            first = root / "first"
            second = root / "second"

            self.assertEqual(_wrap(task, first).returncode, 0)
            self.assertEqual(_wrap(first, second).returncode, 0)

            source = (second / "task.toml").read_text(encoding="utf-8")
            config = tomllib.loads(source)
            self.assertEqual(source.count('network_mode = "allowlist"'), 1)
            self.assertEqual(config["agent"]["timeout_sec"], 900)
            self.assertEqual(config["agent"]["allowed_hosts"], [])

    def test_agent_header_lookalike_inside_a_string_cannot_fail_open(self) -> None:
        # A line reading '[agent]' inside a TOML multiline string appears
        # before the real [agent] table; the header regex matches the
        # lookalike, so the policy text lands inside the string value and the
        # real agent table stays unrestricted. The configurator must detect
        # that the policy did not land and fail closed (non-zero), never stage
        # a silently-public agent phase.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            task = _make_task(
                root,
                task_toml_suffix=(
                    '\n[input_data]\nnotes = """\nquoting a config example:\n'
                    '[agent]\nnothing real here\n"""\n\n[agent]\ntimeout_sec = 900\n'
                ),
            )
            staging = root / "staging"
            proc = _wrap(task, staging)
            if proc.returncode == 0:
                config = tomllib.loads(
                    (staging / "task.toml").read_text(encoding="utf-8")
                )
                self.assertEqual(config["agent"]["network_mode"], "allowlist")
                self.assertEqual(config["agent"]["allowed_hosts"], [])
            else:
                self.assertIn("[agent]", proc.stdout + proc.stderr)

    def test_compose_only_tasks_receive_the_same_external_policy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            task = _make_task(root, compose_only=True)
            staging = root / "staging"
            proc = _wrap(task, staging)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            config = tomllib.loads((staging / "task.toml").read_text(encoding="utf-8"))
            self.assertEqual(config["agent"]["network_mode"], "allowlist")
            self.assertTrue((staging / "environment/docker-compose.yaml").exists())

    def test_conflicting_phase_policies_fail_closed(self) -> None:
        cases = {
            "agent public": '\n[agent]\nnetwork_mode = "public"\n',
            "agent extra host": (
                '\n[agent]\nnetwork_mode = "allowlist"\n'
                'allowed_hosts = ["github.com"]\n'
            ),
            "environment restricted": '\n[environment]\nnetwork_mode = "no-network"\n',
            "legacy environment restricted": (
                "\n[environment]\nallow_internet = false\n"
            ),
            "verifier restricted": '\n[verifier]\nnetwork_mode = "no-network"\n',
            "separate verifier restricted": (
                '\n[verifier.environment]\nnetwork_mode = "no-network"\n'
            ),
            "step bypass": (
                '\n[[steps]]\nname = "unsafe"\n'
                '[steps.agent]\nnetwork_mode = "public"\n'
            ),
        }
        for label, suffix in cases.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                task = _make_task(root, task_toml_suffix=suffix)
                proc = _wrap(task, root / "staging")
                self.assertEqual(proc.returncode, 1)
                self.assertIn("cannot apply eval-baseline network policy", proc.stderr)


class RunnerPolicyTests(unittest.TestCase):
    def _capture_harbor_args(self, agent: str, model: str) -> list[str]:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            task = _make_task(root)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            os.symlink(sys.executable, bin_dir / "python3")
            arg_log = root / "args.txt"
            harbor = bin_dir / "harbor"
            harbor.write_text(
                "#!/bin/sh\n"
                'if [ "$1" = "--version" ]; then echo 0.18.0; exit 0; fi\n'
                'printf "%s\\n" "$@" > "$ARG_LOG"\n'
                "exit 1\n",
                encoding="utf-8",
            )
            harbor.chmod(0o755)
            env = os.environ.copy()
            env.update(
                {
                    "PATH": f"{bin_dir}:{env['PATH']}",
                    "ARG_LOG": str(arg_log),
                    "OPENAI_API_KEY": "test-openai",
                    "ANTHROPIC_API_KEY": "test-anthropic",
                    "GEMINI_API_KEY": "test-gemini",
                    "HARBOR_FLAGS": "--env docker -y --debug",
                }
            )
            proc = subprocess.run(
                ["bash", str(RUN), str(task), agent, model],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
            return arg_log.read_text(encoding="utf-8").splitlines()

    def test_each_agent_receives_only_its_provider_and_no_web_tools(self) -> None:
        cases = {
            "codex": (
                "gpt-5.4",
                "api.openai.com",
                {"version=0.144.5", "web_search=disabled"},
            ),
            "gemini-cli": (
                "google/gemini-3.1-pro-preview",
                "generativelanguage.googleapis.com",
                {"version=0.51.0", "GEMINI_TELEMETRY_ENABLED=false"},
            ),
            "claude-code": (
                "claude-sonnet-4-6",
                "api.anthropic.com",
                {
                    "disallowed_tools=WebSearch,WebFetch",
                    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
                    "DISABLE_AUTOUPDATER=1",
                },
            ),
        }
        for agent, (model, host, expected_values) in cases.items():
            with self.subTest(agent=agent):
                args = self._capture_harbor_args(agent, model)
                host_index = args.index("--allow-agent-host")
                self.assertEqual(args[host_index + 1], host)
                for value in expected_values:
                    self.assertIn(value, args)
                joined = "\n".join(args)
                for forbidden in (
                    "github.com",
                    "raw.githubusercontent.com",
                    "huggingface.co",
                    "arxiv.org",
                ):
                    self.assertNotIn(forbidden, joined)

    def test_runner_gives_the_verifier_thirty_minutes(self) -> None:
        args = self._capture_harbor_args("codex", "gpt-5.4")
        timeout_index = args.index("--verifier-timeout-multiplier")
        self.assertEqual(args[timeout_index + 1], "3")
        self.assertEqual(args.count("--verifier-timeout-multiplier"), 1)

    def test_runner_and_installers_pin_the_required_harbor_version(self) -> None:
        runner = RUN.read_text(encoding="utf-8")
        workflow = (ROOT / ".github/workflows/eval-baseline.yml").read_text(
            encoding="utf-8"
        )
        justfile = (ROOT / ".github/scripts/justfile").read_text(encoding="utf-8")
        self.assertIn('HARBOR_ACTUAL" != "$HARBOR_PACKAGE_VERSION', runner)
        self.assertIn('"harbor==$HARBOR_PACKAGE_VERSION"', workflow)
        self.assertNotIn("uv pip install harbor --system", workflow)
        self.assertGreaterEqual(justfile.count('"harbor==$HARBOR_PACKAGE_VERSION"'), 2)

    def test_gemini_adapter_preserves_render_fix_and_disables_remote_web_tools(self) -> None:
        source = (BASELINE / "eval_agents/patched_gemini.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('startsWith(\\"gemini-3\\")', source)
        self.assertIn("tools.exclude", source)
        self.assertIn('"google_web_search","web_fetch"', source)
        self.assertIn("enabled:false", source)

    def test_gemini_web_tool_exclusion_survives_the_runtime_settings_rewrite(self) -> None:
        # Harbor's GeminiCli.run() truncate-overwrites ~/.gemini/settings.json
        # from _build_settings_config() just before launching the CLI (always,
        # since GEMINI_API_KEY forces a resolved auth type). An install-time
        # settings write therefore CANNOT carry the web-tool exclusion to run
        # time: the adapter must override _build_settings_config itself. Parse
        # the adapter and assert the exclusions live inside that override.
        import ast

        path = BASELINE / "eval_agents/patched_gemini.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        cls = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.ClassDef) and n.name == "PatchedGeminiCli"
        )
        override = next(
            (
                n for n in cls.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == "_build_settings_config"
            ),
            None,
        )
        self.assertIsNotNone(
            override,
            "PatchedGeminiCli must override _build_settings_config; an "
            "install-time settings.json write is clobbered by harbor's "
            "run-time rewrite and leaves google_web_search/web_fetch enabled",
        )
        body_src = ast.get_source_segment(
            path.read_text(encoding="utf-8"), override
        )
        module_src = path.read_text(encoding="utf-8")
        for tool in ("google_web_search", "web_fetch"):
            self.assertTrue(
                tool in body_src or "_EXCLUDED_WEB_TOOLS" in body_src
                and tool in module_src,
                f"run-time settings override must exclude {tool}",
            )
        self.assertIn("telemetry", body_src)

    def test_gemini_runtime_settings_config_effectively_excludes_web_tools(self) -> None:
        # Behavioral check — runs wherever harbor is importable (skipped in
        # the bare-unittest CI job, which has no harbor install).
        try:
            import harbor  # noqa: F401
        except ImportError:
            self.skipTest("harbor not installed in this environment")
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "eval_agents.patched_gemini", BASELINE / "eval_agents/patched_gemini.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        agent_cls = module.PatchedGeminiCli
        stub = agent_cls.__new__(agent_cls)
        stub.mcp_servers = []
        stub._reasoning_effort = None
        config, _alias = agent_cls._build_settings_config(
            stub, model=None, auth_type="gemini-api-key"
        )
        self.assertIsNotNone(config)
        excluded = config.get("tools", {}).get("exclude", [])
        self.assertIn("google_web_search", excluded)
        self.assertIn("web_fetch", excluded)
        self.assertIs(config.get("telemetry", {}).get("enabled"), False)

    def test_legacy_in_container_blocker_is_removed(self) -> None:
        network_dir = BASELINE / "network"
        self.assertFalse(any(network_dir.glob("*")))
        wrapper = WRAP.read_text(encoding="utf-8")
        self.assertNotIn("Dockerfile.fragment", wrapper)
        self.assertNotIn(".eval_baseline_block", wrapper)


if __name__ == "__main__":
    unittest.main()
