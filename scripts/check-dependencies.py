"""Check the full graph of declared APM module dependencies."""

import argparse
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path, PurePosixPath
import re
from runpy import run_path


DECLARATION = re.compile(r"<!-- agentcraft:dependency (load|handoff) ([^\s]+) -->")
DECLARATION_PREFIX = "<!-- agentcraft:dependency"
KINDS = {"load", "handoff"}
EXEMPTIBLE = {"boundary", "private-entry"}
INVESTIGATOR = "agents/investigator.md"
Edge = tuple[str, str, str]


@dataclass(frozen=True, order=True)
class Dependency:
    source: str
    kind: str
    target: str
    line: int

    @property
    def edge(self) -> Edge:
        return (self.source, self.kind, self.target)

    @property
    def location(self) -> str:
        return f".apm/{self.source}:{self.line}"


def entry_points(apm: Path) -> dict[str, str]:
    paths = [*apm.glob("agents/*.md"), *apm.glob("skills/*/SKILL.md")]
    if not paths:
        raise ValueError("no APM agent or skill entry points found")
    modules = {}
    for path in sorted(paths):
        module = path.relative_to(apm).as_posix()
        if not regular_module_file(path):
            raise ValueError(f".apm/{module}: module entry point must be a regular file")
        modules[module] = path.read_text(encoding="utf-8")
    return modules


def regular_module_file(path: Path) -> bool:
    return path.is_file() and path.resolve() == path


def module_header(source: str, content: str):
    lines = iter(enumerate(content.splitlines(), 1))
    first = next(lines, None)
    if first is None:
        return
    if first[1] == "---":
        for _, text in lines:
            if text == "---":
                break
        else:
            raise ValueError(f".apm/{source}: unterminated frontmatter")
    else:
        yield first
    yield from lines


def declarations(modules: dict[str, str]) -> list[Dependency]:
    dependencies = []
    for source, content in modules.items():
        for line, text in module_header(source, content):
            text = text.strip()
            if not text:
                continue
            if not text.startswith(DECLARATION_PREFIX):
                break
            match = DECLARATION.fullmatch(text)
            if match is None:
                raise ValueError(f".apm/{source}:{line}: invalid dependency declaration")
            dependencies.append(Dependency(source, *match.groups(), line=line))
    return sorted(dependencies)


def policy_edge(value: object) -> Edge:
    if (not isinstance(value, list) or len(value) != 3
            or not all(isinstance(part, str) and part.strip() for part in value)
            or value[1] not in KINDS):
        raise ValueError("expected [source, kind, target] in the dependency policy")
    return tuple(value)


def required_text(record: dict, key: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"each dependency approval requires a non-empty {key}")
    return value


def load_policy(path: Path) -> tuple[set[Edge], dict[tuple[str, Edge], str]]:
    policy = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(policy, dict) or set(policy) != {"allowed", "approvals"}:
        raise ValueError("the dependency policy requires allowed and approvals")
    if not all(isinstance(entries, list) for entries in policy.values()):
        raise ValueError("allowed and approvals must be lists")
    allowed = [policy_edge(edge) for edge in policy["allowed"]]
    if len(set(allowed)) != len(allowed):
        raise ValueError("duplicate allowed dependency")
    return set(allowed), approval_records(policy["approvals"])


def approval_records(records: list) -> dict[tuple[str, Edge], str]:
    approvals = {}
    for record in records:
        if not isinstance(record, dict) or set(record) != {"rule", "edge", "reason", "approval"}:
            raise ValueError("each dependency approval requires rule, edge, reason and approval")
        rule = required_text(record, "rule")
        if rule not in EXEMPTIBLE:
            raise ValueError(f"{rule} cannot be waived by an edge approval")
        key = (rule, policy_edge(record["edge"]))
        if key in approvals:
            raise ValueError(f"duplicate dependency approval for {key}")
        approvals[key] = f'{required_text(record, "reason")} ({required_text(record, "approval")})'
    return approvals


def target_exists(apm: Path, target: str) -> bool:
    path = PurePosixPath(target)
    if not path.parts or path.is_absolute() or ".." in path.parts or path.as_posix() != target:
        return False
    if path.parts[0] not in {"agents", "skills"}:
        return False
    return regular_module_file(apm / path)


def edge_rules(root: Path, nodes: set[str], allowed: set[Edge], dependency: Dependency) -> list[str]:
    if dependency.source == INVESTIGATOR and dependency.kind == "handoff":
        return ["investigator-handoff"]
    if dependency.target not in nodes:
        if not target_exists(root, dependency.target):
            return ["missing-target"]
        return ["private-entry"] if dependency.kind == "load" else ["private-handoff"]
    return [] if dependency.edge in allowed else ["boundary"]


