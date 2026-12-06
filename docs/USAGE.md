# duet — usage guide

Companion reference to the [README](../README.md). The README has the
overview and quick start; this file has installation options, recipes, and the
full reference: flag details, sandbox/network rules, worktree mode, output
layout, `--status` mode, force prompt, and session memory.

## Contents

- [Installation](#installation)
- [Upgrade](#upgrade)
- [Other ways to start](#other-ways-to-start)
- [Drive duet from any tool, any folder](#drive-duet-from-any-tool-any-folder)
- [Plugin entry points](#plugin-entry-points)
- [Real loop test](#real-loop-test)
- [Same-backend peering](#same-backend-peering)
- [Antigravity peers](#antigravity-peers)
- [Review only](#review-only)
- [Review and fix with Codex only](#codex-only-review)
- [Subagent policy](SUBAGENTS.md)
- [CLI flags](#cli-flags)
- [Output layout and status mode](#output-layout-and-status-mode)
- [How session memory works](#how-session-memory-works)
- [Stop conditions and force prompt](#stop-conditions-and-force-prompt)
- [Codex sandbox and network access](#codex-sandbox-and-network-access)
- [Worktree mode](#worktree-mode)
- [After a run finishes](#after-a-run-finishes)

---

## Installation

Duet requires Python 3.9+ and the CLI tools for your selected agents, installed
and authenticated. Follow the official
[Claude Code setup](https://code.claude.com/docs/en/quickstart) and
[Codex CLI setup](https://developers.openai.com/codex/cli#getting-started)
guides for the default pairing. Install
the `duet-cli` package with `pipx` to put the `duet` command on PATH:

```bash
pipx install duet-cli
```

Equivalent persistent options are `uv tool install duet-cli`,
`python3 -m pip install --user duet-cli`, or `make install` from a clone.
The package name is `duet-cli`; bare `duet` on PyPI is Google's async library.

For YAML configs, install the optional extra: `pipx install 'duet-cli[yaml]'`,
`uv tool install 'duet-cli[yaml]'`, or
`python3 -m pip install --user 'duet-cli[yaml]'`. JSON configs work with the
stdlib-only install.

For a one-shot run without a persistent installation:

```bash
uvx --from duet-cli duet --task "Fix the failing test" --cwd ~/code/myrepo
```

This does not put `duet` on PATH. The `/duet` and `$duet` plugins need one of
the persistent installations above; see [Plugin entry points](#plugin-entry-points).

The [installation guide](INSTALLATION.md) covers prerequisites and the single
shared skill for Claude Code, Codex, OpenCode, and ZCode.

## Upgrade

For a pipx CLI install and a shared skill installed with `npx skills`:

```bash
pipx upgrade duet-cli
npx skills update duet --global
```

The CLI and skill are updated separately. Start a new agent session afterward.
See [the upgrade guide](INSTALLATION.md#upgrade) for `uv`, `pip`, source
checkouts, and native marketplace plugins.

## Other ways to start

Hand off an existing Claude conversation by session id — this is duet's founding workflow: plan with claude interactively, hand the plan to codex via duet, claude reviews each codex turn.

```bash
# 1. Start the task in Claude interactively.
claude
> let's design a CSV-to-JSON converter in Go with table tests
> /exit

# 2. Hand Claude's session id to duet. Codex picks up the next step,
#    then duet passes Codex's reply back to Claude for review.
./duet.py --resume-claude 106c1c57-ca42-473f-b2f1-1ea764f78c46 \
          --partner codex:coder \
          --cwd ~/code/csv2json \
          --turns 4
```

What you'll see (the silence + heartbeat is normal — claude `-p` is silent on stderr during the API call):

```text
[duet] run dir: runs/20260507-191155
[duet] claude-lead resumes session 0ce8ad74-972f-4bce-a6cc-1d21a76528dd
[duet] extracting latest message from claude session 0ce8ad74…
[duet]   `claude -p` is silent on stderr during the API call; expect 30–120s.
[duet]   from another terminal: duet --status 20260507-191155
  │ [duet] still working… (20s; subprocess silent — typical for `claude -p`)
  │ [duet] still working… (40s; subprocess silent — typical for `claude -p`)

--- Turn 1 :: codex-partner (codex/coder) [started 19:13:17] ---
  │ … codex's live reasoning + tool calls stream here …
```

The `[duet] still working…` heartbeat fires every 20s when a subprocess goes quiet, so you'll know the run is alive even before the first turn banner prints. Pair with `duet --status <run_id>` from another terminal for a richer health view.

Without a prior Claude session — give it a fresh task and let lead+partner roles drive:

```bash
./duet.py --task "Implement fizzbuzz in Go with tests" \
          --lead claude:planner --partner codex:coder \
          --cwd ~/code/scratch --turns 6
```

With an explicit first message (skips the "extract latest" call):

```bash
./duet.py --resume-claude <id> \
          --kickoff "Now implement step 1 of the plan; run tests." \
          --partner codex:coder
```

With a YAML config:

```bash
./duet.py --config duet.example.yaml
```

The same config can set a mechanical convergence gate:

```yaml
verify_cmd: "make test"
```

Roles ship with: `planner`, `coder`, `reviewer`, `triage-reviewer`. Override via `role_prompt` in YAML config to define new ones.
The two reviewer roles ask the agent to test changed behavior with its own
inputs. These include inputs that should fail, removed cases, and large inputs.
When the reviewer cannot run a command, it asks its partner to run the check
and paste the command and output.

---

## Drive duet from any tool, any folder

`--task` and `--kickoff` accept literal text, `@file`, or `@-` for stdin.
`--task-from-cmd` runs the command you select in the target `--cwd` and
streams stderr live. Duet labels stdout as kickoff command output and sends it
as task data. You set the task scope, permissions, and any allowed follow-up
actions.

In a fresh run with two new sessions, Duet sends the selected opening brief
to both peers on their first turns. The second peer also receives the first
peer's reply. A `--continue` run sends its continuation kickoff to the opening
peer. Later turns use the latest handoff.
Published releases through 0.2.30 sent the brief directly to the opening peer only.

Duet sends combined prompts over 64 KiB through standard input for Codex,
Gemini, Copilot, and OpenCode. Gemini CLI limits this input to 8 MiB.
Claude always receives the partner message through standard input. Duet uses
a private temporary file for Claude system prompts over 64 KiB. Antigravity
receives the combined prompt as a JSON event on standard input. ZCode uses one
native argument. Its size limit depends on the platform and environment. See
[ZCode](ZCODE.md) for the error and available options.

Canonical recipes:

```bash
# Read a task from a file, but operate on another project.
duet --task @review-notes.md --cwd ~/workspace/project

# Call Claude Code's real /review skill and let duet manage the loop.
duet --recipe review --cwd ~/workspace/project

# Let duet run the upstream tool itself from inside the target project.
duet --task-from-cmd 'npm test 2>&1' --cwd ~/workspace/project

# With the Claude Code /duet plugin installed, plain /duet runs /review.
/duet

# With the Codex plugin installed, invoke the packaged skill.
$duet

# Or pass a different upstream command.
/duet 'npm test 2>&1' --turns 4
```

When `--cwd` points at a different directory and `--runs-dir` is omitted, run artifacts land under that project at `.duet/runs/<run_id>/`. Pass `--runs-dir runs` to keep the legacy invocation-relative `runs/<run_id>/` layout.

Raw run artifacts stay in this configured directory for compatibility and for
agent access. Independently, enabled runs emit a sanitized numeric/configuration
snapshot at `~/.duet/metrics/runs/<UUID>.json`; this central store does not use
the `~/.duet/runs` legacy index or symlinks. See [Central metrics](#central-metrics)
for collection, privacy, and refresh details.

### Real examples: review an implementation

Use Codex as the reviewer and Claude as the coder when you want a high-effort
review pass over recent implementation work:

```bash
duet --recap \
     --task "Review the current main branch changes. Codex should act as reviewer: identify any blocking issues in the latest commit. Claude should act as coder: implement only the fixes Codex explicitly requests. Preserve project constraints and run make test before convergence." \
     --lead claude:coder \
     --partner codex:reviewer \
     --reasoning max \
     --worktree --worktree-for lead \
     --turns 6
```

The partner agent speaks first in the loop, so this pairing has Codex open
turn 1 with the review and Claude reply in turn 2 with the requested fixes.
`--worktree-for lead` keeps the editable worktree under the coder (the lead).
Do not add `--codex-fast` here. Codex is the reviewer, so the point of
`--reasoning max` is to keep the review deep.

If the review needs an untracked notes file too, seed the latest commit and the
file contents into the task:

```bash
duet --recap \
     --task-from-cmd 'git show --stat --patch --no-ext-diff HEAD && printf "\n\n--- TODO.md ---\n" && cat TODO.md' \
     --lead claude:coder \
     --partner codex:reviewer \
     --reasoning max \
     --worktree --worktree-for lead \
     --turns 6
```

That second command gives both agents the untracked file contents as context.
The fresh worktree still starts from committed `HEAD`; commit the file first if
the coder must edit it as a normal tracked file in the worktree.

### Concrete walkthrough: read a GitHub issue, fix the implementation

**Dry-run first** (verify the recipe builds the right cmd; no agent calls):

```bash
duet --dry-run \
     --task-from-cmd 'gh issue view 304 --repo Fluentra/fluentra-flutter --json number,title,state,body,comments' \
     --cwd /Users/volkan.altan/workspace/fluentra/fluentra-flutter \
     --partner codex:coder --worktree \
     --turns 2
```

If that prints the run dir + faked agent replies cleanly, drop `--dry-run` and bump turns:

```bash
duet --task-from-cmd 'gh issue view 304 --repo Fluentra/fluentra-flutter --json number,title,state,body,comments' \
     --cwd /Users/volkan.altan/workspace/fluentra/fluentra-flutter \
     --partner codex:coder --worktree \
     --reasoning high --turns 8
```

> ⚠ **Use `--json` here, not `--comments`.** `gh issue view --comments` routes its formatted output through `$PAGER` (often `less`), which produces *empty stdout* in a pipe — duet then fails fast with "task-from-cmd produced empty stdout". `gh ... --json field,…` skips the pager entirely. Codex and Claude both read JSON natively.

What this does:

1. Runs the `gh` command with cwd = the target project. The issue body + comments JSON becomes the kickoff text handed to codex.
2. Creates a fresh git worktree at `<cwd>/.duet/runs/<run_id>/wt/` on branch `duet/<run_id>` so the fix is isolated from the working copy. (OpenCode v2 peers default to `~/.duet/worktrees/<cwd-slug>/<run_id>/` instead — see `--worktree-root` below.)
3. codex reads the issue, explores the codebase, applies a minimal fix in the worktree, runs whatever quick checks make sense.
4. claude (lead, planner role) sees the auto-appended worktree handoff block and diff each turn, then either flags issues or accepts Codex's convergence rationale with its own `LGTM rationale:` plus `<<<LGTM>>>`.
5. Worktree is left intact at end. Merge / drop instructions printed on exit.

To monitor from another terminal: `duet --status <cwd>/.duet/runs/<id>/`.

To adapt:
- Different issue: change the URL/number in `--task-from-cmd`.
- Different project: change `--cwd`.
- Edit main directly (no rollback isolation): drop `--worktree`. Risky; only do this if the repo is fully committed.
- Need network for `gh`/`curl` inside codex's sandbox: codex's `workspace-write` blocks outbound network by default. The default `--partner codex:coder` doesn't pass the override. For configs that need it, prefer YAML (`extra_args: ["-c", "sandbox_workspace_write.network_access=true"]`); see [Codex sandbox and network access](#codex-sandbox-and-network-access).
- Default `--turns` is 2 (one codex pass + one claude review). Bump to 6–10 for multi-step fixes; the `force>` prompt at the end of the loop lets you push more rounds without restarting.

### More recipes

Keep Claude's planning effort high while Codex coder turns use low effort:

```bash
duet --reasoning high --codex-fast --task "Fix the issue"
```

Use `--no-codex-fast` to override a config or continued run that enabled it.
See [Codex fast mode](#codex-fast-mode) for role restrictions.

Require a passing project check before a convergence proposal counts:

```bash
duet --task "Fix the issue" \
    --lead claude:coder --partner codex:reviewer \
    --verify-cmd 'make test' --worktree --worktree-for lead
```

Replace `make test` with your project's check command. A failed check feeds
back into the next turn. The check must leave the candidate files unchanged.
In Git, ignore the files it writes. Outside Git, write them outside the
candidate.

Hand a Codex planning session to the loop, with Codex implementing and Claude
reviewing:

```bash
duet --resume-codex <codex-session-id> --worktree --reasoning max \
    --task "Implement the plan from your Codex planning session."
```

Reusable configs live under [`examples/`](../examples/): `pr-review.yaml`
reviews `HEAD`, and `codex-test-fix.yaml` pairs a Codex planner with a Codex
coder to fix failing checks. From a clone, run
`duet --config examples/pr-review.yaml` after installing the YAML extra.

For automation, use `--run-info-file` to discover the run and
`duet --status RUN_DIR --json` to poll it without parsing terminal prose.
See the [status and launch schemas](#output-layout-and-status-mode).

### Edge cases

| situation | result |
|---|---|
| `--task @file` + `--task-from-cmd` together | `argparse.error()` — mutually exclusive |
| `--task @nonexistent` | `SystemExit("--task: file not found: <path>")` |
| `--task @binary.bin` (non-UTF-8) | `SystemExit("--task: file not UTF-8 text: <path>")` |
| resolved task > 512 KB | `SystemExit("task too large (N > 524288); pipe a shorter summary")` |
| `--task-from-cmd` non-zero rc | runtime exit 1; run-info/state remain available with `finished_reason: kickoff_error` and the stderr log |
| `--task-from-cmd` empty stdout | runtime exit 1 with the same durable kickoff-failure record |

Stdin is cached so `--task @-` and `--kickoff @-` can coexist in the same invocation.

## Plugin entry points

### One shared skill

Install the same `duet` skill for Claude Code, Codex, OpenCode, and ZCode:

```bash
npx skills add volkan/duet --skill duet --global \
  --agent claude-code --agent codex --agent opencode --agent zcode
```

Choose **Symlink** to keep one canonical copy at `~/.agents/skills/duet`.
The installer creates host-specific links as needed. Start a new session,
then invoke `/duet` in Claude Code, `$duet` in Codex, or ask OpenCode or ZCode
to use the `duet` skill. The [installation and upgrade guide](INSTALLATION.md)
covers prerequisites, manual installation, updates, and migration.

The shared skill runs the `duet` CLI from PATH. A named change review defaults
to read-only. The skill asks which peers to use if no pair is specified, and
honors a named pair. For findings only, follow [Review only](#review-only).
To review and fix with Codex in both roles, use
the [`codex-review` recipe](#codex-only-review). For custom pairings, install
the selected backends.

A bare invocation uses the default recipe with authenticated Claude Code and
Codex CLIs. The skill creates a private run-info path and runs this command.

```bash
duet --recipe review --run-info-file "$DUET_RUN_INFO"
```

The skill validates schema 1 in that file and polls
`duet --status <run_dir> --json`. The run-info and initial state exist before
the default `claude -p /review --model sonnet` kickoff starts.

### Native marketplace options

Both native marketplaces expose the same skill from `plugins/duet`.
Choose either the shared installer above or a native plugin for each host.

In Claude Code:

```text
/plugin marketplace add volkan/duet
/plugin install duet@volkan-duet
/reload-plugins
```

The native plugin uses `/duet:duet`. See the
[Claude Code guide](CLAUDE_CODE_PLUGIN.md) for examples and plugin upgrades.

For Codex, from a terminal:

```bash
codex plugin marketplace add volkan/duet
codex plugin add duet@volkan-duet
```

Use `/path/to/duet` instead of `volkan/duet` for a local marketplace. If plugin
installation reports `not found` while marketplace add reports
`already added from a different source`, follow the reset reminder in the
[Codex install checklist](CODEX_PLUGIN.md#install-checklist).
Start a new Codex thread, then invoke `$duet`. See the
[Codex guide](CODEX_PLUGIN.md) for examples and plugin upgrades.

### OpenCode command option

OpenCode discovers the shared skill natively. The optional `/duet` wrapper
loads that skill through OpenCode's skill tool and forwards the user's
arguments. See the [OpenCode guide](OPENCODE_PLUGIN.md) for the wrapper,
non-interactive use, and migration from the old standalone command.

Across all hosts, custom-command worktree defaults are conditional.
`--no-worktree`, `--worktree-path`, and `--allow-worktree-fallback` suppress
incompatible defaults. The skill inspects only Duet flags after the quoted
upstream command and does not pre-add `--recap`, keeping `--no-recap` valid.

---

## Real loop test

`make test` is the fast regression suite — it runs the stdlib unit tests in
`tests/test_duet.py` (pure-function coverage of the convergence detector,
codex/copilot/opencode session-id parsers, recap header parser, file-path heuristic, reasoning
maps, partner spec parser, markdown fence sizer, age formatter, and status
heuristic) followed by `scripts/smoke.sh` dry-run cases that exercise the
CLI surface and exit-code contract). Use `make unit-test` or
`make smoke-test` to run just one half.

`make ci` runs the fast local merge gate — `make test` plus
`make reasoning-check` (the reasoning-effort translation check),
`make complexity` (a stdlib cyclomatic-complexity/length budget that guards
this single file against sprawl), and `make distribution-check` (source
package/plugin metadata validation, including the Claude and Codex plugin
files). GitHub Actions also runs package artifact validation, an
installed-wheel smoke test, and `claude plugin validate .` on every PR;
`.github/BRANCH_PROTECTION.md` shows how to make all jobs required (admins
keep a force-merge escape hatch).

To check the actual product loop with real agents, run:

```bash
make loop-test
```

This invokes `scripts/duet_loop_e2e.py`, which builds disposable git fixtures
under a durable local artifact directory:

```text
runs/test-loop/<suite-id>/
  fixtures/       # generated seed repos and per-scenario configs
  duet-runs/      # duet transcripts, state, recap, stderr logs, worktrees
  failures/       # copied failed run dirs for triage
  results.tsv
```

The suite is intentionally not part of `make test`: it launches real Claude
and Codex turns, can take several minutes, and consumes model calls. Each
scenario uses `--worktree --recap` and validates more than agent agreement:
visible tests, hidden validators, unchanged `LOCKED.md`, clean host repo,
recap/transcript parser consistency, no stale `turn-*.pid` files, and
`duet --status` exit behavior.

Useful variants:

```bash
# Run one scenario while iterating on the harness.
python3 scripts/duet_loop_e2e.py --scenario S1

# Store artifacts somewhere else.
python3 scripts/duet_loop_e2e.py --base-dir ~/duet-loop-runs/$(date +%Y%m%d-%H%M%S)

# Compare lower-cost reasoning behavior with default behavior.
python3 scripts/duet_loop_e2e.py --reasoning low
```

### Loop-test any backend pairing

The scenarios default to a Claude reviewer + Codex coder, but
`--lead-backend` / `--partner-backend` / `--lead-model` / `--partner-model`
retarget the *same* scenarios at any backend, and the suite then requires only
the backends it actually uses (not always `claude` + `codex`):

```bash
# OpenCode v2 loop — big-pickle may be available without model credentials.
# This needs no claude/codex on PATH (only git + opencode):
make loop-test LOOP_TEST_ARGS="--scenario S1 \
  --lead-backend opencode --partner-backend opencode \
  --lead-model opencode/big-pickle --partner-model opencode/big-pickle"

# Gemini coder reviewed by Claude:
python3 scripts/duet_loop_e2e.py --scenario S1 --partner-backend gemini
```

Use the supported v2 CLI when testing free-model access. Install it with the
[official instructions](https://opencode.ai/docs/).

Run S2 to test a plan-mode Antigravity reviewer and a Codex coder. Use an
Antigravity model ID available to the signed-in account.

```bash
make loop-test LOOP_TEST_ARGS="--scenario S2 \
  --lead-backend agy --lead-model gemini-4-neon-xhigh \
  --partner-backend codex --permission-mode plan"
```

The loop driver defaults to `acceptEdits`. In this pairing, `plan` selects
Antigravity's read-only profile. The Codex coder uses the worktree and its
configured sandbox. Run `python3 scripts/check_agy_tools.py` to check the
native tool declarations on fresh and resumed turns. This check uses the
native `agy` binary and a local test endpoint without account credentials.

### Scheduled S1 canary

`.github/workflows/real-loop-canary.yml` runs scenario S1 every Monday at
06:17 UTC and can also be started from **Actions → real-loop-canary → Run
workflow**. It installs the latest v2 CLI from the official `@opencode/cli`
package and exercises both roles with `opencode/big-pickle`. See the
[official installation instructions](https://opencode.ai/docs/).
The canary detects upstream CLI, model-catalog, and live-loop drift. Each run
has a 45-minute job limit, gives each model turn a 300-second timeout,
summarizes `results.tsv`, and uploads the run artifact directory for 14 days
even when S1 fails.

A failed canary stays red so it is visible, but the workflow has no pull-request
trigger and `OpenCode S1 canary` must not be configured as a required check.
Model availability, rate limits, and nondeterminism can all cause transient
failures: inspect the artifact and rerun the workflow before classifying a Duet
regression. The canary complements the full manual `make loop-test` suite; it
does not replace the backend-specific real-loop checks required for risky loop
changes.

Do not run multiple loop-test sweeps concurrently. UUID-pinned Codex resume is
parallelism-safe but the `--last` fallback path is still cwd-based; the harness
isolates each fixture and worktree, but parallel sweeps add unnecessary
ambiguity if any of them hit the fallback.

### Which tests to run for a change (testing policy)

**Broken code must never reach `main`/PyPI.** Run tests proportional to what a
change touches — at minimum the fast gate, escalating to a real loop when the
change is risky:

| change | run before commit/PR |
|---|---|
| any change at all | `make ci` (unit + reasoning + smoke + complexity + distribution) — the hard floor; it must be green |
| a pure helper, flag, exit code, or YAML key | `make ci` (its unit/smoke case is mandatory in the same commit — see the sync table in `../CLAUDE.md`) |
| backend adapter / `call_*` / session-resume / convergence / worktree / force-prompt — anything that affects the live loop | `make ci` **and** a real `make loop-test` for the affected backend(s); for a new or changed backend, run the loop-test with that backend (`--lead-backend`/`--partner-backend`); use an OpenCode model without credentials only when OpenCode currently offers it that way |
| packaging / plugin / release tooling | `make ci` + `make package-check` (+ `make plugin-check`) |

If you cannot run the relevant real loop (no auth/keys for that backend), say so
explicitly in the PR. Use the OpenCode model loop only when OpenCode currently
offers that model without credentials, and run the dry-run matrix. Do not
silently skip the real loop and call the change verified.

---

## Same-backend peering

The backend is the CLI Duet invokes; the model is a choice inside that CLI.

The native [ZCode review backend](ZCODE.md) uses the connected account and
a provider-qualified model ID. It supports read-only roles, requires
standalone login initialization, and pins model/effort across resumes.
ZCode as a skill host does not itself establish those prerequisites.
Two Codex sessions can use different models with the same sign-in. A second
CLI or a Claude account is not required for that pairing.

New model versions need no Duet code change when the selected CLI accepts
their ID. Duet has no model allowlist. The CLI, provider, and account decide
whether a model is available. A catalog listing does not prove account access
or execution. Saved model strings can be moving aliases. Claude aliases such
as `opus` and `sonnet` can vary by provider, settings, and CLI version. Use
`claude-opus-5-5` to request Opus 5.5. It does not prove provider execution.
See [Claude model configuration](https://code.claude.com/docs/en/model-config)
for provider aliases and CLI requirements. Opus 5.5 needs Claude Code v2.1.280+.
See [model limits in metrics](METRICS.md#reading-comparisons-responsibly) for
the difference between requested and CLI-reported models.

Duet disables native subagent delegation so each peer does its own work.
See the [subagent policy](SUBAGENTS.md) for backend controls, version requirements,
and the limits of enforcing this through CLI launches.

### Antigravity peers

Install the native Antigravity CLI and complete its sign-in flow. The
`agy` executable must be on PATH in the environment that launches Duet.
Duet requires at least CLI 1.3.4 for the restricted agent profile. Native
tool selection was tested with CLI 1.5.24. See
[Google's Antigravity setup](https://antigravity.google/docs/install?tab=cli).

Use `agy models` to list the native model IDs. Use `agy:reviewer` and
pass the exact model ID with that slot's model flag. This pair uses Gemini 4
Neon to review the latest commit's patch and hands findings to a Codex coder.

```bash
duet --lead codex:coder --partner agy:reviewer \
  --partner-model gemini-4-neon-xhigh --permission-mode plan \
  --task-from-cmd 'printf "%s\n\n" "Review this patch for correctness and missing tests." &&
    git show --no-ext-diff --no-textconv HEAD'
```

Use `--permission-mode plan` to select Antigravity's read-only tool profile
(`--mode plan` plus `read_file`-only tools; CLI 1.5.25 logs a benign stderr
warning about `--mode plan` with `--disable-slash-commands` while still
applying plan-mode workspace scoping).
Duet accepts `default`, `acceptEdits`, `plan`, and `bypassPermissions` for
Antigravity. It rejects unknown values before launch.
Give a plan-mode reviewer the patch or changed file paths. Duet supplies the
peer's working directory for absolute file reads. In headless mode (tested on
CLI 1.5.25), `read_file` permits normal files inside `--cwd`, explicit
`--add-dir` roots (plus the other peer's derived worktree), and `$TMPDIR`
(on macOS `/tmp` is outside `$TMPDIR`), while auto-denying symlinks that
resolve outside allowed roots and protected paths such as `.env*` and `.git/*`
(accounts without `auto` mode enforce the same workspace scope outside `plan`
mode). Include short approved external excerpts in `--task @FILE`, or pass a
narrow `--add-dir DIR` only when all receiving peers are authorized to access
that directory. The regular profile includes editing and terminal tools. For
headless shell checks, permit the required commands in Antigravity before
launch. Whenever Antigravity reports any `denied_actions` in a headless turn,
Duet stops the turn with `agent_error` (even if partial assistant text was
emitted) without adopting a new session, writing a receipt, or counting an
approval; inspect the `[duet] AGENT ERROR` block for the denied action counts
and next steps. See the [subagent policy](SUBAGENTS.md).

If you specify effort, Duet passes `low`, `medium`, `high`, `xhigh`, and
`max` unchanged with `--effort`. The available levels depend on the
selected model and account. Duet rejects `minimal` for Antigravity. Omit
effort to use the native default for the selected model. See
[Antigravity's headless options](https://antigravity.google/docs/cli/headless/).

### Review only

Use the [README command](../README.md#review-only) to review staged changes
with two Codex reviewers. The Codex sandbox is read-only. Duet creates a
directory for the run under the private path you pass to `--runs-dir`. Open
`review.md` in the printed run directory or pass that path to `duet --report`.
Check the findings against the evidence before acting on them.

Name the exact diff, commit, or files to review in `--task`. The partner
speaks first in this explicit pairing. To select different models, pass
`--lead-model` and `--partner-model` with IDs your Codex CLI accepts.
See [FINDINGS.md](FINDINGS.md) for what the report records.

### Codex-only review

The `codex-review` recipe starts a Codex reviewer, then hands its findings to
a Codex coder in a separate worktree. It reviews the latest committed `HEAD`,
uses up to six turns, and writes recap and finding reports. There is no
separate kickoff agent. Explicit task, model, turn, and worktree flags override
the defaults. With only `--resume-codex`, the reviewer still starts with the
default task and then hands its findings to the resumed coder. A custom seed
combined with `--resume-codex`, or a resumed Claude lead, preserves the existing
partner-first handoff. A custom seed without resume still starts the reviewer.

Check `duet --help` for this recipe. If your installed release does not list
it, use the current checkout as shown below or install that checkout with
`make install`. The published 0.2.12 package predates this recipe.

From this Duet checkout, select two models available to your account:

```bash
python3 duet.py --recipe codex-review --cwd /path/to/your/project \
    --lead-model gpt-6-astra --partner-model gpt-5.6-sol \
    --reasoning high
```

Here Astra reviews first and Sol implements supported fixes in the recipe
worktree. Inspect the changes before merging.
Omit both model flags to use Codex's configured default in two sessions. You
can also pass another string the Codex CLI accepts. Run `codex debug models` to
list the catalog as JSON, with `slug`, `visibility`, and
`supported_reasoning_levels` per entry, without opening a session.

Codex supports [ChatGPT subscription sign-in](https://learn.chatgpt.com/docs/auth)
for local CLI use; `codex login status` shows the active method. Duet reuses
that sign-in, without a separate API key. Both sessions use the account's
usage allowance. [Model availability](https://learn.chatgpt.com/docs/models)
depends on account, rollout, and client; Duet does not bypass those limits.

The `review` recipe remains the Claude + Codex workflow. Changing only its
`--lead` and `--partner` flags still leaves its Claude `/review` kickoff in
place. Use `codex-review` for Codex-only fixes or the [explicit pairing](#review-only)
for a Codex-only review without edits.

### Review recipe kickoff

The `review` recipe builds its kickoff command from the final run settings.
The command asks Claude for JSON output and adds the evidence rule that
reviewers follow. If the kickoff cannot run a check, it must name the missing
check in its findings so that the coder can run it. Duet requests permission
mode `plan` when the run uses `plan`. In all other cases, including
`acceptEdits` and `bypassPermissions`, it requests `default`. Duet only
requests the mode. Your Claude Code settings and allow rules still decide
which tools run.

Duet reads the `result` text and the denied tool-call counts from the JSON.
It discards the rest, including the session ID and tool input. An envelope that
is not JSON, is not an object, has `is_error: true`, or has an empty `result`
ends the run with `kickoff_error`. The `result` text has the same size limit as
`--task`. The kickoff entry in `state.json` has `agent: "review-kickoff"` and
`kind: "kickoff"`. Its `tool_denials` field records the counts for that kickoff
when Claude reports them. Duet adds the denial note to the kickoff output.
When that output is the opening brief, both fresh peers receive the note on
their first turns. Duet treats custom `--task-from-cmd` output as plain text,
including output that contains Claude JSON. The kickoff entry does not change
loop turn numbers or `turns_used`.

### Other pairings

`--lead` and `--partner` may use the same backend when you want role separation.
Use `--lead-model` and `--partner-model` when those roles should use different
models. Set `model` and `reasoning_effort` in
[duet.example.yaml](../duet.example.yaml) for reusable YAML or JSON pairs.

```bash
# Codex planner + Codex coder. Partner speaks first and runs in the worktree.
./duet.py --task "Fix the issue" \
     --lead codex:planner --partner codex:coder \
     --lead-model gpt-6-astra --partner-model gpt-5.6-sol \
     --reasoning max --worktree --turns 6

# Claude coder + Claude reviewer. The coder can edit the current cwd.
./duet.py --task "Review and fix the current change" \
     --lead claude:coder --partner claude:reviewer \
     --lead-model opus --partner-model sonnet \
     --turns 6

# Copilot planner + Copilot coder.
./duet.py --task "Fix the issue" \
     --lead copilot:planner --partner copilot:coder \
     --worktree --turns 6

# OpenCode planner + OpenCode coder (set per-agent models in YAML, or via
# --lead-model / --partner-model, in the provider/model form OpenCode expects).
./duet.py --task "Fix the issue" \
     --lead opencode:planner --partner opencode:coder \
     --worktree --turns 6
```

For `codex`/`codex` peers sharing the same effective cwd, duet requires both
Codex agents to emit a `session id: <uuid>` on their first turns. If either
peer does not, duet exits immediately because the legacy
`codex exec resume --last` fallback is cwd-based and could resume the other
peer's session. `--worktree` or `--worktree-for lead` gives one peer a separate
cwd, so the fallback remains isolated.

For a ready-to-run same-backend workflow, see
`examples/codex-test-fix.yaml`: it captures failing `make test` output, has a
Codex planner diagnose the failure, and lets a Codex coder fix it in a
worktree gated by `verify_cmd`.

---

## CLI flags

| flag | purpose |
|---|---|
| `--version` | print the canonical runtime/package version and exit |
| `--recipe review` | canonical harness launch: current cwd, `.duet/runs`, recap, `claude:reviewer`, `codex:coder`, six turns, strict worktree, `--on-turn-timeout continue`, and a JSON `claude -p /review --model sonnet` kickoff (permission mode `plan` or `default`; see "Review recipe kickoff"). Explicit seed/model/topology flags override recipe values; a Claude `--lead-model` replaces `sonnet` for both the lead and kickoff |
| `--recipe codex-review` | two Codex sessions: lead reviewer speaks first, partner coder works in a strict worktree, latest committed `HEAD` task, six turns, recap, finding reports, and timeout continuation. No separate kickoff agent; model flags are optional. A lone `--resume-codex` keeps the default task and reviewer-first order. Combining `--resume-codex` with a custom seed, or resuming a Claude lead, starts the partner |
| `--resume-claude SESSION_ID` | resume an existing Claude conversation as the lead agent. If `--lead/--partner` put Claude elsewhere, duet moves Claude into the lead slot so it can extract the latest message as the seed |
| `--resume-codex SESSION_ID` | resume Codex as the partner/coder, even if conflicting `--lead/--partner` flags put Codex elsewhere. With an explicit seed, Codex speaks first. Alone with a recipe, retain its default seed: `review` runs its Claude kickoff, while `codex-review` starts its lead reviewer before the resumed coder |
| `--continue RUN_DIR_OR_ID` | start a new run from a prior run's `state.json`. Restore agents and session IDs, reuse the saved worktree when available, and send the next peer a continuation kickoff. Add human guidance with `--task` or `--kickoff`, or add command output with `--task-from-cmd` |
| `--stop RUN_DIR_OR_ID` | request a graceful stop for one live run. The argument resolves like `--status`. Duet validates the exact supervisor PID and saved process-start identity, then signals only that PID. The active child turn can finish before the run records `force_stop` |
| `--immediate` | with `--stop`, ask that supervisor to terminate its active child process group and record `force_stop` without waiting for the turn to finish. It does not signal another run or a broad supervisor process group |
| `--task "…"`, `--task @file`, `--task @-` | task description, used if no resume seed and no kickoff |
| `--kickoff "…"`, `--kickoff @file`, `--kickoff @-` | explicit first message for the opening speaker: normally the partner, or the lead reviewer for `codex-review` |
| `--task-from-cmd "CMD"` | allocate the run, write initial state and run-info, then run `CMD` in `--cwd`. Send stdout as labeled task data when selected as the opening brief or added to a continuation. On failure, record `kickoff_error` and exit 1 |
| `--lead BACKEND:ROLE` | lead agent spec, default `claude:planner`. Supported backends: `claude`, `codex`, `gemini`, `copilot`, `opencode`, `agy`, `zcode` (read-only roles). May use the same backend as `--partner` |
| `--partner BACKEND:ROLE` | partner agent spec, default `codex:coder`. Supported backends: `claude`, `codex`, `gemini`, `copilot`, `opencode`, `agy`, `zcode` (read-only roles). May use the same backend as `--lead` |
| `--lead-model MODEL` | model name for the declared lead agent. Duet sends it with the selected backend syntax. Claude defaults to the `sonnet` alias when omitted. See [Same-backend peering](#same-backend-peering) for availability limits |
| `--partner-model MODEL` | model name for the declared partner agent. Duet sends it with the selected backend syntax. Claude defaults to the `sonnet` alias when omitted. See [Same-backend peering](#same-backend-peering) for availability limits |
| `--turns N` | max turns (default 2 — codex tries, claude reviews; the `force>` prompt at the end lets you push more rounds. Bump to 6+ for multi-step bugs) |
| `--sentinel STR` | convergence sentinel (default `<<<LGTM>>>`). A reply must also include an `LGTM rationale:` / `Rationale:` outside fenced code, and both agents must approve the same candidate revision in back-to-back turns |
| `--verify-cmd CMD` | optional shell command to check a convergence proposal. The command must exit 0 and leave the candidate revision unchanged for the approval to count. See [Stop conditions and force prompt](#stop-conditions-and-force-prompt). YAML key: `verify_cmd:` |
| `--cwd PATH` | working dir for both agents |
| `--sandbox` | Codex sandbox: `read-only`, `workspace-write`, `danger-full-access`. No-op for Claude, Gemini, Antigravity, Copilot, OpenCode, and ZCode |
| `--permission-mode` | Claude permissions: `default`, `acceptEdits`, `plan`, `bypassPermissions`. Gemini maps these to `--approval-mode default\|auto_edit\|plan\|yolo`. Antigravity uses a read-only tool profile in `plan` mode and native permission settings otherwise. No-op for Copilot, OpenCode, and ZCode |
| `--timeout SEC` | per-turn timeout. Without this flag the default scales with the run's effective reasoning levels: 900 normally, 1200 when any agent runs at `high`, 1800 at `xhigh`/`max` (a stderr note says when scaling applied). Precedence per config path: plain CLI — `--timeout` beats the derived default; `--config` — the file's `per_turn_timeout:` beats `--timeout`, which beats the derived default (file-wins matches `sentinel`/`sandbox`/`permission_mode`); `--continue` — `--timeout` beats the saved state value, and the derived default only lands for legacy states missing the key. `--codex-fast` never affects derivation (it only lowers one role's effort; the single per-run budget must still cover the slowest agent) |
| `--on-turn-timeout stop\|continue` | what a per-turn timeout does to the loop. `stop` (default) ends the run with `reason=timeout`. `continue` records the timeout block as that agent's reply and hands it to the partner — plus the worktree handoff/diff when the timed-out agent ran in a worktree — so the pair can still react (the review recipe defaults to `continue` so the reviewer reviews the coder's on-disk work). A second **consecutive** timeout still stops, a timeout on the final turn is terminal, and Ctrl-C beats continuation. Applies to automatic loop turns only: seed extraction and forced turns always stop on timeout. YAML key: `on_turn_timeout:` |
| `--runs-dir DIR` | where to save transcripts; default is `runs/` from the invocation directory, or `<cwd>/.duet/runs/` for a foreign `--cwd` |
| `--run-info-file FILE` | atomically publish schema-v1 launch JSON immediately after allocation; refuses an existing path. Contains only version/run ids, absolute run/state paths, and PID |
| `--config PATH` | YAML/JSON config (overrides most flags) |
| `--worktree` | run the partner agent in a throwaway git worktree on a fresh `duet/<run_id>` branch; the worktree is left intact at the end |
| `--no-worktree` | disable worktree creation, including the review recipe default |
| `--require-worktree` | fail closed with a durable `setup_error` instead of silently falling back to same-repo mode if reuse/creation fails |
| `--allow-worktree-fallback` | allow the legacy same-repo fallback; overrides the review recipe's strict setting |
| `--worktree-for partner\|lead` | which agent runs in the worktree (default: partner) |
| `--worktree-root PATH` | parent dir for new worktrees; lands at `<PATH>/<run_id>/`. Default: `<runs_dir>/<run_id>/wt/` (durable across reboots & OS temp cleaners). Pass `/tmp` or `$TMPDIR` for OS-temp behavior. OpenCode v2 peers instead get an independent `git clone` at `~/.duet/worktrees/<cwd-slug>/<run_id>/`, because v2 resolves git-worktree sessions to the main checkout |
| `--reasoning minimal\|low\|medium\|high\|xhigh\|max` | reasoning effort for both agents. A per-agent `reasoning_effort` in a `--config` file overrides this value for that agent. **Codex:** passes every explicit value unchanged as `-c model_reasoning_effort=<v>`. Model support varies, so Codex reports an unsupported level instead of duet silently changing it. Without `--reasoning`, Codex uses the selected model's native default. **Claude:** passes `--effort <v>`; `minimal` maps to Claude's lowest documented value, `low`, while `xhigh` and `max` pass through. **Copilot:** passes `--effort <v>`; `minimal` maps to Copilot's lowest documented value, `none`. **OpenCode:** v1 passes `run --variant <v>` with the level unchanged; v2 joins the level onto the model reference as `-m provider/model#<v>`. An unknown variant fails the turn with a model-resolution error. A v2 peer without an explicit model keeps native reasoning. Only high, xhigh, and max add prompt guidance. Duet prints a note in this case. **Antigravity:** passes `low`, `medium`, `high`, `xhigh`, and `max` unchanged with `--effort` and rejects `minimal`. The native model decides available levels. **ZCode:** writes the requested native reasoning level into a private provider profile; resumed peers retain their initial model/effort. **Gemini:** has no documented effort flag, so it emits no backend effort argument; high/xhigh/max only add prompt nudges (`think hard` / `think very hard` / `ultrathink`) for extra in-context guidance. |
| `--codex-fast` | Codex-only fast mode: pin **codex coder turns** to `model_reasoning_effort=low` and `model_reasoning_summary=concise`, regardless of `--reasoning` or per-agent `reasoning_effort`. Role-scoped to `codex:coder` so it can't silently downgrade a `codex:planner` / `codex:reviewer`; duet prints a stderr warning and treats the flag as a no-op when no codex coder is present. Claude turns and non-coder codex agents are untouched, so `--reasoning high --codex-fast` keeps the planner deep and the coder snappy. YAML key: `codex_fast: true` |
| `--no-codex-fast` | explicitly disable fast mode, including `codex_fast: true` from YAML/JSON or a value restored by `--continue` |
| `--trust-state` | with `--continue`, allow `state.json`-sourced `verify_cmd`, agent `extra_args`, extra access roots, and authority-widening sandbox/permission values to be replayed after you inspect and trust that run directory. Fresh CLI values override saved settings without requiring this flag |
| `--status RUN_DIR_OR_ID` | print a one-shot health summary of an existing run and exit. Accepts a path or a bare run id (`20260507-082801`); see [Output layout and status mode](#output-layout-and-status-mode). Read-only |
| `--json` | with `--status`, `--stats`, or `--report`, emit the corresponding schema-v1 JSON document |
| `--finding-reports` | request structured claim assessments and write local `review.md`; enabled by both review recipes; YAML key `finding_reports:` |
| `--no-finding-reports` | disable finding reports, including recipe, config, or continued-run settings |
| `--report RUN_DIR_OR_ID` | render saved finding assessments and executed checks as Markdown, or JSON with `--json`; read-only; exit 0 for readable state (including unavailable findings), 3 for read/format errors |
| `--resolve FINDING_ID` | with `--continue`, focus on a currently unresolved finding; repeat for multiple IDs. Defaults to two turns; explicit `--turns` must be at least two |
| `--feedback RUN_DIR_OR_ID` | explicitly save the latest human outcome for one run; requires both `--usefulness` and `--decision`; exit 0 on local success, 3 on failure |
| `--usefulness useful\|mixed\|not_useful\|unknown` | optional human judgment used with `--feedback`, never inferred from agent agreement |
| `--decision accepted_finding\|rejected_finding\|corrected_comment\|no_change\|not_applied` | self-reported review decision used with `--feedback`, separate from technical correctness |
| `--stats` | read the central curated metrics store and print an aggregate report; does not inspect or modify raw run directories |
| `--stats --json` | emit the stable `duet.metrics.report` JSON document |
| `--stats --refresh [PATH]` | explicitly import discoverable older `state.json` files into central metrics, then report. With no `PATH`, uses the default roots and known home index; with a path, imports that runs root. Refresh never runs commands or edits originals; duplicates are ignored |
| `--no-metrics` | disable collection of the new central metrics snapshot for this run |
| `--metrics-kind live\|test` | label a run for reporting (default `live`); manual evaluations belong under `test`. Dry runs are always counted separately |
| `--list [PATH]` | list all runs found under `PATH` (or under the default search paths if omitted: `./runs/`, `./.duet/runs/`, `~/.duet/runs/*/`). Every run dir registers a symlink at `~/.duet/runs/<cwd-slug>/<run_id>` at creation time, so a foreign-cwd run (`duet --cwd /other/proj …`) shows up in `duet --list` from anywhere. One row per run; runs found via both a cwd-relative path and a home-index symlink are deduped. Read-only — except a self-healing backfill writes the symlink for any pre-existing run dir it discovers (idempotent) |
| `--add-dir PATH` | extra path Claude, Gemini, Antigravity, or Copilot may access outside `--cwd` (repeatable). Claude, Antigravity, and Copilot receive `--add-dir`; Gemini receives `--include-directories`; Codex and OpenCode ignore this and should use backend-specific `extra_args` when needed. With `--worktree`, these four backends also receive the other agent's worktree path when it is outside their own cwd (see [Worktree mode](#worktree-mode)); this derived root is not part of `add_dirs`. YAML key: `add_dirs:` |
| `--quiet` | suppress live mirroring of subprocess stderr to your terminal |
| `--recap` | compact per-turn debug view; suppresses the live `│`-mirror and writes `recap.md` next to `transcript.md` |
| `--no-recap` | disable recap mode, including the review recipe default |
| `--dry-run` | preview without agent, kickoff, or verification commands; always enables preview even with `--config` containing `dry_run: false`. With recap enabled, no fake turn blocks are written |

---

## Central metrics

Central metrics are standalone, local snapshots for comparing runs on one
machine. Collection is enabled by default unless `DUET_METRICS=0`; configure
`metrics_enabled: false` or pass `--no-metrics` to opt out. A run may be
classified with `--metrics-kind live|test` (or YAML `metrics_kind:`), with
`live` as the default. `--dry-run` is always classified separately.
`DUET_METRICS=0` overrides config files and saved `--continue` settings, even
when they contain `metrics_enabled: true`.

The snapshot is written best effort to `~/.duet/metrics/runs/<UUID>.json` using
an atomic replace. It contains the duet version, bounded backend CLI version
probes, role, requested model, CLI-reported model when available, reasoning
requested/effective/backend values and transport, fast-mode effects, turn
budget, timing fields, per-turn prompt transport, prompt/output/handoff byte counts, and optional
provider-reported token and USD cost data. Missing values remain unknown and
are accompanied by coverage information. Codex remains on its current text
transport: absent actual-model, token, and cost metadata stays unknown. Duet
never guesses prices or converts bytes to token counts.

Snapshots contain no raw task, repository or folder name, filesystem paths,
prompts, errors, command text, session IDs, or credentials. A stable locally
salted opaque working-context identifier can group runs on the same machine;
it is not proof of a unique repository or anonymous user. A home-directory
permission or storage failure warns and does not fail the agent run.

`duet --stats` reads only the central snapshot directory. `--stats --json`
prints schema `duet.metrics.report`, grouping observations by duet/backend
versions, requested and reported models, reasoning values, roles, subagent
policy, and paired agent profiles. Missing historical subagent policies stay
unknown. It reports timing, verification, provider-usage coverage, and
skipped malformed, unreadable, unknown-schema, or duplicate snapshots.
Overflowing cost totals become `null` in JSON and `unknown (overflow)` in the
human report; timing medians use arithmetic that avoids overflow.
Legacy imports are counted separately and excluded from default live
performance groups. Dry-run, test, unknown-kind, and incomplete snapshots are
also excluded from those groups. Agreement between agents is an outcome signal
and does not establish correctness; these observations are not a controlled
vendor benchmark, and provider usage scopes may differ.

`--stats --refresh` explicitly imports older discoverable states without
running commands or editing source run directories. Without a path it scans
the default roots and known home index; `--stats --refresh PATH` scans the
specified runs root. Imports are deduplicated. Historic version, budget, and
live-versus-dry classification remain unknown when the old state cannot prove
them.
Refresh also recovers missing or stale metrics from new-format states, without
replacing a newer snapshot. The imported count includes recovered updates.
Invalid imported timestamps become unknown without aborting the refresh.

See [docs/METRICS.md](METRICS.md) for the snapshot fields and limitations.

## Finding reports

The review recipe enables local finding reports; other runs opt in with
`--finding-reports` or `finding_reports: true` in config. Each successful turn
can publish stable claim IDs, supported/refuted/unresolved agent assessments,
cited evidence, and objections. `duet --report RUN` rebuilds the report from
saved state without running commands. Private claim text stays in the run
directory, outside central metrics. Missing structured output remains visible.
When a turn recorded denied tool calls, `review.md` names the agent and its
total in an "Execution limits" line. The `review` recipe kickoff appears there
as `review-kickoff`.

Each unresolved finding carries a reason: `single_assessment` (only one agent
assessed it), `disputed` (one supported it and the other refuted it), or `open`
(both assessed it and at least one still marks it unresolved). The report and
`--report --json` show the reason and the count per reason. When a run ends
with unresolved findings, the `[duet] finding report:` line shows these counts
and a second line prints a `duet --continue RUN_DIR --runs-dir RUNS_DIR --resolve ID ...`
command with the real, shell-quoted run directory, its parent as `RUNS_DIR`, and
at most five IDs. See
[FINDINGS.md](FINDINGS.md) for the schema and limits.

`duet --continue RUN --resolve L1` preserves inherited IDs and focuses a new,
two-turn run on an unresolved finding. The original run and stop reason remain
unchanged; ordinary convergence, timeout, and force controls still apply.
`--feedback RUN --usefulness useful --decision corrected_comment` records an
optional human outcome, with only fixed-choice labels eligible for central
aggregation. See [FINDINGS.md](FINDINGS.md) for the schema, limitations, and
all feedback choices.

## Output layout and status mode

Each run produces:

```
runs/                                       # or <cwd>/.duet/runs/ for foreign --cwd
  20260506-194122/
    transcript.md                            # full conversation, human-readable
    recap.md                                 # compact per-turn debug view, if --recap
    review.md                                # local claim assessments, if finding reports enabled
    feedback.json                            # latest human outcome, only after --feedback
    state.json                               # task, agents, session_ids, history,
                                             # phase, finished_reason, duet_pid,
                                             # sentinel/sandbox/permissions/reasoning,
                                             # worktree/worktree_for/worktree_kind,
                                             # owned_worktree_path when eligible for a drop hint,
                                             # verify_cmd/last_verify if present,
                                             # recap_path if --recap,
                                             # continue_from for --continue runs
                                             # finding_reports/finding_baseline/finding_focus if enabled
    turn-01-codex-coder.stderr.log           # live stderr from each agent invocation
    turn-01-codex-coder.pid                  # PID file (only present while the turn runs)
    turn-01-verify.log                       # verify stdout/stderr and metadata, if --verify-cmd runs
    turn-01-verify.pid                       # PID file while the verify command runs
    turn-02-claude-reviewer.stderr.log
    …
    wt/                                      # the git worktree (if --worktree; OpenCode v2
    #                                            peers keep theirs at ~/.duet/worktrees/<cwd-slug>/<run_id>/)
```

The files above are the raw, agent-accessible run artifacts. They remain under
the configured `--runs-dir`; central metrics snapshots live independently at
`~/.duet/metrics/runs/` and are not symlinks into this tree.

When `--task-from-cmd` is used, `turn-00-kickoff.pid` exists while it runs and
`turn-00-kickoff.stderr.log` preserves diagnostics. If `--run-info-file` is
set, that separate caller-owned JSON file points to this run before kickoff.
The raw shell command is never written to launch metadata or `state.json`.

The per-turn `*.stderr.log` files record the stderr that Duet captures from
each peer, including Codex reasoning summaries, tool calls, and Claude
progress messages. If the terminal cannot keep up, the live view can skip
output. Read the log for the captured stderr. After the peer exits, Duet
waits up to 250 ms for inherited output. It then captures any bytes still
queued in the pipes before closing them.

`turn-00-extract-*` is the optional Claude seed-extraction call.
`turn-NN-forced-*` is a human-forced post-loop turn. When a timeout or
command error ends the run, Duet records it in `state.json["history"]` and
links the stderr log from a bounded error block in `transcript.md`.
The block includes the start and end of the error, up to 12,000 characters.
It also reports the number of omitted characters.

For a kickoff failure, the transcript and terminal error summary include a
bounded excerpt. Read `turn-00-kickoff.stderr.log` for the full subprocess stderr.

When `--verify-cmd` is configured, `turn-NN-verify.log` records the turn,
command, cwd, exit code, stdout, and stderr for each verification run.
`state.json` also records the continuation-critical safety knobs
(`sentinel`, `sandbox`, `permission_mode`, `add_dirs`, `reasoning`,
`codex_fast`, `per_turn_timeout`, `on_turn_timeout`) plus `verify_cmd` and a
capped `last_verify` summary. A turn that records a valid approval includes
the SHA-256 fingerprint in `state.json` under `history[].approval_revision`.
Use `duet --status` for the run result.

### Recap view

`--recap` replaces the verbose live `│` stderr mirror with one compact block per completed turn. While a turn is running, duet redraws a single line like:

```text
Turn 01 | codex-partner (coder) · running [00:14]
```

When the turn finishes, that line is replaced with the turn summary:

```text
Turn 01 | codex-partner (coder) · 18s · 2.1KB · 87 lines
RECAP:  Proposed sidecar recap.md with per-turn metadata.
FILES:  duet.py, docs/USAGE.md, README.md, scripts/smoke.sh
STATUS: ready-for-review · convergence: no
```

duet also writes `recap.md` next to `transcript.md`. The sidecar starts with the run dir, mode, and transcript path, then appends one Markdown block per turn. The full agent prose remains in `transcript.md`; `recap.md` is for humans only and is never fed back into agent prompts. Recap runs record `recap_path` in `state.json`, and `duet --status <run>` prints the recap path whenever `recap.md` is present.

In recap mode, duet asks each agent to begin every reply with:

```text
RECAP: <one short sentence describing what you produced this turn>
FILES: <comma-separated paths you touched or referenced, or "none">
STATUS: <one of: planning | implementing | reviewing | requesting-changes | ready-for-review | converged>
```

If an agent omits or mangles a header, duet derives a fallback from the reply. Fallback values are prefixed with `·` in `recap.md`, so `FILES: · duet.py` means duet inferred the file path instead of reading an agent-emitted `FILES:` header. Use `recap.md` to scan what each turn produced, `transcript.md` to read the full conversation, and `turn-*.stderr.log` to inspect the underlying CLI progress stream.

`--dry-run --recap` validates the flag path, prints the recap banner, initializes `transcript.md` / `recap.md`, and exits without synthetic turn blocks.

`state.json` includes both agents' session ids, rolling worktree metadata, and
enough turn history for `--continue` to pick the next speaker:

```bash
duet --continue runs/<ts> \
     --turns 4
```

`--continue` writes a fresh run directory; it does not mutate the old
transcript/state. If the old run used worktree mode, the new run reuses that
worktree path instead of creating a new branch. For runs created before
worktree metadata was persisted in rolling `state.json`, duet also checks for
the conventional `<run>/wt/` directory. Use `--task` or `--kickoff` to append
human guidance to the generated continuation prompt. Use `--task-from-cmd` to
append labeled command output as task data.

Duet picks the next speaker from loop and forced turns. If no loop turn ran,
Duet uses the saved opening slot, including lead-first runs of `codex-review`.
For an older Codex run without a saved session ID, Duet needs a successful
loop or forced turn from that peer before it can infer a resume handle.

### `--status RUN_DIR_OR_ID`

A one-shot health probe of any run. Read-only, suitable for cron / external pollers / Linear bots / tmux status lines. Accepts:

- a **path** (absolute or relative): `duet --status runs/20260506-194122/`
- a **bare run id** like `20260507-082801` — auto-resolved against the same default search paths as `--list` (`./runs/`, `./.duet/runs/`, `~/.duet/runs/*/`). The natural pairing: `duet --list` to scan, copy the id, `duet --status <id>` to drill in.

For automation, always add `--json`. Schema version 1 has these top-level keys:

```text
schema_version, kind, duet_version, run_id, run_dir, health, phase,
exit_code, turns_used, finished_reason, per_turn_timeout, active_turn,
last_completed_turn, last_timeout, tool_denials, artifacts, error
```

`kind` is `duet.status`; paths are absolute, timestamps are UTC RFC 3339, and
unavailable values are `null`. Phases are `kickoff_pending`,
`kickoff_running`, `turn_running`, `between_turns`, `awaiting_force`,
`finished`, or `unknown`. The document is curated: it never includes task
prompts, kickoff/verify shell commands, credentials, agent `extra_args`, or raw
state/history errors. Treat `schema_version`, not an exact `duet_version`, as
the compatibility boundary. `health` is `terminal`, `running`, `stuck`, or
`error`; `artifacts` contains `state`, `transcript`, `recap`, and `worktree`.
`per_turn_timeout` is the sanitized positive-integer budget saved for the run.
During a live turn, `active_turn.budget_seconds` repeats that budget and
`active_turn.remaining_seconds` reports the budget minus elapsed time, clamped
at zero. All three fields are `null` when saved state contains a missing or
invalid budget; status never performs arithmetic on the raw state value.
`turns_used` counts loop and forced turns after the peer call ends.
Seed extraction and forced turns enter `turn_running` after the resume check passes.
The prompt between forced turns uses `awaiting_force`.
`last_completed_turn.finished_reason` is that turn's sanitized outcome or
`null`. `last_timeout` uses the same sanitized turn shape and retains the most
recent timeout even when `--on-turn-timeout continue` absorbs it and a later
partner turn completes. Neither field exposes the saved error or raw history.
`tool_denials` is the number of tool calls that the backend denied in
successful loop and forced turns and in the `review` recipe kickoff. Seed
extraction is not counted. During turn 1, `last_completed_turn` can be the
kickoff entry. `last_completed_turn` and `last_timeout` each have
their own `tool_denials` count; `active_turn` has none. In state that Duet
writes, `last_timeout.tool_denials` is always `null`, because a failed or
timed-out call records nothing. The total counts only
turns whose backend reports denials on completed turns (Claude, plus an
Antigravity turn that explicitly returns an empty `denied_actions` list;
nonempty Antigravity denials stop with `agent_error` and record nothing on the
failed turn), so `0` does not cover Codex or other backends. The value is
`null` when no turn recorded the field, for example with other backends,
Antigravity clean turns that omit `denied_actions`, dry runs, or older Claude
CLIs. A value above zero means that some checks that needed the denied tools
did not run. Status never shows tool names, commands, or tool input. Invalid
saved values become `null`.

The matching launch handoff is written by `--run-info-file FILE` with
`schema_version: 1`, `kind: duet.run`, `duet_version`, `run_id`, absolute
`run_dir`, absolute `state_path`, and `pid`. It is written atomically and FILE
must not already exist.

```bash
$ duet --status 20260506-194122
[duet] /Users/.../runs/20260506-194122
  turns_used:      3
  finished_reason: None
  turn_timeout:    1200s
  recap:           /Users/.../runs/20260506-194122/recap.md
  in-flight turn:  turn-04-claude-planner
    pid:           44967  (alive: True)
    started:       2026-05-07T06:40:43Z  (171s ago)
    budget:        1200s  (1029s remaining)
    last stderr:   2026-05-07T06:43:32Z (15909 bytes)
```

Exit codes:

| exit | meaning |
|---|---|
| `0` | terminal run (`finished_reason` set, including convergence, limits, timeout, agent/kickoff/setup failures) |
| `1` | running — either an in-flight turn (`.pid` file present) or between turns / awaiting `force>` (verified via `state["duet_pid"]` matching a live duet process) |
| `2` | stuck/crashed — no `.pid` file, no `finished_reason`, AND duet's recorded PID is gone or the PID has been recycled by an unrelated process |
| `3` | `--status` itself errored (bad path, malformed `state.json`) |

The exit-1 vs exit-2 distinction relies on `state.json["duet_pid"]` plus a cmdline check (`/proc/<pid>/cmdline` on Linux, `ps -o command=` on macOS/BSD). Runs from before the `duet_pid` field shipped fall through to a conservative exit-2 with a one-line note.

### `--stop RUN_DIR_OR_ID`

Use `duet --stop <run>` for a graceful stop. Duet sends a dedicated signal to
the exact supervisor PID. This has the same first-Ctrl-C behavior: the active
turn can finish, and the run then records `finished_reason=force_stop`.
Repeated graceful stop requests stay graceful. They do not trigger the
double-Ctrl-C hard-exit path.

Use `duet --stop <run> --immediate` when the active turn must end now. Duet
sends `SIGTERM` to the exact supervisor PID. That supervisor terminates only
its tracked active child process group. It then records
`finished_reason=force_stop`.

Both forms fail closed. Duet refuses an invalid PID, PID 1, a stale PID, a
terminal run, a reused PID, a foreign process, or a run without saved
process-start identity. A bare run ID that exists under multiple roots is also
refused. Pass an explicit path for that case. Duet also refuses when the
platform cannot prove the start identity. The command never uses `pkill`,
`killall`, process-name matching, or a broad supervisor process group.

Stop exit codes are `0` when the request was sent, `2` when identity or run
state made the stop unsafe, and `3` for lookup or unreadable-state errors.
After exit `0`, poll `duet --status <run> --json` until the run is terminal.
There is one TTY limitation. A signal does not reliably wake the blocking
`force>` input on all platforms. If status remains `awaiting_force`, press
Enter in the original duet terminal or close its stdin. Duet then records
`force_stop`. `--immediate` has the same limitation at this prompt because no
child process is active.

### `--list [PATH]`

Multi-row companion to `--status`. With no path, `--list` scans the three places duet writes runs (`./runs/`, `./.duet/runs/`, `~/.duet/runs/*/`) and prints one row per run dir, newest first. With an explicit path, it scans only that directory.

```bash
$ duet --list
      run id           status          turns  activity  dir
      ---------------  --------------  -----  --------  ---
  ✅   20260507-082801  converged       2      3h ago    /Users/.../runs/20260507-082801
  🟢   20260507-180412  in-flight       1      4s ago    /Users/.../.duet/runs/20260507-180412
  ⚠   20260506-234519  stuck (no pid)  1      18h ago   /Users/.../runs/20260506-234519

  3 run(s). Per-run health: duet --status <run-id>
```

Status emoji map: ✅ converged · ⏰ max_turns · 🔴 force_stop · ⏱ timeout · ⚠ agent_error / revision_changed / crashed / stuck · 🟢 running (in-flight or between turns) · ❓ unknown. Same vocabulary as `--status`, packed for the table column. The "activity" column is the most-recent mtime across `state.json`, `turn-*.pid`, and `turn-*.stderr.log`.

`duet --cwd /other/project …` records its run under `/other/project/.duet/runs/<id>/`, but it also drops a symlink at `~/.duet/runs/<cwd-slug>/<run_id>/` so the run is visible to `duet --list` (and `duet --status <run_id>`) from any cwd. Runs surfaced via both the cwd-relative path and the home-index symlink show as one row (deduped on resolved real path); the cwd-relative path wins for display because that's usually the more informative one. Runs created before this index existed get backfilled the first time `--list` walks their dir — idempotent and silent.

Use `--list` to triage ("which runs are still alive?") and `--status <run-id>` to drill into one specifically.

---

## How session memory works

- **Resume flag placement**: `--resume-claude` and `--resume-codex` normalize the run into the corresponding handoff workflow instead of depending on whichever slot the flags happened to use. Claude resume is normalized to `claude-lead` because duet asks Claude for the latest message before the loop. Codex resume is normalized to `codex-partner`, retaining its prior context. The recipe determines speaking order as described under [Codex-only review](#codex-only-review). If the backend was already in that conventional slot, duet preserves its role; if duet has to move/create it, the slot default role is used (`planner` for lead, `coder` for partner). Model selection stays with the declared agent before normalization; see [`--lead-model` and `--partner-model`](#cli-flags).
- **Claude**: each call uses `claude -p ... --model <model> --output-format json` and sends the message on standard input. With the default Claude lead, an omitted model defaults to `sonnet`, including with `--resume-claude`. Pass `--lead-model <model>` to change that default. Explicit CLI or YAML model selections stay with their declared agents when slots move. Resumed calls also add `--resume <session_id>`. We capture `session_id` from the JSON wrapper and reuse it. In a fresh run with two new sessions, both peers receive the opening brief as described above. Later turns receive the latest handoff. Claude keeps its thread in its session.
- **Codex**: first call is `codex exec`. Duet then scans Codex's stderr for a `session id: <uuid>` line and persists the UUID to both the live `Agent` and `state.json`. Subsequent calls are `codex exec resume <uuid>` when a UUID was captured (parallel Codex sessions sharing the cwd are safe in this mode — Codex looks the session up by id, not recency). When no UUID was captured (older Codex builds, parser regressions, or continuing an older run that pre-dates UUID parsing), duet falls back to `codex exec resume --last` in the same `--cd`, which is keyed on "most recent in cwd". **In the `--last` fallback mode, don't run other codex sessions in that cwd while a duet is running** — they'd compete for recency. For `codex`/`codex` peers sharing one effective cwd, duet is stricter: Duet rejects a cwd-keyed resume before the call. If a first call returns a reply without a UUID, Duet saves the reply for diagnosis and records `setup_error`. The unsafe session handle is discarded. `--worktree` gives one duet Codex peer its own cwd; in fallback mode a parallel Codex session inside that same worktree can still race.
- **Gemini**: each call uses `gemini -p ... --output-format json`, and resumes with `gemini --resume <session_id> -p ...`. Duet requires JSON output with `session_id`; if the installed Gemini CLI omits it, duet stops with `agent_error` because it cannot preserve multi-turn memory safely.
- **Antigravity**: Duet reads the conversation UUID and reply from a successful JSON stream result. Use `--continue` with the original plan setting and the local receipt Duet stores under `~/.duet/agy-sessions/`. A dry run creates no receipt. Start a fresh run if the receipt is missing or if you need to change the plan setting.
- **Copilot**: each call uses `copilot -p ... --output-format json`, and resumes with `copilot --resume=<session_id> -p ...`. Duet reads the final `result.sessionId` from Copilot's JSONL stream and persists it to the live `Agent` and `state.json`. If the installed Copilot CLI omits `sessionId`, returns malformed JSONL, or reports a nonzero `result.exitCode`, duet stops with `agent_error` because it cannot preserve multi-turn memory safely.
- **OpenCode**: each call uses `opencode run --format json` (v1 adds `--dir <cwd>`; v2 adds `--standalone` and takes the project from the process cwd), and resumes with `opencode run -s <sessionID> ...`. Duet reads the top-level `sessionID` from OpenCode's JSONL event stream and persists it; the id is stable across turns (OpenCode does not rotate it), so resume is robustly id-keyed and two OpenCode agents can safely share one cwd. **`opencode run` exits 0 even when the model or a tool errors** — the failure is an `{"type":"error"}` event in the stream — so duet inspects the events and stops with `agent_error` on an error event or a missing `sessionID` rather than forwarding a broken reply.

---

## Stop conditions and force prompt

| trigger | result |
|---|---|
| both agents approve the same candidate revision in back-to-back turns | `reason=converged` |
| `--turns` reached | `reason=max_turns` |
| a forced turn completes two back-to-back approvals of the same candidate revision | `reason=converged_after_force` |
| press Enter or send EOF after a forced turn without a matching approval pair | `reason=forced_continuation` |
| the final candidate differs from the approved revision, or Duet cannot read it to confirm convergence | `reason=revision_changed` |
| Ctrl-C once | finishes current turn, exits with `reason=force_stop` |
| Ctrl-C twice | hard exit (130) |
| `duet --stop RUN` | validates and signals only that run's supervisor; finishes the current turn, then exits with `reason=force_stop` |
| `duet --stop RUN --immediate` | validates and signals only that run's supervisor; terminates its active child process group, then exits with `reason=force_stop` |
| per-turn agent timeout, `--on-turn-timeout stop` (default) | turn rc=124 or timeout exception, error inserted, loop stops with `reason=timeout` |
| per-turn agent timeout, `--on-turn-timeout continue` (review recipe default) | the timeout block becomes that agent's reply and the partner takes the next turn; a second consecutive timeout, a timeout on the final turn, or a Ctrl-C during the timed-out turn still stops with `reason=timeout`. Seed extraction and forced turns are always terminal on timeout |
| agent command failure, malformed required output, or Antigravity headless permission denial | error inserted, loop stops with `reason=agent_error` |
| Codex peers share a working directory and a peer requires a cwd-keyed resume | Duet stops with `reason=setup_error`. A refusal before the call adds a `setup_error` transcript block. The launch exits 1 and `--status` reports the terminal run with exit 0 |
| a ZCode peer fails its launch check | error names the agent and the fix, no agent runs, run stops with `reason=setup_error` and exit code 1; for a peer in a worktree, the MCP check runs after the configured kickoff command; `--dry-run` skips the check |

`force_stop` is reserved for intentional human interruption: Ctrl-C or a
user-requested force-prompt stop. Agent/runtime failures are recorded as
`timeout` or `agent_error`, so `state.json`, `duet --status`, and `duet --list`
do not make them look like a deliberate stop.

After any normal exit, if stdin is a TTY:

```
[duet] loop ended (reason=converged). Press Enter to finish, or type feedback to force another turn (your text is appended as a human-feedback message and sent to the next agent):
force>
```

Press Enter to accept; type anything to inject a synthetic human-feedback turn and force the next agent in rotation to respond. The forced prompt includes the previous agent reply plus your feedback, so the next agent can review the existing work and appended worktree handoff block without you pasting the transcript back in. Then it asks again. Each forced turn is preserved in the transcript marked `human — force-feedback` and `<agent> — forced`.
If Duet refuses the resume before the peer call, the transcript preserves the feedback and records the refusal under `<agent> — setup_error`.

A convergence proposal needs `<<<LGTM>>>` on its own line and an
`LGTM rationale:` or `Rationale:`. Both must be outside fenced code.
Duet accepts convergence after different agents approve the same candidate
revision in consecutive turns. An ordinary reply or failed verification
breaks the pair. A valid approval on a changed revision starts a new pair.
Duet checks the revision again after the final handoff and any force prompt.
This check also runs in noninteractive sessions.

The candidate comes from the selected worktree, or from `--cwd` when there
is no worktree. Duet computes a SHA-256 fingerprint over file paths, file
contents, executable bits, symbolic link targets, and directories. In Git, the
fingerprint covers tracked and non-ignored untracked files in that directory,
submodule directories, and untracked embedded repositories. The scan uses the
candidate checkout's index even when another Git command launched Duet.
If a directory replaces a deleted regular file, only its Git-visible children count.
Outside Git, or when Git ignores the candidate directory itself, it covers the
whole directory contents. Duet excludes Git metadata and its own run files.

If Duet cannot hash part of the candidate, it ignores the approval. It adds
a note that names the path and the cause. Examples are a directory that Git
cannot open and a file type that Duet cannot hash, such as a FIFO. Make the
path readable or remove it. In Git, you can also ignore the directory. The
note goes to the transcript and the next agent prompt. `state.json` does not
store it.

A forced turn can pair with the last automatic turn's valid approval if
both apply to the same revision. If the candidate changes, the two agents
must approve the new revision. A continued run starts with a fresh pair.

Agent agreement can include code that neither agent ran. For example, Duet's
default permission mode for Claude, `acceptEdits`, can deny the Bash tool in
`claude -p`.
The prompts ask each agent to name the checks that either agent ran. Each
check needs who ran it, its command, and its result. A claim that depends on a
check with no command and result in the conversation is unverified.
Duet cannot confirm that an agent followed these instructions.

When Claude reports denied tool calls in a turn, Duet appends one note to that
reply. The note goes to the transcript and to the partner's next message:

```text
[duet] note: claude-reviewer was denied 2 tool call(s) this turn (Bash×2). Checks that needed them did not run; treat dependent claims as unverified.
```

The note never blocks convergence. Duet detects convergence on the agent's own
reply text, before it adds the note. `state.json` stores only tool names and
counts for each turn, never tool input. Antigravity behaves differently in
headless mode: because `agy` aborts a turn immediately on denial, Duet treats
any nonempty `denied_actions` list as a failed turn (`agent_error`) instead of
accepting truncated text or an approval.

After a non-dry run that ends with `converged` or `converged_after_force`,
Duet prints this line:

```text
[duet] note: converged means both agents agreed; it is not an independent review. Review the final diff in a fresh context and run its checks before you merge.
```

After any non-dry run in which a turn recorded denials, Duet also prints the
run total and says that the claims that need those tools are unverified. The
total counts successful loop and forced turns and the `review` recipe kickoff,
but not seed extraction. Dry runs print neither note.

With `--verify-cmd`, Duet runs the command only when the reply contains a
convergence proposal. The approval counts when the command exits 0 and the
candidate fingerprint is the same before and after it runs. A nonzero exit,
timeout, or execution error breaks the pair. Duet adds a capped verification
failure block to the transcript and the next agent prompt.
If the command changes the candidate, Duet ignores the approval. The note
lists up to five added, removed, or changed paths, then `+N more`. The command
must leave the candidate unchanged. In Git, ignore the files it writes.
Outside Git, write them outside the candidate. If Duet cannot compute the
fingerprint, the note names the path and the cause instead. A successful
command still records exit code 0 and a `[duet verify passed]` block.
Repeated rejected approvals can reach the `--turns` limit. `--dry-run`
simulates convergence and shows the configured command without executing it.

While duet is at the `force>` prompt, `duet --status RUN_DIR` from another terminal returns exit 1 with `state: between turns / awaiting force> prompt`.

---

## Codex sandbox and network access

Backend safety flags are adapter-specific. `--sandbox` is sent only to Codex.
`--permission-mode` is sent to Claude as-is; for Gemini, duet maps
`default -> --approval-mode default`, `acceptEdits -> --approval-mode auto_edit`,
`plan -> --approval-mode plan`, and `bypassPermissions -> --approval-mode yolo`.
Gemini extra roots from `--add-dir` / `add_dirs:` are emitted as
`--include-directories`. Antigravity receives `--add-dir` for extra roots.
Use Antigravity's `plan` mode to omit editing and terminal tools. Otherwise
Antigravity applies its native permission settings. Duet rejects Antigravity
`extra_args`. Copilot receives `--add-dir` for extra roots and runs
in non-interactive mode with `--allow-all-tools`; use Copilot `extra_args` for
additional `--deny-tool`, URL, or path policy. OpenCode permissions are
likewise native: duet runs `opencode run --auto` so
tool-using turns don't hang, scopes the project with `--dir <cwd>` on CLI v1
(v2 takes the project from the process cwd), and has no
`add_dirs:` equivalent (OpenCode operates on the whole project); use
OpenCode `extra_args` for narrower tool/permission policy. A `#variant`
suffix in `model:` is rejected for OpenCode; set `reasoning_effort` or
`--reasoning` instead (duet owns the model#variant suffix on v2). Duet sets
`subagent_depth: 0` (top-level on v1; `experimental.subagent_depth` plus a
`subagent` permissions deny on v2) and checks the native config before each
turn — on v2 through `--standalone`, the only path where the inline override
reaches config. The v2 check rejects any source that allows or asks for
`subagent` or `task`, including action patterns with `*` and `?`.
It checks top-level and agent-scoped rules, including legacy permission maps.
Other pattern characters are literal, and action matching is case-sensitive.
A v2 peer running in Duet's worktree also carries an `external_directory` deny
for OpenCode's native external-directory requests. These controls do not provide an operating system sandbox.
If managed settings override the policy or the check fails, the peer does not start.
Remote `--attach` and the old permission-bypass flag are incompatible with the
[subagent policy](SUBAGENTS.md).

duet runs Codex with `--sandbox workspace-write` by default (configurable via `--sandbox` / YAML `sandbox:`). That sandbox **blocks outbound network by default** as a security feature — DNS, HTTPS, anything. So `gh`, `curl`, `npm install`, `pip install`, web APIs, etc. all fail from inside codex turns unless you opt in. Symptom looks like:

```
error connecting to api.github.com
check your internet connection or https://githubstatus.com
```

Codex's `exec resume` subcommand does not accept the `--sandbox` flag. On every
resumed Codex turn, duet therefore reasserts the selected policy with the
supported `-c sandbox_mode="<mode>"` override. This applies both a sandbox
restored by `--continue` and a fresh `--sandbox` override instead of silently
falling back to Codex's invocation or user-config default.

To enable network for a run, pass codex this config override via the codex agent's `extra_args` in your YAML:

```yaml
agents:
  - name: codex-partner
    backend: codex
    role: coder
    extra_args: ["-c", "sandbox_workspace_write.network_access=true"]
```

`duet.example.yaml` ships with this on. Remove the entry to keep strict network isolation (e.g. for analysis-only or air-gapped runs).

The other two sandbox modes:

- **`read-only`** — read-only filesystem, no network. Good for review/analysis runs.
- **`danger-full-access`** — filesystem + network unrestricted. Rarely the right choice when `workspace-write + network_access=true` covers the same surface but keeps writes scoped.

Source: [`[sandbox_workspace_write] network_access`](https://github.com/openai/codex) in codex-rs.

### Codex fast mode

`--codex-fast` (CLI) or `codex_fast: true` (YAML) pins **codex coder turns** in this run to `model_reasoning_effort=low` and adds `model_reasoning_summary=concise`. It overrides `--reasoning` and per-agent `reasoning_effort` for `codex:coder` agents only — Claude turns and non-coder codex agents (planner, reviewer, custom roles) keep whatever effort you set. Fast mode uses `low`, not `minimal`, because current Codex tool-enabled runs reject `minimal` effort.

`--no-codex-fast` is the explicit off switch. It overrides `codex_fast: true`
from a YAML/JSON config and disables fast mode restored by `--continue`.

This role scoping is deliberate: it stops `--reasoning max --codex-fast --lead codex:planner` from silently running the planner at low effort. If no codex agent has role `coder` in your run, duet prints a `WARNING` to stderr and treats `--codex-fast` as a no-op. If only some codex agents are coders, duet prints a `note:` listing the non-coder codex agents that keep their normal effort.

Escape hatch: if you really want fast on a non-coder codex role, set per-agent `reasoning_effort: low` in YAML for that agent.

Use it when:

- You want a cheap/snappy implementation pass and let the Claude planner do the heavy thinking. `--reasoning high --codex-fast` with the default `claude:planner + codex:coder` is the canonical combo.
- You're iterating on a tight feedback loop and don't need codex to deliberate over every change.

Skip it when the codex side is the one doing the careful reasoning (e.g. `codex:reviewer` reading a long diff, or `codex:planner` driving the work).

---

## Worktree mode

`--worktree` creates a git worktree on a fresh `duet/<run_id>` branch and runs the partner there. The lead keeps editing the original repo (or, with `--worktree-for lead`, you flip it). After every worktree-agent turn duet appends a handoff block and diff to that agent's reply, so the other agent sees what actually changed — not just what the worktree agent claims changed.

By itself, `--worktree` preserves the legacy warning + same-repo fallback when
setup fails. Add `--require-worktree` to fail closed with a durable
`setup_error`; the `review` recipe enables this strict mode. Use
`--allow-worktree-fallback` only when same-repo edits are acceptable.

The handoff block names the exact worktree path and branch, warns that the receiving agent's current cwd may be a clean checkout, and gives project-agnostic review commands:

```bash
git -C <worktree-path> status --short
git -C <worktree-path> diff HEAD
```

Project-specific test commands belong in `CLAUDE.md` / `README` — the handoff stays generic so it works in any project. The diff section then includes `git status --short` + `git diff --stat` + truncated `git diff HEAD`, plus fenced previews of untracked text files.

Duet takes the candidate revision from the selected worktree. It runs
`--verify-cmd` in the same directory. Without a worktree, both use `--cwd`.

### Access to the worktree from the other agent

The worktree can sit outside the other agent's cwd. This happens with an
explicit `--runs-dir` or `--worktree-root` outside `--cwd`, and with an OpenCode
v2 clone under `~/.duet/worktrees/`. The default layout (`<cwd>/.duet/runs`) is
inside the cwd and needs nothing extra.

On every call, Duet adds the worktree path to the roots of a Claude, Gemini,
Antigravity, or Copilot agent that does not run in the worktree. Claude,
Antigravity, and Copilot get `--add-dir`. Gemini gets `--include-directories`.
Duet skips a path that equals
or sits inside the agent's own cwd or an existing `add_dirs` entry. Without this
grant, a Claude reviewer is denied `Read` on the worktree.

Duet derives this grant at call time. It never writes it to `add_dirs`,
`state.json`, metrics, or status. `--continue` restores `add_dirs` as saved,
needs no `--trust-state` for the grant, and derives it again from the saved
worktree path.

An added root is writable too. Under Claude `acceptEdits`, the agent that does
not run in the worktree can edit its files, as it can already edit its own cwd.
Use `--permission-mode plan` for a Claude agent that must not edit.

Codex, OpenCode, and ZCode get no derived root. Codex reads outside its cwd in
its sandbox. OpenCode has no per-call extra-root flag, and its v2 peer policy
denies external directories by design. ZCode peers are read-only and use their
own permission checks.

### Where the worktree lives

By default the worktree lands at `<runs_dir>/<run_id>/wt/`, beside the run's `transcript.md` and `state.json`.
OpenCode v2 peers receive an independent `git clone` at `~/.duet/worktrees/<cwd-slug>/<run_id>/`, on branch `duet/<run_id>`.
OpenCode v2 can resolve linked worktrees to the main checkout, as verified on v2.2.5.
The clone starts at the source checkout's committed `HEAD`, including when the source is a linked worktree.
When `--cwd` names a subdirectory, Duet clones its repository root and starts the peer at the clone root.
The other peer keeps the requested `--cwd`. Merge with `git fetch <clone> <branch> && git merge FETCH_HEAD`.
Duet prints a clone drop hint only during the invocation that created it. Two reasons for the default:

1. **Durability.** OS temp-dir cleaners (`periodic` on macOS, `systemd-tmpfiles` on Linux, reboot-time `/tmp` wipes on some distros) can erase a worktree mid-run on long duets. Living under `runs/` survives all of that.
2. **Forensics.** Coming back a week later, the transcript, state, and the actual code state of that run sit in one folder.

To override, use `--worktree-root PATH`. The worktree lands at `<PATH>/<run_id>/`. Use separate roots when different repositories can share a run ID. Existing destinations fail setup. Pass `/tmp` (or `$TMPDIR`) if you want the old throwaway-temp behavior.

Duet keeps any existing `<runs_dir>/.gitignore`. Otherwise, it creates one
with `*` to keep run artifacts out of `git status`. Duet skips creation if
`<runs_dir>` is or contains `--cwd` or a reused worktree.

### Cleanup

`state.json` records `worktree_kind` as `clone` or `linked`, or `null` when unknown.
`owned_worktree_path` records the path eligible for a drop hint, or `null`.
`--continue` never restores clone ownership, even with `--trust-state`.
Linked ownership can survive continuation when Git confirms repository membership and the saved `duet/` branch.
The same checks apply to legacy linked states without ownership fields.
An explicit `--worktree-path` clears ownership, even for the same path.
Supplied paths receive no drop hint. Cleanup hints quote shell arguments and do not probe the backend CLI.
The default clone slug comes from the source checkout root.
Normalization and truncation can give different roots the same slug. Existing destinations fail setup.

The worktree is **not deleted** when duet exits — you'll see merge / drop instructions printed at the end:

```
[duet] worktree left intact at runs/20260506-202021/wt (branch duet/20260506-202021).
        review: git -C runs/20260506-202021/wt diff HEAD
        merge:  git -C /your/repo merge duet/20260506-202021
        drop:   git -C /your/repo worktree remove runs/20260506-202021/wt && git -C /your/repo branch -D duet/20260506-202021
```

If `--cwd` is not a Git repository, ordinary runs warn and fall back to same-repo mode.
`--require-worktree`, including both review recipes, stops with `setup_error` instead.

---

## After a run finishes

When duet exits — converged, max-turns, force-stopped, timed out, hit an agent error, or you Ctrl-C'd — the run dir is preserved at `<runs_dir>/<run_id>/`. Three things to do, usually in order:

### 1. See what happened

```bash
# Health summary (works on a bare run id from anywhere on PATH)
duet --status 20260507-191155

# Compact turn-by-turn recap, when the run used --recap
less <runs_dir>/20260507-191155/recap.md

# Full transcript: every agent turn, the kickoff seed, the auto-appended diffs
less <runs_dir>/20260507-191155/transcript.md

# Codex's live reasoning trace (often huge — multi-MB on heavy turns)
less <runs_dir>/20260507-191155/turn-01-codex-partner.stderr.log

# Or scan all your runs at once
duet --list
```

### 2. Apply, iterate, or discard the changes

#### Fastest finalize: let claude commit, push, and open the PR

When both agents approved the same revision with rationale-backed
`<<<LGTM>>>` turns, claude already has the full diff and the spec in its
session context — it reviewed every turn. Convergence is pair agreement, not
an independent review. Before you merge, review the final diff in a fresh
context and run its checks. Check `tool_denials` in `duet --status RUN --json`
too. The
quickest way to land the work is to resume claude interactively and just
ask:

```bash
CLAUDE_SID=$(jq -r '.agents[] | select(.backend=="claude") | .session_id' \
                 <runs_dir>/<id>/state.json)
claude --resume "$CLAUDE_SID"

> If needed, create a topic branch first. Commit the changes from our duet
> with a clear message that summarises what we did, push the branch, and open
> a PR against main with a description that links back to the spec we agreed
> on. Follow docs/AGENT_WORKFLOW.md; do not push directly to main or master.
```

claude already knows the spec, exactly what codex changed (it reviewed the
auto-appended diff each turn), and the convergence verdict. With `gh` on
PATH it'll typically run something like:

```bash
git add -A
git commit -m "<concise summary based on the spec>"
git push -u origin HEAD
gh pr create --fill --base main
```

Use this shortcut when:
- Both agents approved the same revision in rationale-backed `<<<LGTM>>>` turns.
- You're fine with claude composing the message + PR description.
- You'll skim the resulting commit / PR but don't need to micro-stage.
- The final merge will still happen through the PR after all required checks
  pass; follow `docs/AGENT_WORKFLOW.md` and do not use this shortcut to push
  directly to `main`.

Skip it and use Case A/B below when:
- You want to read the diff carefully and decide hunk-by-hunk.
- You want to split codex's work across multiple commits.
- You're targeting a non-default base branch, a draft PR, or specific
  labels/reviewers/assignees.

#### Manual review path

There are two manual cases — figure out which one you're in by reading `state.json`'s `worktree` field:

```bash
jq '{worktree, worktree_branch, finished_reason}' <runs_dir>/<id>/state.json
```

#### Case A — `worktree: <some-path>` (you ran with `--worktree`)

Codex edited a fresh `duet/<run_id>` branch in that worktree. Your working copy is untouched. From the host repo:

```bash
cd <project>

# Review
git -C <runs_dir>/<id>/wt diff main

# Pick one:
git merge duet/<id>                           # accept — fast-forward or merge commit
git branch -D duet/<id>                       # reject — branch is gone

# Either way, clean up the worktree:
git worktree remove <runs_dir>/<id>/wt

# duet prints the exact merge/drop commands at end-of-run; copy them.
```

This is non-destructive — your working copy never sees codex's edits unless you `git merge`.

#### Case B — `worktree: null` (you ran without `--worktree`)

Codex edited the working copy directly. Changes are sitting uncommitted in your repo.

```bash
cd <project>

# Review
git status --short
git diff                          # full unified diff
git diff --stat                   # one-line per file

# Pick one:
git add -A && git commit -m "duet: …"   # keep everything
git restore .                            # discard everything
git add -p                               # selective (interactive)
```

> ⚠ Quick tip: case B is a destructive default. If you change your mind after `git restore`, codex's edits are gone (the run dir's transcript still has them, but you'd be re-applying by hand). For any non-trivial run, prefer `--worktree` so "rejection" is just `git branch -D`.

### 3. Continue the conversation (optional)

The shortest path is `--continue`. It reads the prior `state.json`, restores
the same agent names/roles/session ids, restores saved run knobs such as
`sentinel`, `sandbox`, `permission_mode`, `add_dirs`, `reasoning`, `codex_fast`,
`per_turn_timeout`, and `on_turn_timeout`, reuses the saved worktree when
present, and starts with the agent who should speak next:

```bash
RUN=<runs_dir>/20260507-191155

duet --continue "$RUN" \
     --turns 4
```

Notes:
- The argument accepts the same path-or-bare-id forms as `--status`.
- Pass at most one of `--task`, `--kickoff`, and `--task-from-cmd`. The first two supply human guidance. The command supplies task data.
- Continuation creates a new run directory whose `state.json` includes `continue_from`. Both agents must approve the candidate in the new run.
- If the old run used worktree mode, duet reuses that worktree. To override which agent owns it, pass `--worktree-for lead` or `--worktree-for partner`.
- `state.json` is inside the run directory and may have been writable during the original run. `--continue` refuses to replay a saved `verify_cmd`, agent `extra_args`, non-empty `add_dirs`, `danger-full-access`/unknown sandbox, or `bypassPermissions`/unknown permission mode unless you pass `--trust-state` after inspecting that file. Safe saved values (`read-only`/`workspace-write` and `default`/`acceptEdits`/`plan`) still restore normally. Fresh `--verify-cmd`, `--sandbox`, `--permission-mode`, or `--add-dir` values count as explicit user overrides.
- Pass `--no-codex-fast` when you want to disable a saved `codex_fast: true` value for the continued run.
- Don't run other Codex sessions in the relevant cwd/worktree between runs if the prior run's `state.json` has no Codex `session_id` (i.e. it pre-dates UUID parsing or never managed to capture one) — that continuation will fall back to `codex exec resume --last`, which is cwd-based. When a UUID was captured, continuation pins to it and parallel Codex sessions in the same cwd are safe.

You can also drop into a single agent without duet:

```bash
# Talk to claude alone, full context preserved
claude --resume "$CLAUDE_SID"

# Or hand codex a one-off in the same cwd. Prefer the captured session id
# from state.json so it isn't ambiguous which codex session you're resuming;
# fall back to `--last` for older runs that didn't capture one.
CODEX_SID=$(jq -r '.agents[] | select(.backend=="codex") | .session_id // empty' \
    runs/<id>/state.json)
( cd <project> && \
  if [ -n "$CODEX_SID" ] && [ "$CODEX_SID" != "codex-current" ]; then \
    codex exec resume "$CODEX_SID" \
        "Now also write a unit test for the new error path."; \
  else \
    codex exec resume --last \
        "Now also write a unit test for the new error path."; \
  fi )
```
