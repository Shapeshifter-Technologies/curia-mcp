# Check the mapping file

A user maps agent tool calls to Curia business actions in `<state-dir>/hook-map.toml` and runs
`curia-mcp hook check` after every edit. The command reports the number of rules, or each error with its rule and the
file path; an absent file is reported as "every tool call is unmapped".

## Sub-features

- `check-ok` a valid file prints `hook-map.toml OK: <n> rules`, exit 0.
- `check-errors` an invalid file prints each error prefixed by the file path, exit 1.
- `check-absent` no file prints that every call is unmapped, exit 0.
- `check-example` the shipped `examples/hook-map.toml` validates.

## How to get to it (user POV)

- `uvx curia-mcp hook check --state-dir <state-dir>` in a terminal.

## Driving it with the shell

Preconditions:

- The baseline of `README.md`. No Curia is needed: the check never contacts Curia.

- **Example.** Copy `examples/hook-map.toml` into a new `$VS/state-map` and run
  `uvx curia-mcp@$VERSION hook check --state-dir "$VS/state-map"`. Stdout `hook-map.toml OK: 3 rules`, exit 0.
- **Errors.** Write `version = 2` plus a rule without `action` into `$VS/state-bad/hook-map.toml` and run the check
  on `$VS/state-bad`. Exit 1; each stdout line starts with the file's path; one says `version must be 1 (found 2)`,
  one names the rule and the missing `action`.
- **Absent.** Run the check on a new empty `$VS/state-empty`. Exit 0; stdout says the file was not found and every
  tool call is unmapped.

## Gotchas

- TOML needs backslashes doubled inside basic strings (`"\\b"`); a single one is an invalid escape and fails the
  check.
- The check validates the file only; whether an action is registered is Curia's answer at call time
  (`MAPPING_REQUIRED`).
