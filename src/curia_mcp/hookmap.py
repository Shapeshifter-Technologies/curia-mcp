"""``hook-map.toml``: which agent tool calls are which Curia business action.

The file lives in the state directory, user level only, and is read with ``tomllib``. Standard library only.

    version = 1

    [[rule]]
    name = "production deploys"          # shown in messages
    tool = "Bash"                        # exact tool name; or tool_regex = "^mcp__ads__.*" (full match)
    command_regex = "^kubectl apply .* -n prod\\b"   # searched in tool_input.command
    path_glob = "config/pricing/**"      # an edited path: Edit/Write file_path, or a path a Codex apply_patch names
    action = "deploy_service"
    target = "prod"
    purpose = "release"
    [rule.parameters]
    command = "{command}"

A rule matches when every condition it sets holds; the first matching rule wins. ``action``, ``target``, ``purpose``
and each ``parameters`` value may contain ``{field}``, replaced by ``tool_input[field]`` (a non-string value as its
JSON text). ``path_glob`` is an ``fnmatch`` pattern (``*`` also matches ``/``), tried against each edited path as given
and, for an absolute path inside the call's ``cwd``, relative to it.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

FILENAME = "hook-map.toml"
TOP_KEYS = {"version", "rule"}
STRING_KEYS = ("name", "tool", "tool_regex", "command_regex", "path_glob", "action", "target", "purpose")
RULE_KEYS = {*STRING_KEYS, "parameters"}
REQUIRED = ("action", "target", "purpose")
TEMPLATE = re.compile(r"\{([A-Za-z0-9_]+)\}")
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.MULTILINE)


class TemplateError(Exception):
    """A matched rule names a ``tool_input`` field the call lacks."""

    def __init__(self, rule: Rule, field_name: str):
        super().__init__(
            f'rule {rule.label} uses {{{field_name}}}, but the call has no tool_input field "{field_name}"'
        )
        self.rule = rule
        self.field = field_name


@dataclass(frozen=True)
class Rule:
    index: int
    name: str
    action: str
    target: str
    purpose: str
    tool: str | None = None
    tool_regex: re.Pattern[str] | None = None
    command_regex: re.Pattern[str] | None = None
    path_glob: str | None = None
    parameters: dict[str, str] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f'{self.index} ("{self.name}")'


@dataclass(frozen=True)
class Mapped:
    """A mapped call: the business action it stands for."""

    rule: Rule
    action: str
    target: str
    purpose: str
    parameters: dict[str, str]


@dataclass
class HookMap:
    path: Path
    exists: bool
    rules: list[Rule] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def map_path(state_dir: Path) -> Path:
    return state_dir / FILENAME


def _check_types(table: dict, where: str) -> list[str]:
    errors = [
        f"{where}: {key} must be a string" for key in STRING_KEYS if key in table and not isinstance(table[key], str)
    ]
    parameters = table.get("parameters", {})
    if not isinstance(parameters, dict) or not all(isinstance(v, str) for v in parameters.values()):
        errors.append(f"{where}: parameters must be a table of strings")
    return errors


def _compile(table: dict, key: str, where: str, errors: list[str]) -> re.Pattern[str] | None:
    pattern = table.get(key)
    if not isinstance(pattern, str):
        return None
    try:
        return re.compile(pattern)
    except re.error as exc:
        errors.append(f"{where}: invalid {key} {pattern!r}: {exc}")
        return None


def _rule(index: int, table: object) -> tuple[Rule | None, list[str]]:
    """One ``[[rule]]`` table as a Rule, or None and its load errors."""
    if not isinstance(table, dict):
        return None, [f"rule {index}: must be a table"]
    where = f'rule {index} ("{table.get("name", "")}")'
    errors = [f"{where}: unknown key {key!r}" for key in sorted(set(table) - RULE_KEYS)]
    errors += [f"{where}: missing {key}" for key in REQUIRED if key not in table]
    if "tool" not in table and "tool_regex" not in table:
        errors.append(f"{where}: needs tool or tool_regex")
    errors += _check_types(table, where)
    tool_regex = _compile(table, "tool_regex", where, errors)
    command_regex = _compile(table, "command_regex", where, errors)
    if errors:
        return None, errors
    rule = Rule(
        index=index,
        name=table.get("name", ""),
        action=table["action"],
        target=table["target"],
        purpose=table["purpose"],
        tool=table.get("tool"),
        tool_regex=tool_regex,
        command_regex=command_regex,
        path_glob=table.get("path_glob"),
        parameters=dict(table.get("parameters", {})),
    )
    return rule, []


def _parse(document: dict) -> tuple[list[Rule], list[str]]:
    errors = [f"unknown key {key!r}" for key in sorted(set(document) - TOP_KEYS)]
    if document.get("version") != 1:
        errors.append(f"version must be 1 (found {document.get('version')!r})")
    tables = document.get("rule", [])
    if not isinstance(tables, list):
        return [], [*errors, "rule must be an array of tables ([[rule]])"]
    rules: list[Rule] = []
    for index, table in enumerate(tables, start=1):
        rule, rule_errors = _rule(index, table)
        errors += rule_errors
        if rule is not None:
            rules.append(rule)
    return rules, errors


def load(state_dir: Path) -> HookMap:
    """The state directory's mapping. An absent file maps nothing; an unreadable or invalid one has ``errors``."""
    path = map_path(state_dir)
    try:
        text = path.read_text()
    except FileNotFoundError:
        return HookMap(path, exists=False)
    except (OSError, UnicodeDecodeError) as exc:
        return HookMap(path, exists=True, errors=[f"cannot read the file: {exc}"])
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return HookMap(path, exists=True, errors=[f"invalid TOML: {exc}"])
    rules, errors = _parse(document)
    return HookMap(path, exists=True, rules=[] if errors else rules, errors=errors)


