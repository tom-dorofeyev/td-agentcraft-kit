import json
import os
import re
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("configure-models requires Python 3.11 or later.")

import tomllib

from model_catalog import MODEL_ID, PICKERS, discover_models


ROLES = ("agent", "architect", "builder", "investigator", "refactorer", "reviser", "specifier")
HARNESSES = (
    ("codex", "Codex CLI or SDK"),
    ("copilot", "GitHub Copilot CLI or SDK"),
    ("copilot-ide", "GitHub Copilot in an IDE"),
    ("opencode", "OpenCode"),
)
YAML_MODEL_KEY = r"""(?:model|"model"|'model')[ \t]*:[ \t]*"""
YAML_MAPPING_KEY = re.compile(r"""^([ ]*)(?:[\w.-]+|"[^"]+"|'[^']+')[ \t]*:(?:[ \t]|$)""")
TOML_KEY = re.compile(r"""^[ \t]*(?:model|"model"|'model')[ \t]*=[ \t]*""")
VALUE = re.compile(
    r"""(?:"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[\w-][\w ./@:()+#-]*?)([ \t]+#.*|[ \t]*)"""
)


@dataclass(frozen=True)
class AgentFile:
    role: str
    path: Path
    content: str


@dataclass(frozen=True)
class ModelChange:
    agent: AgentFile
    model: str
    content: str


def choose(options, prompt):
    for index, (_, label) in enumerate(options, 1):
        print(f"  {index}. {label}")
    while True:
        answer = input(prompt).strip()
        for index, (key, _) in enumerate(options, 1):
            if answer == str(index):
                return key
        print("Choose one of the displayed numbers.")


def confirm(prompt):
    return input(prompt).strip().lower() in {"y", "yes"}


def configured_agent_home(value, variable, default):
    if not value.strip():
        return default
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError(f"{variable} must be an absolute path. Set it or unset it to use {default}.")
    return path


def agent_location(harness, scope):
    if scope == "project":
        return {
            "codex": (Path.cwd() / ".codex/agents", ".toml"),
            "copilot": (Path.cwd() / ".github/agents", ".agent.md"),
            "opencode": (Path.cwd() / ".opencode/agents", ".md"),
        }[harness]
    home = Path.home()
    if harness == "opencode":
        config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
        if not config.is_absolute():
            config = home / ".config"
        return config / "opencode/agents", ".md"
    if harness == "copilot":
        value = os.environ.get("COPILOT_HOME", "").strip()
        return configured_agent_home(value, "COPILOT_HOME", home / ".copilot") / "agents", ".agent.md"
    value = os.environ.get("CODEX_HOME", "")
    return configured_agent_home(value, "CODEX_HOME", home / ".codex") / "agents", ".toml"


def kit_signature(role):
    if role == "agent":
        return "You are a helpful, precise, and efficient AI coding assistant."
    return f"You are the native {role.title()} execution endpoint."


def installed_agents(folder, suffix):
    agents = []
    for role in ROLES:
        path = folder / (role + suffix)
        if path.is_symlink() or not path.is_file():
            continue
        content = path.read_bytes().decode("utf-8")
        if kit_signature(role) in content:
            agents.append(AgentFile(role, path, content))
    return agents


def replace_model_line(lines, key, model_line, newline):
    matches = [index for index, line in enumerate(lines) if key.match(line)]
    if not matches:
        return [model_line + newline, *lines]
    if len(matches) != 1:
        raise ValueError("Found multiple model fields.")
    index = matches[0]
    line = lines[index].rstrip("\r\n")
    field = key.match(line)
    value = VALUE.fullmatch(line[field.end():])
    if not value:
        raise ValueError("The existing model uses a complex value. Edit it in the native config.")
    replacement = line[:field.end()] + key.sub("", model_line, count=1) + value[1]
    return [*lines[:index], replacement + lines[index][len(line):], *lines[index + 1:]]


def yaml_content(lines):
    return (line.rstrip("\r\n") for line in lines if line.strip() and not line.lstrip().startswith("#"))


def yaml_model_key(lines):
    first = next(yaml_content(lines), "")
    mapping = YAML_MAPPING_KEY.match(first)
    if first and not mapping:
        raise ValueError("Expected YAML block mapping frontmatter. Edit it in the native config.")
    indent = mapping[1] if mapping else ""
    key = re.compile("^" + indent + YAML_MODEL_KEY)
    for index, line in enumerate(lines):
        if key.match(line):
            following = next(yaml_content(lines[index + 1:]), "")
            if following.startswith(indent + " "):
                raise ValueError("The existing model spans several lines. Edit it in the native config.")
    return key, indent


