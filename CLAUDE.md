# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

After each change, follow the repository's [duet-maintenance skill](.agents/skills/duet-maintenance/SKILL.md).

## What this project is

**duet** is a single-file Python harness (`duet.py`, stdlib-only, Python 3.9+) that runs two CLI agents — `claude` and `codex` by default, with `gemini`, `copilot`, `opencode`, `agy`, and read-only `zcode` available as additional backends and same-backend pairings supported — in alternating turns until both agents approve the same candidate revision in back-to-back turns, hit `--turns`, time out, or get Ctrl-C'd. With `--on-turn-timeout continue` (the review recipe's default; plain runs default to `stop`) a single loop-turn timeout is not terminal: the timeout block — plus the worktree handoff/diff when the timed-out agent ran in a worktree — becomes that agent's reply and the partner takes the next turn, while two consecutive timeouts, a final-turn timeout, or a Ctrl-C during the timed-out turn still end the run with `reason=timeout` (`_timeout_may_continue` is the pre-call eligibility that also keeps an eligible timeout out of the persisted `finished_reason`; `_continue_after_timeout` re-checks the stop flag after the call so SIGINT beats continuation; seed extraction and forced turns are always terminal on timeout). A timed-out or errored turn does **not** mark the agent as seen — `seen_first_turn` flips only on a successful call, so a retry runs under first-turn rules and the same-cwd codex guards re-validate it. Each agent keeps its own conversation memory across turns: Claude via `--resume <session_id>` parsed from its JSON-wrapped output; Codex via `codex exec resume <uuid>` (UUID parsed out of Codex's stderr by `_parse_codex_session_id`) with a `codex exec resume --last` cwd-keyed fallback for builds that don't print one or for legacy continued runs; Gemini via JSON `session_id` from `gemini -p ... --output-format json` and `gemini --resume <session_id>`; Copilot via JSONL `sessionId` from `copilot -p ... --output-format json` and `copilot --resume=<sessionId>`; OpenCode via the top-level `sessionID` in the JSONL event stream from `opencode run --format json` and `opencode run -s <sessionID>` (the id is stable across turns, so resume is always id-keyed, never cwd-keyed).

The single-file shape is a hard constraint. PyYAML is the one optional import, gated behind `--config foo.yaml`; the smoke test uses JSON configs to stay stdlib-only. `README.md` has the user-facing pitch; `docs/USAGE.md` is the full flag reference; this file is for someone modifying `duet.py`.

Packaging shims sit beside the file without changing its shape:
`duet.__version__` is the canonical runtime version and `pyproject.toml` derives
`duet-cli` from it (console script `duet = "duet:main"`, flat module `duet`,
optional `[yaml]` extra, zero runtime dependencies). Both marketplaces point
at one narrowed plugin root, `plugins/duet/`, with Claude and Codex manifests
and the shared `skills/duet/SKILL.md`. The `skills` installer distributes that
same skill through `~/.agents/skills`, with host-specific links where needed.
OpenCode and ZCode can load it natively. Their optional command wrappers live
under `plugins/duet/integrations/opencode/` and `plugins/duet/integrations/zcode/`.
Keep workflow logic in the shared skill. All hosts launch the PATH-installed CLI with
`--run-info-file`, validate schema 1, and poll `duet --status <run_dir> --json`.
Keep both native manifest versions in lockstep with `duet.__version__`.
[Installation and upgrades](docs/INSTALLATION.md) documents the shared and
native routes.

`plugins/duet-chatgpt/` contains the separate ChatGPT conversation skill.
It supports Debate, Brainstorm, Challenge and Decision. Native peers are optional.
`scripts/package_chatgpt_plugin.py` validates and builds the private and public
ZIPs. Their version is independent of `duet.__version__`. The public build adds
the listing, icon, MCP connection and connected instructions from
`packaging/duet-chatgpt/`. The legacy control and summary helpers stay in
source for earlier runs. Neither helper belongs in the conversation ZIPs.
See [ChatGPT installation and validation](docs/CHATGPT_PLUGIN.md).

The [Worker](workers/duet-mcp/README.md) serves two discussion tools, a
scenario card and two legacy run tools. Its build embeds the four HTML
pages from `site/`. Keep page text in sync with `docs/publication/duet-chatgpt/`.
Verify deployed URLs separately from the local files.

## Common commands

```bash
make install            # symlink duet.py → ~/.local/bin/duet (PREFIX= to override)
make ci                 # fast local gate including skill security, unit tests and smoke tests
make test               # skill security scan, unit tests and scripts/smoke.sh
make unit-test          # only the stdlib unittest suite under tests/
make smoke-test         # only scripts/smoke.sh dry-run cases
make complexity         # cyclomatic-complexity/length gate (scripts/check_complexity.py)
make reasoning-check    # reasoning-effort translation check (scripts/check_reasoning_levels.py)
make distribution-check # validate pyproject/plugin manifests and source metadata
make skill-security-check # scan repository skills after every change
make package-check      # build sdist/wheel and validate packaged metadata
make plugin-check       # validate the Claude Code plugin manifest with claude
make chatgpt-plugin-check # validate the separate portable ChatGPT-native plugin
make chatgpt-plugin     # build and inspect its private ZIP in dist/
make chatgpt-plugin-public # build and inspect the public upload ZIP in dist/openai/
make loop-test          # real E2E loop suite (default Claude/Codex; any backend via --lead-backend/--partner-backend); slow, writes runs/test-loop/
make build              # sdist+wheel into dist/ (needs: python3 -m pip install build)
make uninstall

./duet.py --dry-run --task "x" --cwd /tmp        # quickest end-to-end smoke
./duet.py --recipe review                         # Claude review + Codex coder
./duet.py --recipe codex-review                   # Codex reviewer first + Codex coder
./duet.py --config examples/hello.yaml           # 2-turn real run, no edits to disk
./duet.py --status runs/<id>/ --json             # stable machine-readable health probe
./duet.py --continue runs/<id>/ --task "next"    # fresh run from saved state/session ids
```

