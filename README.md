# Duet

Duet pairs two agents to review code, fix a problem or debate a decision. They take turns,
keep separate conversations, and leave a transcript you can inspect.

Use [two models in one command-line tool](https://github.com/volkan/duet/blob/main/docs/USAGE.md#same-backend-peering)
or pair tools. Duet supports Claude Code, Codex, Gemini, Copilot, OpenCode,
[Antigravity (`agy`)](https://github.com/volkan/duet/blob/main/docs/USAGE.md#antigravity-peers),
and [ZCode for read-only work](https://github.com/volkan/duet/blob/main/docs/ZCODE.md).

For Debate, Brainstorm, Challenge and Decision, see
[Duet in ChatGPT](https://github.com/volkan/duet/blob/main/docs/CHATGPT_PLUGIN.md).
This separate plugin works without the CLI.

[![Watch the review demo](https://raw.githubusercontent.com/volkan/duet/main/docs/demos/finding-review.png)](https://volkan.github.io/duet/demos/)

The [demo](https://github.com/volkan/duet/blob/main/docs/demos/README.md)
is an edited replay from a public sample project.

## A real example

A work audit describes a fix that exposed sensitive values. A test accepted
the exposed values. The second agent caught the problem, and the first
revised both the fix and the test. [Read the cases and their limits](https://github.com/volkan/duet/blob/main/docs/REAL_CASES.md).

## Quick start

Install Python 3.9+, `pipx`, and Git. Sign in to the
[Codex CLI](https://developers.openai.com/codex/cli#getting-started), then install Duet.

```bash
pipx install duet-cli
```

### Review only

From a Git repository, ask two Codex reviewers to check your staged changes.

```bash
DUET_REVIEW_DIR=$(mktemp -d /tmp/duet-review.XXXXXXXX) &&
duet --lead codex:reviewer --partner codex:reviewer \
  --sandbox read-only --no-worktree --finding-reports --turns 4 \
  --runs-dir "$DUET_REVIEW_DIR" \
  --task 'Review the staged changes (git diff --cached). Report findings with evidence. Do not edit files.'
```

Open `review.md` in the private run directory that Duet prints.

### Review and fix

Sign in to [Claude Code](https://code.claude.com/docs/en/quickstart) as well.
Run this from your repository.

```bash
duet --recipe review
```

Claude reviews the code. Codex edits a separate Git worktree.
Inspect the changes and run your checks before merging.
For two Codex sessions, use [`duet --recipe codex-review`](https://github.com/volkan/duet/blob/main/docs/USAGE.md#codex-only-review).

### Debate a decision

Ask Claude and Codex to [test a choice](https://github.com/volkan/duet/blob/main/docs/USAGE.md#debate-a-decision).

```bash
duet debate --task "Should we use webhooks? One carrier supports only polling."
```

Open `decision.md` for the answer, strongest objection and what would change the answer.

### Run from an agent

[Install the shared skill](https://github.com/volkan/duet/blob/main/docs/INSTALLATION.md#shared-skill)
for Claude Code, Codex, [OpenCode](https://github.com/volkan/duet/blob/main/docs/OPENCODE_PLUGIN.md),
or [ZCode](https://github.com/volkan/duet/blob/main/docs/ZCODE.md#host-shortcuts).
For a native plugin, use the [Codex](https://github.com/volkan/duet/blob/main/docs/CODEX_PLUGIN.md#install-checklist)
or [Claude Code](https://github.com/volkan/duet/blob/main/docs/CLAUDE_CODE_PLUGIN.md) guide.
Choose one method per host.

## Guides

- [Installation and upgrades](https://github.com/volkan/duet/blob/main/docs/INSTALLATION.md) · [Recipes and CLI flags](https://github.com/volkan/duet/blob/main/docs/USAGE.md)
- [Review reports and feedback](https://github.com/volkan/duet/blob/main/docs/FINDINGS.md) · [Local metrics and privacy](https://github.com/volkan/duet/blob/main/docs/METRICS.md) · [Usage evidence](https://github.com/volkan/duet/blob/main/docs/USAGE_EVIDENCE.md)
- [Contributor guide](https://github.com/volkan/duet/blob/main/CLAUDE.md) · [Codex notes](https://github.com/volkan/duet/blob/main/AGENTS.md) · [Merge checks](https://github.com/volkan/duet/blob/main/.github/BRANCH_PROTECTION.md)

Duet uses one Python file and the standard library. YAML support is optional. MIT license.
