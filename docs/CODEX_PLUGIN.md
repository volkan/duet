# Duet in Codex

Use `$duet` to review changes or apply fixes from Codex. The plugin
adds the skill. [Install the Duet CLI](INSTALLATION.md#install-the-cli) separately.
If you use the [shared skill](INSTALLATION.md#shared-skill), skip this plugin.
The marketplace also lists [Duet (`duet-chatgpt`)](CHATGPT_PLUGIN.md).
Choose **Explore ideas and trade-offs** for the separate conversation workflow.
That plugin does not launch the CLI.

## Install checklist

For two Codex agents, sign in once. Both sessions share the account's
limits. You can use your ChatGPT sign-in without an API key.
The default Claude and Codex pair also needs [Claude Code](INSTALLATION.md#prerequisites).

```bash
command -v git
command -v codex
command -v duet
codex login status
```

In a terminal, add the marketplace and install the plugin.
For a local checkout, replace `volkan/duet` with its absolute path.

```bash
codex plugin marketplace add volkan/duet
codex plugin add duet@volkan-duet
```

Start a new Codex thread and use `$duet`.

### Recover a cached marketplace

If Codex reports `not found`, check `codex plugin marketplace list` first.
If adding the marketplace also reports `already added from a different source`,
reset the registration. Use your checkout path for a local source.

```bash
codex plugin marketplace remove volkan-duet
codex plugin marketplace add volkan/duet
codex plugin add duet@volkan-duet
```

## Run it

To [debate a decision](USAGE.md#debate-a-decision), ask for a challenge.
Read `decision.md` for the result. A stopped debate can still show a provisional answer.

```text
$duet Debate whether to use webhooks. One carrier supports only polling.
```

### Review only

```text
$duet Review the staged changes with two Codex reviewers. Report findings only.
```

Both reviewers use a [read-only sandbox](USAGE.md#review-only).
Duet writes its own run files, including `review.md`.

### Review and fix

Use `$duet` alone for [Claude review](USAGE.md#review-recipe-kickoff) and Codex fixes.
The Claude reviewer is [read-only](USAGE.md#read-only-reviewer).
To use Codex for both roles, ask for the [Codex-only recipe](USAGE.md#codex-only-review).

```text
$duet Review and fix with Codex only. Use --recipe codex-review.
```

The reviewer starts with the latest commit. The coder edits a separate
Git worktree. Both recipes allow six turns by default.
If `duet --help` lacks `codex-review`, stop and [update the CLI](INSTALLATION.md#upgrade).

### Model selection

Name a family to select its latest compatible version at launch.
If `duet --help` lacks Codex families, [update the CLI](INSTALLATION.md#upgrade).
For example, ask Astra to review and Sol to apply fixes.

```text
$duet Use --recipe codex-review with --lead-model astra
and --partner-model sol.
```

Run `codex debug models` to check model IDs and reasoning levels.
The catalog cannot confirm account access. Duet keeps exact IDs even
when the catalog omits them. See [model selection](USAGE.md#same-backend-peering),
[per-agent settings](../plugins/duet/skills/duet/SKILL.md#config-file-runs-per-agent-model-and-effort)
and [OpenCode model limits](OPENCODE_PLUGIN.md#opencode-peer-models).
For extra config keys, give Codex a [local reference](INSTALLATION.md#custom-launches).

## Approval and escalation

Codex requests elevated access for each Duet launch, including `--continue`.
The agents can send task text, files, or diffs to their model services.
Local `--status` and `--report` checks send nothing and normally need no escalation.

If automatic review denies a launch, the skill stops. It names the
content and services and asks for your approval. Reply after the
denial to approve that exact launch. Your original request does not count.

The skill cannot split or rephrase the command, change permissions, or
widen access to get approval. A second denial ends the attempt.
The [approval rules](../plugins/duet/skills/duet/SKILL.md#codex-host-approval)
require an explicit request for `--sandbox danger-full-access`
or `--permission-mode bypassPermissions`. These flags remove safeguards.

## Custom launches and results

```text
$duet Run 'npm test 2>&1' with --turns 4.
```

Use a local command whose output you can share with both peers.
For text from others or unknown sources, follow the
[skill input rules](../plugins/duet/skills/duet/SKILL.md#upstream-command).
Duet treats [command output](USAGE.md#drive-duet-from-any-tool-any-folder)
as task data. Only you can authorize more work.

Use `duet --report RUN` to inspect [findings and checks](FINDINGS.md).
Use `--no-finding-reports` to opt out.

## Runtime expectations

The skill [tracks the run](../plugins/duet/skills/duet/SKILL.md#discover-and-monitor)
and reports blocked tools and missing checks. Review the final diff
and run the checks even if both agents agree.
Ask for an [offline discussion map](USAGE.md#after-a-run-finishes) after a run or for a saved run.

## Upgrade

For a pipx install and a GitHub marketplace, run these commands.

```bash
pipx upgrade duet-cli
codex plugin marketplace upgrade volkan-duet
codex plugin add duet@volkan-duet
```

For a local marketplace, pull its checkout before running `plugin add` again.
Start a new Codex thread. See [other upgrade methods](INSTALLATION.md#upgrade).

## Troubleshooting

| Problem | Action |
|---|---|
| Plugin missing | Check the [marketplace source](#recover-a-cached-marketplace). Restart Codex or start a new thread. |
| A tool is missing | Check [`PATH` and sign-in](INSTALLATION.md#prerequisites) in Codex's shell. For Codex alone, use `codex-review`. |
| No run details | Check the original Duet process and [run-info file](USAGE.md#output-layout-and-status-mode). |
| The input command failed | Check its exit code and standard output in the target project. |
