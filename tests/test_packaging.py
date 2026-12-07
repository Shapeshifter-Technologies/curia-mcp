"""AH5: packaging metadata, the built wheel, the release workflow and the README."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text())


def _triggers(workflow: dict) -> dict:
    # YAML 1.1 reads the key `on` as the boolean true.
    return workflow.get("on") or workflow.get(True) or {}


def _runs(job: dict) -> list[str]:
    return [str(step.get("run") or "") for step in job.get("steps", [])]


def _publishes(job: dict) -> bool:
    uses = " ".join(str(step.get("uses") or "") for step in job.get("steps", []))
    return any("publish" in run for run in _runs(job)) or "pypi-publish" in uses


def test_pyproject_metadata() -> None:
    assert PROJECT["name"] == "curia-mcp"
    assert PROJECT["version"] == "0.1.0"
    assert PROJECT["requires-python"] == ">=3.11"
    assert PROJECT["license"] == "MIT"
    assert PROJECT["scripts"] == {"curia-mcp": "curia_mcp.cli:main"}
    assert PROJECT["dependencies"] == ["mcp>=2.0.0,<3"]
    assert (ROOT / "LICENSE").read_text().startswith("MIT License")


def test_build_produces_sdist_and_wheel_that_uvx_runs(tmp_path: Path) -> None:
    out = tmp_path / "dist"
    subprocess.run(["uv", "build", "--out-dir", str(out), str(ROOT)], check=True, capture_output=True)
    wheels = sorted(out.glob("*.whl"))
    sdists = sorted(out.glob("*.tar.gz"))
    assert len(wheels) == 1 and len(sdists) == 1
    env = {**os.environ, "UV_NO_CONFIG": "1"}
    done = subprocess.run(
        ["uvx", "--isolated", "--from", str(wheels[0]), "curia-mcp", "--help"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert done.returncode == 0, done.stderr
    for word in ("login", "hook", "--state-dir"):
        assert word in done.stdout


def test_release_workflow_publishes_only_on_v_tags_with_trusted_publishing() -> None:
    release = _workflow("release.yml")
    assert _triggers(release) == {"push": {"tags": ["v*"]}}
    publish = release["jobs"]["publish"]
    assert publish["environment"] == "pypi"
    assert publish["permissions"]["id-token"] == "write"
    assert any("uv publish --trusted-publishing always" in run for run in _runs(publish))
    assert "verify" in publish["needs"]
    assert release["permissions"] == {"contents": "read"}


def test_release_fails_before_publishing_on_version_mismatch_or_failed_tests() -> None:
    verify = _workflow("release.yml")["jobs"]["verify"]
    runs = _runs(verify)
    check = next(i for i, run in enumerate(runs) if "pyproject.toml" in run and "exit 1" in run)
    assert '"${TAG#v}" != "$version"' in runs[check]
    assert runs.index("make test") > check
    assert not _publishes(verify)


def test_version_check_script_rejects_a_mismatched_tag(tmp_path: Path) -> None:
    verify = _workflow("release.yml")["jobs"]["verify"]
    script = next(run for run in _runs(verify) if "TAG#v" in run)
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    for tag, expected in ((f"v{PROJECT['version']}", 0), ("v9.9.9", 1)):
        done = subprocess.run(["sh", "-ec", script], cwd=tmp_path, env={**os.environ, "TAG": tag})
        assert done.returncode == expected, tag


def test_no_token_or_password_in_github_dir() -> None:
    for path in (ROOT / ".github").rglob("*"):
        if path.is_file():
            text = path.read_text()
            assert "password" not in text.lower(), path
            assert "PYPI_API_TOKEN" not in text, path


def test_only_release_publishes_and_ci_runs_on_push_and_pr() -> None:
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = _workflow(path.name)
        publishing = [name for name, job in workflow["jobs"].items() if _publishes(job)]
        if path.name != "release.yml":
            assert publishing == [], path
    ci = _triggers(_workflow("ci.yml"))
    assert "pull_request" in ci and ci["push"] == {"branches": ["main"]}
    assert "tags" not in ci["push"]


def test_readme_names_usage_fallback_licence_and_drift_note() -> None:
    readme = (ROOT / "README.md").read_text()
    assert "https://pypi.org/project/curia-mcp/" in readme
    assert "uvx curia-mcp" in readme
    assert "uvx --from git+https://github.com/Shapeshifter-Technologies/curia-mcp@v<version> curia-mcp" in readme
    assert re.search(r"\bMIT\b", readme)
    assert "canonical" in readme and "wins" in readme
