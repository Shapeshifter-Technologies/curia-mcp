# AGENTS.md

Instructions for coding agents working in this repository. This file is canonical; `CLAUDE.md` only imports it
(`@AGENTS.md`) so Claude Code loads the same instructions. This repository is public: never add secrets, credentials,
private hostnames or paths, or content from private repositories.

## Repository

- `src/curia_mcp/`: the `curia-mcp` Python package (Curia's MCP server and the Claude Code / Codex pre-action hooks).
  Python >= 3.11, MIT licence. Runtime dependency: only the MCP SDK (`mcp>=2.0.0,<3`), used only for serving; the
  client, login and hook must use the standard library only.
- `tests/`: the package's tests (pytest).
- `tools/`: repository tooling, not shipped: `tools/artifacts.py` (external artifact run directories) and
  `tools/crap/` (the CRAP collector), with their tests in `tools/tests/`.
- `.github/workflows/ci.yml`: CI. `.github/workflows/release.yml`: publishes to PyPI with trusted publishing, only for a
  pushed `v*` tag that equals the `pyproject.toml` version, after `make test` passes (story AH5). Never trigger it
  without the user's authorization.

## Development process

Work follows the parent-led process of the devproc library (Claude Code plugin `devproc`; its `process.md` and
`runbooks/stages/`): Research, Planning, Setup Tooling, Coding, Reviewing, and a separately authorized Deployment.

- **Planning** writes one increment's three documents: `specification.md`, `user-stories.md` and `build-plan.md`
  (fixed names) in a planning directory, `PLANNING_DIR`. The current increment (agent hooks) is planned in the
  private Curia-TLD repository, `docs/agent-hooks/`; each brief supplies its resolved absolute `PLANNING_DIR` and the
  three file paths. Resolve them canonically (symlinks included) and reject paths that escape that directory. Only
  the planner writes them, during authorized Planning; every other role reads them only. Never copy them into this
  repository or commit them. The specification leads: a requirement or scope change goes back to Planning, and
  Coding waits until all three documents agree again.
- **Setup Tooling** configures the tools, the Make targets below, the CRAP profile and the artifact routing.
- **Coding** implements the build plan in order with meaningful tests for every in-scope acceptance criterion,
  simplifies new and changed code with `code-simplifier`, creates or maintains the verification skill, and fixes
  findings. Its gates are `make test`, `make lint`, `make static-analysis` and `make format-check`, rerun on the final
  candidate. A missing tool or check is a blocker, never a pass. Coding does not run the dependency audit.
- **Reviewing** independently checks the exact candidate through all six Stage 5 checks, including
  `make dependency-audit`, `make quality-crap-test` and `make quality-crap`, and assesses and runs the verification
  skill. Reviewers verify; coding agents make the fixes.
- No stage implies authority to install, commit, push, tag, release or deploy; each needs explicit user
  authorization.

Keep the harness capabilities the process requires available and the five devproc role agents (coder, infra,
planner, researcher, reviewer) enabled whenever an agent works here.

Report progress and review findings in conversation by default. Do not create extra agent-authored Markdown progress
logs, status reports, review reports, or ledgers in `docs/`, `docs/reviews/`, or elsewhere in the checkout. Such
process records need explicit permission or the agreement approved during Setup and belong under the approved external
`ARTIFACT_DIR`. Normal build outputs, coverage, caches, logs, tool-generated reports, and owned temporary files may use
standard project/tool locations without a separate artifact agreement. Permission to implement or review is not
blanket permission to create additional process documents.

The three planning documents are expected Planning outputs, and the verification skill with its feature map is a
required Coding output; neither counts as an extra report.

## Commands

Install [uv](https://docs.astral.sh/uv/) first (developed with uv 0.7.3; CI pins the same version). All tool commands
go through the project-root `Makefile` (`make help` lists every target):

```bash
make setup                          # .venv exactly from uv.lock (uv sync --locked); the only target that installs
make test                           # Coding gate: pytest over tests/ and tools/tests/
make lint                           # Coding gate: Ruff lint of src/, tests/, tools/
make static-analysis                # Coding gate: Pyright (src/, tests/, tools/) and Bandit (src/curia_mcp)
make format-check                   # Coding gate: Ruff format --check (changes nothing)
make format                         # rewrites formatting (the one target that edits source)
make build                          # uv build: one sdist and one wheel into dist/
make dependency-audit               # Reviewing only: pip-audit of uv.lock; reports, never upgrades
make quality-crap-test              # Reviewing: CRAP collector tests with real coverage.py fixtures
make quality-crap                   # Reviewing: CRAP of every function in src/curia_mcp (strict < 30)
make quality-crap-report RUN=<dir>  # Reviewing: revalidate a collection and regenerate its reports
```

Every tool target first checks that `.venv` matches `uv.lock` (`uv sync --locked --check`) and fails with "run
`make setup`" otherwise; no target except `setup` installs, upgrades or re-locks anything, and none edits source except
`format`. Every target preserves the tool's failure status. `uv lock --check` confirms the lock matches
`pyproject.toml` (CI runs it). Change dependencies only with `uv add`/`uv lock` as part of an authorized change, and
commit `uv.lock` with it.

### Tools and pins

| Area | Tool (exact pin) | Configuration |
| --- | --- | --- |
| Environment | uv (0.7.3 locally and in CI), `uv.lock` committed; Python 3.11 (`.python-version`) | `pyproject.toml` (`[dependency-groups] dev`) |
| Tests | pytest 9.1.1 | `pyproject.toml` (`[tool.pytest.ini_options]`) |
| Lint / format | Ruff 0.17.4 (`F`, `E4`, `E7`, `E9`, `B`; line length 120; target py311) | `ruff.toml` |
| Types | Pyright 1.1.414 (PyPI `pyright[nodejs]` wrapper: bundled Pyright, Node from `nodejs-wheel-binaries`), `standard` mode, Python 3.11, `.venv` | `pyrightconfig.json` |
| Security | Bandit 1.9.4 over `src/curia_mcp` | defaults |
| Audit | pip-audit 2.10.1, `--strict --disable-pip --require-hashes` over `uv export --locked --all-groups --no-emit-project` | `Makefile` |
| CRAP | radon 6.0.1, coverage.py 7.17.2 | `tools/crap/` |
| Build | `uv build` with the hatchling 1.33.0 backend | `pyproject.toml` (`[build-system]`) |
| Runtime | `mcp>=2.0.0,<3` (locked at 2.3.0) | `pyproject.toml` |

Scope: Ruff and Pyright cover `src/`, `tests/` and `tools/`; Bandit covers the product package only (the tooling runs
local tools by design). Pyright must report zero errors: fix the type; never add `# type: ignore`,
`# pyright: ignore`, a silencing `cast`/`Any`, or a baseline. A suppression (`# nosec <id>` for a confirmed Bandit
false positive, `# noqa: <code>` where Ruff misreads a construct) is narrow and carries its reason on the line; never
suppress a real finding, and never widen a rule's scope without the user.

Dependency audit: pip-audit queries PyPI's vulnerability service (network needed) for every locked package whose
environment markers apply to the auditing platform; on Linux and macOS that leaves out `pywin32` (Windows only) and
`httpx2-jsfetch` (Emscripten only). A finding, or an audit that cannot complete, fails the target. Do not suppress
advisories, exclude packages or accept risk without the user's approval.

## Continuous integration

`.github/workflows/ci.yml` runs on pushes to `main`, pull requests and manual dispatch, on `ubuntu-latest` with
Python 3.11 and uv 0.7.3 (actions pinned by commit SHA): job `checks` runs `uv lock --check`, `make setup`, `make test`,
`make lint`, `make static-analysis`, `make format-check`, `make quality-crap-test` and `make quality-crap`; job
`dependency-audit` runs `make setup` and `make dependency-audit` on its own, so the Coding gates never include the
audit. CI keeps no artifacts beyond its logs. Only a separate `release.yml` may publish (trusted publishing on a
version tag); no other workflow has a publish step, and no workflow references an API token or password.

## Artifacts

Normal outputs stay in their usual, gitignored places in the checkout: `.venv/`, `dist/`, `.pytest_cache/`,
`.ruff_cache/`, `__pycache__/`, and any local coverage files. Do not reroute them.

CRAP collections, verification evidence and review records live outside the repository, under the approved root
`~/.local/state/agent-workflows/curia-mcp-<key>/`, where `<key>` is the first 12 hex digits of the SHA-256 of this
checkout's real path (`python3 tools/artifacts.py root` prints it). Each run is one directory directly beneath it
with `crap/`, `verification/`, `reviews/`, `logs/` and `scratch/`.

- Make targets take `ARTIFACT_DIR=<absolute run directory>`; without it, each `make quality-crap` creates a fresh
  `run-<UTC time>-<random>`. `tools/artifacts.py` rejects relative paths, paths outside the root, the root itself,
  nested paths and anything inside the checkout, after resolving symlinks; directories are created mode 0700.
  Collections are written with umask 077.
- Approved classes: `crap` (collections), `verification` (verification-skill evidence), `reviews` (review records),
  `logs` and `scratch`. No review ledger is approved yet; ask before creating one.
- Retention: 30 days, pruned manually. Clean only a run's own directory; never prune other runs or global caches.

## CRAP measurement

`make quality-crap` measures every function in the production scope and fails unless every function's **unrounded**
CRAP is strictly below 30 (CRAP = C² × (1 − v)³ + C; exactly 30 fails). There is no ratchet (`BASELINE` is refused),
no exclusion, and no changed-lines mode: the whole package is gated. A function that cannot reasonably reach < 30 is
escalated to the user, never excluded.

| Profile | Production scope | Tests | Complexity | Coverage basis and fallback |
| --- | --- | --- | --- | --- |
| `python-curia-mcp-v1` | `src/curia_mcp/**/*.py`, every file, imported or not | `pytest tests` under `coverage run` (project pytest configuration, no cache plugin), Python subprocesses measured (`patch = subprocess`) | radon 6.0.1 cyclomatic per function/method; nested functions scored separately; lambdas and comprehensions count toward their enclosing function | coverage.py 7.17.2 branch arcs per function (`branch-arcs`: the arcs whose source line lies in the function's own code region, as coverage.py's function report assigns them); fallback `function-hit-fallback` (no branch arcs: v = 1 if any own body statement ran, else 0); a function whose body starts on its `def` line is `unmeasured-same-line`, scored with v = 0 |

The collector (`python -m tools.crap collect|report`) writes its own coverage configuration with branch measurement
and empty `exclude_lines`/`partial_branches`, so pragmas exclude nothing; it refuses any other coverage.py or radon
version. A measurement is invalid (exit 1) when the test run fails, collects no tests, or every test is skipped;
coverage records no branch data; inputs (`src/curia_mcp`, `tests`, `pyproject.toml`, `uv.lock`, `.python-version`)
change during collection; radon's functions and coverage.py's regions do not match one to one (for example a class
defined inside a function, which radon cannot score); or the output path is unsafe or not new. Exit 2 is a valid
measurement with a function at or above 30. Make reports either as its own failure (`Error 1` or `Error 2` in its
message); call `.venv/bin/python -m tools.crap` directly when the distinction matters.

Each collection (default `ARTIFACT_DIR/crap/measurement-<UTC time>-<random>`, or `OUTPUT=<new dir>` inside
`ARTIFACT_DIR/crap`) holds `manifest.json` (status, outcome, profile, tool versions, git revision and dirty state,
input and artifact hashes), `tests.log`, `tests.xml`, `coverage/` (configuration and data), `report.json` and
`functions.csv`. `make quality-crap-report RUN=<collection>` revalidates the collection against the unchanged
checkout and tool versions, then regenerates the reports.

## Verification skill

The project verification skill will be `skills/verify-curia-mcp/SKILL.md`, with its maintained feature map in
`skills/verify-curia-mcp/features/`. It does not exist yet: Coding creates it with the devproc
`create-verification-skill` skill (or maintains it with `maintain-verification-skill` once it exists) when the
package first has behaviour to drive, and completes it with the live check. Expected outcomes come from the approved
requirements, not from the implementation. Run evidence goes to `ARTIFACT_DIR/verification/`, never the repository.
The skill grants no deployment, installation or production authority.

## Validate claims; never present inference as fact

Before stating anything as true, verify it. Treat broad or absolute summaries such as "nothing else changed" as claims
too: reconcile them with every observed side effect before reporting them. If a claim cannot be verified, label it
unverified and say what would settle it. Do not round an assumption up to a fact, and do not let a plausible-sounding
recollection stand in for a source.

### Order of authority

1. **This repository's code and configuration**: the authority for how this package behaves. Read it; don't recall
   it.
2. **The vendor's own documentation**, fetched at the time of the claim, for anything external (Claude Code, Codex,
   the MCP SDK, uv, PyPI). Primary documentation beats blog posts, and both beat memory.
3. **Nothing else.** No inference from adjacent facts, no "it's probably".

### Verify, specifically, before asserting

- Third-party tools and frameworks: footprints, limits, capabilities, licences
- API and configuration surfaces: parameter names, configuration keys, CLI flags, hook event names and fields
- Whether a feature exists **in the version actually pinned here**
- Anything numeric: sizes, latencies, timeouts, quotas

### Surface your own unverified claims

When something said earlier in a session turns out to rest on assumption, say which claim, correct it, and move on.
Do not defend an inference once it is identified as one.
