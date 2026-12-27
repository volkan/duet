# Subagents in the Duet CLI

Duet disables native delegation for both agents. This covers fresh
and resumed turns, seed extraction, forced turns, and Claude's
built-in review kickoff. Both agents must do their own work even
when project instructions ask them to delegate.

[Duet in ChatGPT](CHATGPT_PLUGIN.md) can use two native agents
when you ask for them and the host supports them.
This guide covers the command-line tools.

## Native controls

| Backend | Control applied by Duet | Official reference |
| --- | --- | --- |
| Codex | `agents.enabled=false`, `features.multi_agent=false`, and `--disable multi_agent` on fresh and resumed calls. Top-level and default app approval review use `user`; `features.guardian_approval=false` and `--disable guardian_approval` turn off the Guardian feature. `--approve-for-me` is rejected. See the validation limits below for named app overrides. | [Configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference) |
| Claude Code | Deny `Agent`, its legacy `Task` alias, `TeamCreate`, `SendMessage`, and `Skill`. Disable agent-team and fork-mode environment toggles for peer calls. `Skill` is denied because forked skills can create subagents. | [Subagents](https://code.claude.com/docs/en/sub-agents), [CLI deny rules](https://code.claude.com/docs/en/cli-reference) |
| Copilot | Exclude `task` and `write_agent` from the model's available tools. | [Tool availability](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference#tool-availability-values) |
| OpenCode | Set `subagent_depth: 0` in the child process's inline config (top-level on CLI v1; `experimental.subagent_depth` plus a `permissions` `subagent` deny on v2). Check `opencode debug config` before every turn. V2 probes with `--standalone` and refuses any source that overrides depth zero or re-allows subagents. A v2 worktree peer also denies native `external_directory` requests. Use `--auto`, which preserves explicit permission denials. | [v2 Experimental settings](https://opencode.ai/v2/docs/config/#experimental), [v2 Permissions](https://opencode.ai/v2/docs/permissions/), [v1 config](https://opencode.ai/docs/config/#subagent-depth) |
| Antigravity | Select a private main-agent profile with `excludeDefaultComponents: true`, an explicit built-in tool list, and inheritance of MCP and customizations disabled. Check the selected agent in the native initialization event. | [Custom agents](https://antigravity.google/docs/build-plugins/#subagents), [CLI changelog](https://antigravity.google/docs/changelog) |
| ZCode | Fixed plan-mode review calls deny `Task`, `Agent`, `Skill`, workflow, shell, and write tools; dynamic workflows are disabled. `extra_args` and coder roles are refused; native MCP must be disabled explicitly. | [Native backend and limits](ZCODE.md) |
| Gemini | Set `experimental.enableAgents: false` through a private temporary system-settings overlay. Preserve the original system-defaults file location for each child process. | [Configuration and precedence](https://geminicli.com/docs/reference/configuration/), [Settings loader](https://github.com/google-gemini/gemini-cli/blob/main/packages/cli/src/config/settings.ts) |

### Decision debates

In [a debate](USAGE.md#debate-a-decision), all slots use native read-only controls.
The auditor starts in a separate session. Duet does not share the working directories.

- Claude receives no built-in tools. Duet selects strict MCP settings and disables slash commands.
- Codex receives settings to disable shell tools, apps, plugins, memory and web search.
  Duet lists MCP servers, disables each enabled server for the call and checks the result.
  A failed check blocks launch. Duet does not log the listing.
- Antigravity receives a profile that requests no tools. The CLI can still add `manage_task`.

These controls apply to fresh and resumed turns. Local instructions, hooks and managed settings
can still affect an agent. The controls do not isolate the whole operating system.

### Antigravity

Duet checks the original profile name, conversation ID, and plan
setting against a private receipt in `~/.duet/agy-sessions/`.
It writes the receipt once after a successful fresh turn.
Dry runs create none. Missing or mismatched receipts block resume
even with `--trust-state`.

Only the owner can access the receipt directory. You must own
`~/.duet` and prevent group or other writes. Duet creates new
directories with owner-only access.

For code reviews with `--mode plan`, the profile requests only `read_file`.
The regular profile adds `write_file`, `edit_file`, and `run_command`.
The CLI can add `manage_task` to both. Any denied action in a headless
result ends the turn with `agent_error` before Duet accepts a reply,
session, or receipt.

### Configuration checks

Duet keeps user exclusions. It applies Codex controls after extra
arguments, including on continuation. `--trust-state` cannot disable them.

Unsupported flags and config errors stop the turn. Duet never retries
with delegation on. Version 0.2.12 predates this policy.

OpenCode accepts JSONC comments and trailing commas in `OPENCODE_CONFIG_CONTENT`.
Duet rejects `--attach` and `--dangerously-skip-permissions`.
On v2 the shared service ignores inline settings, so Duet uses
`--standalone` for the run and its check.

Before each OpenCode call, Duet checks the configuration in the agent's
directory and environment. The check uses up to 30 seconds of the turn.
It sends no model request and never logs or saves the output.
On v1 it keeps `--dir` and `--pure` even with standard input.

On v2, any `allow` or `ask` matching `subagent` or `task` blocks launch.
Duet checks each source, including agent rules and legacy maps.
A later `deny` cannot override the check. Matches cover the whole value
and respect case. Only `*` and `?` have special meanings.

Gemini accepts comments. Duet resolves relative paths from the agent's
directory and removes its private settings copy after each call.
Unless overridden, the defaults file stays beside the configured path,
even for a symbolic link.

Both adapters preserve quoted strings and
other settings. They reject invalid syntax and non-object configs.
They leave credentials and global settings in place.

## What the policy establishes

The policy limits native delegation. Hooks, plugins, MCP servers, and shell commands can start other processes.
Custom kickoff and verification commands can also call other services. It cannot cancel
existing child sessions. Use fresh sessions when their history is unknown.

Check native events for delegation calls and child sessions.
`subagent_policy: "disabled"` in state and metrics records launch settings
only. Older records with no policy stay in a separate group.
Retries, compaction, checks, and kickoff can add more model calls.

## Validation

These checks cover specific versions and runs. They cannot rank models.

| Tool | What the checks showed |
|---|---|
| Antigravity 1.5.24 | Fresh and resumed requests to a local test endpoint included the profile tools and `manage_task`. They excluded delegation tools despite the longer `init.tools` list. Repeat with `python3 scripts/check_agy_tools.py`. |
| Codex 0.149.0 | Both `multi_agent` and `guardian_approval` resolved to `false` even with conflicting flags and a named app's `approvals_reviewer="auto_review"`. The test did not trigger an app-specific review event. |
| OpenCode 1.18.12 | Checks accepted JSONC and zero depth and rejected a managed depth of two before launch. The four-turn S2 run without `task` calls predates this check. The OpenAI-only environment lacked the provider for a live retest. Adapter tests cover resume, privacy, and timeouts. |
| Claude Code 2.1.221 | The CLI accepted the flags. Expired OAuth stopped the live turn. |
| Gemini and Copilot | Both CLIs were absent. Checks used official references and mock calls. |

A four-turn Codex review used `gpt-5.6-sol` and `gpt-5.6-terra` at high
effort on one account. It found missing input and a wrong starting
agent on resume. The agents agreed after fixes and follow-up checks.
Native events confirmed the selections and showed no delegation or
matching child sessions.

The S2 loop test used the same pair at low effort. Rejection, correction,
verification, and the hidden check passed in four turns. Neither session
recorded delegation. An earlier unrestricted reviewer called `spawn_agent`
once and `wait_agent` twice.
