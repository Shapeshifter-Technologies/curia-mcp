"""Tests of the CRAP collector: the formula, radon's inventory, and real coverage.py collections of fixture projects."""

from __future__ import annotations

import json
import math
import textwrap
from pathlib import Path
from typing import Any

import pytest

from tools.crap import collect as collect_module
from tools.crap.collect import INVALID, OVER_THRESHOLD, VALID, Profile, collect, regenerate
from tools.crap.inventory import functions
from tools.crap.score import MeasurementError, crap, fails_gate

# ---------------------------------------------------------------------------------------------------------------------
# Formula and gate


@pytest.mark.parametrize(
    ("complexity", "coverage", "expected"),
    [(1, 1.0, 1.0), (1, 0.0, 2.0), (5, 0.0, 30.0), (6, 0.0, 42.0), (10, 0.0, 110.0), (10, 0.5, 22.5), (30, 1.0, 30.0)],
)
def test_crap_formula(complexity: int, coverage: float, expected: float) -> None:
    assert crap(complexity, coverage) == expected


def test_gate_is_strict_and_unrounded() -> None:
    assert fails_gate(30.0)
    assert fails_gate(30.000000001)
    assert not fails_gate(29.999999999)
    # C=5 with a sliver of coverage is just below 30, although it displays as 30.00 when rounded.
    nearly = crap(5, 1e-9)
    assert f"{nearly:.2f}" == "30.00" and not fails_gate(nearly)


@pytest.mark.parametrize(
    ("complexity", "coverage"),
    [(0, 0.5), (-1, 0.5), (True, 0.5), (1.5, 0.5), (1, -0.01), (1, 1.01), (1, math.nan), (1, math.inf)],
)
def test_crap_refuses_invalid_input(complexity: Any, coverage: float) -> None:
    with pytest.raises(MeasurementError):
        crap(complexity, coverage)


# ---------------------------------------------------------------------------------------------------------------------
# Inventory


def test_inventory_scores_nested_functions_and_methods_separately() -> None:
    source = textwrap.dedent(
        """
        def outer(x):
            def inner(y):
                if y and x:
                    return 1
                return [z for z in y if z]
            if x:
                return inner(x)
            return None

        class Outer:
            class Inner:
                async def method(self):
                    return 1

            def plain(self, a):
                return a or 2
        """
    )
    found = {(record.qualname, record.complexity) for record in functions(source, "m.py")}
    # outer: 1 + if; inner: 1 + if + `and` + comprehension + its if; method: 1; plain: 1 + `or`.
    assert found == {("outer", 2), ("outer.inner", 5), ("Outer.Inner.method", 1), ("Outer.plain", 2)}


def test_inventory_refuses_a_class_inside_a_function() -> None:
    source = "def factory():\n    class Local:\n        def method(self):\n            return 1\n    return Local\n"
    with pytest.raises(MeasurementError, match="unsupported construct"):
        functions(source, "m.py")


def test_inventory_refuses_unparsable_source() -> None:
    with pytest.raises(MeasurementError, match="cannot parse"):
        functions("def broken(:\n", "m.py")


# ---------------------------------------------------------------------------------------------------------------------
# Real coverage.py collections

MIXED_MODULE = """
import subprocess
import sys


def simple(x):
    return x + 1


def branchy(x):
    if x > 0:
        return 1
    return 2


def outer(x):
    def inner(y):
        if y:
            return y
        return 0

    return inner(x)


class Box:
    @property
    def value(self):
        return 1

    @value.setter
    def value(self, new):
        pass


def same_line(x): return x


def pragma(x):
    if x:  # pragma: no cover
        return 1
    return 2


def boolean(x, y):
    return x and y


def run_child():
    subprocess.run([sys.executable, "-c", "import mixed; mixed.child_only(1)"], check=True)


def child_only(x):
    if x:
        return 1
    return 2
"""

MIXED_TEST = """
import mixed


def test_mixed():
    assert mixed.simple(1) == 2
    assert mixed.branchy(1) == 1
    assert mixed.outer(0) == 0
    box = mixed.Box()
    assert box.value == 1
    box.value = 2
    assert mixed.same_line(3) == 3
    assert mixed.pragma(0) == 2
    assert mixed.boolean(1, 0) == 0
    mixed.run_child()
"""

