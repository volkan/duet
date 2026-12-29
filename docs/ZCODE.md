# ZCode with Duet

Use ZCode to start Duet or as a read-only agent. To run as an agent,
ZCode needs a [native account](#account-initialization) and Duet 0.2.17
or later. [Upgrade the CLI](INSTALLATION.md#upgrade) if needed.

## Host shortcuts

Install the [shared skill](INSTALLATION.md#shared-skill). In ZCode, type
`/skill duet` followed by your task or options. Name the review target
and say whether you want [findings only](USAGE.md#review-only)
or [fixes](../README.md#review-and-fix).
For extra config keys, give ZCode a [local reference](INSTALLATION.md#custom-launches).
Ask for an [offline discussion map](USAGE.md#after-a-run-finishes) after a run or for a saved run.

ZCode can start [a decision debate](USAGE.md#debate-a-decision) as the host.
Choose `claude`, `codex` or `agy` as peers.
Duet refuses ZCode as a debate peer even with [MCP](#native-mcp-prerequisite) off.
Duet can check the setting but cannot verify which tools ZCode makes available.

```text
/skill duet Debate whether to use webhooks. One carrier supports only polling.
```

For a `/duet` shortcut, use your checkout's absolute path.
Run these commands from the target project.

```bash
mkdir -p .zcode/commands
ln -s /absolute/path/to/duet/plugins/duet/integrations/zcode/duet.md .zcode/commands/duet.md
zcode commands inspect duet --json
```

The link needs a free destination. Restart ZCode and use `/duet`.
The command passes your arguments to the shared skill.
Before you share command output, check the [skill input rules](../plugins/duet/skills/duet/SKILL.md#upstream-command).

## Native review peer

ZCode supports `reviewer`, `triage-reviewer`, and `planner`.
Use another backend for edits. Custom API providers and `extra_args`
are unavailable.

Duet uses the official `zcode` on `PATH` or, on macOS, the
[desktop runtime](#desktop-cli-in-a-terminal) with Node.js.
Complete [sign-in](#account-initialization) and
[disable native MCP](#native-mcp-prerequisite) before launch.

Use your ZCode account's provider and model ID. This example uses
Z.ai Individual. OpenCode's `opencode/glm-5.3` uses a different account.

```bash
duet --lead zcode:reviewer \
  --lead-model account:zai-individual-coding-plan/GLM-5.3 \
  --partner codex:reviewer --partner-model sol \
  --reasoning max --turns 6 --no-worktree \
  --task 'Review the plan against current source. Do not edit files.'
```

For a review and fix loop with a ZCode reviewer and Sol coder, reuse the existing recipe:

```bash
duet --recipe codex-review --lead zcode:reviewer \
  --lead-model account:zai-individual-coding-plan/GLM-5.3 \
  --partner-model sol --reasoning max
```

The explicit lead overrides the recipe's Codex reviewer. The coder uses a strict Git worktree.

For different reasoning per peer, use a JSON config:

```json
{
  "task": "Review the plan against current source. Do not edit files.",
  "max_turns": 6,
  "worktree": false,
  "sandbox": "read-only",
  "agents": [
    {"name": "glm", "backend": "zcode", "role": "reviewer",
     "model": "account:zai-individual-coding-plan/GLM-5.3", "reasoning_effort": "max"},
    {"name": "gpt", "backend": "codex", "role": "reviewer",
     "model": "sol", "reasoning_effort": "high"}
  ]
}
```

The provider catalog sets the model's effort levels. An unsupported
level returns the available choices. Ask before changing the level.
`--reasoning` applies to both agents. Use `reasoning_effort` per agent
in a config file.

## Account initialization

The standalone CLI needs an account identity and login source even if
you use the desktop app. Run `login zai` or `login bigmodel`.
Use a separate profile to keep model settings out of your desktop config.

```bash
mkdir -p "$HOME/.duet/zcode"
ZCODE_PERSONAL_PROVIDER_CONFIG_FILE="$HOME/.duet/zcode/provider.json" \
  zcode login zai --no-browser
```

For the installed macOS desktop runtime:

```bash
mkdir -p "$HOME/.duet/zcode"
ZCODE_BUILTIN_PROVIDER_CONFIG_FILE="/Applications/ZCode.app/Contents/Resources/config/provider/zcode-builtin.json" \
ZCODE_PERSONAL_PROVIDER_CONFIG_FILE="$HOME/.duet/zcode/provider.json" \
  node /Applications/ZCode.app/Contents/Resources/glm/zcode.cjs \
  login zai --no-browser
```

Complete the provider's sign-in. The desktop app and CLI share
`~/.zcode/v2/credentials.json`. The profile above holds model settings.
Never copy tokens or set an identity by hand. `zcode logout` removes
the shared login.

## Desktop CLI in a terminal

If `zcode` is absent from `PATH` on macOS, Duet uses the app's CLI
through Node.js. Bun fails with `No such built-in module: node:sea`.
For headless use in a terminal, put Node.js on `PATH` and create this
link if the name is free.

```bash
ln -s /Applications/ZCode.app/Contents/Resources/glm/zcode.cjs ~/.local/bin/zcode
```

The bundle supports `-p`, `login`, `logout`, `doctor`, and `app-server`.
With no command it reports `Cannot find package '@zcode/tui'`.
For a terminal interface, use a separate installation. If you need both,
use a wrapper in place of the link.

```sh
#!/usr/bin/env sh
case "${1-}" in
  ""|tui) exec /path/to/other/zcode "$@" ;;
  *) exec node /Applications/ZCode.app/Contents/Resources/glm/zcode.cjs "$@" ;;
esac
```

Duet follows links to the executable's catalog. A wrapper hides that path.
For `Cannot locate the PATH ZCode CLI's catalog`, use a link or set
the catalog path for the Duet command only. Match the installation
that runs headless calls. A global export can also affect the terminal interface.

```bash
ZCODE_BUILTIN_PROVIDER_CONFIG_FILE=/Applications/ZCode.app/Contents/Resources/config/provider/zcode-builtin.json \
  duet --lead zcode:reviewer ...
```

### Check the login

Pass `--mode plan` because `-p` defaults to `yolo`.

```bash
zcode doctor
zcode -p 'Reply with OK.' --mode plan
```

Before a model call, the CLI exchanges the saved login token for
a project token. On failure, Duet looks for these strings in error
output or the JSON `error` field. It adds a `[duet] hint:` with the login
command. It skips replies and timeouts.

| Message | What to check |
|---|---|
| `project_token_login_required` | Missing login token or identity. Sign in again. |
| `project_token_login_failed` | The service rejected the token or could not be reached. Check the network and sign in again. |
| `Select a model before` | Check account access before changing the model ID. |

## Native MCP prerequisite

Plan mode can allow Model Context Protocol (MCP) tools with missing
safety labels. For read-only reviews, Duet requires native MCP to be off.
It checks your settings without changing them. The file that sets
`features` last must contain only this document.

```json
{"features": {"mcp": false}}
```

Duet first reads `~/.zcode/cli/config.json`. It then reads `zcode.json`
and `.zcode/config.json` in each folder from the repository root to
the target. Outside a repository it checks only the target after
the user config. Extra fields could make ZCode reject the entire file.

**Preserve other settings before replacing a file.** The error names
the file and required contents. A fresh worktree sees only committed
files. For that case, the error names a file to commit in the main
checkout and lists the worktree folders. A reused `--worktree-path`
has its own files.

## Launch check

Duet checks the role, model, runtime, MCP setting, catalog, and effort
before launch and on each turn. The check calls no model.
It runs before kickoff except for worktree checks that need the worktree
to exist. Those run after kickoff.

Failure gives `setup_error` and exit code 1. `--dry-run` skips the check.
Use [status](USAGE.md#--status-run_dir_or_id) to find logs.

## Session and safety contract

Headless ZCode has no model or effort flags. Duet creates a private
profile for each turn and removes it afterward. The profile has no
credentials and leaves global settings intact.

Duet uses a snapshot of the validated catalog. It disables remote refresh
and all other models, including hidden ones. An explicit effort limits
the model to that level. Resume rejects changes. For a wrapper or
self-contained executable, [supply the matching catalog](#desktop-cli-in-a-terminal).

ZCode’s headless CLI takes the combined role and partner message in one
`--prompt` argument. For a fresh second ZCode peer, the original brief and latest
reply count together toward its size limit. The limit depends on the operating
system and the other arguments and environment. If the OS rejects the argument size, Duet
reports an agent error. Shorten the prompt or select a peer that can use stdin.

Calls use plan mode. Duet disables dynamic workflows and denies
delegation, shell, write, web, and workflow tools. These controls
cannot enforce an operating system sandbox. Custom hooks and plugins retain the
same limitations described in [the subagent policy](SUBAGENTS.md).

Duet keeps all user and project tool denials, even if a later file
would replace one. Command-pattern denials become
whole-tool denials. Invalid or unreadable permissions block launch.
Duet also rejects unsupported formats and nonempty `allowedTools` lists.

Duet rechecks permission hashes immediately before launch. It cannot
detect later changes while the agent runs. To keep URL rules consistent,
Duet accepts only canonical ASCII HTTP(S) catalog endpoints.

Duet requires a valid JSON response and a `sess_` ID. Later turns use that
exact ID, never the latest session for a directory. A changed ID or malformed
reply ends the turn. ZCode restores the saved selection.

Duet pins the initial model and effort, including on `--continue`.
It rejects external sessions without that pin. Start a fresh peer
to change either setting. Check native events for the actual settings.

## Verification

Run `make ci` and the affected real loop from the source checkout:

```bash
make loop-test LOOP_TEST_ARGS='--scenario S2 --lead-backend zcode --lead-model account:zai-individual-coding-plan/GLM-5.3 --partner-backend codex --partner-model sol --reasoning max'
```

Inspect the native events as well as the Duet transcript. Require automatic
handoff, a resumed ZCode turn with the same ID, correct model/effort, and no
delegation calls. Dry-run convergence is not model verification.

Sources: [official ZCode source](https://github.com/zai-org/ZCode),
[CLI prompt entry](https://github.com/zai-org/ZCode/blob/main/apps/zcode-cli/packages/cli/src/prompt-command.ts),
[provider profile schema](https://github.com/zai-org/ZCode/blob/main/packages/provider-node/src/provider-config-file-codec.ts),
[standalone login persistence](https://github.com/zai-org/ZCode/blob/main/apps/zcode-cli/packages/bootstrap/src/auth-login-persistence.ts).
