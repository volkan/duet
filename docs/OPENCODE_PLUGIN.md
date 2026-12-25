# Duet in OpenCode

OpenCode loads the shared `duet` skill. Ask it to run Duet or add
the optional `/duet` command. To use OpenCode as one of the two agents,
select a role such as `--partner opencode:coder`.

## Install checklist

1. [Set up OpenCode](https://opencode.ai/docs/). Install the
   [Duet CLI](INSTALLATION.md#install-the-cli) and [shared skill](INSTALLATION.md#shared-skill).
2. Sign in to the tools for your pair. The default uses Claude Code and Codex.
3. Start a new OpenCode session. For a first review, try this request.

```text
Use Duet to review the staged changes with two Codex reviewers.
Report findings only.
```

### Add the optional command

From a Duet checkout, link the [command](https://opencode.ai/docs/commands/)
for all projects.

```bash
mkdir -p ~/.config/opencode/commands
ln -s "$(pwd)/plugins/duet/integrations/opencode/duet.md" ~/.config/opencode/commands/duet.md
```

For a copy, use `cp` in place of `ln -s`. For one project, put
`duet.md` in that project's `.opencode/commands/` directory.
Restart OpenCode. The command needs the skill and shell access
through OpenCode's `build` agent.

## Run it

In OpenCode, use `/duet` alone for [Claude review and Codex fixes](USAGE.md#review-recipe-kickoff).
The Claude reviewer is [read-only](USAGE.md#read-only-reviewer). An OpenCode
reviewer can still edit files.
To start with a command, quote it and put the Duet options after it.

```text
/duet 'npm test 2>&1' --turns 4
/duet 'gh pr diff' --turns 6 --reasoning high
/duet 'cat failing-log.txt' --partner opencode:coder --turns 2
```

For a terminal run, call Duet directly. OpenCode v2 removed `run --command`.

```bash
duet --task-from-cmd 'npm test 2>&1' --turns 4
```

Only your instructions set scope and permissions.
Duet passes [command output](USAGE.md#drive-duet-from-any-tool-any-folder) as task data.

## OpenCode peer models

Use `provider/model` without a `#variant` suffix. Set `--reasoning` for
both agents or [`reasoning_effort` per agent](../plugins/duet/skills/duet/SKILL.md#config-file-runs-per-agent-model-and-effort).
Duet passes exact IDs to the backend even if discovery omits them.
It reports a rejected model without choosing another.

| OpenCode version | How Duet requests effort |
|---|---|
| v1 | `--variant` |
| v2 with a model | `-m provider/model#<level>` |
| v2 without a model | OpenCode chooses its default. Duet prints a note. Only `high`, `xhigh`, and `max` add prompt guidance. |

For v2, check the model's variants in the agent's working directory.
Use the same local service for both commands. The first can start that service.

```sh
opencode models
opencode api model.list --param "location[directory]=$PWD"
```

Check that the service and agent use the same provider, model settings,
and environment, including `OPENCODE_CONFIG_CONTENT`. A running service
does not inherit later changes. If you cannot confirm a match, support is unknown.

In `data`, match `providerID` and `id`. Read only `variants[].id` for effort levels.

- If the service, command, or entry is missing, support is unknown.
  The same applies if `variants` is missing or is not an array.
- An empty array (`variants: []`) means the model supports no named levels.
- If the level is absent or you get `Variant unavailable`, report the returned IDs.
  On Duet's scale (`minimal < low < medium < high < xhigh < max`),
  suggest the nearest level above the request, then the highest below if needed.
  If none match, Duet cannot select those variants. Never map `none`,
  `thinking`, `default`, or `null` to a level.

Keep the requested effort until the user approves a change or omission.
See [model selection](../plugins/duet/skills/duet/SKILL.md#model-selection)
and [v2 clone limits](USAGE.md#where-the-worktree-lives).

## Upgrade

[Update Duet and its skill](INSTALLATION.md#upgrade).
A linked command follows its checkout. For a copy, update the checkout
and copy `duet.md` again.

Older installs used `~/.config/opencode/command/duet.md` or
`.opencode/command/duet.md`. After installing the shared skill, remove
only that old Duet command. [Add the wrapper](#add-the-optional-command)
if you want `/duet`, then restart OpenCode.

## Runtime expectations

The skill [monitors the run](../plugins/duet/skills/duet/SKILL.md#discover-and-monitor).
Review the final diff and run checks even if both agents agree.

## Custom launches and results

Check [worktree options](../plugins/duet/skills/duet/SKILL.md#upstream-command)
for custom commands. Use `duet --report RUN` to read [findings](FINDINGS.md)
and `--no-finding-reports` to opt out when launching a review.

## Troubleshooting

| Problem | Action |
|---|---|
| Missing skill or command | Check `~/.agents/skills/duet/SKILL.md` and the `commands/duet.md` path. Restart OpenCode. |
| Missing executable | Run `command -v duet` in OpenCode's shell. Check the [tools for your pair](INSTALLATION.md#prerequisites). |
| Launch stalls | Check for a shell permission prompt on the `build` agent. Explicit denials still apply with `--auto`. |
| No run details | Check the original process, `duet --list`, or the [run-info file](USAGE.md#output-layout-and-status-mode). |
| Input command failed | Check its exit code and standard output in the target project. |