HOTSPOT_MODULE = """
def hotspot(a, b, c, d, e):
    if a:
        return 1
    if b:
        return 2
    if c:
        return 3
    if d:
        return 4
    if e:
        return 5
    return 6
"""


def make_project(root: Path, modules: dict[str, str], tests: dict[str, str]) -> Profile:
    for name, text in modules.items():
        (root / "pkg").mkdir(exist_ok=True)
        (root / "pkg" / name).write_text(textwrap.dedent(text))
    (root / "tests").mkdir()
    for name, text in tests.items():
        (root / "tests" / name).write_text(textwrap.dedent(text))
    return Profile(name="fixture", root=root, package="pkg", tests="tests", import_root="pkg", fingerprinted=())


def run_collect(profile: Profile) -> tuple[int, Path]:
    output = profile.root / "out"
    output.mkdir()
    return collect(profile, output), output


def by_id(output: Path) -> dict[str, dict[str, Any]]:
    report = json.loads((output / "report.json").read_text())
    return {entry["id"]: entry for entry in report["functions"]}


def manifest(output: Path) -> dict[str, Any]:
    return json.loads((output / "manifest.json").read_text())


def test_real_coverage_measures_each_function_on_its_declared_basis(tmp_path: Path) -> None:
    profile = make_project(tmp_path, {"mixed.py": MIXED_MODULE}, {"test_mixed.py": MIXED_TEST})
    status, output = run_collect(profile)
    assert status == VALID, (output / "tests.log").read_text()
    results = by_id(output)

    def row(name: str) -> tuple[object, ...]:
        entry = results[f"pkg/mixed.py::{name}"]
        return (
            entry["basis"],
            entry["complexity"],
            entry["branches_executed"],
            entry["branches_total"],
            entry["coverage"],
        )

    assert row("branchy") == ("branch-arcs", 2, 1, 2, 0.5)
    assert row("outer.inner") == ("branch-arcs", 2, 1, 2, 0.5)  # the closure owns its own branch
    assert row("outer") == ("function-hit-fallback", 1, 0, 0, 1.0)
    assert row("child_only") == ("branch-arcs", 2, 1, 2, 0.5)  # executed only in a subprocess
    assert row("pragma") == ("branch-arcs", 2, 1, 2, 0.5)  # the pragma excludes nothing
    assert row("boolean") == ("function-hit-fallback", 2, 0, 0, 1.0)
    assert row("same_line")[0] == "unmeasured-same-line" and row("same_line")[4] == 0.0
    assert {"pkg/mixed.py::Box.value", "pkg/mixed.py::Box.value#2"} <= results.keys()
    assert results["pkg/mixed.py::branchy"]["crap"] == 2.5
    assert manifest(output)["status"] == "complete" and manifest(output)["outcome"] == "pass"


def test_a_function_at_or_above_30_fails_with_status_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    tests = {"test_hot.py": "import hot\n\ndef test_import():\n    assert hot.hotspot\n"}
    profile = make_project(tmp_path, {"hot.py": HOTSPOT_MODULE}, tests)
    status, output = run_collect(profile)
    assert status == OVER_THRESHOLD
    hotspot = by_id(output)["pkg/hot.py::hotspot"]
    assert (hotspot["complexity"], hotspot["coverage"], hotspot["crap"]) == (6, 0.0, 42.0)
    assert manifest(output)["outcome"] == "over-threshold"
    assert "FAIL pkg/hot.py::hotspot" in capsys.readouterr().out


def test_unimported_files_are_measured_with_zero_coverage(tmp_path: Path) -> None:
    modules = {"used.py": "def used():\n    return 1\n", "unused.py": "def unused(x):\n    if x:\n        return 1\n"}
    tests = {"test_used.py": "import used\n\ndef test_used():\n    assert used.used() == 1\n"}
    status, output = run_collect(make_project(tmp_path, modules, tests))
    assert status == VALID
    unused = by_id(output)["pkg/unused.py::unused"]
    assert (unused["basis"], unused["coverage"], unused["crap"]) == ("branch-arcs", 0.0, 6.0)


@pytest.mark.parametrize(
    ("tests", "reason"),
    [
        ({"test_fail.py": "def test_fail():\n    assert False\n"}, "test run failed"),
        ({"test_none.py": "X = 1\n"}, "test run failed"),
        ({"test_skip.py": "import pytest\n\n@pytest.mark.skip\ndef test_s():\n    pass\n"}, "no test ran"),
    ],
)
def test_failed_or_empty_test_runs_are_invalid(tmp_path: Path, tests: dict[str, str], reason: str) -> None:
    status, output = run_collect(make_project(tmp_path, {"m.py": "def f():\n    return 1\n"}, tests))
    assert status == INVALID
    assert manifest(output)["status"] == "invalid" and reason in manifest(output)["reason"]