def edited_paths(tool_input: dict) -> list[str]:
    """The paths a call edits: ``file_path`` (Claude Edit/Write) or the files a Codex ``apply_patch`` names."""
    paths = [tool_input["file_path"]] if isinstance(tool_input.get("file_path"), str) else []
    command = tool_input.get("command")
    if isinstance(command, str) and command.lstrip().startswith("*** Begin Patch"):
        paths += [match.strip() for match in PATCH_PATH.findall(command)]
    return paths


def _path_candidates(path: str, cwd: str | None) -> list[str]:
    candidates = [path]
    if cwd and os.path.isabs(path):
        relative = os.path.relpath(path, cwd)
        if not relative.startswith(".."):
            candidates.append(relative)
    return candidates


def _path_matches(glob: str, tool_input: dict, cwd: str | None) -> bool:
    return any(
        fnmatch.fnmatchcase(candidate, glob)
        for path in edited_paths(tool_input)
        for candidate in _path_candidates(path, cwd)
    )


def _tool_matches(rule: Rule, tool_name: str) -> bool:
    if rule.tool is not None and rule.tool != tool_name:
        return False
    return rule.tool_regex is None or rule.tool_regex.fullmatch(tool_name) is not None


def matches(rule: Rule, tool_name: str, tool_input: dict, cwd: str | None = None) -> bool:
    if not _tool_matches(rule, tool_name):
        return False
    if rule.command_regex is not None:
        command = tool_input.get("command")
        if not isinstance(command, str) or rule.command_regex.search(command) is None:
            return False
    return rule.path_glob is None or _path_matches(rule.path_glob, tool_input, cwd)


def first_match(hook_map: HookMap, tool_name: str, tool_input: dict, cwd: str | None = None) -> Rule | None:
    return next((rule for rule in hook_map.rules if matches(rule, tool_name, tool_input, cwd)), None)


def _render(rule: Rule, template: str, tool_input: dict) -> str:
    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in tool_input:
            raise TemplateError(rule, name)
        found = tool_input[name]
        return found if isinstance(found, str) else json.dumps(found)

    return TEMPLATE.sub(value, template)


def apply(rule: Rule, tool_input: dict) -> Mapped:
    """The business action of a call ``rule`` matched; raises ``TemplateError`` for a missing field."""
    return Mapped(
        rule=rule,
        action=_render(rule, rule.action, tool_input),
        target=_render(rule, rule.target, tool_input),
        purpose=_render(rule, rule.purpose, tool_input),
        parameters={key: _render(rule, value, tool_input) for key, value in rule.parameters.items()},
    )


def check(state_dir: Path) -> tuple[int, list[str]]:
    """``curia-mcp hook check``: (exit status, lines to print). Sends nothing to Curia."""
    hook_map = load(state_dir)
    if not hook_map.exists:
        return 0, [f"{FILENAME} not found at {hook_map.path}: every tool call is unmapped"]
    if hook_map.errors:
        return 1, [f"{hook_map.path}: {error}" for error in hook_map.errors]
    return 0, [f"{FILENAME} OK: {len(hook_map.rules)} rules"]
