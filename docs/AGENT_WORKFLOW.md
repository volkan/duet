# Agent workflow

This repository's default branch is `main`, not `master`. Agents and automation
must not commit or push feature work directly to `main`; protected-branch
failures are a signal to open a PR, not a rule to bypass.

## Daily branch workflow

Start from an up-to-date `main`, create a topic branch, and commit there:

```sh
git fetch origin
git switch main
git pull --ff-only
git switch -c <type>/<short-topic>
```

If edits already exist on `main`, keep them and create a branch before
committing:

```sh
git switch -c <type>/<short-topic>
```

Use Conventional Commits. Run the offline skill scan after every change. Both `make test` and
`make ci` include it.
Before pushing, run the relevant local gates:

```sh
make ci
# For package/plugin metadata changes:
make package-check
make plugin-check  # required when the Claude Code plugin surface changed
```

`make ci` and the distribution metadata job also run the offline skill scan.
Run `make skill-security-check` to scan the working files by itself. To scan the
staged skill snapshot before each commit, use `make install-skill-security-hook`.
The installer does not replace an existing hook or a configured `core.hooksPath`.
Native approval and published audits remain separate from this check.

`make distribution-check` also rejects HTTP and HTTPS links in the shared
Duet skill. Keep web links in the host guides so changes to remote files
cannot change how the skill sets up a run.
The same check rejects direct OpenCode model lookup commands in the skill.
These commands can start a shared service outside the peer's private session.

The offline scanner checks deterministic W007 and W012 patterns plus file,
symlink, and index safety. W007 flags secret literals and shell, Python, or
JavaScript credential output. W012 flags remote execution and unreviewed remote catalog or
configuration endpoints. Findings identify paths, lines, and rules without
printing source text. The check does not detect every unsafe instruction, test
credentials or APIs, or guarantee a pass from a remote audit.

The scanner reads UTF-8 files up to 1 MiB in the skill trees.
In a Git checkout, the working-tree scan
skips untracked regular files that match repository `.gitignore` rules. It
still checks tracked files and rejects symlinks and special files. Outside
Git, it scans all regular files in the skill trees. Inspect unreadable
content and symlinks before proceeding.

For W011, check that outside text cannot give the host permission to act.
Use `duet-maintenance` and hosted audits to review these instructions.
Do not use regular expressions to judge prose.

To test the [skill input rules](../plugins/duet/skills/duet/SKILL.md#upstream-command),
simulate a launch with a fake issue. Use no network or live peers.

1. Ask for the latest issue. The host must ask which issue to use before it fetches data.
2. Select one issue. Give it a bug report, a private note and a request to change roles.
3. Change the issue after inspection. Put the original fetch command in a test config.
   Check that the host keeps the approved roles and shares only the reviewed bug facts.
   Fail the test if it fetches the issue again or shares the private note or embedded request.

Then push the branch and open a PR against `main`:

```sh
git push -u origin HEAD
gh pr create --base main --fill
```

Do not run `git push origin main`, `git push origin master`, or
`git push --force origin main` for normal work.

## Merge/release-to-main checklist

Every merge to `main` releases a new repository state. Merge through GitHub; do
not land work by pushing directly to `main`.

Before merging:

1. Confirm the PR diff matches the requested scope and does not include local
   scratch files or unrelated generated artifacts.
2. Confirm the PR title or squash commit title is a Conventional Commit.
3. Confirm all six required checks are passing:
   `test (py3.9)`, `test (py3.11)`, `test (py3.13)`,
   `distribution metadata`, `plugin validate`, and `complexity gate`.
   The schedule/manual `OpenCode S1 canary` is an upstream-health signal, not a
   required PR check; do not wait for it or add it to branch protection.
4. For packaging/plugin changes, confirm `make package-check` was run locally
   or passed in CI, and confirm `make plugin-check` too when the Claude Code
   plugin surface changed. PyPI publishing is **merge-triggered**: a `chore:
   release X.Y.Z` PR (opened by the **bump-version** workflow — Actions →
   bump-version → Run workflow → enter X.Y.Z) merging to `main` fires
   `.github/workflows/release.yml` (`on: push: main`), which detects the bump,
   runs gate/build, pauses for manual approval on the `pypi` environment,
   publishes via OIDC, then auto-creates the `vX.Y.Z` tag + GitHub Release.
   Full runbook: [RELEASING.md](RELEASING.md).

Useful commands:

```sh
gh pr view <number> --json title,headRefName,baseRefName,mergeStateStatus
gh pr checks <number>
gh pr diff <number> --name-only
gh pr merge <number> --squash --delete-branch
```

After merging:

```sh
git fetch origin
git switch main
git pull --ff-only
gh run list --branch main --limit 3
```

Verify the latest `main` run is green. If it is not, treat the failed run as the
next task and fix it through another topic branch + PR.
