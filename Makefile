# Project commands (AGENTS.md, "Commands"). Tools run from .venv, created from uv.lock by `make setup`; no other
# target installs, upgrades or locks anything. Only `make format` edits source.
#
# Coding gates: test, lint, static-analysis, format-check. Reviewing also runs dependency-audit, quality-crap-test and
# quality-crap. Normal outputs stay in their usual gitignored places (.venv, dist/, caches). CRAP collections go to an
# external run directory, ARTIFACT_DIR: an absolute path directly beneath
# ~/.local/state/agent-workflows/curia-mcp-<key>/ (python3 tools/artifacts.py root); without it a fresh run is created.

.DEFAULT_GOAL := help
SHELL := /bin/sh

BIN := .venv/bin
PYTHON := $(BIN)/python
PY_PATHS := src tests tools
ARTIFACT_DIR ?=
OUTPUT ?=
RUN ?=

.PHONY: help setup check-env build test lint static-analysis format format-check dependency-audit \
        quality-crap-test quality-crap quality-crap-report

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-20s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo "  Options: ARTIFACT_DIR=<absolute run dir>  OUTPUT=<new dir in ARTIFACT_DIR/crap>  RUN=<collection dir>"

setup: ## Create or update .venv exactly from uv.lock (fails if the lock is stale; never re-locks)
	uv sync --locked

check-env: ## Fail unless .venv matches uv.lock (run by every tool target; installs nothing)
	@uv sync --locked --check --quiet || { echo "make: .venv is missing or differs from uv.lock: run 'make setup'" >&2; exit 1; }

build: check-env ## Build the sdist and wheel into dist/ (uv build, hatchling backend)
	rm -rf dist
	uv build --out-dir dist

test: check-env ## Coding gate: pytest over tests/ and tools/tests/
	$(PYTHON) -m pytest

lint: check-env ## Coding gate: Ruff lint of src/, tests/, tools/
	$(BIN)/ruff check $(PY_PATHS)

static-analysis: check-env ## Coding gate: Pyright (src/, tests/, tools/) and Bandit (src/curia_mcp)
	$(BIN)/pyright
	$(BIN)/bandit -q -r src/curia_mcp

format: check-env ## Rewrite formatting with Ruff format (the one target that edits source)
	$(BIN)/ruff format $(PY_PATHS)

format-check: check-env ## Coding gate: Ruff format --check (changes nothing)
	$(BIN)/ruff format --check $(PY_PATHS)

dependency-audit: check-env ## Reviewing only: pip-audit of every package in uv.lock (all groups, hashes); never upgrades
	@req=$$(mktemp "$${TMPDIR:-/tmp}/curia-mcp-audit.XXXXXX") || exit 1; \
	trap 'rm -f "$$req"' EXIT; \
	uv export --locked --all-groups --no-emit-project --format requirements-txt --quiet -o "$$req" && \
	$(BIN)/pip-audit --strict --disable-pip --require-hashes -r "$$req"

quality-crap-test: check-env ## Reviewing: test the CRAP collector (formula, inventory, real coverage.py fixtures)
	$(PYTHON) -m pytest tools/tests/test_crap.py

quality-crap: check-env ## Reviewing: CRAP of every function in src/curia_mcp; exit 1 invalid, 2 a function >= 30
	$(if $(BASELINE),$(error BASELINE is not supported: the policy has no ratchet (AGENTS.md)))
	@run=$$($(PYTHON) tools/artifacts.py run "$(ARTIFACT_DIR)") || exit 1; \
	echo "ARTIFACT_DIR=$$run"; \
	$(PYTHON) -m tools.crap collect --artifact-dir "$$run" $(if $(OUTPUT),--output "$(OUTPUT)")

quality-crap-report: check-env ## Reviewing: revalidate a collection and regenerate its reports: RUN=<collection dir>
	$(if $(RUN),,$(error RUN=<collection dir> is required))
	$(PYTHON) -m tools.crap report --run "$(RUN)"
