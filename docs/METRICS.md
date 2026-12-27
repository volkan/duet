# Central metrics

Run `duet --stats` to compare runs on this computer. Duet keeps local
records even after you delete a run folder. It uploads nothing.

## Storage and controls

Duet excludes [debates](USAGE.md#debate-a-decision) from collection and refresh.
This keeps decision votes out of code review results.

For other runs, Duet saves one snapshot at `~/.duet/metrics/runs/<UUID>.json`.
Run files stay under `--runs-dir`. The index at `~/.duet/runs` helps
`--list` and `--status` find them.

| Goal | Setting |
|---|---|
| Turn off collection for one run | `--no-metrics` |
| Turn it off in YAML or JSON | `metrics_enabled: false` |
| Override config and saved settings | `DUET_METRICS=0` |
| Mark a trial | `--metrics-kind test` or `metrics_kind: test` |

Collection defaults to `live`. Dry runs always use `dry_run`.
Turning collection off keeps old records. Deleting the metrics directory
removes them.

Duet replaces snapshots atomically. A per-ID lock keeps a refresh
from replacing newer data. If a write fails, Duet warns and continues.
You can [refresh](#reporting-and-refresh) later.

Snapshots omit tasks, paths, folder and repository names, prompts, and replies.
They also omit commands, errors, session IDs, and credentials. A locally
salted ID can group runs on this machine. It cannot prove they share
a repository. Custom model names can still identify a user.

## Snapshot contract

Each JSON file uses `schema_version: 1` and `kind: "duet.metrics.run"`.

| Field | Meaning |
|---|---|
| `id` | UUID snapshot identifier |
| `source` | `recorded` for a new snapshot or current-state recovery, `legacy` for an explicit refresh import |
| `run_kind` | `live`, `test`, `dry_run`, or `unknown` |
| `duet_version` | Duet version when known |
| `phase`, `finished_reason` | Curated lifecycle outcome; missing values remain unknown |
| `agents` | Safe profile for each slot: backend, built-in/custom role, requested model, bounded CLI version, reasoning requested/effective/backend value and transport, fast-mode, subagent policy, and whether unrecorded extra arguments were present |
| `max_turns`, `per_turn_timeout` | Configured run budget when known |
| `wall_elapsed_s` | End-to-end elapsed time when available |
| `turns` | Numeric timing/byte fields and safe outcome labels for each turn |
| `verification` | Verification attempts, passes, and failures |

### Timing and usage

Each turn can record `agent_elapsed_s`, `verify_elapsed_s`,
`system_prompt_bytes`, `partner_message_bytes`, `raw_output_bytes`,
`delivered_output_bytes`, and `handoff_bytes`. Duet counts its input
strings before the backend adds its own text. It never converts bytes
to tokens or estimates prices.

Providers can report `model_reported` or a bounded `models_reported` list,
`usage`, `usage_scope`, and `cost_usd`. Only `invocation` values count
toward token and cost totals. A missing counter in any entry makes
that total unknown. Some providers include `usage.reasoning_tokens`
in other counts. Adding them again can count the same tokens twice.

| Backend | What Duet can record |
|---|---|
| Claude, Gemini, OpenCode | Usage from `modelUsage`, `stats.models`, and `step_finish` respectively |
| Antigravity | Initial model ID when present. Cumulative tokens have `usage_scope: session` and stay out of totals. |
| Codex, Copilot | Model settings, effort, time, and bytes. Usage and cost stay unknown. |
| ZCode | Requested effort via `config_file`. Check native events for the actual selection. |

### Prompt and model settings

`prompt_transport` records `combined_argv`, `combined_stdin`,
`system_flag_and_message`, or `system_file_and_message`.
Claude uses the last two and reads the message from standard input.
Synthetic or older turns can lack this field. Older profiles can
record it once per run.

Without an explicit OpenCode v2 model, `reasoning_backend_value` stays
unknown. The transport is `prompt` for high, xhigh, and max,
or `native_default` for minimal, low, and medium. If Duet cannot
identify the OpenCode version, the transport stays unknown.

`subagent_policy: "disabled"` records the [launch policy](SUBAGENTS.md).
It does not count actual child agents. Reports group older profiles
with unknown policies separately.

## Reporting and refresh

| Command | Result |
|---|---|
| `duet --stats` | Human summary of local snapshots |
| `duet --stats --json` | `kind: "duet.metrics.report"` with counts, outcomes, checks, timing coverage, agent groups, and pairs |
| `duet --stats --refresh` | Import old `state.json` files from default roots and the home index, then report |
| `duet --stats --refresh PATH` | Scan one runs directory |

Refresh runs no saved commands and leaves source runs intact.
It skips duplicates and counts repairs to missing or stale snapshots
as imports. It cannot recover deleted files. Invalid dates and
missing versions, budgets, or run types stay unknown.

Duet counts duplicates and files it cannot read or that exceed size limits.
It also skips unknown schemas and invalid numbers.

Timing medians
stay finite. If total cost overflows, JSON shows `null` and the
summary shows `unknown (overflow)`. Coverage still counts the values.

## Reading comparisons responsibly

Default comparisons use complete live runs. Duet counts legacy imports,
tests, dry runs, and unknown types separately.

Groups account for versions, agents, models, effort, roles, policy, and pairs.
They also distinguish fresh and resumed sessions, turn types, usage scope,
and time and turn limits.

Read coverage before comparing numbers. Missing values are unknown.
Effective effort describes what Duet intended to send. Extra arguments
or provider settings can change it.

Only a provider report can confirm
the model. Agreement cannot prove correctness or rank vendors.

[Optional feedback](FINDINGS.md#record-an-optional-human-outcome)
records the latest decision and usefulness labels per run.
See `feedback` in JSON for counts by run type and skipped files.
The summary shows live responses. Volunteers' answers cannot tell
you how often all users succeed.
