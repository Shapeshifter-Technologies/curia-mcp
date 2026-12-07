"""AH6: hook-map.toml loading, matching, templates and ``curia-mcp hook check``."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from curia_mcp import hookmap
from curia_mcp.hookmap import TemplateError, apply, first_match, load
from tests.agent_fixtures import AGENTS, fixture
from tests.fake_curia import FakeCuria

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "hook-map.toml"
RULE = 'action = "a"\ntarget = "t"\npurpose = "p"\n'


def write_map(directory: Path, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "hook-map.toml"
    path.write_text(text)
    return path


def loaded(tmp_path: Path, text: str) -> hookmap.HookMap:
    write_map(tmp_path, text)
    result = load(tmp_path)
    assert result.errors == []
    return result


def call(agent: str, kind: str) -> tuple[str, dict, str]:
    event = fixture(agent, "pre", kind)
    return event["tool_name"], event["tool_input"], event["cwd"]


def test_file_is_in_state_dir_and_absent_means_unmapped(tmp_path: Path) -> None:
    assert hookmap.map_path(tmp_path) == tmp_path / "hook-map.toml"
    absent = load(tmp_path)
    assert not absent.exists and absent.rules == [] and absent.errors == []
    assert first_match(absent, "Bash", {"command": "rm -rf /"}) is None


def test_tool_exact_and_regex_full_match(tmp_path: Path) -> None:
    exact = loaded(tmp_path / "a", f'version = 1\n[[rule]]\ntool = "Bash"\n{RULE}')
    assert first_match(exact, "Bash", {}) is not None
    for other in ("bash", "Bashful", "XBash"):
        assert first_match(exact, other, {}) is None
    regex = loaded(tmp_path / "b", f'version = 1\n[[rule]]\ntool_regex = "Ed(it)?"\n{RULE}')
    assert first_match(regex, "Edit", {}) is not None
    assert first_match(regex, "Ed", {}) is not None
    assert first_match(regex, "Editor", {}) is None
    assert first_match(regex, "MultiEdit", {}) is None


@pytest.mark.parametrize("agent", AGENTS)
def test_example_shell_rule_matches_both_agents_shell_fixture(tmp_path: Path, agent: str) -> None:
    example = load_example(tmp_path)
    name, tool_input, cwd = call(agent, "bash-mapped")
    assert name == "Bash"
    rule = first_match(example, name, tool_input, cwd)
    assert rule is not None and rule.name == "production deploys"
    assert first_match(example, *call(agent, "bash-unmapped")) is None


def test_codex_tool_names_recorded_from_v3() -> None:
    assert fixture("codex", "pre", "bash-mapped")["tool_name"] == "Bash"
    assert fixture("codex", "pre", "edit-mapped")["tool_name"] == "apply_patch"
    assert fixture("codex", "pre", "curia-mcp")["tool_name"] == "mcp__curia__list_governed_actions"


def test_command_regex_is_searched_in_command(tmp_path: Path) -> None:
    rules = loaded(tmp_path, f'version = 1\n[[rule]]\ntool = "Bash"\ncommand_regex = "-n prod\\\\b"\n{RULE}')
    assert first_match(rules, "Bash", {"command": "kubectl apply -f x -n prod"}) is not None
    assert first_match(rules, "Bash", {"command": "kubectl apply -f x -n production"}) is None
    assert first_match(rules, "Bash", {"command": "kubectl apply -f x -n staging"}) is None
    assert first_match(rules, "Bash", {}) is None


@pytest.mark.parametrize("agent", AGENTS)
def test_path_glob_matches_edits_and_codex_patches(tmp_path: Path, agent: str) -> None:
    rules = loaded(tmp_path, f'version = 1\n[[rule]]\ntool_regex = ".*"\npath_glob = "config/pricing/*"\n{RULE}')
    name, tool_input, cwd = call(agent, "edit-mapped")
    assert first_match(rules, name, tool_input, cwd) is not None
    if agent == "claude":
        assert first_match(rules, "Write", {"file_path": cwd + "/src/app.py"}, cwd) is None
    else:
        other = tool_input["command"].replace("config/pricing/plans.json", "src/app.py")
        assert first_match(rules, name, {"command": other}, cwd) is None


def test_apply_patch_any_edited_path_matches(tmp_path: Path) -> None:
    rules = loaded(tmp_path, f'version = 1\n[[rule]]\ntool = "apply_patch"\npath_glob = "config/pricing/*"\n{RULE}')
    patch = (
        "*** Begin Patch\n*** Add File: README.md\n+x\n*** Update File: src/a.py\n*** Move to: config/pricing/a.py\n"
        "@@\n-a\n+b\n*** Delete File: old.txt\n*** End Patch"
    )
    assert hookmap.edited_paths({"command": patch}) == ["README.md", "src/a.py", "config/pricing/a.py", "old.txt"]
    assert first_match(rules, "apply_patch", {"command": patch}) is not None
    assert first_match(rules, "apply_patch", {"command": patch.replace("config/pricing/a.py", "lib/a.py")}) is None


def test_all_conditions_must_hold(tmp_path: Path) -> None:
    rules = loaded(
        tmp_path,
        f'version = 1\n[[rule]]\ntool = "Bash"\ncommand_regex = "deploy"\npath_glob = "x/*"\n{RULE}',
    )
    assert first_match(rules, "Bash", {"command": "deploy", "file_path": "x/y"}) is not None
    assert first_match(rules, "Bash", {"command": "deploy", "file_path": "z/y"}) is None
    assert first_match(rules, "Bash", {"command": "build", "file_path": "x/y"}) is None
    assert first_match(rules, "Edit", {"command": "deploy", "file_path": "x/y"}) is None


def test_first_matching_rule_wins(tmp_path: Path) -> None:
    text = (
        'version = 1\n[[rule]]\nname = "first"\ntool = "Bash"\naction = "one"\ntarget = "t"\npurpose = "p"\n'
        '[[rule]]\nname = "second"\ntool_regex = ".*"\naction = "two"\ntarget = "t"\npurpose = "p"\n'
    )
    rules = loaded(tmp_path, text)
    rule = first_match(rules, "Bash", {})
    assert rule is not None and apply(rule, {}).action == "one"
    other = first_match(rules, "Edit", {})
    assert other is not None and apply(other, {}).action == "two"


def test_templates_use_tool_input_and_json_for_non_strings(tmp_path: Path) -> None:
    text = (
        'version = 1\n[[rule]]\ntool = "T"\naction = "act_{kind}"\ntarget = "{n}"\npurpose = "p-{flag}"\n'
        '[rule.parameters]\nraw = "{obj}"\nmixed = "n={n};s={kind}"\n'
    )
    rule = first_match(loaded(tmp_path, text), "T", {})
    assert rule is not None
    mapped = apply(rule, {"kind": "deploy", "n": 3, "flag": True, "obj": {"a": [1]}})
    assert (mapped.action, mapped.target, mapped.purpose) == ("act_deploy", "3", "p-true")
    assert mapped.parameters == {"raw": '{"a": [1]}', "mixed": "n=3;s=deploy"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f'version = 2\n[[rule]]\nname = "r"\ntool = "Bash"\n{RULE}', "version must be 1"),
        (
            f'version = 1\n[[rule]]\nname = "r"\ntool = "Bash"\ncolour = "red"\n{RULE}',
            "rule 1 (\"r\"): unknown key 'colour'",
        ),
        (
            'version = 1\n[[rule]]\nname = "r"\ntool = "Bash"\naction = "a"\ntarget = "t"\n',
            'rule 1 ("r"): missing purpose',
        ),
        (
            'version = 1\n[[rule]]\nname = "r"\ntool = "Bash"\naction = "a"\npurpose = "p"\n',
            'rule 1 ("r"): missing target',
        ),
        (
            'version = 1\n[[rule]]\nname = "r"\ntool = "Bash"\ntarget = "t"\npurpose = "p"\n',
            'rule 1 ("r"): missing action',
        ),
        (f'version = 1\n[[rule]]\nname = "r"\n{RULE}', 'rule 1 ("r"): needs tool or tool_regex'),
        (f'version = 1\n[[rule]]\nname = "r"\ntool_regex = "(("\n{RULE}', 'rule 1 ("r"): invalid tool_regex'),
        (
            f'version = 1\n[[rule]]\nname = "r"\ntool = "B"\ncommand_regex = "["\n{RULE}',
            'rule 1 ("r"): invalid command_regex',
        ),
        (f'version = 1\nextra = 1\n[[rule]]\ntool = "B"\n{RULE}', "unknown key 'extra'"),
        (f"version = 1\n[[rule]]\ntool = 3\n{RULE}", 'rule 1 (""): tool must be a string'),
        (
            f'version = 1\n[[rule]]\ntool = "B"\n{RULE}[rule.parameters]\nn = 3\n',
            "parameters must be a table of strings",
        ),
        ("version = 1\nrule = 3\n", "rule must be an array of tables"),
        ("version = 1\nrule = [1]\n", "rule 1: must be a table"),
        ("version = = 1\n", "invalid TOML"),
    ],
)
def test_load_errors_name_the_rule(tmp_path: Path, text: str, expected: str) -> None:
    write_map(tmp_path, text)
    result = load(tmp_path)
    assert result.rules == []
    assert any(expected in error for error in result.errors), result.errors


def test_second_rule_error_names_index_2(tmp_path: Path) -> None:
    write_map(tmp_path, f'version = 1\n[[rule]]\ntool = "B"\n{RULE}[[rule]]\nname = "bad one"\n{RULE}')
    assert load(tmp_path).errors == ['rule 2 ("bad one"): needs tool or tool_regex']


def test_unreadable_file_is_an_error(tmp_path: Path) -> None:
    path = write_map(tmp_path, f'version = 1\n[[rule]]\ntool = "B"\n{RULE}')
    path.chmod(0o000)
    try:
        result = load(tmp_path)
    finally:
        path.chmod(0o600)
    assert result.exists and result.errors and "cannot read the file" in result.errors[0]


def test_missing_template_field_names_rule_and_field(tmp_path: Path) -> None:
    rule = first_match(
        loaded(
            tmp_path,
            'version = 1\n[[rule]]\nname = "deploys"\ntool = "B"\naction = "a"\ntarget = "{namespace}"\npurpose = "p"\n',
        ),
        "B",
        {},
    )
    assert rule is not None
    with pytest.raises(TemplateError) as caught:
        apply(rule, {"command": "x"})
    assert caught.value.field == "namespace"
    assert '"deploys"' in str(caught.value) and "namespace" in str(caught.value)
    assert apply(rule, {"namespace": "prod"}).target == "prod"


def run_check(state: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "curia_mcp.cli", "hook", "check", "--state-dir", str(state)],
        capture_output=True,
        text=True,
    )


def test_hook_check_valid_invalid_absent(tmp_path: Path, fake: FakeCuria) -> None:
    absent = run_check(tmp_path / "none")
    assert absent.returncode == 0 and "not found" in absent.stdout
    write_map(tmp_path / "ok", f'version = 1\n[[rule]]\ntool = "B"\n{RULE}[[rule]]\ntool = "C"\n{RULE}')
    valid = run_check(tmp_path / "ok")
    assert valid.returncode == 0 and valid.stdout.strip() == "hook-map.toml OK: 2 rules"
    write_map(tmp_path / "bad", f'version = 2\n[[rule]]\nname = "x"\n{RULE}')
    invalid = run_check(tmp_path / "bad")
    assert invalid.returncode == 1
    lines = invalid.stdout.strip().splitlines()
    assert len(lines) == 2
    assert "version must be 1" in lines[0] and 'rule 1 ("x"): needs tool or tool_regex' in lines[1]
    assert fake.requests == []


def load_example(directory: Path) -> hookmap.HookMap:
    directory.mkdir(parents=True, exist_ok=True)
    shutil.copy(EXAMPLE, directory / "hook-map.toml")
    return load(directory)


def test_example_file_passes_validation(tmp_path: Path) -> None:
    shutil.copy(EXAMPLE, tmp_path / "hook-map.toml")
    assert hookmap.check(tmp_path) == (0, ["hook-map.toml OK: 3 rules"])
