"""Collect a CRAP measurement and regenerate its reports (AGENTS.md, "CRAP measurement").

A collection directory holds:

    manifest.json        status, outcome, profile, tool versions, input fingerprints, artifact hashes
    tests.log, tests.xml the pytest run under coverage (output and JUnit results)
    coverage/            coveragerc and the combined coverage.py data file
    report.json          every function with full-precision scores
    functions.csv        the same inventory as a table

Exit status: 0 a valid measurement with every function below 30; 1 an invalid or incomplete measurement; 2 a valid
measurement with a function at or above 30.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import coverage

from tools.crap.measure import COVERAGE_VERSION, FunctionResult, measure_file
from tools.crap.score import THRESHOLD, MeasurementError, fails_gate

SCHEMA = 1
RADON_VERSION = "6.0.1"
VALID, INVALID, OVER_THRESHOLD = 0, 1, 2
RAW_ARTIFACTS = ("tests.log", "tests.xml", "coverage/coveragerc", "coverage/.coverage")
# Fixed profile: pytest's own options come from the project configuration; these environment variables would change it.
DROPPED_ENV = ("PYTEST_ADDOPTS", "COVERAGE_RCFILE", "COVERAGE_PROCESS_START", "COVERAGE_FILE")


@dataclass(frozen=True)
class Profile:
    """What is measured: production files under ``package`` and the tests under ``tests``, both relative to ``root``."""

    name: str
    root: Path
    package: str
    tests: str
    import_root: str
    fingerprinted: tuple[str, ...]

    def production_files(self) -> list[Path]:
        files = sorted((self.root / self.package).rglob("*.py"))
        if not files:
            raise MeasurementError(f"no production files under {self.package}")
        return files

    def input_files(self) -> list[Path]:
        paths = {*self.production_files(), *(self.root / self.tests).rglob("*.py")}
        paths.update(self.root / name for name in self.fingerprinted if (self.root / name).is_file())
        return sorted(paths)


def project_profile(root: Path) -> Profile:
    return Profile(
        name="python-curia-mcp-v1",
        root=root,
        package="src/curia_mcp",
        tests="tests",
        import_root="src",
        fingerprinted=("pyproject.toml", "uv.lock", ".python-version"),
    )


def collect(profile: Profile, output: Path) -> int:
    """Run the tests under coverage, score every production function, and write the collection to ``output``.

    ``output`` must be a new, empty directory owned by this collection.
    """
    if any(output.iterdir()):
        raise OSError(f"collection directory is not empty: {output}")
    (output / "coverage").mkdir(mode=0o700)
    manifest: dict[str, object] = {"schema": SCHEMA, "profile": _profile_info(profile), "status": "running"}
    try:
        _check_tools()
        manifest["tools"] = _tools()
        manifest["revision"] = _revision(profile.root)
        before = _fingerprints(profile)
        manifest["inputs"] = before
        manifest["tests"] = _run_tests(profile, output)
        if _fingerprints(profile) != before:
            raise MeasurementError("inputs changed during collection")
        manifest["artifacts"] = {name: _sha256(output / name) for name in RAW_ARTIFACTS}
        return _score_and_report(profile, output, manifest)
    except MeasurementError as error:
        return _invalid(output, manifest, str(error))


def regenerate(profile: Profile, run: Path) -> int:
    """Revalidate an existing collection against the unchanged checkout and rewrite its reports."""
    try:
        manifest = json.loads((run / "manifest.json").read_text())
    except (OSError, ValueError) as error:
        print(f"crap: cannot read {run / 'manifest.json'}: {error}", file=sys.stderr)
        return INVALID
    try:
        if manifest.get("schema") != SCHEMA or manifest.get("profile") != _profile_info(profile):
            raise MeasurementError("collection schema or profile differs from this collector")
        if manifest.get("status") != "complete":
            raise MeasurementError(f"collection status is {manifest.get('status')!r}, not complete")
        _check_tools()
        if manifest.get("tools") != _tools():
            raise MeasurementError("tool versions differ from the collection's")
        if manifest.get("inputs") != _fingerprints(profile):
            raise MeasurementError("source, tests or configuration changed since the collection (stale)")
        if manifest.get("artifacts") != {name: _sha256(run / name) for name in RAW_ARTIFACTS}:
            raise MeasurementError("collection artifacts were modified (hash mismatch)")
        return _score_and_report(profile, run, manifest)
    except MeasurementError as error:
        print(f"crap: invalid collection {run}: {error}", file=sys.stderr)
        return INVALID


def _score_and_report(profile: Profile, output: Path, manifest: dict[str, object]) -> int:
    cov = coverage.Coverage(
        data_file=str(output / "coverage/.coverage"), config_file=str(output / "coverage/coveragerc")
    )
    cov.load()
    if not cov.get_data().has_arcs():
        raise MeasurementError("coverage collected no branch data (no production code ran)")
    results: list[FunctionResult] = []
    for path in profile.production_files():
        relpath = path.relative_to(profile.root).as_posix()
        results.extend(measure_file(cov, str(path), relpath, path.read_text(encoding="utf-8")))
    if manifest.get("inputs") != _fingerprints(profile):
        raise MeasurementError("inputs changed while scoring")
    results.sort(key=lambda result: (-result.crap, result.id))
    failing = [result for result in results if fails_gate(result.crap)]
    outcome = "over-threshold" if failing else "pass"
    report = {
        "schema": SCHEMA,
        "profile": profile.name,
        "threshold": THRESHOLD,
        "rule": "every function's unrounded CRAP must be < 30",
        "outcome": outcome,
        "summary": _summary(results, failing),
        "functions": [result.as_dict() for result in results],
    }
    _write_json(output / "report.json", report)
    _write_csv(output / "functions.csv", results)
    manifest.update(status="complete", outcome=outcome)
    manifest["reports"] = {name: _sha256(output / name) for name in ("report.json", "functions.csv")}
    _write_json(output / "manifest.json", manifest)
    _print_summary(output, results, failing)
    return OVER_THRESHOLD if failing else VALID


def _summary(results: list[FunctionResult], failing: list[FunctionResult]) -> dict[str, object]:
    bases = Counter(result.basis for result in results)
    return {
        "functions": len(results),
        "at_or_above_threshold": len(failing),
        "max_crap": max((result.crap for result in results), default=None),
        "bases": dict(sorted(bases.items())),
    }


def _print_summary(output: Path, results: list[FunctionResult], failing: list[FunctionResult]) -> None:
    print(f"crap: {len(results)} functions measured; {len(failing)} at or above {THRESHOLD:g}; collection {output}")
    for result in failing:
        print(
            f"crap: FAIL {result.id} (line {result.line}) CRAP={result.crap!r} C={result.complexity} "
            f"v={result.coverage!r} [{result.basis}]"
        )


def _invalid(output: Path, manifest: dict[str, object], reason: str) -> int:
    manifest.update(status="invalid", reason=reason)
    _write_json(output / "manifest.json", manifest)
    print(f"crap: INVALID measurement: {reason} (collection {output})", file=sys.stderr)
    return INVALID


def _run_tests(profile: Profile, output: Path) -> dict[str, object]:
    rcfile = output / "coverage/coveragerc"
    rcfile.write_text(_coveragerc(profile))
    data_file = output / "coverage/.coverage"
    env = {key: value for key, value in os.environ.items() if key not in DROPPED_ENV}
    import_root = str(profile.root / profile.import_root)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [import_root, env.get("PYTHONPATH")]))
    base = [sys.executable, "-m", "coverage"]
    test_cmd = [
        *base,
        "run",
        f"--rcfile={rcfile}",
        f"--data-file={data_file}",
        "-m",
        "pytest",
        profile.tests,
        "-p",
        "no:cacheprovider",
        f"--junitxml={output / 'tests.xml'}",
    ]
    with (output / "tests.log").open("w") as log:
        status = subprocess.run(test_cmd, cwd=profile.root, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    if status != 0:
        raise MeasurementError(f"the test run failed (pytest/coverage exit {status}; see {output / 'tests.log'})")
    combine = [*base, "combine", f"--rcfile={rcfile}", f"--data-file={data_file}", "-q"]
    if subprocess.run(combine, cwd=profile.root, env=env).returncode != 0:
        raise MeasurementError("coverage combine failed (no coverage data?)")
    return _junit_summary(output / "tests.xml")


def _coveragerc(profile: Profile) -> str:
    # Branch measurement of the production package only, subprocesses included. The empty exclusion lists switch off
    # coverage.py's default pragmas, so nothing can be excluded from the measurement.
    return (
        "[run]\n"
        "branch = True\n"
        f"source = {profile.root / profile.package}\n"
        "patch = subprocess\n"
        "\n"
        "[report]\n"
        "exclude_lines =\n"
        "partial_branches =\n"
    )


def _junit_summary(path: Path) -> dict[str, object]:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as error:
        raise MeasurementError(f"cannot read the test results: {error}") from error
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    counts = {
        key: sum(int(suite.get(key, "0")) for suite in suites) for key in ("tests", "failures", "errors", "skipped")
    }
    if counts["tests"] == 0:
        raise MeasurementError("the test run collected no tests")
    if counts["tests"] == counts["skipped"]:
        raise MeasurementError(f"no test ran (all {counts['tests']} skipped)")
    if counts["failures"] or counts["errors"]:
        raise MeasurementError(f"the test run reported failures: {counts}")
    skipped = sorted(
        f"{case.get('classname')}::{case.get('name')}"
        for case in root.iter("testcase")
        if case.find("skipped") is not None
    )
    return {**counts, "skipped_tests": skipped}


def _check_tools() -> None:
    found = {"coverage": version("coverage"), "radon": version("radon")}
    wanted = {"coverage": COVERAGE_VERSION, "radon": RADON_VERSION}
    if found != wanted:
        raise MeasurementError(f"tool versions {found} differ from the pins {wanted}")


def _tools() -> dict[str, str]:
    return {
        "coverage": version("coverage"),
        "radon": version("radon"),
        "pytest": version("pytest"),
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": sys.platform,
    }


def _revision(root: Path) -> dict[str, object]:
    """The git commit and whether the worktree is dirty; null outside a repository or before the first commit."""

    def git(*args: str) -> str | None:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
        return result.stdout.strip() if result.returncode == 0 else None

    status = git("status", "--porcelain")
    return {"commit": git("rev-parse", "--verify", "-q", "HEAD"), "dirty": None if status is None else bool(status)}


def _profile_info(profile: Profile) -> dict[str, object]:
    return {
        "name": profile.name,
        "production_scope": f"{profile.package}/**/*.py",
        "tests": f"pytest {profile.tests}",
        "complexity": f"radon {RADON_VERSION} cyclomatic, per function; nested functions separate",
        "coverage_basis": "branch-arcs per function; function-hit-fallback; unmeasured-same-line scored v=0",
        "threshold": "unrounded CRAP < 30 for every function; no exclusions; no ratchet",
    }


def _fingerprints(profile: Profile) -> dict[str, str]:
    return {path.relative_to(profile.root).as_posix(): _sha256(path) for path in profile.input_files()}


def _sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise MeasurementError(f"cannot read {path}: {error}") from error


def _write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _write_csv(path: Path, results: list[FunctionResult]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(FunctionResult.__dataclass_fields__))
        writer.writeheader()
        for result in results:
            writer.writerow(
                {key: repr(value) if isinstance(value, float) else value for key, value in result.as_dict().items()}
            )
