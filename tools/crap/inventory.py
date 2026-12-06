"""Function inventory and cyclomatic complexity from radon, cross-checked against the AST.

Convention (radon 6.0.1 ``cc_visit``): every ``def`` and ``async def`` is a function, including methods and nested
functions; a nested function is scored on its own and its decisions do not count toward its parent; lambdas and
comprehensions count toward their enclosing function. Radon silently drops methods of a class defined inside a
function, so every ``def`` the AST holds must appear exactly once in radon's records, or the file is unsupported.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from radon.complexity import cc_visit
from radon.visitors import Class, Function

from tools.crap.score import MeasurementError


@dataclass(frozen=True)
class FunctionRecord:
    qualname: str
    line: int
    end_line: int
    complexity: int


def functions(source: str, path: str) -> list[FunctionRecord]:
    """Every function of ``source`` with its radon complexity, ordered by line."""
    try:
        tree = ast.parse(source)
        blocks = cc_visit(source)
    except SyntaxError as error:
        raise MeasurementError(f"{path}: cannot parse: {error}") from error
    records: list[FunctionRecord] = []
    for block in blocks:
        if isinstance(block, Function) and block.is_method:
            continue  # methods are reached through their class, with nested classes and closures
        _collect(block, "", records)
    _check_against_ast(tree, records, path)
    return sorted(records, key=lambda record: (record.line, record.qualname))


def _collect(block: Any, prefix: str, out: list[FunctionRecord]) -> None:
    qualname = f"{prefix}{block.name}"
    if isinstance(block, Class):
        for method in block.methods:
            _collect(method, f"{qualname}.", out)
        for inner in block.inner_classes:
            _collect(inner, f"{qualname}.", out)
        return
    out.append(FunctionRecord(qualname, block.lineno, block.endline, block.complexity))
    for closure in block.closures:
        _collect(closure, f"{qualname}.", out)


def _check_against_ast(tree: ast.AST, records: list[FunctionRecord], path: str) -> None:
    expected = sorted(_ast_defs(tree, ""))
    found = sorted((record.line, record.qualname) for record in records)
    if expected != found:
        missing = sorted(set(expected) - set(found))
        extra = sorted(set(found) - set(expected))
        raise MeasurementError(
            f"{path}: unsupported construct: radon's functions differ from the source's (missing {missing}, extra {extra})"
        )


def _ast_defs(node: ast.AST, prefix: str) -> list[tuple[int, str]]:
    defs: list[tuple[int, str]] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.append((child.lineno, f"{prefix}{child.name}"))
            defs.extend(_ast_defs(child, f"{prefix}{child.name}."))
        elif isinstance(child, ast.ClassDef):
            defs.extend(_ast_defs(child, f"{prefix}{child.name}."))
        else:
            defs.extend(_ast_defs(child, prefix))
    return defs
