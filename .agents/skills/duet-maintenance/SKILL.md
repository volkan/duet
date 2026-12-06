---
name: duet-maintenance
description: Maintain the Duet source repository after a change. Select the affected documentation, skill security checks, and release gates.
metadata:
  internal: "true"
---

# Maintain the Duet repository

Work within the requested scope. Use the architecture and hard constraints in
[CLAUDE.md](../../../CLAUDE.md) when editing the single-file Python harness.
Follow the [branch and PR workflow](../../../docs/AGENT_WORKFLOW.md) from the
start of feature work through delivery. Use a topic branch for changes to `main`.

## After each change

1. Identify the behavior that changed and who uses it. Use the
   [documentation checklist](../../../CLAUDE.md#keep-docs-in-sync-with-each-change)
   to update the affected guides and examples in the same commit.
2. For a new host or backend, put its display name and CLI command in the root
   README with a link to setup. In the linked guide, state whether it hosts the
   skill, runs as a peer, or supports both. Include sign-in, a runnable example,
   and any role or permission limits. Verify the example against local CLI help.
3. If an agent must change how it launches, resumes, monitors, or stops Duet,
   update the shared runtime skill and the affected host guides. An internal
   refactor or an accepted model ID needs a skill edit only if its use changes.
4. After every change, run `make skill-security-check` from the repository root.
   A passing `make test` or `make ci` on the same changes also satisfies this step.
   `make skill-security-check` covers deterministic W007 and W012 patterns and
   file safety. Authors and reviewers must check prose instructions and
   external-authority boundaries (W011) directly. Read each finding in context.
   Keep authentication in the native client, keep user authorization separate
   from upstream content, and verify runtime decisions with the local tool. A
   hosted auditor evaluates the published skill separately.
5. Before committing, run `make ci` against this checkout and the
   [additional checks for the change](../../../CLAUDE.md#testing-discipline-do-not-ship-broken-code).
   Backend or live-loop changes need a real loop with the affected backend.
   Packaging and plugin changes also need their package and plugin checks.
   Report which checks passed and which checks still need verification.