def handoff_cycle(nodes: set[str], dependencies: list[Dependency]) -> list[str]:
    graph = TopologicalSorter()
    for dependency in dependencies:
        if dependency.kind == "handoff" and dependency.target in nodes:
            graph.add(dependency.target, dependency.source)
    try:
        graph.prepare()
    except CycleError as error:
        return error.args[1]
    return []


FIXES = {
    "investigator-handoff": "Remove the handoff. Investigator performs discovery locally.",
    "missing-target": "Declare an existing module entry point.",
    "private-entry": "Use the target module's public entry point.",
    "private-handoff": "Hand off only to a public module entry point.",
    "boundary": "Route the dependency through an allowed module or request explicit approval.",
}


def dependency_findings(root: Path, nodes: set[str], allowed: set[Edge],
                        dependencies: list[Dependency]) -> list[dict]:
    findings = []
    for dependency in dependencies:
        for rule in edge_rules(root, nodes, allowed, dependency):
            findings.append({"rule": rule, "location": dependency.location,
                             "edge": dependency.edge, "fix": FIXES[rule]})
    return findings


def apply_approvals(findings: list[dict], approvals: dict[tuple[str, Edge], str]) -> list[dict]:
    used = set()
    for finding in findings:
        key = (finding["rule"], finding["edge"])
        if key in approvals:
            finding["approval"] = approvals[key]
            used.add(key)
    for rule, edge in sorted(approvals.keys() - used):
        findings.append({"rule": "unused-approval", "location": "dependency-policy.json", "edge": edge,
                         "fix": f"Remove the unused approval for {rule}."})
    return findings


def check(root: Path) -> dict:
    apm = root / ".apm"
    modules = entry_points(apm)
    nodes = set(modules)
    dependencies = declarations(modules)
    allowed, approvals = load_policy(root / "dependency-policy.json")
    findings = apply_approvals(dependency_findings(apm, nodes, allowed, dependencies), approvals)
    cycle = handoff_cycle(nodes, dependencies)
    if cycle:
        findings.append({"rule": "handoff-cycle", "path": cycle, "fix": "Remove a handoff from the cycle."})
    return {"nodes": sorted(nodes), "dependencies": [item.edge for item in dependencies], "findings": findings}


def describe(finding: dict) -> str:
    if "path" in finding:
        target = " -> ".join(finding["path"])
    else:
        source, kind, destination = finding["edge"]
        target = f'{finding["location"]}: {source} --{kind}--> {destination}'
    approval = f' Approved: {finding["approval"]}' if "approval" in finding else ""
    return f'{finding["rule"]}: {target}. {finding["fix"]}{approval}'


def flagged_edges(findings: list[dict]) -> set[Edge]:
    flagged = set()
    for finding in findings:
        if finding["rule"] == "handoff-cycle":
            path = finding["path"]
            flagged.update((source, "handoff", target) for source, target in zip(path, path[1:]))
        elif "approval" not in finding:
            flagged.add(finding["edge"])
    return flagged


def write_diagram(output: Path, report: dict) -> None:
    output = output.resolve()
    if not output.is_relative_to(Path.cwd().resolve()):
        raise ValueError("UML output must be inside the current working directory")
    viewer = Path(__file__).resolve().parents[1] / ".apm/skills/uml-visualization/scripts/visualize.py"
    render = run_path(str(viewer))["render"]
    findings = report["findings"]
    flagged = flagged_edges(findings)
    edges = [(source, target, kind, (source, kind, target) in flagged)
             for source, kind, target in report["dependencies"]]
    data = {"nodes": report["nodes"], "edges": edges, "source": "declared APM dependencies",
            "warnings": [describe(finding) for finding in findings]}
    with output.open("x", encoding="utf-8") as file:
        file.write(render(data))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--json", action="store_true", help="emit the checked graph and findings as JSON")
    parser.add_argument("--uml", type=Path, help="write the checked graph as an interactive HTML file")
    args = parser.parse_args()
    try:
        report = check(args.root.resolve())
        if args.uml:
            write_diagram(args.uml, report)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for finding in report["findings"]:
            print(describe(finding))
    blocked = any("approval" not in finding for finding in report["findings"])
    if not args.json and not blocked:
        print(f'Dependency check passed for {len(report["nodes"])} modules.')
    return int(blocked)


if __name__ == "__main__":
    raise SystemExit(main())
