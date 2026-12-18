# duet

**A second opinion for your AI coding work.**

Duet runs two coding agents in alternating turns: one reviews or plans, the
other implements or challenges the result. Each keeps its own conversation,
and you get a saved transcript to inspect.

Run **two different models through a single agent harness (CLI)**, such as
Codex or OpenCode. You can also pair different CLIs, such as Claude Code and
Codex. Gemini, Copilot, and [Antigravity (`agy`)](https://github.com/volkan/duet/blob/main/docs/USAGE.md#antigravity-peers)
are also supported. A native ZCode account can
provide a [read-only review peer](https://github.com/volkan/duet/blob/main/docs/ZCODE.md).
[See examples using one CLI](https://github.com/volkan/duet/blob/main/docs/USAGE.md#same-backend-peering).

[![Watch the review demo](https://raw.githubusercontent.com/volkan/duet/main/docs/demos/finding-review.png)](https://volkan.github.io/duet/demos/)

An edited replay using a public toy fixture. [Demo details and evidence](https://github.com/volkan/duet/blob/main/docs/demos/README.md).

## A real example

A supplied work audit describes a proposed fix that accidentally stopped
hiding sensitive values. The other agent challenged it, and the first revised
both the code and a test that had accepted the incorrect output.

[Read the anonymized cases and their limits](https://github.com/volkan/duet/blob/main/docs/REAL_CASES.md).

## Quick start

To use two native agents without the CLI, see
[Duet in ChatGPT Work](https://github.com/volkan/duet/blob/main/docs/CHATGPT_PLUGIN.md).
The guide covers private installation and optional run analysis in the public package.

Install Duet with Python 3.9+ and `pipx`. The examples use Git and a signed-in
[Codex CLI](https://developers.openai.com/codex/cli#getting-started).

```bash
pipx install duet-cli
```

### Review only

Run this from a Git repository with staged changes. Both Codex reviewers use
a read-only sandbox. Duet saves the run files in a private directory under `/tmp`.

```bash
DUET_REVIEW_DIR=$(mktemp -d /tmp/duet-review.XXXXXXXX) &&
duet --lead codex:reviewer --partner codex:reviewer \
  --sandbox read-only --no-worktree --finding-reports --turns 4 \
  --runs-dir "$DUET_REVIEW_DIR" \
  --task 'Review the staged changes (git diff --cached). Report findings with evidence. Do not edit files.'
```

Open `review.md` in the run directory that Duet prints.

### Review and fix

Install and sign in to [Claude Code](https://code.claude.com/docs/en/quickstart)
and Codex. Run the recipe from your Git repository.

```bash
duet --recipe review
```

The coder works in a separate Git worktree. Inspect the changes before merging.
To use Codex for both roles, follow the [Codex-only recipe](https://github.com/volkan/duet/blob/main/docs/USAGE.md#codex-only-review).

### Run from an agent

Already working inside an agent? Install the **same Duet skill** for Claude
Code, Codex, OpenCode, and ZCode (requires Node.js/npm; choose **Symlink**):

```bash
npx skills add volkan/duet --skill duet --global \
  --agent claude-code --agent codex --agent opencode --agent zcode
```

Start a new session. Use `/duet` in Claude Code, `$duet` in Codex, or `/skill duet` in ZCode.
Ask OpenCode to use the `duet` skill.
[Installation details](https://github.com/volkan/duet/blob/main/docs/INSTALLATION.md)
cover `~/.agents/skills`, prerequisites, and alternative installers. See the
[OpenCode guide](https://github.com/volkan/duet/blob/main/docs/OPENCODE_PLUGIN.md)
for its native skill and optional command wrapper.
The [ZCode guide](https://github.com/volkan/duet/blob/main/docs/ZCODE.md#host-shortcuts)
provides its `/duet` shortcut and native peer setup.

## Native plugin installation

These optional native routes install the same shared Duet skill. Use one route
per host.

Codex, in a terminal:

```bash
codex plugin marketplace add volkan/duet
codex plugin add duet@volkan-duet
```

Start a new Codex session, then invoke `$duet`. See the [Codex installation
guide](https://github.com/volkan/duet/blob/main/docs/CODEX_PLUGIN.md#install-checklist)
for setup and marketplace recovery.

Claude Code, inside Claude Code:

```text
/plugin marketplace add volkan/duet
/plugin install duet@volkan-duet
/reload-plugins
```

Then invoke `/duet:duet`. See the [Claude Code installation
guide](https://github.com/volkan/duet/blob/main/docs/CLAUDE_CODE_PLUGIN.md).

## Upgrade

Update the CLI and, if installed, the shared skill:

```bash
pipx upgrade duet-cli
npx skills update duet --global
```

If pipx reports `already at latest version` despite a newer release on PyPI,
retry without pip's cache:

```bash
pipx upgrade duet-cli --pip-args="--no-cache-dir"
duet --version
```

Start a new agent session afterward. For `uv`, `pip`, source checkouts, or
native marketplace plugins, follow the
[upgrade guide](https://github.com/volkan/duet/blob/main/docs/INSTALLATION.md#upgrade).

## Go further

- [Installation, recipes, and CLI reference](https://github.com/volkan/duet/blob/main/docs/USAGE.md)
- [Review reports and feedback](https://github.com/volkan/duet/blob/main/docs/FINDINGS.md) · [Recorded workflow demo](https://github.com/volkan/duet/blob/main/docs/demos/README.md)
- [Local metrics and privacy](https://github.com/volkan/duet/blob/main/docs/METRICS.md) · [Usage evidence](https://github.com/volkan/duet/blob/main/docs/USAGE_EVIDENCE.md)

One Python file. Stdlib-only runtime; YAML support is optional. MIT licensed.

Contributing: [project guidance](https://github.com/volkan/duet/blob/main/CLAUDE.md),
[Codex notes](https://github.com/volkan/duet/blob/main/AGENTS.md), and
[merge checks](https://github.com/volkan/duet/blob/main/.github/BRANCH_PROTECTION.md).
