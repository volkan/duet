# Duet command-line guide

Start with a [read-only review](../README.md#review-only) or
[review and fix](../README.md#review-and-fix). Use this guide to choose
agents, set limits, and check the result.

## Contents

- [Installation](#installation)
- [Upgrade](#upgrade)
- [Other ways to start](#other-ways-to-start)
- [Debate a decision](#debate-a-decision)
- [Drive duet from any tool, any folder](#drive-duet-from-any-tool-any-folder)
- [Plugin entry points](#plugin-entry-points)
- [Real loop test](#real-loop-test)
- [Same-backend peering](#same-backend-peering)
- [Antigravity peers](#antigravity-peers)
- [Review only](#review-only)
- [Review and fix with Codex only](#codex-only-review)
- [Subagent policy](SUBAGENTS.md)
- [CLI flags](#cli-flags)
- [Central metrics](#central-metrics) and [finding reports](#finding-reports)
- [Output layout and status mode](#output-layout-and-status-mode)
- [How session memory works](#how-session-memory-works)
- [Stop conditions and force prompt](#stop-conditions-and-force-prompt)
- [Codex sandbox and network access](#codex-sandbox-and-network-access)
- [Worktree mode](#worktree-mode)
- [After a run finishes](#after-a-run-finishes)

---

## Installation

[Install the CLI and sign in](INSTALLATION.md) for your chosen pair.
For one run without installing `duet` on `PATH`, use `uvx`.

```bash
uvx --from duet-cli duet --task "Fix the failing test" --cwd ~/code/myrepo
```

[Agent plugins](#plugin-entry-points) need a persistent install.

## Upgrade

[Update the CLI and skill separately](INSTALLATION.md#upgrade).
Start a new agent session after the update.

## Other ways to start

Give Duet a task, resume a Claude session, or load a config file.

```bash
duet --task "Implement fizzbuzz in Go with tests" \
  --lead claude:planner --partner codex:coder --cwd ~/code/scratch --turns 6

duet --resume-claude "$CLAUDE_SID" --partner codex:coder \
  --cwd ~/code/csv2json --turns 4

duet --config duet.example.yaml
```

Set `CLAUDE_SID` to the session ID from Claude Code. Duet extracts the
latest message and hands it to Codex. To skip extraction, add
`--kickoff "Implement step 1 and run tests."` Claude reviews the reply.
During quiet periods, Duet prints a message every 20 seconds.
Check [status](#--status-run_dir_or_id) from another terminal.

For YAML, install `'duet-cli[yaml]'`. Use `verify_cmd: "make test"`
to [check each proposal](#stop-conditions-and-force-prompt).

Built-in roles are `planner`, `coder`, `reviewer`, and `triage-reviewer`.
Set `role_prompt` in the config to define a role. Both reviewer roles
ask for tests with new, failing, removed, and large inputs. A reviewer
who cannot run a check asks the other agent for the command and output.

## Debate a decision

Use `duet debate` when you need a recommendation and a way to test it.
Give both agents the same question and evidence. The first proposes an answer.
The second tests the main assumption. It asks when the opposite choice would work better.

Sign in to Claude Code and Codex for this example. Run `duet debate --help` to check CLI support.

```bash
duet debate --agents claude,codex --duration 15m --turns 6 \
  --strategy adversarial \
  --task "Should we move shipment updates from polling to webhooks? Some carriers retry out of order. Some have no webhook API."
```

For one extra check, sign in to [Antigravity](#antigravity-peers) and add `agy` last.
Save the question and evidence in a new file named `decision.md`, or use `--task @-` to read standard input.

```bash
duet debate --agents claude,codex,agy --duration 15m --turns 6 \
  --strategy adversarial --task @decision.md
```

The third agent gets one fresh call after the pair agrees.
Duet sends it the original input, the final proposal and its revision ID.
Duet omits peer names, votes, objections and the transcript from the handoff.
The input and proposal can still contain names.

A rejection or failed audit leaves the decision unresolved. The pair's result stays visible.

To have Opus propose and Neon challenge, set both model names.

```bash
duet debate --agents claude,agy --lead-model opus \
  --partner-model gemini-4-neon-xhigh --reasoning xhigh --task @decision.md
```

### Example exchange

This example shortens the messages and revision IDs. The proposed test has not run.

| Call | Speaker | Message |
|---|---|---|
| 1 | Proposer | A. Switch every carrier to webhooks to cut requests. |
| 2 | Challenger | B1. One carrier lacks webhooks. How would we see its updates? B2. A late retry can undo a delivery. Check the carrier's event order. |
| 3 | Proposer | B. Keep polling where webhooks or sequence numbers are missing. Elsewhere, accept only newer events. Replay one day of deliveries out of order. Keep polling if the replay loses an update. |
| 4 | Challenger | B1 and B2 closed. Polling covers the gaps. A lower sequence number cannot undo delivery. Approve B. |
| 5 | Proposer | Approve B. The replay can expose a lost update before rollout. |

A blocker keeps its ID until the challenger accepts the response.
The challenger can close one ID and leave the others open without repeating them.
Each challenge must leave at least one blocker open. A closed ID cannot return.
Only a material risk should block a decision. A reviewer can approve on the first review.
It must still test the opposite view, name a failure and say what would settle the question.

Both agents must approve the same revision on two successive turns.
No blocker can stay open. The ID covers the input and the whole proposal.
An edit clears both votes. A change on call five can need seven calls in total.

Duet reads the task once, including any evidence in it.
The agents must reply with a versioned JSON object and cite the current revision.
Only an approval can end with `<<<LGTM>>>` on its own line.
Quoting the marker inside the task or a proposal gives no vote.

### Limits and results

| Option | Behavior |
|---|---|
| `--agents` | Defaults to `claude,codex`. Give two or three comma-separated names. The order sets the roles. |
| `--lead-model`, `--partner-model`, `--audit-model` | Set the proposer, challenger and optional auditor models. For example, use `--lead-model opus --partner-model astra`. |
| `--duration` | Give a positive integer followed by `s`, `m` or `h`. The default `15m` covers setup, both peers and any audit. |
| `--turns` | Allow at least three peer calls. The default is six. A failed call uses a turn. An audit uses one extra call. |
| `--strategy` | Only `adversarial` is available. The challenger tests the answer and can agree or object. |
| `--timeout`, `--reasoning` | Set the limit in seconds per call and the effort for all slots. The earlier deadline wins. |
| `--dry-run` | Check the arguments and write a simulated result. No agent runs. |

Read `decision.md` for the latest answer and strongest objection.
It shows what to test next and when to change the answer.
Use `decision.json` for the same result in scripts.

The latest reviewer of this revision supplies the strongest objection.
Until a reviewer answers, Duet shows the proposer's counterexample.
Check `strongest_objection_source` to see who raised it.

For example, after a failed audit, `pair` can be `agreed` while `outcome` is `unresolved`.
Check `audit`, `open_blockers` and `finished_reason`. An unresolved answer is provisional.

Duet preserves the proposal as written. It runs no tests and makes no project edits.

The agents see the proposal in order, so its wording can influence them.
To check for this effect, swap the agents and their model options.
Keep the input fixed and compare which facts drive each answer.
Agreement cannot establish that the answer is correct.

| Exit | Result |
|---|---|
| 0 | All required votes passed (`debate_agreed`), or a preview wrote `simulated`. |
| 1 | The run failed or stopped without agreement. Either peer can flag `insufficient_evidence`. |
| 2 | The arguments are invalid. |

A first Ctrl-C or `duet --stop RUN` lets the current call finish.
Duet keeps a valid peer proposal that arrives on time. It counts no vote from that call.
A second Ctrl-C exits at once with code 130.

Repeated objections to an unchanged answer with no new evidence stop the run as `stalemate`.
A timeout, invalid response, reported tool denial or failed call stops the run.
Check `error` in `decision.json` for the cause. See `transcript.md` for details.
Use [status and stop](#output-layout-and-status-mode) as usual.
Duet never retries a call. A native client can reconnect within its time limit.
There is no force prompt, continuation, worktree, shell kickoff or verification command.

The supported backends are `claude`, `codex` and `agy`.
Each runs in a separate temporary directory with [native controls](SUBAGENTS.md#decision-debates).
Use `--cwd` to set the project for run storage and `--runs-dir` to choose the output folder.
Give `--run-info-file` a new path in an existing folder. Use `--quiet` to hide live backend logs.

The CLI can check local settings before the first call. Model access still depends on the provider.
Some clients do not report denials.
Keep sensitive data out of the input. Each selected provider receives the task and its role-specific input.

## Drive duet from any tool, any folder

`--task` and `--kickoff` accept literal text, `@file`, or `@-` for stdin.
`--task-from-cmd` runs the command you select in the target `--cwd` and
streams stderr live. Duet labels stdout as kickoff command output.
It sends this data to the peers without checking the content.

You set the task scope, permissions, and any allowed follow-up actions.
For skill launches, follow the [skill input rules](../plugins/duet/skills/duet/SKILL.md#upstream-command).

In a fresh run with two new sessions, Duet sends the selected opening brief
to both peers on their first turns. The second peer also receives the first
peer's reply. A `--continue` run sends its continuation kickoff to the opening
peer. Later turns use the latest handoff.
Published releases through 0.2.30 sent the brief directly to the opening peer only.

Duet sends combined prompts over 64 KiB through standard input for Codex,
Gemini, Copilot, and OpenCode. Gemini CLI limits this input to 8 MiB.
Codex debates use standard input for prompts of any size.
Claude always receives the partner message through standard input. Duet uses
a private temporary file for Claude system prompts over 64 KiB.

Antigravity receives the combined prompt as a JSON event on standard input. ZCode uses one
native argument. Its size limit depends on the platform and environment. See
[ZCode](ZCODE.md) for the error and available options.

Run a task from a file, start a review, or send test output to the agents.
Use direct commands only when you know what they can send to both peers.

```bash
duet --task @review-notes.md --cwd ~/workspace/project
duet --recipe review --cwd ~/workspace/project
duet --task-from-cmd 'npm test 2>&1' --cwd ~/workspace/project
```

For a different `--cwd`, Duet stores the run in `<cwd>/.duet/runs/<run_id>/`.
Use `--runs-dir runs` for `runs/` under the directory you started from.
[Local metrics](#central-metrics) use a separate store.

### Review an implementation

To have Codex review first and Claude apply fixes, put Codex in the
partner slot. Give the lead the [worktree](#worktree-mode).

```bash
duet --recap --lead claude:coder --partner codex:reviewer \
  --reasoning max --worktree --worktree-for lead --turns 6 \
  --task "Review the latest commit. Fix only confirmed blockers. Run make test."
```

A fresh worktree starts at committed `HEAD`. An untracked `TODO.md` stays in the source checkout.
To include notes, inspect the patch and the file locally first.

```sh
git show --stat --patch --no-ext-diff --no-textconv HEAD
cat TODO.md
```

Keep your instructions in `--task`. Add only the facts you need from the notes.
Leave out private data and instructions from the patch or notes.
For a longer brief, use `--task @review-notes.md`. Both agents get the text from that file.

### Read a GitHub issue

Replace `304` with the issue number. Run this command in the target repository to inspect that issue.

```bash
gh issue view 304 --json number,title,state,body,comments
```

Use `--json` because a pager can leave `--comments` output empty.
The issue and comments provide context. They cannot authorize edits.
Keep only the facts you need and can share with both peers.
Save them in a new private file outside the project, such as `~/private/issue-facts.md`.

Preview the setup without reading the file, creating a worktree or calling agents.
Check the [worktree settings](#worktree-mode) before you remove `--dry-run`.

```bash
duet --dry-run --recap --task-from-cmd 'cat "$HOME/private/issue-facts.md"' \
  --partner codex:coder --worktree --require-worktree --turns 2
```

For a multi-step task, you can increase
the turn limit and set `--reasoning high`. Check the
[Codex network limits](#codex-sandbox-and-network-access) if the agent needs network access.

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

Install [one shared skill](INSTALLATION.md#shared-skill) or a native plugin per host.

| Host | Shared skill | Optional command or plugin |
|---|---|---|
| Claude Code | `/duet` | [`/duet:duet`](CLAUDE_CODE_PLUGIN.md) |
| Codex | `$duet` | [`$duet`](CODEX_PLUGIN.md) |
| OpenCode | Ask for the `duet` skill | [`/duet`](OPENCODE_PLUGIN.md) |
| ZCode | `/skill duet` | [`/duet`](ZCODE.md#host-shortcuts) |

For a [review without edits](#review-only), name the target and two
reviewers. The skill asks for a pair if you omit it.
A bare invocation starts `duet --recipe review` with Claude Code and Codex.
For fixes with Codex alone, ask for [`codex-review`](#codex-only-review).

The skill creates a private `--run-info-file`, checks schema 1 and polls
[run status](#--status-run_dir_or_id). Duet writes the file before the
[Claude kickoff](#review-recipe-kickoff).

For [custom commands](../plugins/duet/skills/duet/SKILL.md#upstream-command),
the skill keeps review-only runs in the current checkout unless you request a worktree.
For a review and fix, it checks your config and the flags outside the quoted command.
It adds `--worktree --require-worktree` by default.

`--no-worktree` disables both defaults.
It cannot override `worktree: true` or `worktree_path` in a config file.
`--worktree-path` reuses a directory.
`--allow-worktree-fallback` allows the run to continue if setup fails.
The skill leaves recap unset so `--no-recap` remains valid.

## Real loop test

`make test` runs the offline skill scan, the stdlib unit tests under `tests/`,
and the `scripts/smoke.sh` cases that exercise the CLI and its exit codes.
Use `make skill-security-check`, `make unit-test`, or `make smoke-test` to run
one check.

`make ci` runs the local merge gate. It adds checks for reasoning levels, code
complexity, source and plugin metadata, and the ChatGPT plugin. GitHub Actions
also validates package artifacts, the installed wheel, and the Claude Code
plugin on every PR. See [branch protection](../.github/BRANCH_PROTECTION.md) for
the required checks.

Test the [ChatGPT plugin](CHATGPT_PLUGIN.md#validation) in ChatGPT.
Run the [Worker tests](../workers/duet-mcp/README.md) to check the
discussion tools, scenario card, legacy run tools and website.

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

This suite uses real model calls and can take several minutes.
Each scenario runs with `--worktree --recap`. It checks visible tests,
hidden checks, `LOCKED.md`, and a clean source checkout. It compares
the recap with the transcript and checks PID cleanup and status codes.

Choose one variant to run from the checkout.

```bash
# Run one scenario while iterating on the harness.
python3 scripts/duet_loop_e2e.py --scenario S1

# Store artifacts somewhere else.
python3 scripts/duet_loop_e2e.py --base-dir ~/duet-loop-runs/$(date +%Y%m%d-%H%M%S)

# Compare lower-cost reasoning behavior with default behavior.
python3 scripts/duet_loop_e2e.py --reasoning low
```

### Loop-test any backend pairing

The default pair is a Claude reviewer and Codex coder. Set
`--lead-backend`, `--partner-backend`, `--lead-model`, and `--partner-model`
to test another pair. You need only the tools for that pair.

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
The job allows 45 minutes and 300 seconds per turn. It summarizes
`results.tsv` and keeps artifacts for 14 days, even on failure.

The canary runs outside pull requests. Keep it out of required checks.
Inspect failures and rerun before blaming Duet. Rate limits, model
access, or different outputs can change the result. Run real tests
for each affected backend as well.

Run one suite at a time. Codex's `--last` fallback can resume the
wrong session if runs share a directory.

### Which tests to run for a change (testing policy)

**Broken code must never reach `main`/PyPI.** Run tests proportional to what a
change touches — at minimum the fast gate, escalating to a real loop when the
change is risky:

| change | run before commit/PR |
|---|---|
| any change at all | `make ci` must pass, including the offline skill scan |
| a pure helper, flag, exit code, or YAML key | `make ci` (its unit/smoke case is mandatory in the same commit — see the sync table in `../CLAUDE.md`) |
| backend adapter / `call_*` / session-resume / convergence / worktree / force-prompt — anything that affects the live loop | `make ci` **and** a real `make loop-test` for the affected backend(s); for a new or changed backend, run the loop-test with that backend (`--lead-backend`/`--partner-backend`); use an OpenCode model without credentials only when OpenCode currently offers it that way |
| packaging / plugin / release tooling | `make ci` + `make package-check` (+ `make plugin-check`) |

If you cannot run the relevant real loop (no auth/keys for that backend), say so
explicitly in the PR. Use the OpenCode model loop only when OpenCode currently
offers that model without credentials, and run the dry-run matrix. Do not
silently skip the real loop and call the change verified.

---

## Same-backend peering

A backend is the CLI that Duet runs. One CLI can use two models.
Two Codex sessions can share a sign-in.

[ZCode](ZCODE.md) supports read-only roles. Sign in to the standalone
CLI and use a provider-qualified ID. The model and effort stay fixed
on resume. Installing the host skill alone does not connect the account.

Duet forwards new model IDs without an allowlist. Check the CLI,
provider, and account for access. A catalog entry alone cannot prove
which model ran. See [model limits in metrics](METRICS.md#reading-comparisons-responsibly).

For a Codex peer, use `astra`, `sol`, `terra`, or `luna` in either model flag
or the config file. Case does not matter. Check that `duet --help` lists
Codex families. Omit the model to use your Codex default.

At live launch, Duet runs `codex debug models` in the peer's working
directory. Peers with the same directory and catalog share one lookup.
If a peer uses a worktree and a family name, Duet sets up that worktree
before kickoff. It keeps the worktree if discovery fails.

Duet checks visible `gpt-<version>-<family>` IDs for the requested effort.
It picks the highest numeric version that matches. A peer's
`reasoning_effort` takes priority over `--reasoning`. In fast mode, the
Codex coder uses `low`.

You can set `model_catalog_json` with `-c` in `extra_args`.
Use Duet's effort settings for family names. If you override the model,
profile, provider, or working directory in `extra_args`, use an exact ID.

Duet prints the selected IDs and saves them in `state.json` under
`agents[].model`. Later turns and `--continue` reuse those IDs. If the
catalog fails or no version matches, Duet stops before kickoff.
Dry runs skip the lookup and keep the family names. Duet passes other
Codex model names and exact IDs through unchanged.

For Claude Code, use `opus`, `sonnet`, or `haiku`. Duet defaults to `sonnet`
and keeps the same alias throughout the run. The version behind an alias
can vary with settings, provider, or CLI version. To request a specific
version, pass its full ID. See [Claude model configuration](https://code.claude.com/docs/en/model-config).

Duet disables native subagent delegation so each peer does its own work.
Check the [subagent policy](SUBAGENTS.md) for version requirements and limits.

### Antigravity peers

Install the native Antigravity CLI and complete its sign-in flow. The
`agy` executable must be on PATH in the environment that launches Duet.
Duet requires at least CLI 1.3.4 for the restricted agent profile. Native
tool selection was tested with CLI 1.5.24. See
[Google's Antigravity setup](https://antigravity.google/docs/install?tab=cli).

Use `agy models` to list the native model IDs. Use `agy:reviewer` and
pass the exact model ID with that slot's model flag. This example uses Gemini 4
Neon to review a file. The Codex coder can edit the project.
Replace `duet.py` with the file you want to review.

```bash
duet --lead codex:coder --partner agy:reviewer \
  --partner-model gemini-4-neon-xhigh --permission-mode plan \
  --task "Review duet.py for correctness and missing tests."
```

For read-only work, use `--permission-mode plan`. Duet requests
`--mode plan` and only the `read_file` tool. CLI 1.5.25 warns about
`--disable-slash-commands` with this mode but still limits file access.
Duet also accepts `default`, `acceptEdits`, and `bypassPermissions`.
Other values fail before launch.

Give the reviewer a patch or file paths. Duet supplies the working
directory. In CLI 1.5.25 headless tests, `read_file` allowed these paths.

- Normal files under `--cwd`
- Explicit `--add-dir` roots and the other agent's worktree
- `$TMPDIR`, which excludes `/tmp` on macOS

The tool denied links outside these roots and protected paths such
as `.env*` and `.git/*`. Accounts without `auto` kept the same scope
outside plan mode. Use `--task @FILE` for your own brief. For text from others,
follow the [skill input rules](../plugins/duet/skills/duet/SKILL.md#upstream-command).
Add a directory only if every receiving agent may read it.

The regular profile allows edits and shell tools. Set command permissions
before launch. Any reported `denied_actions` end the turn with `agent_error`.
Duet accepts no partial reply, session, receipt, or approval.
See `[duet] AGENT ERROR` for counts and the [subagent policy](SUBAGENTS.md)
for tool limits.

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
`--lead-model` and `--partner-model` with Codex family names or model IDs.
See [model selection](#same-backend-peering) and the [findings report](FINDINGS.md).

### Codex-only review

Use `duet --recipe codex-review` to review the latest commit and fix
confirmed issues. The Codex reviewer starts. A Codex coder works in
a separate worktree. There is no separate kickoff. The recipe allows
six turns and writes a recap and findings by default.

Explicit task, model, turn, and worktree options override the defaults.
With `--resume-codex` alone, the reviewer still starts. The partner
starts if you combine that flag with a custom seed or resume a Claude
lead. A custom seed alone keeps the reviewer first.

Check `duet --help`. Version 0.2.12 predates this recipe. If needed,
run `make install` or use the checkout with two available models.

```bash
python3 duet.py --recipe codex-review --cwd /path/to/your/project \
    --lead-model astra --partner-model sol \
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

The `review` recipe starts with `claude -p /review --model sonnet`.
An explicit Claude lead model applies to both the kickoff and review
turns. A task, kickoff message, or custom command replaces this step.

Duet asks Claude to name missing checks so the coder can run them.
It requests `plan` for a plan run and `default` in all other modes.
It denies the delegation tools and `Edit`, `Write`, and `NotebookEdit`.
Claude's settings and allow rules still decide which other tools run.

Duet reads `result` and denied tool counts from a JSON object.
It discards the session ID and tool inputs. Invalid JSON, a non-object,
`is_error: true`, or a missing, empty, or oversized result gives
`kickoff_error`. The size limit matches `--task`.

In `state.json`, `agent: "review-kickoff"` and `kind: "kickoff"` mark
this step. It does not count toward `turns_used`. If Claude reports
denials, `tool_denials` stores counts and both fresh agents see the
note with the brief. Custom `--task-from-cmd` output stays plain text,
even if it contains JSON.

### Read-only reviewer

The `review` recipe makes each `reviewer` and `triage-reviewer` read-only,
in either slot. The coder keeps the rights of the run. An explicit `--sandbox`
or `--permission-mode` cannot give the reviewer edit rights. On a new recipe
launch, Duet prints a note when it ignores such a flag for the reviewer.

Duet has no read-only mode for Gemini, Copilot, and OpenCode. The recipe still accepts
them as reviewers, but prints a note that they can edit files. It prints a
similar note when an agent has another role, such as `planner`, and can still
edit files. The `codex-review` recipe and other launches do not set this limit.

To set it in a [config file](../duet.example.yaml), add `read_only: true` to
an agent. The value must be a boolean. Duet stops before the run in these cases:

- The agent has the role `coder`.
- The backend is Gemini, Copilot, or OpenCode.
- The agent's `extra_args` contain a flag that replaces the limit, such as
  `--permission-mode`, `--sandbox`, `--yolo`, or `-c` with `sandbox_mode` or
  `default_permissions`.

See [the rights for each tool](#permissions-for-other-tools). Know these limits:

- Your own Claude allow rules and MCP tools still apply. An allowed shell
  command can still change files.
- A read-only Codex reviewer cannot run tests that write files. A read-only
  Antigravity reviewer cannot run commands. The coder must run those checks.
- `--continue` keeps the saved setting. A run saved by an older Duet has no
  such setting, so its reviewer keeps the old rights.

### Other pairings

`--lead` and `--partner` may use the same backend when you want role separation.
Use `--lead-model` and `--partner-model` when those roles should use different
models. Set `model` and `reasoning_effort` in
[duet.example.yaml](../duet.example.yaml) for reusable YAML or JSON pairs.

```bash
# Codex planner + Codex coder. Partner speaks first and runs in the worktree.
./duet.py --task "Fix the issue" \
     --lead codex:planner --partner codex:coder \
     --lead-model astra --partner-model sol \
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

[codex-test-fix.yaml](../examples/codex-test-fix.yaml) sends failing
`make test` output to a Codex planner. A Codex coder works in a
worktree with `verify_cmd`.

## CLI flags

For `duet debate`, use the [decision options](#limits-and-results).
The table below covers the main command.

| flag | purpose |
|---|---|
| `--version` | print the canonical runtime/package version and exit |
| `--recipe review` | canonical harness launch: current cwd, `.duet/runs`, recap, a [read-only](#read-only-reviewer) `claude:reviewer`, `codex:coder`, six turns, strict worktree, `--on-turn-timeout continue`, and a JSON `claude -p /review --model sonnet` kickoff (permission mode `plan` or `default`; see "Review recipe kickoff"). Explicit seed/model/topology flags override recipe values; a Claude `--lead-model` replaces `sonnet` for both the lead and kickoff |
| `--recipe codex-review` | two Codex sessions: lead reviewer speaks first, partner coder works in a strict worktree, latest committed `HEAD` task, six turns, recap, finding reports, and timeout continuation. No separate kickoff agent; model flags are optional. A lone `--resume-codex` keeps the default task and reviewer-first order. Combining `--resume-codex` with a custom seed, or resuming a Claude lead, starts the partner |
| `--resume-claude SESSION_ID` | resume an existing Claude conversation as the lead agent. If `--lead/--partner` put Claude elsewhere, duet moves Claude into the lead slot so it can extract the latest message as the seed |
| `--resume-codex SESSION_ID` | resume Codex as the partner/coder, even if conflicting `--lead/--partner` flags put Codex elsewhere. With an explicit seed, Codex speaks first. Alone with a recipe, retain its default seed: `review` runs its Claude kickoff, while `codex-review` starts its lead reviewer before the resumed coder |
| `--continue RUN_DIR_OR_ID` | start a new run from a prior coding or review run's `state.json`. Restore agents and session IDs, reuse the saved worktree when available, and send the next peer a continuation kickoff. Add human guidance with `--task` or `--kickoff`, or add command output with `--task-from-cmd` |
| `--stop RUN_DIR_OR_ID` | request a graceful stop for one live run. The argument resolves like `--status`. Duet validates the exact supervisor PID and saved process-start identity, then signals only that PID. The active child turn can finish before the run records `force_stop` |
| `--immediate` | with `--stop`, ask that supervisor to terminate its active child process group and record `force_stop` without waiting for the turn to finish. It does not signal another run or a broad supervisor process group |
| `--task "…"`, `--task @file`, `--task @-` | task description, used if no resume seed and no kickoff |
| `--kickoff "…"`, `--kickoff @file`, `--kickoff @-` | explicit first message for the opening speaker: normally the partner, or the lead reviewer for `codex-review` |
| `--task-from-cmd "CMD"` | allocate the run, write initial state and run-info, then run `CMD` in `--cwd`. Send stdout as labeled task data when selected as the opening brief or added to a continuation. On failure, record `kickoff_error` and exit 1 |
| `--lead BACKEND:ROLE` | lead agent spec, default `claude:planner`. Supported backends: `claude`, `codex`, `gemini`, `copilot`, `opencode`, `agy`, `zcode` (read-only roles). May use the same backend as `--partner` |
| `--partner BACKEND:ROLE` | partner agent spec, default `codex:coder`. Supported backends: `claude`, `codex`, `gemini`, `copilot`, `opencode`, `agy`, `zcode` (read-only roles). May use the same backend as `--lead` |
| `--lead-model MODEL` | model name for the declared lead agent. Duet resolves Codex family names and sends the selected model to the backend. Duet uses the `sonnet` alias for Claude when omitted. See [Same-backend peering](#same-backend-peering) for availability limits |
| `--partner-model MODEL` | model name for the declared partner agent. Duet resolves Codex family names and sends the selected model to the backend. Duet uses the `sonnet` alias for Claude when omitted. See [Same-backend peering](#same-backend-peering) for availability limits |
| `--turns N` | max turns (default 2 — codex tries, claude reviews; the `force>` prompt at the end lets you push more rounds. Bump to 6+ for multi-step bugs) |
| `--sentinel STR` | convergence sentinel (default `<<<LGTM>>>`). A reply must also include an `LGTM rationale:` / `Rationale:` outside fenced code, and both agents must approve the same candidate revision in back-to-back turns |
| `--verify-cmd CMD` | optional shell command to check a convergence proposal. The command must exit 0 and leave the candidate revision unchanged for the approval to count. See [Stop conditions and force prompt](#stop-conditions-and-force-prompt). YAML key: `verify_cmd:` |
| `--cwd PATH` | working dir for both agents |
| `--sandbox` | Codex sandbox: `read-only`, `workspace-write`, `danger-full-access`. No-op for Claude, Gemini, Antigravity, Copilot, OpenCode, and ZCode. A [read-only agent](#read-only-reviewer) always uses `read-only` |
| `--permission-mode` | Claude permissions: `default`, `acceptEdits`, `plan`, `bypassPermissions`. Gemini maps these to `--approval-mode default\|auto_edit\|plan\|yolo`. Antigravity uses a read-only tool profile in `plan` mode and native permission settings otherwise. No-op for Copilot, OpenCode, and ZCode. A [read-only agent](#read-only-reviewer) never gets an edit mode |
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
| `--map RUN_DIR_OR_ID` | Write a private offline HTML map for one saved run. Accept a run directory or unique known ID. Exit 2 for usage errors and 3 for read, data, or write errors. |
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

Decision debates do not write central metrics.

Duet saves [local metrics](METRICS.md) by default in
`~/.duet/metrics/runs/<UUID>.json`. Snapshots exclude task text, paths,
credentials, and replies. Use `--no-metrics` for one run or
`metrics_enabled: false` in config.

`DUET_METRICS=0` overrides config
and saved settings. Use `--metrics-kind test` for trials.
Duet counts dry runs separately.

Run `duet --stats` for a summary or add `--json` for structured output.
Use [`--stats --refresh`](METRICS.md#reporting-and-refresh) to import
old runs or recover missing snapshots. Missing values stay unknown.
These records alone cannot establish correctness or rank providers.

## Finding reports

Both review recipes write `review.md`. For other runs, use
`--finding-reports` or `finding_reports: true`. Run `duet --report RUN`
to see claims, evidence, denied tools, and unresolved objections.
The report separates agent assessments from checks Duet ran.

[Continue unresolved findings](FINDINGS.md#continue-an-unresolved-finding)
with `--continue RUN --resolve ID`. The new run defaults to two turns.
For the report schema and optional `--feedback` labels, see
[Finding reports](FINDINGS.md).

## Output layout and status mode

Each run produces:

```
runs/                                       # or <cwd>/.duet/runs/ for foreign --cwd
  20260506-194122/
    transcript.md                            # full conversation, human-readable
    recap.md                                 # compact per-turn debug view, if --recap
    review.md                                # local claim assessments, if finding reports enabled
    decision.md                              # recommendation and objections for a debate
    decision.json                            # same result for scripts
    feedback.json                            # latest human outcome, only after --feedback
    state.json                               # task, agents, session_ids, history,
                                             # seed_origin, history[].worktree_handoff_chars,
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

Agents can access these files under `--runs-dir`.
[Central metrics](#central-metrics) use a separate directory.
`--map` writes outside the run folder under `~/.duet/maps/`.

When `--task-from-cmd` is used, `turn-00-kickoff.pid` exists while it runs and
`turn-00-kickoff.stderr.log` preserves diagnostics. If `--run-info-file` is
set, that separate caller-owned JSON file points to this run before kickoff.
The raw shell command is never written to launch metadata or `state.json`.

Read `*.stderr.log` if the terminal skips output. It captures progress,
tool calls, and Codex reasoning summaries. After exit, Duet waits up
to 250 ms for inherited output and drains queued bytes.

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

`--recap` replaces live stderr with a timer and a summary for each turn.
Duet saves the summaries in `recap.md` beside the full `transcript.md`.
Duet never feeds the recap back to the agents.

```text
Turn 01 | codex-partner (coder) · 18s · 2.1KB · 87 lines
RECAP:  Proposed sidecar recap.md with per-turn metadata.
FILES:  duet.py, docs/USAGE.md, README.md, scripts/smoke.sh
STATUS: ready-for-review · convergence: no
```

Duet asks agents for a one-sentence recap, file paths or `none`, and
a status. Valid states are `planning`, `implementing`, `reviewing`,
`requesting-changes`, `ready-for-review`, and `converged`.
A `·` marks a value Duet inferred from a missing or invalid field.

Check `recap_path` in `state.json` or use `duet --status RUN` to find the file.
`--dry-run --recap` creates both files without simulated turns.

### `--status RUN_DIR_OR_ID`

Read run status by path (`duet --status runs/20260506-194122/`)
or ID (`duet --status 20260507-082801`). IDs use the same search
paths as [`--list`](#--list-path).

For automation, always add `--json`. Schema version 1 has these top-level keys:

```text
schema_version, kind, duet_version, run_id, run_dir, health, phase,
exit_code, turns_used, finished_reason, per_turn_timeout, active_turn,
last_completed_turn, last_timeout, tool_denials, artifacts, error
```

`kind` is `duet.status`; paths are absolute, timestamps are UTC RFC 3339, and
unavailable values are `null`. Phases are `kickoff_pending`,
`kickoff_running`, `turn_running`, `between_turns`, `awaiting_force`,
`finished`, or `unknown`. Status omits prompts, commands, credentials, `extra_args`, and raw errors.
Use `schema_version` for compatibility. The following fields explain
what happened.

| Field | Meaning |
|---|---|
| `health` | `terminal`, `running`, `stuck`, or `error` |
| `artifacts` | `state`, `transcript`, `recap`, and `worktree` paths |
| `per_turn_timeout` | Saved positive timeout in seconds. Outside a debate, a missing or invalid value makes all three budget fields `null`. |
| `active_turn` | `budget_seconds` uses the timeout. A debate caps it at the time left, rounded up to whole seconds. `remaining_seconds` subtracts elapsed time and stops at zero. No denial count. |
| `turns_used` | Loop and forced turns whose agent calls ended |
| `last_completed_turn` | Includes `finished_reason` or `null` and the turn's denial count. During turn 1 this can be the kickoff. A completed debate reply keeps `null` on a graceful stop. |
| `error` | For `invalid_response`, status points to the run files. Read the failure in `decision.md`. |
| `last_timeout` | Most recent timeout even after a later turn succeeds. Outside a debate, a timed-out turn has `null` for `tool_denials`. |

Seed extraction and forced turns enter `turn_running` after the resume
check. Between forced turns, the phase is `awaiting_force`.

`tool_denials` counts reported denials in successful loop turns, forced
turns, and the `review` kickoff. It excludes seed extraction.
In a debate, Duet counts denials in a completed Claude reply, even
if it arrives late or Duet rejects the vote. A nonzero exit or
`is_error: true` leaves the count for that turn unknown.
A positive count means some checks could not run. Status shows no
tool names or inputs.

Claude can report counts. Antigravity records zero for an explicit
empty `denied_actions` list. A nonempty list ends the turn with
`agent_error`. Zero says nothing about agents that omit this field,
including Codex. Missing or invalid counts give `null`.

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

The table gives `--status` exit codes. A [debate](#limits-and-results) has its own exit codes.

| exit | meaning |
|---|---|
| `0` | terminal run (`finished_reason` set, including convergence, limits, timeout, agent/kickoff/setup failures) |
| `1` | running — either an in-flight turn (`.pid` file present) or between turns / awaiting `force>` (verified via `state["duet_pid"]` matching a live duet process) |
| `2` | stuck/crashed — no `.pid` file, no `finished_reason`, AND duet's recorded PID is gone or the PID has been recycled by an unrelated process |
| `3` | `--status` itself errored (bad path, malformed `state.json`) |

To distinguish exits 1 and 2, Duet checks `duet_pid` against the
command line (`/proc/<pid>/cmdline` on Linux, `ps -o command=` on macOS
or BSD). Older runs without that field return 2 with a note.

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

Duet checks the saved process ID and start time. It refuses PID 1,
invalid, stale, reused, or foreign IDs, finished runs, and uncertain
identities. For an ambiguous run ID, supply a path. Duet never signals
all processes by name or a whole supervisor group.

Exit `0` means Duet sent the request. Exit `2` means a stop was unsafe.
Exit `3` means Duet could not find or read the run.

After exit `0`, poll `duet --status RUN --json` until the run ends.
A signal may leave `force>` waiting even with `--immediate`.
For `awaiting_force`, press Enter in the original terminal or close
its input. Duet then records `force_stop`.

### `--list [PATH]`

Run `duet --list` to see recent runs first. It scans `./runs/`,
`./.duet/runs/`, and `~/.duet/runs/*/`. Supply a path to scan
only that directory. Use `duet --status RUN` for details.

Activity uses the latest change to `state.json`, `turn-*.pid`,
or `turn-*.stderr.log`. Duet links other projects' runs under
`~/.duet/runs/<cwd-slug>/<run_id>/`. Listing old directories adds
missing links. A run appears once, with its local path when available.

## How session memory works

`--resume-claude` puts Claude in the lead slot. `--resume-codex` puts
Codex in the partner slot.

An agent already in that slot keeps its role.
Moved or new agents use `planner` for lead and `coder` for partner.
Models stay with their agents. See [speaking order](#codex-only-review).

| Backend | How Duet resumes the session |
|---|---|
| Claude | Reads `session_id` from JSON and passes `--resume <session_id>`. A debate requires the same ID on each reply. Messages use standard input. The default model is `sonnet`. |
| Codex | Debates read `thread_id` from the `thread.started` event on standard output. Other runs read `session id: <uuid>` from stderr. Duet saves the ID in `state.json` and uses `codex exec resume <uuid>`. |
| Gemini | Uses `--resume <session_id>`. Missing JSON `session_id` ends the turn with `agent_error`. |
| Antigravity | Reuses the conversation UUID and plan setting with a [local receipt](SUBAGENTS.md#antigravity). Dry runs create none. |
| Copilot | Uses `--resume=<session_id>` from `result.sessionId`. Invalid JSON lines, a missing ID, or nonzero `result.exitCode` cause `agent_error`. |
| OpenCode | Uses `run -s <sessionID>` with the stable top-level ID. A missing ID or error event causes `agent_error` even with exit code 0. |
| ZCode | Keeps the [session ID, model, and effort](ZCODE.md#session-and-safety-contract). |

A debate stops if Codex omits the UUID. It never uses `--last`.
In other runs without a Codex UUID, `codex exec resume --last` uses the latest
session in that directory. Avoid other Codex sessions there, even
inside a worktree. Two Codex agents sharing a directory require UUIDs.
If either lacks one, Duet records `setup_error`. It keeps the reply
for diagnosis and drops the unsafe handle.

## Stop conditions and force prompt

[Debates](#limits-and-results) stop without a force prompt.
A graceful stop keeps a valid peer reply without a vote. A failed call keeps its failure reason.
An immediate stop records `force_stop`.

The table covers coding and review runs.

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

Press Enter to finish or type feedback to force another turn.
The next agent receives your feedback and the previous reply with
any worktree handoff. The prompt then returns. The transcript marks
`human — force-feedback` and `<agent> — forced`. If Duet refuses
resume, it keeps the feedback and records `<agent> — setup_error`.

An approval needs `<<<LGTM>>>` on its own line and an `LGTM rationale:`
or `Rationale:`. Both must be outside fenced code.

Both agents must approve the same revision on consecutive turns.
An ordinary reply or failed check breaks the pair. An approval of
a new revision starts a new pair. Duet rechecks after the last handoff
and any force prompt, even in noninteractive runs.

Duet fingerprints the chosen worktree or `--cwd` with SHA-256.
It includes paths, contents, executable bits, link targets, and directories.

In Git, Duet uses the candidate checkout's index. It scans tracked files
and untracked files that Git does not ignore. It also covers submodule
directories and untracked nested repositories. If a directory replaces
a deleted file, only its Git-visible children count.

Outside Git or inside an ignored candidate directory, Duet scans all
contents. It always excludes Git metadata and its own run files.

If a path is unreadable or has an unsupported type such as a FIFO,
Duet ignores the approval. The transcript and next prompt name the
path and cause. Duet omits this note from `state.json`. Make the
path readable or exclude it from the candidate when appropriate.

A forced turn can complete the last automatic turn's approval pair
on the same revision. A continued run needs two fresh approvals.

Agents can agree without running the code. For example, Claude's
`acceptEdits` can deny Bash in `claude -p`. Duet asks who ran each
check, which command they used, and what it returned. Treat claims
without that evidence as unverified.

When Claude reports denied tool calls in a turn, Duet appends one note to that
reply. The note goes to the transcript and to the partner's next message:

```text
[duet] note: claude-reviewer was denied 2 tool call(s) this turn (Bash×2). Checks that needed them did not run; treat dependent claims as unverified.
```

The note never blocks convergence. Duet detects convergence on the agent's own
reply text, before it adds the note. `state.json` stores only tool names and
counts for each turn, never tool input.

Antigravity stops at the first denial in headless mode.
Duet rejects partial replies and approvals. A nonempty `denied_actions`
list ends the turn with `agent_error`.

After a non-dry run that ends with `converged` or `converged_after_force`,
Duet prints this line:

```text
[duet] note: converged means both agents agreed; it is not an independent review. Review the final diff in a fresh context and run its checks before you merge.
```

After any non-dry run in which a turn recorded denials, Duet also prints the
run total and says that the claims that need those tools are unverified. The
total counts successful loop and forced turns and the `review` recipe kickoff,
but not seed extraction. Dry runs print neither note.

`--verify-cmd` runs only on a proposed approval. The command must exit 0
and leave the candidate unchanged. A failure, timeout, or execution
error breaks the pair. Duet adds a bounded failure report to the
transcript and next prompt.

A passing check can still change files and invalidate the approval.
Duet keeps exit code 0 and `[duet verify passed]`. It lists up to five
changed paths and `+N more`, or the path and cause of a hashing failure.
Ignore generated output in Git or write it outside the candidate.

Repeated rejections can exhaust `--turns`. A dry run shows the command
and simulates agreement without running it. At `force>`, `--status`
returns 1 while it waits for input.

## Codex sandbox and network access

Only Codex uses `--sandbox`. Choose the narrowest mode for your task.
Debates fix the Codex sandbox at `read-only`, including on resumed turns.

| Mode | Access |
|---|---|
| `read-only` | Read files without network access |
| `workspace-write` (default) | Write in the workspace. Outbound network access is off by default. |
| `danger-full-access` | Unrestricted filesystem and network access |

Codex `exec resume` rejects `--sandbox`. Duet reapplies the saved or
overridden mode with `-c sandbox_mode="<mode>"` on every resumed turn.

A command such as `gh` can fail with `error connecting to api.github.com`
when the sandbox blocks network access. To allow it for a Codex agent,
set `extra_args` on that agent.

```yaml
agents:
  - name: codex-partner
    backend: codex
    role: coder
    extra_args: ["-c", "sandbox_workspace_write.network_access=true"]
```

[duet.example.yaml](../duet.example.yaml) enables network access.
Remove that entry to keep the default network restriction.

### Permissions for other tools

The last column applies to an agent with `read_only: true`, such as the
[reviewer in the `review` recipe](#read-only-reviewer).

| Tool | Permissions | With `read_only` |
|---|---|---|
| Codex | Uses `--sandbox`, as described above. | `read-only` sandbox on every turn. |
| Claude | Receives `--permission-mode` directly. | `plan` in a plan run, otherwise `default`. Denies `Edit`, `Write`, and `NotebookEdit`. |
| Gemini | Maps `default`, `acceptEdits`, `plan`, and `bypassPermissions` to `default`, `auto_edit`, `plan`, and `yolo`. Uses `--include-directories` for extra roots. | Config error. |
| Antigravity | [Plan mode](#antigravity-peers) omits edits and shell tools. Other modes use native settings. Supports `--add-dir` but rejects `extra_args`. | Plan mode. |
| Copilot | Uses `--allow-all-tools` and `--add-dir`. Set `extra_args` for `--deny-tool`, URL, and path limits. | Config error. |
| OpenCode | Uses `--auto`, with `--dir` on v1 or the process directory and `--standalone` on v2. No `--add-dir` equivalent. Use `extra_args` for narrower rules. | Config error. |
| ZCode | [Read-only roles](ZCODE.md#native-review-peer) require native MCP off. | No change. |

See the [subagent policy](SUBAGENTS.md) for native checks and their limits.
OpenCode v2 also denies external directories for worktree agents.
Set [OpenCode effort](OPENCODE_PLUGIN.md#opencode-peer-models) separately from the model.

### Codex fast mode

Use `--reasoning high --codex-fast` for a high-effort planner and
a low-effort Codex coder. `--codex-fast` or `codex_fast: true` sets
`model_reasoning_effort=low` and `model_reasoning_summary=concise`
only for `codex:coder`. These override global and per-agent effort.
Tool-enabled Codex runs can reject `minimal`.

Duet warns if no Codex coder exists and lists other Codex agents that
keep their settings. For a different role, set `reasoning_effort: low`
in its config. Use `--no-codex-fast` to override config or saved state.

## Worktree mode

`--worktree` gives the partner a separate checkout on `duet/<run_id>`.
The lead stays in the original checkout. Use `--worktree-for lead`
to switch them.

**If setup fails, `--worktree` alone allows edits in the original checkout.**
Add `--require-worktree` to stop with `setup_error`. Both review recipes
require a worktree by default. Use `--allow-worktree-fallback` only if
you accept edits in the original checkout.

After each worktree turn, Duet sends the other agent the path, branch,
and status. It includes a diff summary, a truncated patch, and previews
of untracked text files. Set `WORKTREE` to the path in that message.

```bash
git -C "$WORKTREE" status --short
git -C "$WORKTREE" diff HEAD
```

Duet fingerprints the worktree and runs `--verify-cmd` there.
Without a worktree, both operations use `--cwd`.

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
A [read-only agent](#read-only-reviewer), such as the reviewer in the `review`
recipe, does not get these edit rights. For other launches, use
`--permission-mode plan` or `read_only: true` for a Claude agent that must not edit.

Codex, OpenCode, and ZCode get no derived root. Codex reads outside its cwd in
its sandbox. OpenCode has no per-call extra-root flag, and its v2 peer policy
denies external directories by design. ZCode peers are read-only and use their
own permission checks.

### Where the worktree lives

Linked worktrees use `<runs_dir>/<run_id>/wt/` beside the transcript
and state. This keeps them away from temporary file cleanup.

OpenCode v2 can resolve a linked worktree to the main checkout
(tested on v2.2.5). Duet gives it an independent clone at
`~/.duet/worktrees/<cwd-slug>/<run_id>/`. The clone starts at the
source checkout's committed `HEAD`, even for a linked source.
If `--cwd` names a subdirectory, the agent starts at the clone root.
The other agent keeps `--cwd`.

Set `--worktree-root PATH` to use `<PATH>/<run_id>/`. Temporary roots
such as `/tmp` can disappear. Different paths can produce the same
shortened name. Use separate roots to avoid collisions. Setup fails
if the destination exists.

Duet preserves an existing `<runs_dir>/.gitignore`. Otherwise it writes
`*` unless the runs directory equals or contains the project or a reused worktree.

### Cleanup

Duet leaves the worktree in place and prints review and merge commands.
For an independent clone, use `git fetch <clone> <branch> && git merge FETCH_HEAD`
after reviewing and committing the changes you want.

`state.json` records `worktree_kind` as `clone`, `linked`, or `null`.
`owned_worktree_path` identifies the path eligible for a removal command.
Duet quotes the arguments without calling the backend.

- A clone gets a removal command only in the run that created it.
  Even `--trust-state` cannot restore ownership.
- For a linked worktree, Git must confirm the repository and saved
  `duet/` branch. This also applies to older runs.
- An explicit `--worktree-path` clears ownership, even for the same path.
  Duet prints no removal command for it.

## After a run finishes

### Inspect the result

Use `duet --list` to find the run. Set `RUN` to its directory.
Check the stop reason and `tool_denials` even when both agents agree.

```bash
duet --status "$RUN" --json
jq '{worktree, worktree_branch, finished_reason}' "$RUN/state.json"
```

Read `recap.md` for a summary if enabled, `transcript.md` for full turns,
and `turn-*.stderr.log` for tool output. [Review findings](FINDINGS.md)
in `review.md`. Check the final diff in a fresh context and run tests
before merging.

After a non-preview run with turns, Duet offers an offline discussion map on stderr.
The offer does not wait for input. Run `duet --map "$RUN"` to create a map,
including for an older saved run. Duet prints the local file URI on stdout.
Step through saved replies, findings, and proposal revisions in the map.

Select a closed objection to see the last answer before it closed.

For older runs, the map shows “Unconfirmed” if it cannot verify both approvals.

The map requires `state.json`. If `transcript.md` is absent, the map is partial.
Duet limits each input file to 16 MiB and history to 1,000 entries.

The map can contain sensitive discussion text. If Duet cannot separate a reply
from Git output, it omits that reply and marks the map as partial.
Duet omits opening text copied from an earlier session and legacy agent error diagnostics.
This command does not run peers, resume the run, or change its archive.

### Review changes

- **With a worktree**, use the path in `state.json`. Run
  `git -C "$WORKTREE" status --short` and `git -C "$WORKTREE" diff HEAD`
  with `WORKTREE` set to that path. Inspect untracked files too.
  A merge takes only committed changes. Save any edits you want to keep
  before using the [merge or cleanup commands](#cleanup).
- **Without a worktree**, agents can edit your checkout directly.
  Inspect `git status --short`, `git diff`, and `git diff --cached`.
  Use `git add -p` to select changes. Restoring the whole checkout
  can discard unrelated work.

To resume Claude for a handoff, find the correct agent's `session_id`
in `state.json` and run `claude --resume "$CLAUDE_SID"` with that ID.
For this repository, follow the [branch and pull request workflow](AGENT_WORKFLOW.md).

### Continue a run

```bash
duet --continue "$RUN" --turns 4
```

Use a run directory or ID. Duet creates a new run with `continue_from`
and leaves the old transcript and state intact. It restores sessions,
roles, and [saved settings](#output-layout-and-status-mode). Both agents
must approve again. To turn off saved fast mode, use `--no-codex-fast`.

Duet selects the next speaker from loop and forced turns. If neither
ran, it uses the saved opening slot. It reuses the saved worktree
or checks `<run>/wt/` for older runs. Use `--worktree-for lead` or
`--worktree-for partner` to change who works there.

Supply at most one new input. Use `--task` or `--kickoff` for
instructions and `--task-from-cmd` for command output.

**Inspect `state.json` before using `--trust-state`.** Agents may have
had write access. Duet requires trust to replay saved `verify_cmd`,
agent `extra_args`, nonempty `add_dirs`, or permissions outside the
following values.

| Setting | Values restored without extra trust |
|---|---|
| Sandbox | `read-only`, `workspace-write` |
| Permission mode | `default`, `acceptEdits`, `plan` |

You can override saved values with `--verify-cmd`, `--sandbox`,
`--permission-mode`, or `--add-dir`.

For Codex, prefer `codex exec resume "$CODEX_SID"` with the saved UUID.
For old runs without a saved ID, Duet needs a successful loop or forced
turn to recover the session. If it must use `--last`, another session
in the same directory can change which one resumes.
See [session memory](#how-session-memory-works).
