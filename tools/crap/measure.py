"""Per-function coverage from coverage.py 7.17.2, joined to radon's inventory.

Coverage basis ``branch-arcs``: a function's branch arcs are those whose source line lies in the function's own code
region, as coverage.py's function report assigns them (``coverage.regions.code_regions`` and ``AnalysisNarrower``,
the same narrowing its JSON report uses); nested functions own their lines. v = executed / possible branch arcs.

Fallback ``function-hit-fallback``: a function with no branch arcs has v = 1 when any statement of its own body ran,
else 0. A function whose body starts on its ``def`` line cannot be told apart from its definition, so it is
``unmeasured-same-line`` and scored with v = 0.

Joining is by qualified name and ``def`` line; a function missing on either side, or ambiguous, makes the measurement
invalid. These coverage.py interfaces are private, so the collector refuses any coverage.py other than the pin.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import coverage
from coverage.plugin import CodeRegion
from coverage.regions import code_regions
from coverage.results import AnalysisNarrower, Numbers

from tools.crap.inventory import functions
from tools.crap.score import MeasurementError, crap

COVERAGE_VERSION = "7.17.2"


@dataclass(frozen=True)
class FunctionResult:
    id: str
    path: str
    qualname: str
    line: int
    end_line: int
    complexity: int
    basis: str
    branches_total: int
    branches_executed: int
    statements_total: int
    statements_executed: int
    coverage: float
    crap: float

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def measure_file(cov: coverage.Coverage, path: str, relpath: str, source: str) -> list[FunctionResult]:
    """Score every function of one production file from the loaded coverage data."""
    records = functions(source, relpath)
    regions = [region for region in code_regions(source) if region.kind == "function"]
    by_key: dict[tuple[str, int], CodeRegion] = {}
    for region in regions:
        key = (region.name, region.start)
        if key in by_key:
            raise MeasurementError(f"{relpath}: ambiguous coverage region {key}")
        by_key[key] = region
    if sorted(by_key) != sorted((record.qualname, record.line) for record in records):
        raise MeasurementError(f"{relpath}: coverage regions and radon functions do not match one to one")

    analysis = cov._analyze(path)  # private API of the pinned coverage.py (module docstring)
    if analysis.excluded:
        raise MeasurementError(
            f"{relpath}: coverage excluded lines {sorted(analysis.excluded)}; exclusions are not allowed"
        )
    if not analysis.has_arcs:
        raise MeasurementError(f"{relpath}: coverage data has no branch arcs (not a branch measurement)")
    all_lines = set(range(1, len(source.splitlines()) + 1))
    outside = all_lines.difference(*(region.lines for region in regions)) if regions else all_lines
    narrower = AnalysisNarrower(analysis)
    narrower.add_regions(region.lines for region in regions)
    narrower.add_regions([outside])

    results = []
    seen: dict[str, int] = {}
    for record in records:
        region = by_key[(record.qualname, record.line)]
        numbers = narrower.narrow(region.lines).numbers
        same_line = region.start in region.lines
        basis, fraction = _coverage_fraction(numbers, same_line)
        seen[record.qualname] = seen.get(record.qualname, 0) + 1
        suffix = f"#{seen[record.qualname]}" if seen[record.qualname] > 1 else ""
        results.append(
            FunctionResult(
                id=f"{relpath}::{record.qualname}{suffix}",
                path=relpath,
                qualname=record.qualname,
                line=record.line,
                end_line=record.end_line,
                complexity=record.complexity,
                basis=basis,
                branches_total=numbers.n_branches,
                branches_executed=numbers.n_executed_branches,
                statements_total=numbers.n_statements,
                statements_executed=numbers.n_executed,
                coverage=fraction,
                crap=crap(record.complexity, fraction),
            )
        )
    return results


def _coverage_fraction(numbers: Numbers, same_line: bool) -> tuple[str, float]:
    total = numbers.n_branches
    executed = numbers.n_executed_branches
    if not 0 <= executed <= total:
        raise MeasurementError(f"invalid branch counters: {executed} of {total}")
    if same_line:
        return "unmeasured-same-line", 0.0
    if total:
        return "branch-arcs", executed / total
    return "function-hit-fallback", 1.0 if numbers.n_executed else 0.0
