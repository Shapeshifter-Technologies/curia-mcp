"""Command line: ``python -m tools.crap collect|report`` (used by the quality-crap Make targets)."""

from __future__ import annotations

import argparse
import os
import secrets
import sys
import time
from pathlib import Path

from tools.artifacts import CHECKOUT, ArtifactError, check_destination, ensure_root
from tools.crap.collect import INVALID, collect, project_profile, regenerate


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.crap", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect_cmd = commands.add_parser("collect", help="run the tests under coverage and score every function")
    collect_cmd.add_argument("--artifact-dir", required=True, type=Path, help="the run directory (ARTIFACT_DIR)")
    collect_cmd.add_argument("--output", type=Path, help="a new directory inside ARTIFACT_DIR/crap")
    report_cmd = commands.add_parser("report", help="revalidate a collection and regenerate its reports")
    report_cmd.add_argument("--run", required=True, type=Path, help="an existing collection directory")
    args = parser.parse_args(argv)
    os.umask(0o077)  # collections hold logs and coverage data: private to the user
    try:
        if args.command == "collect":
            return collect(project_profile(CHECKOUT), _new_output(args.artifact_dir, args.output))
        return regenerate(project_profile(CHECKOUT), _existing_collection(args.run))
    except (ArtifactError, OSError) as error:
        print(f"crap: {error}", file=sys.stderr)
        return INVALID


def _new_output(artifact_dir: Path, output: Path | None) -> Path:
    crap_dir = check_destination(artifact_dir / "crap", ensure_root())
    if output is None:
        output = crap_dir / f"measurement-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{secrets.token_hex(3)}"
    resolved = check_destination(output, crap_dir)
    if resolved.exists() or resolved.is_symlink():
        raise ArtifactError(f"collection directory already exists: {output} (each collection needs a new directory)")
    resolved.mkdir(mode=0o700)
    if check_destination(resolved, crap_dir) != resolved:
        raise ArtifactError(f"collection directory moved after creation: {output}")
    return resolved


def _existing_collection(run: Path) -> Path:
    resolved = check_destination(run, ensure_root())
    if not resolved.is_dir():
        raise ArtifactError(f"not a collection directory: {run}")
    return resolved
