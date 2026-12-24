import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check-dependencies.py"
PLANNER = "skills/planner/SKILL.md"
BUILDER = "agents/builder.md"
INVESTIGATOR = "agents/investigator.md"
ADAPTER = "skills/specialized-agent/SKILL.md"


class DependencyTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        for module in (PLANNER, BUILDER, INVESTIGATOR, ADAPTER):
            self.module(module)

    def module(self, path, *dependencies):
        target = self.root / ".apm" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        lines = [""]
        lines.extend(f"<!-- agentcraft:dependency {kind} {target} -->" for kind, target in dependencies)
        lines.append("# Test module")
        target.write_text("\n".join(lines), encoding="utf-8")

    def check_dependencies(self, allowed=(), approvals=()):
        policy = {"allowed": allowed, "approvals": approvals}
        (self.root / "dependency-policy.json").write_text(json.dumps(policy), encoding="utf-8")
        return self.run_check(self.root)

    def run_check(self, root):
        result = subprocess.run(
            [sys.executable, str(CHECKER), "--root", str(root), "--json"],
            text=True, capture_output=True, check=False,
        )
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_repository_policy_accepts_current_graph(self):
        status, result = self.run_check(ROOT)
        self.assertEqual(status, 0, result["findings"])
        self.assertIn([BUILDER, "handoff", INVESTIGATOR], result["dependencies"])

    def test_allowed_dependencies_pass(self):
        self.module(PLANNER, ("load", ADAPTER), ("handoff", BUILDER))
        status, result = self.check_dependencies([(PLANNER, "load", ADAPTER), (PLANNER, "handoff", BUILDER)])
        self.assertEqual(status, 0)
        self.assertEqual(result["findings"], [])

    def test_exact_approval_does_not_allow_second_forbidden_edge(self):
        self.module(PLANNER, ("handoff", BUILDER))
        approved = {"edge": [PLANNER, "handoff", BUILDER], "rule": "boundary",
                    "reason": "Temporary migration", "approval": "User decision TEST-1"}
        self.assertEqual(self.check_dependencies(approvals=[approved])[0], 0)

        self.module(ADAPTER, ("handoff", BUILDER))
        status, result = self.check_dependencies(approvals=[approved])
        self.assertEqual(status, 1)
        blocked = [item["edge"] for item in result["findings"] if "approval" not in item]
        self.assertEqual(blocked, [[ADAPTER, "handoff", BUILDER]])

    def test_investigator_cannot_handoff_even_when_policy_allows_the_edge(self):
        self.module(INVESTIGATOR, ("handoff", BUILDER))
        status, result = self.check_dependencies([(INVESTIGATOR, "handoff", BUILDER)])
        self.assertEqual(status, 1)
        self.assertEqual(result["findings"][0]["rule"], "investigator-handoff")

    def test_missing_target_fails_even_when_policy_allows_the_edge(self):
        missing = "agents/missing.md"
        self.module(PLANNER, ("handoff", missing))
        status, result = self.check_dependencies([(PLANNER, "handoff", missing)])
        self.assertEqual(status, 1)
        self.assertEqual(result["findings"][0]["rule"], "missing-target")
        self.assertEqual(result["findings"][0]["location"], f".apm/{PLANNER}:2")

    def test_private_cross_module_load_requires_its_own_approval(self):
        private = "skills/specialized-agent/references/builder.md"
        self.module(private)
        self.module(PLANNER, ("load", private))
        status, result = self.check_dependencies([(PLANNER, "load", private)])
        self.assertEqual(status, 1)
        self.assertEqual(result["findings"][0]["rule"], "private-entry")

    def test_cycle_through_unchanged_modules_is_rejected(self):
        self.module(PLANNER, ("handoff", BUILDER))
        self.module(BUILDER, ("handoff", ADAPTER))
        allowed = [(PLANNER, "handoff", BUILDER), (BUILDER, "handoff", ADAPTER),
                   (ADAPTER, "handoff", PLANNER)]
        self.assertEqual(self.check_dependencies(allowed)[0], 0)

        self.module(ADAPTER, ("handoff", PLANNER))
        status, result = self.check_dependencies(allowed)
        self.assertEqual(status, 1)
        cycle = result["findings"][0]
        self.assertEqual(cycle["rule"], "handoff-cycle")
        self.assertEqual(cycle["path"][0], cycle["path"][-1])
        self.assertEqual(set(cycle["path"]), {PLANNER, BUILDER, ADAPTER})

    def test_unused_approval_fails_after_edge_removed(self):
        approval = {"edge": [PLANNER, "handoff", BUILDER], "rule": "boundary",
                    "reason": "Temporary migration", "approval": "User decision TEST-1"}
        status, result = self.check_dependencies(approvals=[approval])
        self.assertEqual(status, 1)
        self.assertEqual(result["findings"][0]["rule"], "unused-approval")

    def test_policy_cannot_approve_a_missing_target(self):
        approval = {"edge": [PLANNER, "handoff", "agents/missing.md"], "rule": "missing-target",
                    "reason": "Temporary migration", "approval": "User decision TEST-1"}
        (self.root / "dependency-policy.json").write_text(
            json.dumps({"allowed": [], "approvals": [approval]}), encoding="utf-8",
        )
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing-target cannot be waived", result.stderr)

    def test_malformed_declaration_blocks_the_check(self):
        self.module(PLANNER, ("loadd", ADAPTER))
        (self.root / "dependency-policy.json").write_text('{"allowed": [], "approvals": []}', encoding="utf-8")
        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn(f".apm/{PLANNER}:2: invalid dependency declaration", result.stderr)

    def test_fenced_dependency_example_is_ignored_after_the_header(self):
        planner = self.root / ".apm" / PLANNER
        planner.write_text(
            '---\nname: planner\n---\n\n'
            f'<!-- agentcraft:dependency load {ADAPTER} -->\n\n'
            '# Planner\n\n```markdown\n'
            '<!-- agentcraft:dependency load agents/missing.md -->\n```\n',
            encoding="utf-8",
        )
        status, result = self.check_dependencies([(PLANNER, "load", ADAPTER)])
        self.assertEqual(status, 0, result["findings"])
        self.assertEqual(result["dependencies"], [[PLANNER, "load", ADAPTER]])

    def test_symlink_is_rejected_as_a_public_module_entry_point(self):
        outside = self.root / "outside.md"
        outside.write_text("# Outside the package", encoding="utf-8")
        (self.root / ".apm/agents/aliased.md").symlink_to(outside)
        (self.root / "dependency-policy.json").write_text('{"allowed": [], "approvals": []}', encoding="utf-8")

        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn(".apm/agents/aliased.md: module entry point must be a regular file", result.stderr)

    def test_uml_report_contains_the_same_flagged_handoff_and_diagnostic(self):
        self.module(INVESTIGATOR, ("handoff", BUILDER))
        (self.root / "dependency-policy.json").write_text('{"allowed": [], "approvals": []}', encoding="utf-8")
        result = self.run_cli("--uml", "graph.html")
        self.assertEqual(result.returncode, 1)
        self.assertIn("investigator-handoff", result.stdout)

        html = (self.root / "graph.html").read_text(encoding="utf-8")
        payload = html.split("const graph = ", 1)[1].split(";\n", 1)[0]
        report = json.loads(payload)
        self.assertEqual(report["edges"], [[INVESTIGATOR, BUILDER, "handoff", True]])
        self.assertIn(f".apm/{INVESTIGATOR}:2", report["warnings"][0])

    def run_cli(self, *arguments):
        return subprocess.run(
            [sys.executable, str(CHECKER), "--root", str(self.root), *arguments],
            cwd=self.root, text=True, capture_output=True, check=False,
        )