def test_skipped_tests_are_recorded_by_name(tmp_path: Path) -> None:
    tests = {
        "test_some.py": "import m\nimport pytest\n\ndef test_ran():\n    assert m.f() == 1\n\n@pytest.mark.skip\ndef test_s():\n    pass\n"
    }
    status, output = run_collect(make_project(tmp_path, {"m.py": "def f():\n    return 1\n"}, tests))
    assert status == VALID
    assert manifest(output)["tests"]["skipped_tests"] == ["tests.test_some::test_s"]


def test_a_run_that_executes_no_production_code_is_invalid(tmp_path: Path) -> None:
    status, output = run_collect(
        make_project(tmp_path, {"m.py": "X = 1\n"}, {"test_m.py": "def test_m():\n    pass\n"})
    )
    assert status == INVALID
    assert "no production code ran" in manifest(output)["reason"]


def test_edits_during_collection_are_invalid(tmp_path: Path) -> None:
    edit = "from pathlib import Path\n\ndef test_edit():\n    Path(__file__).parent.parent.joinpath('pkg/m.py').write_text('X = 2\\n')\n"
    status, output = run_collect(make_project(tmp_path, {"m.py": "X = 1\n"}, {"test_edit.py": edit}))
    assert status == INVALID
    assert manifest(output)["reason"] == "inputs changed during collection"


def test_unsupported_constructs_are_invalid(tmp_path: Path) -> None:
    module = "def factory():\n    class Local:\n        def method(self):\n            return 1\n    return Local\n"
    tests = {"test_m.py": "import m\n\ndef test_m():\n    assert m.factory()\n"}
    status, output = run_collect(make_project(tmp_path, {"m.py": module}, tests))
    assert status == INVALID
    assert "unsupported construct" in manifest(output)["reason"]


def test_tool_version_drift_is_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(collect_module, "RADON_VERSION", "0.0.0")
    status, output = run_collect(
        make_project(tmp_path, {"m.py": "X = 1\n"}, {"test_m.py": "def test_m():\n    pass\n"})
    )
    assert status == INVALID
    assert "differ from the pins" in manifest(output)["reason"]


def test_a_collection_directory_must_be_new_and_empty(tmp_path: Path) -> None:
    profile = make_project(tmp_path, {"m.py": "X = 1\n"}, {"test_m.py": "def test_m():\n    pass\n"})
    output = tmp_path / "out"
    output.mkdir()
    (output / "other-run.txt").write_text("not ours")
    with pytest.raises(OSError, match="not empty"):
        collect(profile, output)


def test_report_regeneration_validates_its_inputs(tmp_path: Path) -> None:
    tests = {"test_hot.py": "import hot\n\ndef test_import():\n    assert hot.hotspot\n"}
    profile = make_project(tmp_path, {"hot.py": HOTSPOT_MODULE}, tests)
    status, output = run_collect(profile)
    assert status == OVER_THRESHOLD
    original = (output / "report.json").read_text()

    assert regenerate(profile, output) == OVER_THRESHOLD
    assert (output / "report.json").read_text() == original  # deterministic for identical inputs

    log = output / "tests.log"
    log.write_text(log.read_text() + "tampered\n")
    assert regenerate(profile, output) == INVALID


def test_report_regeneration_refuses_stale_or_invalid_collections(tmp_path: Path) -> None:
    tests = {"test_m.py": "import m\n\ndef test_m():\n    assert m.f() == 1\n"}
    profile = make_project(tmp_path, {"m.py": "def f():\n    return 1\n"}, tests)
    status, output = run_collect(profile)
    assert status == VALID
    (tmp_path / "pkg" / "m.py").write_text("def f():\n    return 2\n")
    assert regenerate(profile, output) == INVALID

    invalid = tmp_path / "invalid"
    invalid.mkdir()
    (invalid / "manifest.json").write_text(json.dumps({"status": "invalid"}))
    assert regenerate(profile, invalid) == INVALID
    assert regenerate(profile, tmp_path / "missing") == INVALID