def edit_yaml(content, model, newline):
    lines = content.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        raise ValueError("Expected YAML frontmatter.")
    closing = next((i for i in range(1, len(lines)) if lines[i].rstrip("\r\n") == "---"), 0)
    if not closing:
        raise ValueError("Expected closing YAML frontmatter delimiter.")
    frontmatter = lines[1:closing]
    key, indent = yaml_model_key(frontmatter)
    entry = f"{indent}model: {json.dumps(model, ensure_ascii=False)}"
    yaml = replace_model_line(frontmatter, key, entry, newline)
    return "".join([lines[0], *yaml, *lines[closing:]])


def edit_toml(content, model, newline):
    expected = tomllib.loads(content)
    entry = f"model = {json.dumps(model)}"
    if "model" in expected:
        lines = content.splitlines(keepends=True)
        table = next((i for i, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines))
        changed = replace_model_line(lines[:table], TOML_KEY, entry, newline)
        updated = "".join([*changed, *lines[table:]])
    else:
        updated = entry + newline + content
    expected["model"] = model
    if tomllib.loads(updated) != expected:
        raise ValueError("The TOML model could not be edited without changing other settings.")
    return updated


def native_model_id(model, harness):
    if harness == "copilot-ide":
        return model.isprintable()
    return MODEL_ID.fullmatch(model) and (harness != "opencode" or "/" in model)


def select_model(agent, models, harness):
    choices = {str(index): model for index, model in enumerate(models, 1)}
    while True:
        answer = input(f"{agent.role} model (Enter keeps current): ").strip()
        if not answer:
            return ""
        model = choices.get(answer, answer)
        if model in models:
            return model
        if not models and native_model_id(model, harness):
            return model
        print("Enter a displayed model number or a valid model ID from the selected harness.")


def plan_changes(agents, models, harness):
    edit = edit_toml if harness == "codex" else edit_yaml
    changes = []
    for agent in agents:
        model = select_model(agent, models, harness)
        if model:
            newline = "\r\n" if "\r\n" in agent.content else "\n"
            try:
                content = edit(agent.content, model, newline)
            except ValueError as error:
                raise ValueError(f"{agent.path}: {error}") from error
            if content != agent.content:
                changes.append(ModelChange(agent, model, content))
    return changes


def verify_original(agent):
    if agent.path.is_symlink() or agent.path.read_bytes() != agent.content.encode("utf-8"):
        raise ValueError(f"{agent.path} changed during setup. Run configure-models again.")


def apply_change(change):
    path = change.agent.path
    mode = stat.S_IMODE(path.stat().st_mode)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staged = Path(temporary.name)
    try:
        staged.write_bytes(change.content.encode("utf-8"))
        staged.chmod(mode)
        verify_original(change.agent)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
    print(f"Updated {path}")


def apply_changes(changes):
    if not changes:
        print("No agent model changes selected.")
        return
    print("\nProposed model changes:")
    for change in changes:
        print(f"  {change.agent.path} -> {change.model}")
    if not confirm("Apply these changes? [y/N] "):
        print("Cancelled. No changes written.")
        return
    for change in changes:
        verify_original(change.agent)
    for change in changes:
        apply_change(change)
    print("Start a fresh harness session to verify the models. APM updates may replace agent files.")


def choose_catalog(harness):
    print("Checking the selected harness for available models...", flush=True)
    models = discover_models(harness)
    if models:
        print("\nModels reported by your harness:")
        for index, model in enumerate(models, 1):
            print(f"  {index}. {model}")
    else:
        print(f"No live model list is available here. {PICKERS[harness]}")
        print("Copy the exact model IDs offered there. Availability cannot be verified by this script.")
        if not confirm("Continue with model IDs from your picker? [y/N] "):
            return None
    return models


def main():
    harness = choose(HARNESSES, "Which harness or SDK do you use? ")
    scope = choose((("project", "Current project"), ("global", "Global APM install")),
                   "Which installation should be configured? ")
    target = "copilot" if harness == "copilot-ide" else harness
    folder, suffix = agent_location(target, scope)
    agents = installed_agents(folder, suffix)
    if not agents:
        raise ValueError(f"No installed kit agents found in {folder}. Install the kit for this target first.")
    print(f"Configuring installed kit agents in {folder}")
    models = choose_catalog(harness)
    if models is not None:
        apply_changes(plan_changes(agents, models, harness))


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("\nSetup cancelled.", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError) as error:
        sys.exit(f"configure-models: {error}")
