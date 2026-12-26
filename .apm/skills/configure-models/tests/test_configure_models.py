import contextlib
import io
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
CODEX = """
import json
import sys

for line in sys.stdin:
    message = json.loads(line)
    method = message["method"]
    if method == "initialize":
        result = {}
    elif method == "initialized":
        continue
    elif method == "account/read":
        result = {"requiresOpenaiAuth": True, "account": {"type": "chatgpt"}}
    elif method == "model/list" and not message["params"].get("cursor"):
        assert message["params"]["includeHidden"] is False
        result = {"data": [{"model": "account-model"}, {"model": "hidden-model", "hidden": True}],
                  "nextCursor": "page-two"}
    else:
        assert method == "model/list" and message["params"]["cursor"] == "page-two"
        result = {"data": [{"model": "paginated-model"}], "nextCursor": None}
    print(json.dumps({"id": message["id"], "result": result}), flush=True)
"""


class ConfigureModelsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.commands = self.root / "bin"
        self.commands.mkdir()
        previous = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)

    def file(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(text.encode())
        return path

    def executable(self, name, code):
        self.file(f"bin/{name}", f"#!{sys.executable}\n{code}").chmod(0o755)

    def run_setup(self, responses, expected_error=None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        environment = {
            "PATH": str(self.commands),
            "CODEX_HOME": str(self.root / "custom-codex-home"),
        }
        with (
            patch.dict(os.environ, environment),
            patch.object(sys, "path", [str(SCRIPTS), *sys.path]),
            patch.object(sys, "stdin", io.StringIO(responses)),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            if expected_error:
                with self.assertRaisesRegex(SystemExit, expected_error):
                    runpy.run_path(str(SCRIPTS / "configure_models.py"), run_name="__main__")
            else:
                runpy.run_path(str(SCRIPTS / "configure_models.py"), run_name="__main__")
        return stdout.getvalue(), stderr.getvalue()

    def codex_builder(self, directory=".codex/agents"):
        return self.file(f"{directory}/builder.toml", (
            'name = "builder"\nmodel = "old" # keep this\n'
            'developer_instructions = "You are the native Builder execution endpoint."\n'
            '[env]\nmodel = "unrelated"\n'
        ))

    def test_codex_uses_visible_paginated_models_and_keeps_blank_agents(self):
        builder = self.codex_builder()
        architect = self.file(".codex/agents/architect.toml", (
            'name = "architect"\n'
            'developer_instructions = "You are the native Architect execution endpoint."\n'
        ))
        conflicts = self.file(".codex/agents/reviser.toml", 'name = "other-reviser"\n')
        before_architect = architect.read_bytes()
        previous = tomllib.loads(builder.read_text())
        builder.chmod(0o640)
        self.executable("codex", CODEX)

        output, _ = self.run_setup("invalid\n1\n1\n\nhidden-model\n2\ny\n")

        self.assertIn("  2. paginated-model", output)
        self.assertNotIn(". hidden-model", output)
        self.assertIn("Enter a displayed model number", output)
        self.assertEqual(architect.read_bytes(), before_architect)
        self.assertEqual(conflicts.read_text(), 'name = "other-reviser"\n')
        self.assertIn('model = "paginated-model" # keep this', builder.read_text())
        self.assertEqual(tomllib.loads(builder.read_text()), {**previous, "model": "paginated-model"})
        self.assertEqual(builder.stat().st_mode & 0o777, 0o640)

    def test_global_codex_uses_configured_home_and_cancel_preserves_bytes(self):
        local = self.codex_builder()
        global_agent = self.codex_builder("custom-codex-home/agents")
        self.executable("codex", CODEX)
        previous = global_agent.read_bytes()

        output, _ = self.run_setup("1\n2\n1\nn\n")

        self.assertIn(str(global_agent), output)
        self.assertIn("No changes written", output)
        self.assertEqual(global_agent.read_bytes(), previous)
        self.assertEqual(local.read_bytes(), previous)

    def test_global_copilot_updates_apm_agents_under_copilot_home(self):
        original = "---\ndescription: Builder\n---\nYou are the native Builder execution endpoint.\n"
        configured = self.file("copilot-profile/agents/builder.agent.md", original)
        project = self.file(".github/agents/builder.agent.md", original)

        with patch.dict(os.environ, {"COPILOT_HOME": f" {configured.parents[1]} "}):
            self.run_setup("3\n2\ny\npicker-model\ny\n")

        self.assertEqual(project.read_bytes(), original.encode())
        self.assertEqual(configured.read_text(), original.replace("---\n", '---\nmodel: "picker-model"\n', 1))

    def test_global_opencode_updates_apm_agents_under_absolute_xdg_config_home(self):
        original = "---\ndescription: Builder\n---\nYou are the native Builder execution endpoint.\n"
        configured = self.file("xdg/opencode/agents/builder.md", original)
        project = self.file(".opencode/agents/builder.md", original)
        self.executable("opencode", 'print("provider/fresh")\n')

        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(configured.parents[2])}):
            self.run_setup("4\n2\n1\ny\n")

        self.assertEqual(project.read_bytes(), original.encode())
        self.assertEqual(configured.read_text(), original.replace("---\n", '---\nmodel: "provider/fresh"\n', 1))

    def test_opencode_refreshes_model_list_and_preserves_frontmatter_and_body(self):
        original = (
            '---\r\ndescription: Builder\r\nmodel: old/provider # note\r\nmode: subagent\r\n---\r\n'
            'You are the native Builder execution endpoint.\r\nmodel: inside the body\r\n'
        )
        builder = self.file(".opencode/agents/builder.md", original)
        foreign = self.file("foreign.md", original)
        (builder.parent / "architect.md").symlink_to(foreign)
        self.executable("opencode", (
            "import sys\nassert sys.argv[1:] == ['models', '--refresh']\n"
            "print('\\x1b[32mprovider/fresh#small\\x1b[0m')\n"
        ))

        output, _ = self.run_setup("4\n1\n1\ny\n")

        self.assertIn("  1. provider/fresh#small", output)
        self.assertNotIn("architect model", output)
        self.assertEqual(foreign.read_bytes(), original.encode())
        self.assertEqual(builder.read_bytes(), original.replace(
            "model: old/provider", 'model: "provider/fresh#small"'
        ).encode())

    def test_copilot_filters_disabled_models_and_remains_idempotent(self):
        original = (
            '---\ndescription: Builder\n---\nYou are the native Builder execution endpoint.\n'
        )
        builder = self.file(".github/agents/builder.agent.md", original)
        self.executable("node", (
            "print('starting runtime')\n"
            'print(\'[{"id":"fresh-model"},{"id":"disabled-model","policy":{"state":"disabled"}}]\')\n'
        ))

        output, _ = self.run_setup("2\n1\n1\ny\n")
        changed = builder.read_bytes()
        subsequent, _ = self.run_setup("2\n1\nfresh-model\n")

        self.assertIn("  1. fresh-model", output)
        self.assertNotIn("disabled-model", output)
        self.assertEqual(changed, original.replace("---\n", '---\nmodel: "fresh-model"\n', 1).encode())
        self.assertIn("No agent model changes selected.", subsequent)
        self.assertEqual(builder.read_bytes(), changed)

    def test_copilot_ide_uses_identifier_from_its_picker(self):
        text = "---\ndescription: Builder\n---\nYou are the native Builder execution endpoint.\n"
        builder = self.file(".github/agents/builder.agent.md", text)

        original, _ = self.run_setup("3\n1\ny\n\n")
        self.assertEqual(builder.read_bytes(), text.encode())
        output, _ = self.run_setup("3\n1\ny\nModel Name (vendor)\ny\n")

        self.assertIn("model picker in your signed-in Copilot IDE", output)
        self.assertIn("No agent model changes selected.", original)
        self.assertEqual(builder.read_text(), text.replace(
            "---\n", '---\nmodel: "Model Name (vendor)"\n', 1
        ))

    def test_missing_discovery_allows_only_explicit_picker_fallback(self):
        text = 'name = "builder"\ndeveloper_instructions = "You are the native Builder execution endpoint."\n'
        builder = self.file(".codex/agents/builder.toml", text)

        cancelled, _ = self.run_setup("1\n1\n\n")
        self.assertEqual(builder.read_bytes(), text.encode())
        output, _ = self.run_setup("1\n1\ny\nmodel with spaces\npicker-model\ny\n")

        self.assertIn("Open the Codex model selector", cancelled)
        self.assertIn("Enter a displayed model number", output)
        self.assertEqual(builder.read_text(), 'model = "picker-model"\n' + text)

    def test_malformed_config_prevents_every_planned_change(self):
        original = "---\ndescription: Architect\n---\nYou are the native Architect execution endpoint.\n"
        architect = self.file(".github/agents/architect.agent.md", original)
        malformed = "---\ndescription: Builder\nYou are the native Builder execution endpoint.\n"
        builder = self.file(".github/agents/builder.agent.md", malformed)

        self.run_setup("3\n1\ny\npicker-model\npicker-model\ny\n", "closing YAML frontmatter")

        self.assertEqual(architect.read_bytes(), original.encode())
        self.assertEqual(builder.read_bytes(), malformed.encode())

    def test_preserves_indented_yaml_mapping_when_inserting_model(self):
        original = "---\n  description: Builder\n---\nYou are the native Builder execution endpoint.\n"
        builder = self.file(".github/agents/builder.agent.md", original)

        self.run_setup("3\n1\ny\npicker-model\ny\n")

        self.assertEqual(builder.read_text(), original.replace("---\n", '---\n  model: "picker-model"\n', 1))

    def test_multiline_plain_model_is_not_partially_replaced(self):
        original = (
            "---\ndescription: Builder\nmodel: old\n\n  model value\n---\n"
            "You are the native Builder execution endpoint.\n"
        )
        builder = self.file(".github/agents/builder.agent.md", original)

        self.run_setup("3\n1\ny\npicker-model\ny\n", "model spans several lines")

        self.assertEqual(builder.read_bytes(), original.encode())

    def test_missing_deployed_agents_reports_target_path(self):
        self.run_setup("1\n1\n", r"No installed kit agents found in .*\.codex/agents")

    def test_interrupted_input_leaves_config_unchanged(self):
        builder = self.codex_builder()
        original = builder.read_bytes()
        self.executable("codex", CODEX)

        _, error = self.run_setup("1\n1\n1\n", "^1$")

        self.assertIn("Setup cancelled", error)
        self.assertEqual(builder.read_bytes(), original)

    def test_shell_launcher_preserves_installed_skill_on_cancel(self):
        installed = shutil.copytree(SCRIPTS, self.root / ".agents/skills/configure-models/scripts")
        original_paths = set(installed.rglob("*"))
        self.file(".github/agents/builder.agent.md", (
            "---\ndescription: Builder\n---\nYou are the native Builder execution endpoint.\n"
        ))
        environment = os.environ.copy()
        environment.pop("PYTHONDONTWRITEBYTECODE", None)

        result = subprocess.run(
            ["bash", str(installed / "configure-models.sh")],
            input="3\n1\nn\n", capture_output=True, text=True, env=environment, check=True,
        )

        self.assertIn("Continue with model IDs from your picker?", result.stdout)
        self.assertEqual(set(installed.rglob("*")), original_paths)


if __name__ == "__main__":
    unittest.main()