Six merge gates, in order of granularity. `.github/workflows/ci.yml` runs the runtime checks on every PR (unit + reasoning + smoke on Python 3.9/3.11/3.13), plus source/package metadata validation, Claude Code plugin validation, and complexity once. The source metadata validation covers both native manifests, the shared skill, and the OpenCode command wrapper. `make ci` runs the fast local subset that does not install external CLIs or build frontends. All jobs are advisory until marked **required** in branch protection; see `.github/BRANCH_PROTECTION.md` (admins can still force-merge). `.github/workflows/real-loop-canary.yml` runs the bounded S1 scenario weekly and on demand with the latest v2 CLI from the official `@opencode/cli` package and `opencode/big-pickle`, then retains its run artifacts for 14 days. Install the CLI with the [official instructions](https://opencode.ai/docs/). The model may be available without credentials, depending on OpenCode's current access. This canary is an upstream-health signal, not a PR trigger or required check. `.github/workflows/release.yml` detects when `duet.__version__` changed on `main` and no matching tag exists, then runs gate → build → OIDC PyPI publish → GitHub Release. `.github/workflows/bump-version.yml` bumps `duet.py` plus both plugin manifests and opens the release PR.

1. `tests/` (run via `make unit-test`) — stdlib `unittest` only. Outside `make`, always prefix `DUET_METRICS=0` (one class: `DUET_METRICS=0 python3 -m unittest tests.test_duet.TestReasoningHelpers`); without it the suite writes metrics snapshots and home-index symlinks into your real `~/.duet/`. `test_duet.py` covers pure helpers; `test_zcode_backend.py` covers the native ZCode backend and its launch check; `test_control_plane.py` covers the recipe, run-info/status schemas, deferred kickoff, strict worktree failure, and secret exclusion; `test_stop_control_plane.py` covers `--stop`; `test_no_subagents.py` covers delegation controls; `test_metrics_*.py` and `test_backend_metrics.py` cover central metrics; `test_finding_*.py` and `test_feedback_concurrency.py` cover findings and feedback. Add tests in the same commit as contract changes.
2. `scripts/smoke.sh` (run via `make smoke-test` or as part of `make test`) — the integration net. Each `expect` line is a self-contained `--dry-run` invocation; to run a single case, copy its command out of the script and execute it directly. Smoke compares exit codes, so anything that changes `print_run_status`, the argparse error paths, or `resolve_seed_inputs` will surface there first. The smoke also asserts on side-effects (`<TMPD>/.duet/runs` created, `state.json` contains `duet_pid`, etc.) — read the bottom half of `smoke.sh` before touching foreign-cwd or status logic.
3. `scripts/check_reasoning_levels.py` (run via `make reasoning-check`) — monkey-patches `_run` and asserts each reasoning level emits the right backend cmd; the executable half of invariant 1 below.
4. `scripts/check_distribution_metadata.py` validates source/plugin/artifact metadata; `scripts/check_installed_wheel.py` installs the wheel into a temp venv and checks runtime version plus run-info/status JSON. `scripts/check_sdist_tests.py` extracts the built sdist and runs its full unit suite outside the checkout. `MANIFEST.in` includes the scripts and native plugin resources imported by those tests. `make package-check` runs all three checks after building.
5. `claude plugin validate .` and `claude plugin validate plugins/duet` (run via `make plugin-check`) — validates the Claude Code plugin with the real Claude Code CLI. CI installs the pinned CLI before running this job.
6. `scripts/check_complexity.py` (run via `make complexity`) — stdlib AST cyclomatic-complexity/length gate (budget: CC ≤ 25, length ≤ 160). duet is single-file, so the only defense against sprawl is keeping individual functions small; this fails CI if any function exceeds budget. Before adding branches to a function, run `python3 scripts/check_complexity.py --top 10` to see headroom — several functions (e.g. `build_continue_config`) sit at or near CC 25, so one inline `if` can trip the gate.

`make ci` also runs `skill-security-check` and `chatgpt-plugin-check`. The distribution
job runs the same skill security check on pull requests. The unit suite includes
legacy control tests. The distribution job builds both ChatGPT ZIPs. The plugin
job builds the Worker and runs its Node tests. Local checks do not replace
desktop and mobile tests in ChatGPT.

## Required GitHub workflow for agents

The default branch is `main`; do not use `master` in commands, docs, PR bases,
or automation. Do not commit or push feature work directly to `main`. Create a
topic branch, run the relevant local gates, open a PR, wait for all six required
checks, and merge through GitHub. The detailed branch and merge checklist lives
in `docs/AGENT_WORKFLOW.md`.

## Testing discipline (do not ship broken code)

**Broken code must never reach `main` or PyPI. Run tests proportional to what a
change touches — and always against this repo's code, never an installed copy.**

1. **Minimum, every change:** `make ci` must be green. It includes the skill scan, unit tests,
   reasoning, smoke, complexity, distribution and ChatGPT plugin checks.
2. **Risk-scaled:** anything that affects the live loop — a backend adapter /
   `call_*` helper, session-resume, convergence detection, worktree, or the
   force prompt — also needs a **real `make loop-test` for the affected
   backend(s)**. The loop-test is multi-backend: `--lead-backend` /
   `--partner-backend` / `--lead-model` / `--partner-model` retarget the
   scenarios at any backend, and the OpenCode model pairing
   (`--lead-backend opencode --partner-backend opencode --lead-model
   opencode/big-pickle …`) can give a real loop without model credentials when
   OpenCode makes that model available without credentials. Use v2 when testing
   free-model access; install it with the [official instructions](https://opencode.ai/docs/).
   Do not silently skip a real-loop check for a backend change. Packaging/plugin
   changes additionally need `make package-check` (+ `make plugin-check`).
3. **Always test the repo code, via the root path.** Every test harness must
   invoke duet through the repo-root `duet.py` resolved from the harness's own
   file location — never a cwd-relative path and never a bare `duet` that could
   resolve to a pipx/PATH install. The Python harnesses use
   `Path(__file__).resolve().parent.parent / "duet.py"`; `scripts/smoke.sh`
   anchors `DUET` to `${BASH_SOURCE[0]}/../duet.py`; `scripts/duet_loop_e2e.py`
   defaults `--duet` to `REPO_ROOT/duet.py`. Do not regress any of these to a
   PATH lookup. (The `/duet` plugin recipes deliberately shell out to the PATH
   `duet` — that is the *product* for end users, not a test path; when
   exercising the plugins locally, `make install` so PATH `duet` is the repo
   symlink.)
4. **No silent skips.** If you genuinely cannot run a relevant real loop (no
   auth for that backend), say so in the PR. Use the OpenCode model loop only
   when OpenCode currently offers that model without credentials, and run the
   dry-run matrix. Do not silently skip the real loop and call the change verified.

The full how-to and the per-change matrix live in `docs/USAGE.md`
("Which tests to run for a change").

## Architecture you'll need to read multiple files to grasp

### Decision debates

A debate keeps two agents in `DuetConfig`. The optional auditor gets a fresh session
after both peers approve. Keep all slots read-only, with separate working directories.
The revision covers the frozen task and all proposal fields. Never count an edit as a vote.
Use the [decision limits](docs/USAGE.md#limits-and-results) and test with `tests/test_debate.py`.

### Two state objects

- **`Agent`** (dataclass) — `backend` (`claude`|`codex`|`gemini`|`copilot`|`opencode`|`agy`|`zcode`), `role` (`planner`|`coder`|`reviewer`|`triage-reviewer`|custom), `session_id` (mutated across turns), `cwd_override` (worktree or private debate directory), `reasoning_effort` (per-agent override of cfg-level reasoning), `extra_args`, `role_prompt`, `read_only` (narrows this agent below the run's sandbox and permission mode).
- **`DuetConfig`** (dataclass) — exactly 2 agents plus orchestration knobs (turns, sentinel, sandbox, permission_mode, deferred `task_from_cmd`, strict worktree settings, run-info path, add_dirs, reasoning).

`run_duet()` is the loop. `_prepare_run` owns allocation, initial phase state, atomic run-info publication, the ZCode launch check, worktree setup, and deferred kickoff before handing control to it. `_execute_turn`, `_derive_seed_or_failure`, `_dry_run_recap_state`, and `ask_force` own later phases; every payload still comes from `_build_run_state`. `build_run_status` builds the secret-minimized status schema and both human/JSON renderers consume it. `main()` delegates validation/config construction to named helpers. Keep this decomposition: the complexity gate fails when branch-heavy setup/status logic is inlined into `run_duet` or `main`.

`run_duet` and `ask_force` use `_handoff_message` for automatic and human-requested turns.
The opener receives the selected seed. When it comes from a command, label its stdout
as task data for the opener and for the other fresh peer. A fresh `--task-from-cmd`
run also records the labeled command-output block in the initial `transcript.md` seed
entry, while `state["task"]` keeps the raw output. On continuation, distinguish
appended command output from a user's `--task` or `--kickoff` instruction.
A later speaker gets the original brief with the latest
handoff on its first fresh turn. `seen_first_turn` covers resumed sessions and successful turns.
`_original_brief` excludes continuation prompts and messages extracted from a previous session.

### Read-only agents

`Agent.read_only` only narrows rights. The `_call_*_backend` functions derive
the limit on every call and never change `cfg`: Claude gets
`_restricted_permission_mode` plus `CLAUDE_EDIT_TOOLS` in
`_delegation_safe_extra_args`, Codex the `read-only` sandbox on fresh and
resumed turns. ZCode is always read-only. Antigravity uses
`_agy_agent_plan` in validation and in dispatch; both must agree, or
`--continue` rejects the saved receipt. `_validate_read_only` runs in
`validate_config`, so config files, `state.json`, and resume moves fail before a
run starts. It rejects a non-boolean value, the role `coder`, a backend outside
`READ_ONLY_BACKENDS`, and `extra_args` in `_READ_ONLY_CONFLICT_FLAGS` or `-c`
overrides in `_READ_ONLY_CONFLICT_CODEX_KEYS`. `agent_state` stores the field only when it is true,
and `_agents_from_state` restores the raw value so that validation sees it. The
field narrows rights, so it needs no `--trust-state`; keep it out of the status
schema and central metrics. Dry-run turn lines show ` read-only`, which smoke
checks.

### No native subagent delegation

All adapter calls enforce the controls documented in `docs/SUBAGENTS.md`.
`_delegation_safe_extra_args` merges tool exclusions without discarding user
denials; Codex adds its disable overrides after extras on every resume path,
including the Guardian feature gate. Native feature resolution is tested;
app-specific automatic-review events have not been exercised.
`_agent_environment` supplies child-only environment overlays for Claude,
OpenCode, and Gemini, and `_run` never mutates `os.environ`. Gemini copies
existing system settings into a private temporary directory, preserves the
original system-defaults path even with symlinked settings, and cleans up even
on failure. Configuration
parsing preserves JSONC comments and OpenCode trailing commas without changing
quoted strings. `_check_opencode_subagent_policy` checks native resolved config
before every invocation and refuses managed overrides or unknown depth values;
the quiet probe shares the turn budget and never logs raw config output.
OpenCode passes run options separately from the prompt so the v1 probe sees
the same options when the prompt uses standard input.
Do not remove these controls on retries or continuations.
The default Claude review kickoff must deny delegation tools too. Custom
kickoff/verification shell commands remain explicit caller responsibility.
V2 action checks use case-sensitive whole-value `*` and `?` patterns; all other characters are literal.
They check top-level rules, `agents`/`agent` scopes, and legacy permission maps.
Any matching `allow` or `ask` source fails the check, regardless of later deny rules.

`subagent_policy: "disabled"` in state/metrics describes the launch policy,
not an observed child-agent count. Historical missing fields stay unknown.

### Named review recipes and previews

`_apply_recipe_args` fills only omitted flags for `review` and `codex-review`.
Both enable six turns, recap, finding reports, strict partner worktree isolation,
and timeout continuation. The existing `review` recipe keeps its Claude
`/review` kickoff even with explicit non-Claude slot overrides; an explicit
seed suppresses that kickoff. `_apply_recipe_args` only sets a marker. The
builders call `_attach_review_kickoff`, which builds the command from the
final `cfg` (`_build_review_kickoff_command`) and sets the non-persisted
`cfg._kickoff_kind`, but only when no task, kickoff, or custom command exists.
The command asks for `--output-format json` and requests
`_restricted_permission_mode(cfg.permission_mode)`: `plan` for a `plan` run,
else `default`, never an edit mode. It also denies `CLAUDE_EDIT_TOOLS`.
`_execute_kickoff` runs it through
`run_review_kickoff`, and `_parse_review_kickoff_output` keeps only `result`
and `parse_claude_tool_denials` counts (envelope cap
`KICKOFF_ENVELOPE_MAX_CHARS`; `TASK_MAX_CHARS` applies to `result`). A success
appends a `review-kickoff` history entry (`turn` 0, `kind` `kickoff`, optional
`tool_denials`) and the denial note joins the seed. A custom `--task-from-cmd`
stays opaque text. Use `_loop_turn_count`, not `len(history)`, for turn numbers
and `turns_used`; it skips `kickoff`, `seed_extract`, and `final_review`
entries. `codex-review` defaults to two Codex sessions and
an ordinary latest-commit task, with no separate kickoff process.
`--resume-codex` alone selects the partner session without suppressing either
recipe's default seed. `_recipe_start_speaker` starts the default Codex review
with its lead reviewer, then hands findings to the resumed coder. Combining
`--resume-codex` with an explicit seed, or resuming a Claude lead, preserves
the historical partner-first handoff. Model choices remain optional and stay
with each agent. The Codex plugin uses two read-only reviewers for a
Codex-only review without edits. For a Codex-only review and fix, it selects
`codex-review`. A bare `$duet` retains the `review` recipe.

For `review` only, `_apply_recipe_read_only` sets `read_only` on every `reviewer`
and `triage-reviewer` with a supported backend. Call it after
`apply_resume_overrides`, because a resume flag can change the roles. It prints
one note for a Gemini, Copilot, or OpenCode reviewer, one for a role that is neither
reviewer nor coder when its backend and flags still allow edits, and one when an explicit
`--sandbox` or `--permission-mode` is wider than the reviewer's limit.

CLI `--dry-run` always enables preview on the YAML/JSON config path, including
when the file says `dry_run: false`. It must never execute a configured kickoff,
verification command, or agent. `TestConfigDryRun` guards that boundary.

### Finding reports and feedback

`finding_reports` is enabled by both review recipes and opt-in elsewhere.
`call_agent` appends a literal JSON protocol addendum; successful loop and forced
replies store `finding_updates` in history before publication. Failed replies
and seed/kickoff extraction cannot establish assessments. `parse_finding_updates`,
`build_finding_report`, and `render_finding_report` validate and project local
claim data. `_write_run_state` publishes best-effort atomic `review.md`; the
read-only `--report` command can render it from state without agent calls.
`unresolved_reason` (`single_assessment`, `disputed`, `open`, or `null` for
resolved findings) derives from the same latest-assessment data as the
disposition, and `unresolved_reasons` counts it. `render_finding_report` takes
an optional run directory: `--report` passes the directory it read, `review.md`
its own directory, and `_announce_finding_report` prints the counts plus one
shell-quoted `duet --continue` command with at most five IDs. A known directory
also adds `--runs-dir` set to its parent, because `choose_runs_dir` would
otherwise place the continued run in `./runs`. Without a known
directory the placeholder `<run>` stays; a dry-run (`state["dry_run"]`) passes no
directory and prints no command, and an incomplete ledger gets no command. The
`--continue` kickoff JSON omits `unresolved_reason` so agent-facing text is
unchanged. The announced command never adds `--trust-state`.
`--continue` inherits validated `finding_baseline` events; `--resolve` selects
unresolved IDs with a two-turn default and refuses an incomplete ledger. None
of these helpers changes convergence or promotes agent evidence to executed
checks. Tests live in `test_finding_reports.py` and `test_finding_workflow.py`.

`--feedback` writes the latest explicit human usefulness/decision labels per
run to local `feedback.json`, with an optional curated copy in
`~/.duet/metrics/feedback/`. Environment and saved collection opt-outs keep new
feedback local. Stats aggregate fixed labels by run kind independently of
performance data. Never put claim text, commands, paths, or free-text feedback
in that central store. See `docs/FINDINGS.md` for protocol bounds and contracts.
The live harness accepts `--finding-reports` in `LOOP_TEST_ARGS` to exercise the
addendum against real backend output.

### Three invariants spread across multiple call sites

These break easily if you only update one place.

1. **The reasoning translation layer.** Six duet-abstraction levels (`REASONING_LEVELS = ["minimal","low","medium","high","xhigh","max"]`) → backend-specific maps (`CLAUDE_REASONING_MAP`, `CODEX_REASONING_MAP`, `GEMINI_REASONING_MAP`, `COPILOT_REASONING_MAP`, `OPENCODE_REASONING_MAP`) and prompt-prefix tables → the actual `--effort`/`-c model_reasoning_effort=`/`--variant` emission inside adapter calls. Codex passes every explicit level through unchanged, including `medium` and `max`; selected-model support is Codex's responsibility, so duet never silently substitutes another effort. An omitted reasoning value still uses the selected model's native default. Claude `minimal` maps to `low` (Claude has no `minimal`); Claude `xhigh` and `max` pass through. Copilot `minimal` maps to `none`; Copilot `xhigh` and `max` pass through. OpenCode uses an identity map: v1 emits `run --variant <level>`; v2 joins the level as `-m provider/model#<level>`, where an unknown variant is a model-resolution error, so an unsupported level fails that turn instead of silently running at another effort, and a v2 peer without an explicit model keeps native reasoning. Duet prints a note, and only high/xhigh/max add prompt guidance. Gemini has no documented effort flag, so it emits no backend effort argument; high/xhigh/max only tack a "think hard"/"think very hard"/"ultrathink" prefix onto the prompt (Claude/Gemini/Copilot/OpenCode all reuse `CLAUDE_REASONING_PROMPT_PREFIX`). `scripts/check_reasoning_levels.py` monkey-patches `_run` and asserts each level produces the right cmd; rerun it after touching any of these constants.

   **Reasoning-scaled default timeout.** When no explicit per-turn timeout is given, `derive_default_per_turn_timeout` derives the default from the *per-agent effective* levels (`effective_reasoning(agent, resolved_global)` — an override replaces the global, so a global `max` that every agent overrides to `low` derives 900, not 1800): 900 base, 1200 at `high`, 1800 at `xhigh`/`max`, and emits the one-line stderr note itself. `resolve_default_per_turn_timeout` remains the pure resolver used by its unit tests. Precedence is path-specific and pre-existing: plain CLI — `--timeout` beats the derived default; `--config` — file `per_turn_timeout` beats `--timeout` beats derived (file-wins matches sentinel/sandbox/permission_mode, see `_yaml_per_turn_timeout`); `--continue` — `--timeout` beats state beats derived (`_continue_default_timeout`, which only fires for legacy states missing the key). `codex_fast` deliberately never affects derivation: it only lowers one role's effort, and the single per-run budget must still cover the slowest agent.

   **Codex fast mode override.** `cfg.codex_fast` (CLI `--codex-fast`, YAML `codex_fast: true`) is a Codex-only short-circuit that pins this run's codex turns to `model_reasoning_effort=low` and adds `model_reasoning_summary=concise`, regardless of `cfg.reasoning` or `agent.reasoning_effort`; `--no-codex-fast` explicitly disables a value supplied by YAML/JSON or restored by `--continue`. **Fast mode is role-scoped: it applies only to codex agents whose role is `coder`.** `_call_codex_backend` recomputes `fast = cfg.codex_fast and agent.role == "coder"` per turn, so a `--lead codex:planner --codex-fast` run no longer silently downgrades the planner. Config validation in `main()` warns on stderr and clears `cfg.codex_fast` when no codex:coder agent exists; it prints a softer note when fast is partial (some codex agents are coders, some aren't). The override happens inside `call_codex` (`effective = "low" if fast else reasoning`) so claude turns are unaffected — `--reasoning high --codex-fast` with the default `claude:planner + codex:coder` is the canonical "deep planner, fast coder" combo. If a user really wants fast on a non-coder codex role, they can set per-agent `reasoning_effort: low` in YAML — that's the documented escape hatch. Do not use Codex `minimal` here unless the default Codex tool set changes; real tool-enabled runs currently reject `minimal` effort. Dry-run output tags codex turns with ` fast` so smoke can grep for it; if you change the tag string, update `scripts/smoke.sh`'s `expect_stdout "codex-fast …"` lines.

2. **The launch/status/stop control plane.** `_prepare_run` must write initial state (`kickoff_pending` when applicable) before executing `task_from_cmd`, then atomically publish `--run-info-file` without overwriting. Raw task commands never enter state/run-info; the in-memory `_kickoff_kind` marker is not the command and is never written. `state.json["duet_pid"]`, `state.json["duet_process_start"]`, transient `turn-*.pid`, stderr logs, and the saved `phase` feed control operations. JSON status is schema 1 and curated: never add task/kickoff/verify commands, credentials, `extra_args`, or raw errors/history. Exit codes are 0 terminal (any reason), 1 running, 2 stuck/crashed, 3 status error. Every state payload must still come from `_build_run_state`; phase writes cover kickoff pending/running, turn running, between turns, awaiting force, and finished. `--stop` must validate the exact supervisor PID and saved process-start identity twice before signaling only that PID. It must fail closed for terminal, invalid, stale, PID 1, reused, foreign, unprovable, and ambiguous bare-ID targets. A stop at `awaiting_force` can remain blocked in TTY input; after input returns, `ask_force` must preserve `force_stop`.

   The schema exposes the sanitized top-level `per_turn_timeout`; an active turn also exposes `budget_seconds` and zero-clamped `remaining_seconds`. `last_completed_turn.finished_reason` exposes that turn's sanitized outcome, while top-level `last_timeout` retains the most recent timeout even after a later partner turn completes, so absorbed timeouts remain observable without exposing raw history. `_positive_int_or_none` must coerce the untrusted saved value before either publication or arithmetic, so strings, booleans, zero, and negative values become `null` without breaking the status exit-code contract.

   Each sanitized turn and the top-level snapshot also expose `tool_denials`: an integer total, or `null` when no turn recorded the field. `tool_denial_total` accepts only a map of string names to non-bool integers in `0..TOOL_DENIAL_MAX_COUNT` (10**9); any other saved value makes that turn unknown, so an edited `state.json` cannot inject names or commands. The 10**9 bound keeps the sum of loadable counts below Python 3.11+'s integer-to-text limit. Status publishes totals only, never tool names. The total includes a `review-kickoff` entry; seed extraction records none.

   Status artifact paths are absolute in new state files; the reader also re-anchors legacy relative paths from the resolved run directory, not `state["cwd"]` (an explicit invocation-relative `--runs-dir` may live elsewhere). Duet PID recognition must handle both `python .../duet.py` source launches and `python .../bin/duet` wheel console scripts. When a sandbox permits signal-0 liveness but blocks command-line inspection, `_is_duet_process` accepts the live PID except PID 1; otherwise installed/sandboxed runs are falsely reported dead between turns or at `force>`.

3. **Codex's flag-set bifurcation and same-cwd isolation.** `codex exec` accepts `--sandbox` and `--cd`; both `codex exec resume <uuid>` and `codex exec resume --last` reject them with "unexpected argument". `call_codex` sends those flags only on a fresh exec; every resume reasserts the selected sandbox with the supported `-c sandbox_mode="<policy>"` override and gets its cwd from `subprocess.Popen(cwd=...)`. Resume picks `resume <uuid>` when `agent.session_id` matches `_CODEX_UUID_RE`, else falls back to `resume --last`. After every Codex turn, `_parse_codex_session_id(err)` takes the first line-start `session id: <uuid>` match (anchored and case-insensitive), then `_resolve_codex_session_pin` preserves an established UUID if stderr reports a different id, keeps the current pin when no id was parsed, or upgrades the legacy `"codex-current"` marker when a real UUID appears. `call_codex` uses `"codex-current"` only when neither source provides a pin. For `codex`/`codex` peers sharing one effective cwd, `run_duet` must fail immediately if either peer's first turn does not produce a UUID, or before any peer with a non-UUID session marker would resume; otherwise `--last` can hijack the other peer's most recent session. Both guard failures finalize `state.json` with `setup_error`. A refused completed reply remains in the transcript with its error and stderr log. Duet discards its cwd-keyed session marker and excludes the reply from review findings and approvals. Different effective cwds (for example via `--worktree`) are allowed to use the fallback. Modern Codex's clap parser also requires options *before* the positional prompt — adding any flag after `full_prompt` is a silent regression that surfaces as a confusing rc=2.

### Convergence and candidate revisions

`convergence_proposed()` does a line-by-line scan tracking whether it's inside a markdown code fence (` ``` ` or `~~~`, length-matched closing). The sentinel only counts on its own line *outside* a fence, and the same reply must include an `LGTM rationale:` / `Rationale:` outside a fence. Inline and fenced examples are ignored. Preserve the line-by-line fence scan.

The loop accepts consecutive approvals only when different peers approve the
same candidate revision. The candidate scope comes from `effective_verify_cwd`.
Compute the SHA-256 fingerprint before verification and confirm it after a
successful check. A valid approval on a different revision starts a new pair.
A failed check or ordinary reply clears the pending approval. If the
fingerprint changes or is unavailable, keep the command result and record
that Duet ignored the approval. Store accepted
fingerprints in `state.json` as `history[].approval_revision`. Keep public
status schema 1. Forced turns use the same pair rule. Before recording either
converged result, recheck the candidate after the final handoff and any `force>` input.
Report `revision_changed` if the fingerprint differs or is unavailable. Start `--continue` with a fresh pair. Dry runs
simulate convergence. See [stop conditions](docs/USAGE.md#stop-conditions-and-force-prompt).

`_approval_revision` returns a `_RevisionResult`: the digest, a one-line
problem when hashing failed, and per-path content digests. The problem text
names the relative path and the cause (`_revision_problem`). It decodes paths
with `backslashreplace`, never `os.fsdecode`, because a lone surrogate would
make the UTF-8 encode of the reply raise. It is capped at
`ERROR_SUMMARY_MAX_CHARS`. The notes (`_check_convergence_proposal`,
`_unconfirmed_revision_note`, `_confirm_final_revision`) go only into the reply,
the transcript, and the next prompt, never into state, status, or metrics.
After verification, `_changed_candidate_paths` lists up to five changed paths
from the per-path digests. The rule stays that the verifier must leave the
candidate unchanged; there is no flag to relax it.

The scan uses the candidate checkout's index. In Git it frames directory entries
for gitlinks (index mode `160000`) and untracked embedded repositories.
If a merge conflict also lists tracked descendants of a gitlink, include the paths from both indexes.
A directory replacing a deleted regular file contributes only its selected children.
In a filesystem walk, each directory contributes a frame. When the candidate directory itself is Git-ignored,
`_candidate_root_ignored` (`git check-ignore -q --no-index -- .`) makes Duet
walk it like a non-Git directory. Do not use the index form: it reports the
directory of a force-added tracked file as not ignored. The repository top level
always uses Git's listing, because a root `*` rule does not make the top level
ignored. An unreadable directory stays fail-closed. The note carries Git's
warning and the remedy (make it readable or ignore the directory in Git).
`_allocate_run_dir` writes no generated runs `.gitignore` when the candidate
lies inside the runs directory, because its `*` would hide the candidate.
`CONVERGENCE_INSTRUCTION` tells agents that an approval covers the files as they
are at the end of the turn.

Convergence is pair agreement, not an independent review. `CONVERGENCE_INSTRUCTION` asks for named checks that either agent ran, with who ran it, command, and result, and `REVIEW_EVIDENCE_CRITERIA` is the one shared evidence text for loop reviewers, triage reviewers, and the recipe kickoff; change it in one place. Each context adds its own missing-check sentence, and `REVIEWER_EVIDENCE_INSTRUCTION` is the loop-reviewer composition. After a non-dry `converged`/`converged_after_force` finish, `_print_run_end_notes` prints the "not an independent review" note; after any non-dry finish it also prints a nonzero run denial total. The tool-denial note (`_append_tool_denial_note`) is appended after `convergence_proposed` runs on the raw reply, at the same point as the worktree hand-off; it never changes convergence or the verify gate.

### Subprocess plumbing (`_run`)

`subprocess.Popen` uses `start_new_session=True` to give each child its own
process group. One selector feeds stdin, drains both output pipes, and writes
the stderr log. A separate watcher enforces the child deadline even during a
slow log write. The watcher polls and reaps registered turn children.
It holds the process registry lock while it polls or signals a group.
The supervisor joins the watcher and unregisters the child before its final wait.
The live mirror uses an independent nonblocking terminal descriptor.
A full terminal can skip live output. Capture and the log keep those bytes.
Quiet heartbeats stop when the child exits. Duet waits up to 250 ms for
output from inherited writers. When that window ends, Duet samples both
pipes and captures the queued bytes before closing the pipes and stderr log.
Duet writes the PID file atomically at startup and removes it on return.
`_terminate_active_processes(SIGKILL)` signals tracked child process groups on
the second Ctrl-C. Immediate stop signals only the validated supervisor, whose
handler terminates its tracked child groups and records `force_stop`.

Failed-turn transcript blocks must go through `format_agent_error_for_transcript`: it keeps a bounded head/tail excerpt (`AGENT_ERROR_TRANSCRIPT_MAX_CHARS`) and points at the per-turn stderr log, which contains the captured process output. Do not inline an unbounded `str(exc)` into `transcript.md`. The same rule applies to every **persisted** error: `history[].error` (loop, forced, and seed-extract turns) goes through `_bounded_agent_error_excerpt`, and the first-line summaries in `_launch_failure_state`/kickoff go through `_error_summary` (`ERROR_SUMMARY_MAX_CHARS`) — a raw xhigh-codex stderr dump once ballooned `state.json` to 437KB. Adapter exit errors are built by `_agent_exit_error`, which appends a bounded stdout tail when stderr is blank (`claude -p --resume` has failed with exit 1 and a completely silent stderr); `setup_worktree` failures always carry rc plus bounded tails of both streams, because git's stderr can hold only the "Preparing worktree…" progress line.

`LIVE_STREAM` and `LIVE_PREFIX` are module-level mutable globals. `run_task_from_cmd` swaps `LIVE_PREFIX` to `LIVE_PREFIX_TASK` (`"  $ "`) while running the user's task command and restores it via try/finally — this is the only legitimate write to that global; don't add others.

### `str.replace("{SENTINEL}", ...)`, never `.format(...)`

Role prompts (`ROLE_PROMPTS` and any user-supplied `role_prompt`) frequently contain literal `{...}` (JSON schema examples, jq patterns). `Agent.system_prompt` does `str.replace`, not `.format`, on purpose. If you change this, smoke won't catch it — but any `role_prompt` containing literal `{json: schema}` examples would crash with "unexpected '{' in field name" on the first turn.

### Worktree mode

`--worktree` creates `<runs_dir>/<run_id>/wt/` on a fresh `duet/<run_id>`
branch. The selected agent uses that path through `cwd_override` (partner by
default, lead with `--worktree-for lead`). `--require-worktree` makes missing
paths, non-Git paths, version detection failures, and setup failures durable
`setup_error` outcomes. Ordinary runs retain the warning and same-repo fallback.
Ordinary dry-runs still perform setup and version detection; recap previews skip setup.

After each worktree-agent turn, Duet appends a handoff block and
`git_diff_summary`. The summary includes status, diffstat, a diff capped at
8 KB, and previews of untracked text files. Duet leaves the worktree intact.
The default path survives reboots. Use `--worktree-root /tmp` for temporary storage.

OpenCode v2 peers use `setup_clone` for an independent Git repository at
`~/.duet/worktrees/<cwd-slug>/<run_id>/`. Linked worktrees share repository
identity, which v2 can resolve to the canonical checkout even with external
placement. Independent clones avoid that shared identity. The repository slug
comes from the source checkout root, including when `--cwd` names a subdirectory.
Normalization and truncation can give different roots the same slug.
An explicit `--worktree-root` uses `<PATH>/<run_id>/`; an existing destination fails setup.
`setup_clone` clones the source checkout root at that checkout's `HEAD`, including linked source worktrees.
The selected peer starts at the clone root. The original `cfg.cwd` stays unchanged.

Clone merge hints use `git fetch <clone> <branch> && git merge FETCH_HEAD`.
`worktree_kind` records `clone` or `linked`, or `null` when unknown.
`owned_worktree_path` records the path eligible for a drop hint.
Only clones created during the current invocation receive an `rm -rf` hint.
Continuation never restores clone ownership, including with `--trust-state`.
Linked ownership can survive continuation when Git confirms repository membership and the saved `duet/` branch.
Legacy linked states use the same checks. An explicit `--worktree-path` clears ownership.
Cleanup quotes shell arguments and uses the recorded kind without CLI probes.
OpenCode v2 refuses linked `--worktree-path` paths through `_is_linked_worktree` (fail closed).
Its confined peer policy also denies `external_directory` access.
The child environment pins `PWD` to the effective cwd because v2 uses the logical cwd.

`_agent_add_dirs(agent, cfg)` gives each Claude, Gemini, Antigravity, and Copilot call
`cfg.add_dirs` plus every other agent's `cwd_override` that lies outside the
agent's own cwd and the existing roots. A worktree outside the other agent's
cwd (explicit `--runs-dir`/`--worktree-root`, OpenCode v2 clone) is otherwise
unreadable for it. The grant is derived on every call, fresh or resumed, and is
never written to `cfg.add_dirs`, `state.json`, metrics, or status. `--continue`
therefore restores `add_dirs` as saved, needs no `--trust-state` for it, and
re-derives it from the restored `cwd_override`. Under `acceptEdits` the root is
writable, except for a `read_only` agent. Codex, OpenCode, and ZCode calls do not use it.

`--worktree-path` reuses an existing path. `--continue <run>` reuses the saved
path. `--worktree` and `--worktree-path` remain mutually exclusive.

### Continue mode

`--continue RUN_DIR_OR_ID` is a fresh-run convenience wrapper around saved `state.json`: `_resolve_run_dir` finds the old run, `build_continue_config` restores both `Agent` objects with their saved `session_id`s, restores saved run knobs (`sentinel`, `sandbox`, `permission_mode`, `add_dirs`, `reasoning`, `codex_fast`, `per_turn_timeout`, `on_turn_timeout`) unless the CLI overrides them, chooses the next speaker from loop and forced entries in `history`, reuses the saved worktree path (or legacy `<run>/wt/`), and builds a continuation kickoff. It does **not** append to the old transcript. Because `state.json` is in the run tree, `build_continue_config` refuses to replay state-sourced `verify_cmd`, agent `extra_args`, extra access roots, or permission/sandbox values outside the safe defaults unless the user passes `--trust-state`; fresh CLI values count as explicit overrides, and `--no-codex-fast` disables restored fast mode. `state.json` preserves `DuetConfig.start_speaker_idx` for runs that end before a loop turn. The `codex-review` recipe also uses this slot to start with the lead reviewer (`0`). Other fresh runs use the partner-first value (`1`). In `codex-review`, partner-first applies when `--resume-codex` has an explicit seed or a Claude lead is resumed. Rolling `state.json` writes must keep `transcript_path`, `worktree`, `worktree_branch`, `worktree_for`, `worktree_kind`, `owned_worktree_path`, the restored run knobs, `continue_from`, and `duet_pid` because `--continue` and `--status` both depend on state surviving mid-turn crashes.

### Resume flag normalization

`apply_resume_overrides()` is the single place that applies `--resume-claude` / `--resume-codex` to configured agents. Do not add one-off resume assignment in `main()`. Claude resume is the historical "lead supplies the seed" path, so a resumed Claude agent is normalized into slot 0; `derive_seed()` then extracts its latest message before the partner speaks. Codex resume is the "resume Codex with its prior plan in context" path, so a resumed Codex agent is normalized into slot 1. It speaks first with an explicit seed; the default `codex-review --resume-codex` path starts the lead reviewer before handing findings to that session. If the matching backend is absent, the helper creates the conventional slot (`claude-lead` or `codex-partner`). If the user put the backend in the wrong slot, moved agents get slot-default roles (`planner` for lead, `coder` for partner), which prevents `--resume-codex --lead codex:planner --partner claude:coder` from silently dropping the UUID or running the wrong side first.

### Foreign-cwd default

When `--cwd` is outside the invocation directory and `--runs-dir` is omitted, `choose_runs_dir` puts artifacts at `<cwd>/.duet/runs/<id>/` instead of polluting the invocation dir with a `runs/` folder. `_allocate_run_dir` keeps an existing `<runs_dir>/.gitignore`. It creates one
with `*` if the file is absent and `<runs_dir>` neither equals nor contains
`cwd` or a reused worktree. If the chosen `runs_dir` is unwritable, the
fallback uses a slug of `cwd` under `~/.duet/runs/<slug>/`.

### Home-index symlinks (`~/.duet/runs/<cwd-slug>/<run_id>`)

Without indexing, `duet --list` from cwd=A can't see runs created with `--cwd B` because they live under `B/.duet/runs/`. To fix that, `run_duet` calls `_register_run_in_home_index(run_dir, cfg.cwd)` right after the run dir is created — it drops a symlink at `~/.duet/runs/<cwd-slug>/<run_id>` pointing at the real run dir. The slug uses the same `re.sub(r"[^a-zA-Z0-9._-]+", "-", str(cwd)).strip("-")[:80]` scheme as the unwritable-cwd fallback, so a fallback dir and a registered symlink for the same cwd land under one slug. Three invariants pin this together:

1. **Skip when `run_dir` is already inside `~/.duet/runs/`.** That's the unwritable-cwd fallback case; registering would create a circular self-link.
2. **Best-effort writes.** The helper catches `(OSError, NotImplementedError)`, prints a one-line stderr notice, and returns. A read-only HOME or a filesystem without symlink support never fails the run.
3. **`print_runs_list` and `_resolve_run_dir` dedupe by `child.resolve()`.** Without dedup, every run would show twice (cwd-relative + home-index symlink), and bare-id `--status` would always print the "found under multiple roots" warning. The dedup also means `print_runs_list`'s `dir` column prefers cwd-relative display because `_default_list_paths()` iterates cwd-relative roots first.

`print_runs_list` also self-heals: every run dir it discovers gets backfill-registered (idempotent — symlink-already-exists is a fast no-op), so runs created before this code shipped become visible after one explicit `duet --list <their-runs-dir>`. The smoke covers this with `HOME=$TMPD` exported up top to keep the symlink farm out of the developer's real home dir.

## Codex-specific quirks (bite often)

- **Resolve Codex families in each peer's directory.** `_resolve_codex_families`
  shares a catalog only when the directory and catalog options match.
  A Codex peer that uses a family needs its worktree before kickoff.
  Check family overrides and initial ZCode setup before creating that worktree.
  Stop catalog discovery on request and retain any worktree already created.
  Store the compatible ID in `Agent.model`. Keep discovery out of dry runs, turns, and
  continuations with saved IDs. Pass exact IDs through unchanged.
- **Sandbox blocks network by default.** `--sandbox workspace-write` blocks outbound network — `gh`, `curl`, `npm install`, anything DNS — until you opt in. The fix lives in YAML as `extra_args: ["-c", "sandbox_workspace_write.network_access=true"]`. Symptoms: every `gh` call fails with "error connecting to api.github.com". `duet.example.yaml`'s commented `codex-partner` `extra_args` is the canonical opt-in to copy from.
- **Resume prefers a parsed UUID; `--last` is the fallback.** Modern Codex builds emit a `session id: <uuid>` line on stderr; duet captures it (`_parse_codex_session_id`) and pins the next turn with `codex exec resume <uuid>`, which is robust to other Codex sessions sharing the cwd. When the UUID isn't visible — old Codex builds, parser regressions, or `--continue`-ing a pre-UUID-parsing run that wrote no `session_id` to `state.json` — we fall back to `codex exec resume --last`, which is keyed on cwd; in that mode, don't run parallel codex sessions in the same cwd while a duet is live. Same-cwd `codex`/`codex` peering is stricter: a missing UUID on either peer's first turn is fatal, and a non-UUID resume marker is fatal before the call. `--worktree` isolates one duet Codex peer's cwd from the other, but a parallel codex *inside* that same worktree still races. For an older Codex run with no saved ID, `build_continue_config` uses the peer’s latest successful loop or forced turn. Duet preserves a UUID from that turn when available and uses the legacy `"codex-current"` marker otherwise. The sentinel string `"codex-current"` is a deliberately UUID-shaped non-UUID — `_CODEX_UUID_RE` rejects it, which is how `call_codex` decides between UUID-resume and `--last`-resume.
- **`extra_args` flags must be option-form only** and go before the positional prompt (see invariant 3 above). For prompts over 64 KiB, Duet uses `-` and sends the combined prompt on stdin.

## Claude-specific quirks

- **Claude defaults to the stable `sonnet` alias.** `Agent.__post_init__`
  resolves an omitted Claude model to `sonnet`, so CLI, YAML, resumed-state,
  and direct adapter paths all pass `--model sonnet` and persist that resolved
  value in `state.json`. Explicit `--lead-model`, `--partner-model`, or agent
  `model:` values win unchanged. The review recipe also pins its separate
  kickoff as `claude -p /review --model sonnet`; an explicit Claude lead model
  replaces `sonnet` in both places. `REVIEW_EVIDENCE_CRITERIA` is the shared
  evidence text; each review context adds its own missing-check sentence.
- **Output is JSON-wrapped.** `claude -p ... --output-format json` returns `{"result":"...","session_id":"..."}`. In a code review, Duet saves the returned session ID even if it changes. A debate rejects a different ID on resume. This prevents a different session from voting. Even on exit zero, Duet requires a JSON object with a string result. It rejects `is_error: true`.
- **`--add-dir` is required for any path outside cwd.** Without it Claude silently refuses paths outside `cwd` with a generic permission error. YAML key `add_dirs:` (list); CLI flag `--add-dir` is repeatable. Pre-supply `add_dirs: [..]` (or repeat `--add-dir`) whenever the task writes paths above `cwd`. Duet adds the other agent's worktree path itself when it lies outside this agent's cwd (`_agent_add_dirs`); do not persist it in `add_dirs`.
- **The message goes on standard input.** Claude Code parses a positional prompt that starts with `-` as an option and exits 1, so `call_claude` passes the message through `stdin`, never in the command list. Duet passes system prompts over 64 KiB using a private temporary file and `--append-system-prompt-file`.
- **`--effort` is the authoritative reasoning control;** the high/xhigh/max prompt prefixes are belt-and-braces.
- **Tool denials are silent unless duet surfaces them.** `claude -p` under `acceptEdits` can deny tools such as Bash and still exit 0. `call_claude` reduces the JSON `permission_denials` list to bounded tool-name counts (`parse_claude_tool_denials`: safe names only, at most `TOOL_DENIAL_MAX_NAMES`, the rest under `other`) on `agent.last_tool_denials`, which `call_agent` resets each call. It never keeps `tool_input`, which can hold commands and secrets. A missing field (older CLIs) is `None`, meaning unknown; other backends stay unknown except Antigravity's explicit `denied_actions: []` (see below). Successful loop and forced turns store `history[].tool_denials`; so does a successful recipe review kickoff (`_parse_review_kickoff_output`); ordinary failed turns and seed extraction store nothing. A Claude denial warns in code reviews. A debate records the denial and stops without agreement.

## Gemini-specific quirks

- **JSON `session_id` is required.** `gemini -p ... --output-format json` must include top-level `session_id`; duet stops with `agent_error` if it is absent because multi-turn memory would be unsafe. There is no `--resume-gemini` shortcut yet; use `--continue` from `state.json` or YAML `session_id:` for resumed Gemini agents.
- **Large prompts use stdin.** Duet sends combined prompts over 64 KiB to Gemini with `-p ""`. It rejects input beyond the CLI’s 8 MiB stdin limit to prevent truncation.
- **No effort flag.** Gemini receives the high/xhigh/max prompt nudges but no backend reasoning argument.
- **Safety flags differ.** `--sandbox` is Codex-only. Gemini maps duet's `permission_mode` to `--approval-mode`: `default`, `auto_edit` for `acceptEdits`, `plan`, or `yolo` for `bypassPermissions`. `read_only` is a config error. `add_dirs:` becomes repeated `--include-directories`.
- **Trusted-folder gate.** The Gemini CLI refuses to run in an untrusted directory (e.g. a fresh `/tmp` fixture), exiting 55 with "not running in a trusted directory"; duet surfaces this cleanly as `agent_error`. It is a Gemini policy, not a duet bug. For real Gemini runs in untrusted/temp cwds, export `GEMINI_CLI_TRUST_WORKSPACE=true` (or run in a trusted dir, or pass a per-agent `extra_args` trust opt-in). Real-loop tests that target Gemini in `/tmp` need this.

## Copilot-specific quirks

- **JSONL `sessionId` is required.** `copilot -p ... --output-format json` emits a JSONL event stream; duet takes the last `assistant.message` content as the reply, the final `result.sessionId` as the resume handle, and treats nonzero `result.exitCode` as `agent_error`. Missing or malformed JSONL stops with `agent_error` because multi-turn memory would be unsafe. There is no `--resume-copilot` shortcut yet; use `--continue` from `state.json` or YAML `session_id:` for resumed Copilot agents.
- **Large prompts use stdin.** Duet omits `-p` for combined prompts over 64 KiB and keeps JSONL output enabled.
- **Permissions are Copilot-native.** `--sandbox` and `permission_mode` do not apply to Copilot. duet runs Copilot non-interactively with `--allow-all-tools`, sends the effective cwd via `-C`, and maps `add_dirs:` to repeated `--add-dir`. Use per-agent `extra_args` for Copilot's `--deny-tool`, URL/path policy, or broader `--allow-all` / `--yolo` modes. `read_only` is a config error.
- **Reasoning names differ at the floor.** Copilot accepts `none`, `low`, `medium`, `high`, `xhigh`, and `max`; duet maps user-facing `minimal` to Copilot's `none`.

## Antigravity-specific quirks

Duet launches native `agy` from PATH and passes explicit model IDs unchanged.
The native effort levels are `low`, `medium`, `high`, `xhigh`, and `max`.
Duet rejects `minimal` and leaves omitted effort to the CLI. Pass the prompt
as a JSON event on standard input. Validate the selected private profile and
the final result in the JSON stream. Give the peer its effective working
directory for absolute file reads. Resume with `--conversation` and reject
a different UUID on return. Antigravity retains the tools from the initial
turn. Check the original profile name and plan setting against the read-only
receipt in `~/.duet/agy-sessions/` before native resume. Create the receipt only
after a successful fresh native turn. Dry runs skip this store.
`init.tools` lists the CLI's broader tool inventory. Use
`scripts/check_agy_tools.py` to verify the tools sent to the model.
A `read_only` agent uses the plan setting whatever the run's `permission_mode` is.
Plan mode keeps `--mode plan` alongside `_AGY_READ_TOOLS` so workspace
scoping does not depend on account `auto` mode. In `_parse_agy_turn`,
`parse_agy_tool_denials` inspects only terminal `result.denied_actions[].action`
against `_AGY_KNOWN_DENIAL_ACTIONS` (mapping unknown, malformed, or
filename-shaped values to `other`, ignoring `display_name` and `step_update`
paths, and failing closed on non-list non-`None` shapes). Any nonempty denial
list fails the turn with `agent_error` before accepting text, adopting a
session, writing a receipt, or checking convergence; absent/`None` stays
unknown (`None`) and explicit `[]` records `{}` (`0`) on completed turns.
See [Antigravity peers](docs/USAGE.md#antigravity-peers) for setup.

## ZCode-specific quirks

The native review backend uses headless JSON, an explicit `sess_` resume ID,
and private credential-free provider profiles for model/effort. It supports
account providers and read-only roles only. Keep its selection pin in
`agent_state` and `_agents_from_state`; native resume cannot change it.
The macOS fallback uses the installed desktop bundle through Node.js.
A PATH link to the desktop `glm/zcode.cjs` uses that bundle's own catalog; a wrapper never does.
`_zcode_preflight` runs the per-turn local checks for every ZCode peer before the kickoff, and for the worktree peer after worktree setup; a failure is `setup_error`.
ZCode submits the combined turn text in one `--prompt` argument. The native
headless CLI has no equivalent stdin mode. Duet reports OS argument-size
failures as `agent_error` without including the prompt.
Standalone login needs its own account identity binding. Host skill
installation and desktop worker capabilities do not prove this binding.
See [ZCode](docs/ZCODE.md) for limits, setup, and required live checks.

## OpenCode-specific quirks

- **Two CLI generations, detected once per run.** `opencode_cli_major` probes `opencode --version`, caches the major (1 = legacy, >= 2 = v2), and fails closed on a missing or unparsable version. v1 scopes runs with `--dir`, carries effort in `--variant`, prints `debug config` as one resolved object, and honors `OPENCODE_CONFIG_CONTENT` in the run process; v2 scopes runs from the process cwd, joins variants as `-m provider/model#<level>`, prints `debug config` as a JSON array of source documents, and honors inline config only in a `--standalone` private server.
- **`opencode run` exits 0 even on errors.** A model-not-found, auth, or tool failure is emitted as a `{"type":"error","error":{...}}` event in the JSONL stream, *not* a nonzero exit code. `_parse_opencode_jsonl` scans for that event and `call_opencode` raises `agent_error` on it — never rely on the process rc for OpenCode error detection (rc only catches crashes/timeouts/`command not found`). v1 nests the cause under `error.data.message` (class in `error.name`); v2 puts it directly in `error.message` This is the single biggest footgun; the unit tests `test_opencode_error_event_maps_to_agent_error` and `test_opencode_v2_error_payload_maps_to_agent_error` pin it.
- **JSONL `sessionID` is required and stable.** `opencode run --format json` emits a JSONL event stream on stdout; every event carries a top-level `sessionID`. duet collects reply text from `{"type":"text","part":{"type":"text","text":...}}` events (keyed by part id, last-write-wins, concatenated in arrival order so a tool-split reply isn't lost), and resumes with `opencode run -s <sessionID>`. Unlike Claude, OpenCode does **not** rotate the id across turns, so resume is robustly id-keyed and two OpenCode agents can share one cwd safely (`resume_is_cwd_keyed` stays the default `_resume_never_cwd_keyed`; the same-cwd peer guards in `run_duet` are automatic no-ops for OpenCode). A missing `sessionID` stops with `agent_error`.
- **Non-JSON stdout lines are skipped, not fatal.** OpenCode prints a one-time DB-migration banner on a fresh machine. `_parse_opencode_jsonl` tolerates non-JSON lines (it does *not* mirror Copilot's strict "any banner is malformed" rule) — a genuine failure still surfaces via the missing-`sessionID` / error-event checks.
- **Permissions are OpenCode-native; the subagent policy is version-shaped.** `--sandbox` and `permission_mode` do not apply. duet uses `opencode run --auto`, preserving explicit permission denials, plus a child-only `OPENCODE_CONFIG_CONTENT` overlay: top-level `subagent_depth: 0` on v1; `experimental.subagent_depth: 0` and an ordered `permissions` subagent deny on v2 (the legacy top-level key is dropped there because v2 ignores it). v1 scopes the project with `--dir <eff_cwd>`; v2 takes the project from the process cwd and needs `--standalone` — the shared background service ignores inline config, so both the run and its preflight probe use `--standalone`. The probe reads v1's resolved-config object or v2's source-document list and refuses any source that overrides depth zero or re-allows subagents. v2 `extra_args` additionally ban duet-managed flags (`--standalone`, `--server`, `--session/-s`, `--continue/-c`, `--model/-m`, `--format`, `--dir`, `--prompt`). Invalid inline config, remote `--attach`, and permission-bypass overrides fail instead of weakening the policy. Custom primary agents (e.g. `["--agent", "build"]`) remain supported. There is **no `add_dirs:` equivalent**, and `read_only` is a config error.
- **Large prompts use stdin.** Duet omits the positional message for combined prompts over 64 KiB on both OpenCode generations.
- **Models use the `provider/model` form** (`-m provider/model`); a bare model name will make OpenCode error. v2 reasoning needs an explicit model: duet emits `-m provider/model#<level>`, and without a model the CLI uses native reasoning. Only high/xhigh/max add prompt guidance, and Duet prints a one-line note. A `#variant` suffix in `model:` is rejected — set `reasoning_effort` or `--reasoning` instead. There is no `--resume-opencode` shortcut yet; use `--continue` from `state.json` or YAML `session_id:` for resumed OpenCode agents.

## Keep docs in sync with each change

All commits in this repository must use Conventional Commits (`type: summary`, for example `docs: update commit guidance`).

Keep `README.md` brief: purpose, one real example, quick start, and links.
Use at most one static preview linking to the primary demo; link additional
media from `docs/demos/README.md`. Put new flags, recipes, screenshots, and
detailed limitations in the relevant guide under `docs/` instead of expanding
the README.

Every change to `duet.py` (or anything else under this repo) must update the related documents in the **same commit**. CI validates checked contracts, but code and document drift remains a failure mode. Use this table as a checklist before you commit:

When a change affects how agents use Duet, update
`plugins/duet/skills/duet/SKILL.md` and the affected host guides in the same
commit. This includes model selection, configuration or recipes, launch or
resume, permissions, and monitoring or stop behavior. Do not update the skill
for an internal-only refactor or a new model ID that needs no new instruction.

| change in `duet.py` | also update |
|---|---|
| new / renamed / changed CLI flag | `docs/USAGE.md` flag table; `README.md` "Quick start" if its example changes; `duet.example.yaml` if there's a corresponding YAML key; `scripts/smoke.sh` if the flag has dry-run-able exit-code semantics |
| new / changed YAML config key | `duet.example.yaml` (commented example with default); `docs/USAGE.md` only if it warrants user-facing prose beyond the flag table |
| new / changed exit code or `--status` output | `docs/USAGE.md` exit-code table; add an `expect` line in `scripts/smoke.sh` |
| new / changed reasoning level or backend mapping | rerun `scripts/check_reasoning_levels.py` and update its `EXPECTED` dict if values shift; extend `tests/test_duet.py::TestReasoningHelpers` for the data side; `docs/USAGE.md` `--reasoning` row |
| new / changed pure helper covered by `tests/test_duet.py` (convergence detector, codex session-id parser, copilot JSONL parser, opencode JSONL parser, recap header parser, file-path heuristic, partner spec parser, markdown fence sizer, age formatter, status/state coercion or trust helper) | add a case to `tests/test_duet.py` describing the new behavior in the same commit |
| new / changed Codex fast-mode behavior (`cfg.codex_fast`) | `docs/USAGE.md` `--codex-fast` flag-table row + "Codex fast mode" subsection; `duet.example.yaml` `codex_fast:` line; `scripts/smoke.sh` `codex-fast` expect lines |
| new / changed output-dir layout (per-turn files, run dirs, worktree placement) | `docs/USAGE.md` "Output layout" block; `scripts/smoke.sh` side-effect assertions (the `[[ -d ... ]]` / `[[ -f ... ]]` / `grep -q` checks at the bottom); `README.md` if user-visible |
| new / changed central metrics fields, collection controls, or stats/import behavior | `README.md` metrics link if its destination changes; `docs/USAGE.md` "Central metrics" and CLI flag table; `docs/METRICS.md`; `duet.example.yaml` metrics comments |
| new / changed sandbox / permission-mode / network behavior | `docs/USAGE.md` "Codex sandbox and network access" section; `duet.example.yaml`'s `extra_args` example if users copy that pattern |
| new role or new ROLE_PROMPT entry | `ROLE_PROMPTS` in `duet.py`; the "Roles ship with" line in `docs/USAGE.md` |
| stop-condition / SIGINT / force-prompt change | `docs/USAGE.md` "Stop conditions and force prompt" table; `README.md` overview if its behavior summary changes |
| change to shared Duet skill instructions or recipes | `plugins/duet/skills/duet/SKILL.md`, `docs/INSTALLATION.md`, and the affected host guides (`docs/CLAUDE_CODE_PLUGIN.md`, `docs/CODEX_PLUGIN.md`, `docs/OPENCODE_PLUGIN.md`); keep `docs/USAGE.md` as the concise reference; update native manifest descriptions if the behavior summary shifts |
| change to the OpenCode `/duet` wrapper | `plugins/duet/integrations/opencode/duet.md` and `docs/OPENCODE_PLUGIN.md`; keep launch and monitoring logic in the shared skill; retain the OpenCode guide link in `README.md` |
| packaging / plugin metadata change (`duet.__version__`, `pyproject.toml` dynamic version/console script/extras; plugin manifests/marketplaces) | `README.md` "Quick start"; plugin guides and `docs/USAGE.md` if behavior changes; keep both plugin manifest versions matching `duet.__version__` |
| function grows past the complexity/length budget | extract a named helper (single-file: never a new module); re-run `make complexity`; if the budget itself moves, update `scripts/check_complexity.py` defaults and the merge gates paragraph |
| new CI job / changed check name | `.github/workflows/ci.yml`; the required-check names in `.github/BRANCH_PROTECTION.md`; the merge gates paragraph |
| new / changed release or bump workflow (`release.yml`, `bump-version.yml`, `scripts/bump_release_version.py`) | `docs/RELEASING.md` runbook; the release/bump sentences in the merge-gates paragraph; `tests/test_bump_release_version.py` when the bump logic changes |
| breaking semantics or limit change | relevant `docs/USAGE.md` section; `README.md` if its overview or quick start changes |

If a change is worth doing, it's worth a smoke case. `scripts/smoke.sh` is the executable part of the docs — drift between it and `duet.py` is the failure mode hardest to spot. Add the `expect` line in the same commit as the code, not later. For the pure helpers listed in the table row above, add the corresponding `tests/test_duet.py` case in the same commit too — unit tests catch contract drift that a `--dry-run` exit code can't see.

When the change is purely internal (helper refactor, no user-visible surface), update the relevant section of **this file** (`CLAUDE.md`) if it falsifies anything in the "Architecture you'll need to read multiple files to grasp" or "Hard constraints" sections.

## Hard constraints when modifying `duet.py`

- **Stdlib-only.** PyYAML is the one allowed exception, gated behind `--config foo.yaml`.
- **Don't `.format()` role-prompt templates** — use `str.replace("{SENTINEL}", ...)` (see above).
- **Don't drop `start_new_session=True`** from `subprocess.Popen` — Ctrl-C handling depends on the child being its own process group leader.
- **Atomic writes only** for `state.json`, `transcript.md`, and `*.pid` files — go through `write_text_atomic` / `append_text_atomic`. A non-atomic write can corrupt the file mid-crash and break `--status` parsing.
- **Don't add a second `<runs_dir>/.gitignore` writer.** `_allocate_run_dir` owns creation and checks for candidate overlap.
- **Don't write to `~/.duet/runs/` from anywhere but `_register_run_in_home_index` and the unwritable-cwd fallback.** Both share the same slug scheme on purpose; a third writer with a different scheme would silently fragment the index. If you find yourself wanting one, extend the helper instead.
- **Central metrics use a distinct store.** Curated snapshots belong under `~/.duet/metrics/runs/<UUID>.json`, never in the legacy `~/.duet/runs` index or its symlink tree. Snapshot publication is atomic and best effort: a home-directory failure warns but must not fail the agent run. Keep raw transcripts, state, prompts, paths, commands, errors, credentials, and session IDs out of central snapshots; missing provider metadata stays unknown rather than inferred.
- **Update related docs in the same commit** (see the table above). A code-only commit is a regression of the docs.
