# Duet in Claude Code

Use `/duet:duet` with the native plugin or `/duet` with the
[shared skill](INSTALLATION.md#shared-skill). Install one of them.

## Install checklist

[Install the Duet CLI](INSTALLATION.md#install-the-cli).
The default review needs both [Claude Code](https://code.claude.com/docs/en/quickstart)
and [Codex](https://developers.openai.com/codex/cli#getting-started).
Sign in to both and check that Claude Code's shell can find them.

```bash
command -v duet
command -v claude
command -v codex
```

In Claude Code, install the plugin.

```text
/plugin marketplace add volkan/duet
/plugin install duet@volkan-duet
/reload-plugins
```

## Run it

To [debate a decision](USAGE.md#debate-a-decision), ask for a challenge.
Read `decision.md` for the result. A stopped debate can still show a provisional answer.

```text
/duet:duet Debate whether to use webhooks. One carrier supports only polling.
```

For a review without edits, name the target and ask for two reviewers.

```text
/duet:duet Review the staged changes with two Codex reviewers. Report findings only.
```

For a review **with fixes**, run `/duet:duet` alone. Claude starts with
[`/review`](USAGE.md#review-recipe-kickoff) and stays
[read-only](USAGE.md#read-only-reviewer). Codex works in a separate
Git worktree. The default limit is six turns.

Duet uses `sonnet` by default. To use Opus for both the kickoff and review,
add `--lead-model opus`. For the Codex coder, you can name a family with
`--partner-model sol`. See [model selection](USAGE.md#same-backend-peering).

Quote a local command whose output you can share with both peers.
Put Duet options after it.
For text from others or unknown sources, follow the
[skill input rules](../plugins/duet/skills/duet/SKILL.md#upstream-command).

```text
/duet:duet 'npm test 2>&1' --turns 4
/duet:duet 'cat reviewed-notes.txt' --partner gemini:coder --turns 2 --permission-mode plan
```

Duet runs the command and passes its output as [task data](USAGE.md#drive-duet-from-any-tool-any-folder).
Only your instructions set the scope and permissions.

## Autonomous handoff walkthrough

To review a plan before anyone edits files, specify where the plan is
and what the reviewers should check.

```text
/duet:duet Review the plan in todo.md with two Codex reviewers.
Check it against the current code. Report missing steps. Do not edit files.
```

Open the shell details in Claude Code's auto mode to see the command.

![Claude Code hands a plan to Duet](assets/claude-duet-workflow.png?raw=true)

![Claude Code shows the command status](assets/claude-duet-auto-mode.png?raw=true)

![Shell details show the Duet command](assets/claude-duet-shell-details.png?raw=true)

## Runtime expectations

Check [run status](USAGE.md#--status-run_dir_or_id) and
[denied tools](USAGE.md#stop-conditions-and-force-prompt) before you rely on a result.
The reviewer in the `review` recipe is [read-only](USAGE.md#read-only-reviewer).
In other launches, Claude can edit an added worktree under `acceptEdits`.
For read-only Claude work there, use [`--permission-mode plan`](USAGE.md#access-to-the-worktree-from-the-other-agent).

## Custom launches and results

For a custom config, use the [local launch settings](INSTALLATION.md#custom-launches).
See [custom commands](../plugins/duet/skills/duet/SKILL.md#upstream-command)
for worktree options. Open `review.md` for findings and checks.
[Continue an open finding](FINDINGS.md#continue-an-unresolved-finding)
only if you want another run.
Ask for an [offline discussion map](USAGE.md#after-a-run-finishes) after a run or for a saved run.

## Upgrade

[Update the CLI](INSTALLATION.md#upgrade) separately. In Claude Code,
refresh the marketplace and the installed plugin.

```text
/plugin marketplace update volkan-duet
/plugin update duet@volkan-duet
/reload-plugins
```

In a terminal, use `claude plugin marketplace update volkan-duet` and
`claude plugin update duet@volkan-duet`. Match `--scope` to the install
for project or local plugins. Claude tracks updates by
[plugin version](https://code.claude.com/docs/en/plugins-reference#version-management).

## Troubleshooting

| Problem | Action |
|---|---|
| Plugin already installed or missing | Check `/plugin list`. If disabled, run `/plugin enable duet@volkan-duet` and `/reload-plugins`. Restart Claude Code if needed. |
| Command missing from `PATH` | Check the [CLI prerequisites](../plugins/duet/skills/duet/SKILL.md#prerequisites) in Claude Code's shell. |
| No run details | Check the original process and its [run-info file](../plugins/duet/skills/duet/SKILL.md#discover-and-monitor). |
| Command failed or returned no text | Check its exit code and standard output in the target project. |

## Manual fallback

If you cannot install a plugin, [link the shared skill](INSTALLATION.md#manual-installation-from-a-checkout).
Start a new session and use `/duet`.
