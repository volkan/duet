# Install and upgrade Duet

Install `duet-cli` to run two agents from a terminal. To start Duet inside
an agent, also [install the shared skill](#shared-skill) or a native plugin.

For a [decision debate](USAGE.md#debate-a-decision), check `duet debate --help`.
Sign in to each CLI you select, including any auditor.
If a peer fails, check `decision.md` in the [run folder](USAGE.md#output-layout-and-status-mode).

For discussions and decisions in ChatGPT, use the separate
[Duet plugin (`duet-chatgpt`)](CHATGPT_PLUGIN.md).
It works without an agent CLI, Python or an API key.

## Prerequisites

Use Python 3.9+ and Git. Install and sign in to the command-line tools
for your pair. Each command must be on `PATH` in the shell that starts Duet.

| Pair or agent | Setup |
|---|---|
| Default review and fix | [Claude Code](https://code.claude.com/docs/en/quickstart) and [Codex](https://developers.openai.com/codex/cli#getting-started) |
| Codex only | One Codex sign-in for [review](../README.md#review-only) or [review and fix](USAGE.md#codex-only-review) |
| OpenCode | [Install OpenCode](https://opencode.ai/v2/docs/) and check [peer models](OPENCODE_PLUGIN.md#opencode-peer-models) |
| Antigravity | [Install and sign in](https://antigravity.google/docs/install?tab=cli), then check [`agy`](USAGE.md#antigravity-peers) |
| ZCode | [Set up a native read-only peer](ZCODE.md#native-review-peer) |

To [select a Codex family](USAGE.md#same-backend-peering), check that
`duet --help` lists Codex families and `codex debug models` works.
If the family names are missing, [upgrade Duet](#upgrade).

## Install the CLI

Choose one method to avoid duplicate `duet` commands. The PyPI package
named `duet` is a different project. For YAML, use `'duet-cli[yaml]'`.
JSON needs no extra package.

| Method | Install |
|---|---|
| [pipx](https://github.com/pypa/pipx#install-pipx) | `pipx install duet-cli` |
| uv | `uv tool install duet-cli` |
| pip | `python3 -m pip install --user duet-cli` |
| Source checkout | `make install` from the repository root |

Check the active copy with `command -v duet` and `duet --version`.
Try a [review](../README.md#review-only) or [review and fix](../README.md#review-and-fix).
For one run without installation, use [`uvx`](USAGE.md#installation).

## Shared skill

The skill runs `duet` from `PATH`. It installs no tools and manages no logins.
Use Node.js and npm for the [skills installer](https://github.com/vercel-labs/skills).
Omit the `--agent` options for hosts you do not use.

```bash
npx skills add volkan/duet --skill duet --global \
  --agent claude-code --agent codex --agent opencode --agent zcode
```

Choose **Symlink** to share `~/.agents/skills/duet`. Claude Code needs
a link at `~/.claude/skills/duet`. The other hosts read the shared directory.
If links are unavailable, the installer can make copies.

Start a new session.

| Host | Start Duet |
|---|---|
| [Claude Code](https://code.claude.com/docs/en/skills) | `/duet` |
| [Codex](https://learn.chatgpt.com/docs/build-skills) | `$duet` |
| [OpenCode](https://opencode.ai/docs/skills/) | Ask it to use the `duet` skill or [add `/duet`](OPENCODE_PLUGIN.md#install-checklist) |
| [ZCode](ZCODE.md#host-shortcuts) | `/skill duet` followed by the task, or add `/duet` |

A host starts Duet. The two agents that do the work can use other tools.
Before you share command output, check the [skill input rules](../plugins/duet/skills/duet/SKILL.md#upstream-command).
See [model selection](USAGE.md#same-backend-peering),
[launch checks](../plugins/duet/skills/duet/SKILL.md#prerequisites),
and [Codex approval](CODEX_PLUGIN.md#approval-and-escalation).

### Custom launches

The skill checks flags with `duet --help` and uses its
[JSON example](../plugins/duet/skills/duet/SKILL.md#config-file-runs-per-agent-model-and-effort)
for config files. It does not fetch launch settings from the web.
For other keys, point it to a local copy of `duet.example.yaml` or
`docs/USAGE.md` for your CLI version. You can also paste the relevant lines.

For [OpenCode v2](OPENCODE_PLUGIN.md#opencode-peer-models), the peer checks
the effort level when its turn starts. The skill does not start a shared
service to look up models.

After a run, the skill asks once whether you want an offline discussion map.
It creates and returns a local link only when you request one.
You can also request a map for a saved run. See [map details](USAGE.md#after-a-run-finishes).

The skill stops a run only on request. A merge into your branch and
[worktree removal](USAGE.md#cleanup) each need your explicit request.
Confirm any changes or commits you want to discard.

### Manual installation from a checkout

On macOS or Linux, check both destinations for existing skills first.
From the repository root, create the links and keep the checkout in place.

```bash
mkdir -p ~/.agents/skills ~/.claude/skills
ln -s "$(pwd)/plugins/duet/skills/duet" ~/.agents/skills/duet
ln -s "$HOME/.agents/skills/duet" ~/.claude/skills/duet
```

### Existing installations and native plugins

Use one method per host. For a native plugin, follow the
[Claude Code](CLAUDE_CODE_PLUGIN.md) or [Codex](CODEX_PLUGIN.md#install-checklist)
guide. Both use [the same skill](../plugins/duet/skills/duet/SKILL.md).
The native package from `0.2.14` supports CLI `0.2.13` through schema 1.

Before switching to the shared installer, remove the native plugin in its
host. Claude Code changes from `/duet:duet` to `/duet`. Codex keeps `$duet`.
See [Codex cache recovery](CODEX_PLUGIN.md#install-checklist) or
[OpenCode migration](OPENCODE_PLUGIN.md#upgrade) for older installs.

## Upgrade

Update the CLI with the method you used to install it.

| Method | Upgrade |
|---|---|
| pipx | `pipx upgrade duet-cli` |
| uv | `uv tool upgrade duet-cli` |
| pip | `python3 -m pip install --upgrade --user duet-cli` |
| Source checkout | `git -C /path/to/duet pull --ff-only`, then `make -C /path/to/duet install` |

If pipx says `already at latest version` despite a newer PyPI release,
retry with `pipx upgrade duet-cli --pip-args="--no-cache-dir"`.
Check `command -v duet` and `duet --version`.

Update the skill separately, then start a new session.

- For the global skills installer, run `npx skills update duet --global`.
- For manual links, update the checkout. For copies, copy the new files.
- For native plugins, follow [Claude Code](CLAUDE_CODE_PLUGIN.md#upgrade)
  or [Codex](CODEX_PLUGIN.md#upgrade).

If you see `SKILLS_AUDIT_FLAGGED`, read the [audit findings](https://www.skills.sh/volkan/duet/duet)
before you use the skill. Compare the audit date with the [skill history](https://github.com/volkan/duet/commits/main/plugins/duet/skills/duet/SKILL.md).
A successful update does not mean the audit passed.
