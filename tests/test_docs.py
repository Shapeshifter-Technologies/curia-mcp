"""AH13 and AH14: the guides' structure and content (their commands are run by the verification skill and AH16)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLAUDE_GUIDE = ROOT / "docs" / "claude-code.md"
SECTIONS = [
    "What the hook does and does not do",
    "Prerequisites",
    "Install",
    "Link and verify",
    "The mapping file",
    "Verdicts",
    "Approval and retry",
    "Execution and outcomes",
    "Several Curia servers",
    "Uninstall",
    "Troubleshooting",
]
# Spec section 2.3's decision table, Claude Code column (D12).
CLAUDE_VERDICTS = {
    "Unmapped call, or Curia's own MCP tool": "no output, exit 0",
    "Shadow (any verdict)": "no output (normal permission prompts apply)",
    "Protect, `ALLOW`": "no output (Curia never auto-approves)",
    "Protect, `REVIEW_REQUIRED`": '`permissionDecision: "deny"`, reason with the decision ID and how to wait',
    "Protect, `BLOCK` or `MISSING_INFORMATION`": "deny, Curia's reason",
    "Approval reuse finds `REEVALUATE_REQUIRED`": (
        "that decision is skipped and the call evaluated afresh; the new verdict applies"
    ),
    "`MAPPING_REQUIRED` (local or server)": "deny, naming the unregistered action or purpose",
    "Curia unreachable, not linked or signed out, or a 5xx, on a mapped call": "deny, naming the cause",
    "`hook-map.toml` unreadable or invalid (any call but Curia's own tools)": (
        "deny, naming the error and the file path"
    ),
    "A matched rule's template names a field the call lacks": "deny, naming the rule and the field",
    "Recommend mode (any verdict)": "no decision; the verdict and reason as agent context",
    "The hook itself crashes or times out": 'blocked (`onFailure: "block"`)',
}


def sections(text: str) -> dict[str, str]:
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


GUIDE = CLAUDE_GUIDE.read_text()
PARTS = sections(GUIDE)


def code_lines(section: str) -> list[str]:
    blocks = re.findall(r"```[a-z]*\n(.*?)```", section, flags=re.DOTALL)
    return [line.strip() for block in blocks for line in block.splitlines()]


def test_sections_in_order() -> None:
    assert list(PARTS) == SECTIONS


def test_prerequisites_name_only_uv_with_its_install_page() -> None:
    text = PARTS["Prerequisites"]
    assert "[uv](https://docs.astral.sh/uv/getting-started/installation/) is the only requirement" in text


def test_install_gives_the_exact_commands_and_the_shaper_test_example() -> None:
    lines = code_lines(PARTS["Install"])
    for command in (
        "claude plugin marketplace add Shapeshifter-Technologies/curia-mcp",
        "claude plugin install curia@curia",
        "uvx curia-mcp login --server https://<your-curia-host>/client --state-dir ~/.curia/<name>",
        "uvx curia-mcp login --server https://curia-test.arrowmarkets.net/client --state-dir ~/.curia/mcp-shaper-test",
    ):
        assert command in lines


def test_link_and_verify_describes_the_code_approval_and_the_auth_me_check() -> None:
    text = PARTS["Link and verify"]
    assert "`/link` page" in text and "approve" in text
    assert '"/auth/me"' in text
    assert "session_kind: client" in text
    assert "your user, your account and `session_kind: client`" in text


def test_mapping_section_explains_location_order_check_and_includes_the_example() -> None:
    text = PARTS["The mapping file"]
    assert "Curia's registry knows business actions" in text and "not agent tools" in text
    assert "may move into Curia" in text
    assert "`hook-map.toml` in the plugin's state directory" in text
    assert "first matching rule wins" in text
    assert "uvx curia-mcp hook check --state-dir ~/.curia/mcp-shaper-test" in code_lines(text)
    assert "Run this after every edit" in text
    (example,) = re.findall(r"```toml\n(.*?)```", text, flags=re.DOTALL)
    assert example == (ROOT / "examples" / "hook-map.toml").read_text()


def test_verdicts_reproduce_the_claude_code_column() -> None:
    text = PARTS["Verdicts"]
    rows = re.findall(r"^\| (.+?) \| (.+?) \|$", text, flags=re.MULTILINE)
    table = {situation: answer for situation, answer in rows if not set(situation) <= {"-"}}
    table.pop("Situation")
    assert table == CLAUDE_VERDICTS
    assert "Unmapped calls run with no Curia record" in text
    assert "Curia never approves a call on its own" in text


def test_troubleshooting_covers_each_failure_and_the_disable_recovery() -> None:
    text = PARTS["Troubleshooting"]
    for words in (
        "not linked",
        "signed out",
        "`MAPPING_REQUIRED`",
        "Curia is unreachable",
        "Every mapped call is denied",
        "hook-map.toml is invalid",
        "Every call except Curia's own tools is denied",
        "curia-mcp hook check",
        "cannot start",
    ):
        assert words in text
    assert "claude plugin disable curia@curia" in code_lines(text)


def test_uninstall_gives_the_commands_and_what_each_removes() -> None:
    text = PARTS["Uninstall"]
    lines = code_lines(text)
    assert "claude plugin uninstall curia@curia" in lines
    assert "claude plugin marketplace remove curia" in lines
    assert "rm -rf ~/.curia/mcp-shaper-test" in lines
    assert "unlink the install" in text
    for command in ("claude plugin uninstall curia@curia", "claude plugin marketplace remove curia"):
        assert f"- `{command}` removes" in text
    assert "Deleting the state directory removes" in text


_PRIVATE_HOME = re.compile(r"/Users/(?!<you>)")


def test_guide_names_no_private_paths() -> None:
    assert "Curia-TLD" not in GUIDE and not _PRIVATE_HOME.search(GUIDE)


# --- AH14: the Codex guide -----------------------------------------------------------------------------------------

CODEX_GUIDE = (ROOT / "docs" / "codex.md").read_text()
CODEX_PARTS = sections(CODEX_GUIDE)
# Spec section 2.3's decision table, Codex column (D12, D29).
CODEX_VERDICTS = {
    "Unmapped call, or Curia's own MCP tool": "no output, exit 0",
    "Shadow (any verdict)": "no output",
    "Protect, `ALLOW`": "no output",
    "Protect, `REVIEW_REQUIRED`": '`permissionDecision: "deny"`, same reason',
    "Protect, `BLOCK` or `MISSING_INFORMATION`": "deny, Curia's reason",
    "Approval reuse finds `REEVALUATE_REQUIRED`": "same",
    "`MAPPING_REQUIRED` (local or server)": "same",
    "Curia unreachable, not linked or signed out, or a 5xx, on a mapped call": "deny, naming the cause",
    "`hook-map.toml` unreadable or invalid (any call but Curia's own tools)": "same",
    "A matched rule's template names a field the call lacks": "same",
    "Recommend mode (any verdict)": "same",
    "The hook itself crashes or times out": "the call runs (Codex fails open on hook errors)",
}
TOOLS = [
    "ask_curia",
    "list_governed_actions",
    "get_action_context",
    "check_action",
    "list_action_continuations",
    "authorize_execution",
    "wait_for_action_approval",
    "record_execution",
    "record_outcome",
]


def table_rows(text: str) -> dict[str, str]:
    rows = re.findall(r"^\s*\| (.+?) \| (.+?) \|$", text, flags=re.MULTILINE)
    return {left: right for left, right in rows if not set(left) <= {"-"}}


def test_codex_sections_in_order() -> None:
    assert list(CODEX_PARTS) == SECTIONS


def test_codex_guide_marks_the_manual_path_main_and_the_plugin_pending_v2() -> None:
    intro = CODEX_GUIDE.split("\n## ")[0]
    assert "main path" in intro and "pending V2" in intro
    assert "### Manual setup (main path)" in CODEX_PARTS["Install"]
    assert "### Plugin (pending V2)" in CODEX_PARTS["Install"]


def test_codex_prerequisites_name_only_uv_and_the_hooks_switch() -> None:
    text = CODEX_PARTS["Prerequisites"]
    assert "[uv](https://docs.astral.sh/uv/getting-started/installation/) is the only requirement" in text
    assert "`[features] hooks = false`" in text


def test_codex_install_gives_plugin_trust_review_and_login_commands() -> None:
    text = CODEX_PARTS["Install"]
    lines = code_lines(text)
    for command in (
        "codex plugin marketplace add Shapeshifter-Technologies/curia-mcp",
        "codex plugin add curia@curia",
        "uvx curia-mcp login --server https://<your-curia-host>/client --state-dir ~/.curia/<name>",
        "uvx curia-mcp login --server https://curia-test.arrowmarkets.net/client --state-dir ~/.curia/mcp-shaper-test",
    ):
        assert command in lines
    assert "`/hooks`" in text and "trust" in text


def test_codex_manual_section_gives_the_example_hooks_and_the_mcp_registration() -> None:
    text = CODEX_PARTS["Install"]
    (hooks,) = re.findall(r"```json\n(.*?)```", text, flags=re.DOTALL)
    assert hooks == (ROOT / "examples" / "codex-hooks.json").read_text()
    assert "codex mcp add curia -- uvx curia-mcp@0.1.0 --state-dir ~/.curia/mcp-shaper-test" in code_lines(text)


def test_codex_tool_table_lists_the_nine_tools_without_404_notes() -> None:
    table = table_rows(CODEX_PARTS["What the hook does and does not do"])
    table.pop("Tool")
    assert [name.strip("`") for name in table] == TOOLS
    assert all(purpose and "404" not in purpose for purpose in table.values())


def test_codex_link_verify_and_mapping_match_the_claude_guide() -> None:
    assert "session_kind: client" in CODEX_PARTS["Link and verify"] and '"/auth/me"' in CODEX_PARTS["Link and verify"]
    text = CODEX_PARTS["The mapping file"]
    flat = " ".join(text.split())
    assert "Curia's registry knows business actions" in flat and "may move into Curia" in flat
    assert "first matching rule wins" in flat and "Run this after every edit" in flat
    (example,) = re.findall(r"```toml\n(.*?)```", text, flags=re.DOTALL)
    assert example == (ROOT / "examples" / "hook-map.toml").read_text()


def test_codex_verdicts_reproduce_the_codex_column_and_its_differences() -> None:
    table = table_rows(CODEX_PARTS["Verdicts"])
    text = " ".join(CODEX_PARTS["Verdicts"].split())
    table.pop("Situation")
    assert table == CODEX_VERDICTS
    assert 'Codex has no "ask"' in text
    assert "denied when Curia is unreachable or the install is not linked or signed out" in text
    assert "When the hook itself crashes or times out, Codex runs the call unchecked" in text
    assert "`[features] hooks = false`" in text and "disables all hooks" in text
    assert "Codex does not pass the hook's context text to the model" in text  # D28, V7
    assert "Unmapped calls run with no Curia record" in text


def test_codex_troubleshooting_covers_each_failure() -> None:
    text = " ".join(CODEX_PARTS["Troubleshooting"].split())
    for words in (
        "not linked",
        "signed out",
        "`MAPPING_REQUIRED`",
        "Curia is unreachable",
        "Every mapped call is denied",
        "Every call except Curia's own tools is denied",
        "curia-mcp hook check",
        "The hook cannot start",
        "runs every call unchecked",
    ):
        assert words in text


def test_codex_uninstall_covers_both_paths() -> None:
    text = CODEX_PARTS["Uninstall"]
    lines = code_lines(text)
    for command in (
        "codex mcp remove curia",
        "codex plugin remove curia@curia",
        "codex plugin marketplace remove curia",
        "rm -rf ~/.curia/mcp-shaper-test",
    ):
        assert command in lines
        assert f"- `{command}` removes" in text or command.startswith("rm ")
    assert "delete the two Curia entries from `~/.codex/hooks.json`" in text
    assert "unlink the install" in text


def test_codex_guide_names_no_private_paths() -> None:
    assert (
        "Curia-TLD" not in CODEX_GUIDE and not _PRIVATE_HOME.search(CODEX_GUIDE) and "CONNECT_CODEX" not in CODEX_GUIDE
    )


# --- The README: architecture, why the mapping exists, and links to both guides ----------------------------------

README = (ROOT / "README.md").read_text()


def test_readme_links_both_guides_and_their_uninstall_sections() -> None:
    for guide in ("docs/claude-code.md", "docs/codex.md"):
        assert f"]({guide})" in README and f"]({guide}#uninstall)" in README
        assert (ROOT / guide).is_file() and "\n## Uninstall\n" in (ROOT / guide).read_text()
    assert "uvx curia-mcp@0.1.0" in README


def test_readme_explains_the_flow_and_the_mapping() -> None:
    assert README.count("```mermaid") == 2  # the architecture of both setups, and one tool call's flow
    assert "### Architecture" in README
    assert "hook claude" in README and "hook codex" in README and "codex mcp add curia" in README
    assert "Codex fails open on hook errors" in README and '`onFailure: "block"`' in README
    for words in ("## How it works", "## Why a mapping file is needed", "`MAPPING_REQUIRED`", "hook-map.toml"):
        assert words in README
    assert "Curia-TLD" not in README and not _PRIVATE_HOME.search(README)
