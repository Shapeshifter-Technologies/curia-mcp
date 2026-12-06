"""AH13: the Claude Code guide's structure and content (its commands are run by the verification skill and AH16)."""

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
    blocks = re.findall(r"```(?:bash|text)?\n(.*?)```", section, flags=re.DOTALL)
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


def test_guide_names_no_private_paths() -> None:
    assert "Curia-TLD" not in GUIDE and "/Users/ijonas" not in GUIDE
