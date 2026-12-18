# Codex Plugin

The Codex plugin installs the `duet` skill. It does not install Duet or backend
binaries. The skill shells out to the `duet` CLI on your PATH.

The marketplace also lists [Duet (`duet-chatgpt`)](CHATGPT_PLUGIN.md). Choose that
separate package for ChatGPT Work's native peers. It requires the ChatGPT
host and does not run in Codex.

For the shared `duet` skill used by Claude Code, Codex, OpenCode, and ZCode,
see [Shared skill installation](INSTALLATION.md#shared-skill).
See the shared skill's [CLI checks](../plugins/duet/skills/duet/SKILL.md#prerequisites)
before launch. Command examples may differ from installed CLI versions.

## Install Checklist

1. Install the `duet` CLI.

   From this repository:

   ```bash
   make install
   ```

   Or from PyPI (`pipx` recommended; `uv tool install` or
   `python3 -m pip install --user` also work):

   ```bash
   pipx install duet-cli
   pipx install 'duet-cli[yaml]'                       # optional PyYAML support for --config
   uv tool install duet-cli                            # alternative
   python3 -m pip install --user duet-cli              # alternative
   python3 -m pip install --user 'duet-cli[yaml]'      # alternative, with --config support
   ```

2. Confirm `duet` is visible to Codex's shell.

   ```bash
   command -v duet
   ```

3. Confirm the default Duet skill recipe dependencies are available.

   ```bash
   command -v claude
   command -v codex
   ```

   The default recipe runs `claude -p /review --model sonnet` first, then uses
   `codex:coder` in a worktree. If you pass a custom partner or config, install
   whichever backend that recipe needs instead.

   For a Codex-only review, Claude is not required. Check the narrower set of
   dependencies instead:

   ```bash
   command -v git
   command -v codex
   command -v duet
   codex login status
   ```

   The Codex CLI can use an existing ChatGPT subscription sign-in, so this path
   does not require an API key. Both sessions use the same account limits; two
   models do not establish correctness.

4. Add and install the plugin marketplace in Codex.

   From a local checkout:

   ```bash
   codex plugin marketplace add /path/to/duet
   codex plugin add duet@volkan-duet
   ```

   From GitHub:

   ```bash
   codex plugin marketplace add volkan/duet
   codex plugin add duet@volkan-duet
   ```

   If `codex plugin add duet@volkan-duet` says the plugin is not found while
   `codex plugin marketplace add` says the marketplace is already added from a
   different source, a cached checkout may remain without its configuration
   entry. Reset the marketplace cache and registration, then retry:

   ```bash
   codex plugin marketplace remove volkan-duet
   codex plugin marketplace add volkan/duet
   codex plugin add duet@volkan-duet
   ```

   For a local install, use `/path/to/duet` in place of `volkan/duet`.

   Restart Codex or start a new thread after installing so the bundled skill is
   available.

## Upgrade

Update the CLI separately, then update the native Codex plugin:

```bash
pipx upgrade duet-cli
codex plugin marketplace upgrade volkan-duet
codex plugin add duet@volkan-duet
```

`marketplace upgrade` refreshes the GitHub checkout; `plugin add` reinstalls
Duet from that refreshed snapshot. For a local marketplace, pull its checkout
first, then run `codex plugin add duet@volkan-duet`. Start a new Codex thread
afterward. If a marketplace source conflict occurs, use the reminder in the
[install checklist](#install-checklist).

Use the package-manager upgrade command matching your CLI installation. For
the shared skill, follow [Upgrade](INSTALLATION.md#upgrade).

## Run It

Invoke the skill explicitly with `$duet`, or ask Codex to use Duet in natural
language.

### Review only

```text
$duet Review the staged changes with two Codex reviewers. Report findings only.
```

Both peers review the same target in the Codex read-only sandbox. Duet writes
its own run files and finding report. See [Review only](USAGE.md#review-only).

### Review and fix

Plain `$duet` starts the default Claude + Codex recipe.

```text
$duet
```

The skill creates a private run-info path, then launches the canonical recipe:

```bash
DUET_CONTROL_DIR=$(mktemp -d)
DUET_RUN_INFO="$DUET_CONTROL_DIR/run.json"
duet --recipe review --run-info-file "$DUET_RUN_INFO"
```

`--recipe review` expands to the current project, `.duet/runs`, recap mode,
`claude:reviewer`, `codex:coder`, six turns, strict worktree isolation, and a
`claude -p /review --model sonnet` kickoff. Claude loop turns use Sonnet too.
It continues past one non-final automatic-turn timeout. Duet runs that kickoff
with JSON output, requests `--permission-mode plan` for a `plan` run and
`default` otherwise, and counts its tool denials. Explicit flags override recipe
values.

To review and fix with Codex in both roles, ask for the Codex-only recipe.

```text
$duet Review and fix with Codex only. Use --recipe codex-review.
```

The Codex-only recipe starts with `codex:reviewer`, then hands its findings to
`codex:coder` in a strict worktree, using up to six turns. It enables recap and
finding reports, continues after
one non-final automatic-turn timeout, reviews the latest committed `HEAD`, and
then asks for focused fixes supported by the findings. The coder can edit the
worktree. Inspect the changes before merging.

The `codex-review` recipe may not yet be present in the current PyPI release.
Run `duet --help` first. If `codex-review` is absent, stop and report the
limitation. A current checkout can provide the recipe through `make install`
or its Python entry point.

The recipe also enables local finding reports in `review.md`.
`duet --report RUN` renders them from state; `--no-finding-reports` opts out.
See [FINDINGS.md](FINDINGS.md) for unresolved-ID continuation and optional human
feedback. Finding assessments do not replace the run's convergence status.

### Model selection

Duet passes model IDs and aliases to the selected backend. New IDs need no
Duet code or skill mapping when that backend accepts them. Preserve exact IDs,
the requested backend, topology, task, and roles. Do not guess, substitute, or
silently upgrade a model.

Forward an exact requested ID that meets Duet's input constraints, even if local discovery or a catalog omits it.
The selected backend decides availability. Report its error without substituting
another model.

For OpenCode peers, use `provider/model` without a `#variant` suffix.
Duet rejects that suffix. Set `--reasoning` or the agent's `reasoning_effort`
instead. OpenCode v2 needs an explicit model to receive a backend effort
argument. Without a model, v2 uses native reasoning. Only high, xhigh, and max
add prompt guidance. Duet prints a note. See [OpenCode peer models](OPENCODE_PLUGIN.md#opencode-peer-models).
Preserve the requested effort when reporting this limit.
For OpenCode clone placement and cleanup, see [worktree isolation](USAGE.md#where-the-worktree-lives).

Aliases such as `opus` and `sonnet` can move. Use `claude-opus-5-5` to request
that explicit version. For an unclear friendly name or version, check the
selected backend's current IDs before you choose one. Model access depends on
the CLI, provider, and account. Requested model and reasoning effort are not
proof of the model or effort used.

The default recipe uses `sonnet` for the Claude reviewer and `/review` kickoff.
A Claude `--lead-model` overrides both. For a custom `claude -p /review`
command, add `--model` inside that command. With `--config`, `model` and
`reasoning_effort` select each agent. Slot model flags do not replace config
models. An agent `reasoning_effort` overrides run-level `reasoning`; the
run-level value applies when that field is omitted. Resume normalization keeps
models with their declared agents.

For findings only, request reviewer roles and specify the edit scope. Use
`--sandbox read-only` for Codex or `--permission-mode plan` for Claude.

Run `codex debug models` to list the catalog as JSON without opening a session.
Each `models[]` entry has `slug`, `visibility`, and `supported_reasoning_levels`.
The [shared skill](../plugins/duet/skills/duet/SKILL.md#codex-peer-models) lists
example IDs for both slots. For a per-agent effort, a custom `role_prompt`, or
the speaking order of a config run, see
[Config-file runs](../plugins/duet/skills/duet/SKILL.md#config-file-runs-per-agent-model-and-effort).

```text
Use Duet to review and fix with --recipe codex-review, --lead-model gpt-6.2-astra and --partner-model gpt-6.2-sol.
```

```text
Use Duet to review and fix with --recipe codex-review, --lead-model gpt-6-astra and --partner-model gpt-5.6-sol.
```

```text
Use two Claude reviewers with --lead-model opus and --partner-model sonnet. Use --permission-mode plan and do not edit files.
```

See the canonical [usage guide](https://github.com/volkan/duet/blob/main/docs/USAGE.md#same-backend-peering)
for model examples and availability limits.

Custom upstream command:

```text
Use Duet to run `npm test 2>&1` with --turns 4.
```

For custom commands the skill separates the upstream shell string from the
remaining duet flags. It adds strict worktree defaults only when those flags do
not already select `--worktree`, `--no-worktree`, `--worktree-path`,
`--require-worktree`, or `--allow-worktree-fallback`. This is conditional
command construction, not argument-order overriding: argparse rejects both
members of a mutually exclusive pair even when one appears later. For example,
`--no-worktree` suppresses both defaults, while
`--allow-worktree-fallback` keeps `--worktree` but suppresses
`--require-worktree`. The skill also leaves recap unset for custom commands so
an explicit `--no-recap` cannot conflict with a pre-added `--recap`.

Duet runs the command you select and sends labeled stdout to the peers as task
data. You authorize any changes to scope, permissions, or follow-up actions.
See [command inputs](USAGE.md#drive-duet-from-any-tool-any-folder).

Review a PR diff:

```text
Use Duet to run `gh pr diff` with --turns 6 --reasoning high.
```

Use Gemini instead of the default Codex partner:

```text
Use Duet to run `cat failing-log.txt` with --partner gemini:coder --turns 2 --permission-mode plan.
```

## Runtime Expectations

Run and supervise Duet directly. The skill must not spawn helper agents, and
current Duet disables native delegation inside its peers. See the
[subagent policy](SUBAGENTS.md) for the controls and their limits.

Duet atomically writes `DUET_RUN_INFO` immediately after allocating the run and
writing initial `state.json`, before `/review` starts. The skill validates
`schema_version == 1` and `kind == "duet.run"`, then monitors the absolute
`run_dir` from that document:

```bash
duet --status /path/to/project/.duet/runs/<run_id> --json
```

The status schema reports `health`, `phase`, `finished_reason`, active/last
turns, and artifact paths without exposing prompts, commands, credentials, or
backend extra arguments. Status exit codes are 0 terminal, 1 running, 2
stuck/crashed, and 3 status error.

For a live turn, `active_turn.budget_seconds` reports the saved budget and
`active_turn.remaining_seconds` reports the zero-clamped time left. When
`last_timeout` is non-null, report its turn and agent; it remains present when
the review recipe continues after one non-final coder timeout so the partner
can inspect its failure block and worktree handoff.

Report `converged` or `converged_after_force` as pair agreement. See
[the CLI convergence rule](USAGE.md#stop-conditions-and-force-prompt) for
the candidate revision and force-prompt rules. Duet returns `revision_changed`
if its final check finds a change or cannot read the candidate. For an independent review,
inspect the final diff in a fresh context and run its checks before acceptance.

Report any positive `tool_denials` count and mark dependent claims as
unverified. The count covers successful loop and forced turns and the
`review` recipe kickoff. It excludes seed extraction. A value of `null`
means the backend did not report denials.

For `agent_error` or `timeout`, status reports only `inspect artifacts`.
Read the last `[duet] AGENT ERROR` or `[duet] TIMEOUT` block in the
`artifacts.transcript` file and the stderr log that it names.
For `setup_error`, read the `[duet] SETUP ERROR` transcript block when present.
Otherwise, report the `[duet] ERROR:` message from the Duet process output.
For `kickoff_error`, read the transcript excerpt and the stderr log it names.

You can also list recent runs:

```bash
duet --list
```

Stop one discovered run with:

```bash
duet --stop /path/to/project/.duet/runs/<run_id>
```

This request lets the active turn finish. Add `--immediate` when the run must
stop now. The skill then polls status until the run is terminal. It never uses
`pkill`, `killall`, process-name matching, or a broad process group. If status
remains `awaiting_force`, press Enter in the original Duet terminal or close
its stdin.

The default recipe uses `--worktree`, so edits land under:

```text
<run_dir>/wt/
```

Claude, Gemini, Antigravity, and Copilot peers also receive access to a
worktree outside their cwd, including on resume and `--continue`. Added roots
can permit writes; use `--permission-mode plan` when a Claude or Antigravity
peer must not edit.
See [worktree access](USAGE.md#access-to-the-worktree-from-the-other-agent).

Review or merge from the host repository using the commands duet prints at the
end of the run.

## Approval and escalation

Duet starts other model CLIs, so Codex runs each Duet launch as an escalated
command. This includes `duet --continue`. Escalation of the launch is the normal
path. `duet --status` and `duet --report` send nothing to a model service. They
need no content approval and normally run without escalation.

Codex auto-review can deny a launch. A typical reason is that the run sends
repository content to external model services without your explicit approval for
that transfer. If auto-review denies a launch, the skill does this:

1. It stops. It does not retry, rephrase, or split the command. A changed command
   sends the same content.
2. It tells you about the denial. It names the content that the run sends (task
   text, files, or a diff) and the model services behind the two peers, for
   example Anthropic for Claude and OpenAI for Codex. It asks you to approve.
3. It waits for your approval. The approval must be your affirmative reply to that
   question. You send it after the denial. Your original request to run Duet does
   not count. A question or a message from before the denial does not count.
4. It launches the run after that approval. After a second denial, it stops and
   reports.

After a denial, the skill does not change the launch to get it accepted. It
does not use wider peer access, another sandbox, or another permission mode. You
approved that launch only. The skill also never adds `--sandbox
danger-full-access` or `--permission-mode bypassPermissions` unless you name
those exact flags. Both flags remove the sandbox and permission checks of the
peers. The skill rule is in [Codex host approval](../plugins/duet/skills/duet/SKILL.md#codex-host-approval).

## Custom launches and results

For a custom launch, the skill reads flags from `duet --help`, adds
`--finding-reports`, and puts context in a `--task @FILE` brief. After a run, it
relays findings as assessments, not proof. It runs `duet --continue --resolve`
only after you agree, with `--runs-dir`: without it, Duet can write the new run
to `./runs/<id>` in the current directory instead of beside the source run. See
[Custom launches](../plugins/duet/skills/duet/SKILL.md#custom-launches),
[After the run ends](../plugins/duet/skills/duet/SKILL.md#after-the-run-ends),
[FINDINGS.md](FINDINGS.md#continue-an-unresolved-finding), and [USAGE.md](USAGE.md#after-a-run-finishes).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `codex plugin add duet@volkan-duet` cannot find the plugin | Run `codex plugin marketplace list` and confirm `volkan-duet` is listed. Add the local checkout or GitHub repo with `codex plugin marketplace add` if it is missing. |
| `codex plugin add duet@volkan-duet` cannot find the plugin, while marketplace add says it is already added from a different source | Follow the conditional cache reset reminder in [Install Checklist step 4](#install-checklist). |
| Codex does not invoke the skill after install | Start a new thread or restart Codex so the plugin's bundled skills are loaded. |
| The Duet skill says `duet` is not on PATH | Run `make install` from this repo or `pipx install duet-cli`, then make sure Codex's shell can resolve `command -v duet`. |
| The default recipe says `claude` is not on PATH | The missing binary is `claude`; install or authenticate Claude Code for the default `/review` recipe, or explicitly choose `--recipe codex-review` for the Codex-only path. |
| The default recipe says `codex` is not on PATH | Install Codex, or use a custom partner/config that does not require Codex. |
| No run metadata appears | Check the original duet process. A valid launch atomically creates the requested run-info file before `/review`; never scrape banners as a fallback. |
| Auto-review denies a Duet launch | Follow [Approval and escalation](#approval-and-escalation). Do not retry or rephrase the command. Answer the skill's question with an affirmative reply that you send after the denial. The skill then launches the run. After a second denial, the skill stops and reports. |
| The upstream command exits non-zero or prints no stdout | `duet --task-from-cmd` fails loud. Run that shell command directly in the target repo and fix its output first. |

For a ZCode model peer, use the [native ZCode backend](ZCODE.md).
Skill host support alone does not connect its account or select that backend.

For Antigravity model peers, see [Antigravity peers](USAGE.md#antigravity-peers).
