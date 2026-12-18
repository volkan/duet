# Duet in ChatGPT Work

This plugin runs a reviewer and a coder inside ChatGPT Work. It uses native
ChatGPT subagents and internal models. Its Python helper records turns and
agreement without making model or network calls.

## Choose a package

- **Private 0.1.1** — [Build the ZIP](#build-and-install-privately) from
  [source](../plugins/duet-chatgpt/) or [install locally](#install-privately).
  This version has no remote analysis connection.
- **Public 0.2.0** — This version adds optional analysis of selected run summaries.
  On 2026-12-18, OpenAI listed it as **In review** and **Not published**.

Both versions are independent of the Duet CLI and its plugins.
See the [product site](https://duet.volkanaltan.com/) and
[privacy policy](https://duet.volkanaltan.com/privacy/).

## Host requirements

Use ChatGPT Work with native subagents, persistent peer handles, follow-up
turns, completed reply access, and Python 3.9+ file execution. Both peers
must receive the relevant files and check evidence. The skill checks these
capabilities before starting. It stops when a requirement is unavailable.

OpenAI documents [ChatGPT Work subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)
and [skills and plugins](https://learn.chatgpt.com/docs/skills-and-plugins).
Availability depends on the account and host. At most intelligence levels,
request subagents explicitly. The plugin's default prompt includes that request.

Use the host's internal model routing. Specific model and intelligence
requests require native controls that support them. Unexposed effective
settings remain unknown. The package does not select model IDs through an API.

## Build and install privately

From this checkout:

```sh
make chatgpt-plugin-check
make chatgpt-plugin
```

The build writes `dist/duet-chatgpt-0.1.1.zip`. It verifies every archive
member against the source. The ZIP contains the portable manifest, license,
skill, peer brief, and local state helper. It excludes the CLI, MCP servers,
credentials, marketplaces, and account bindings.

## Prepare an OpenAI public upload

Build the separate public ZIP from the same source:

```sh
make chatgpt-plugin-public
```

The output is `dist/openai/duet-chatgpt-0.2.0-public.zip`. Its portable manifest
includes the listing icon, three starter prompts, release notes, the confirmed
publisher name, all-country targeting, and the no-commerce declaration.
The public build leaves the private package's metadata unchanged.
Public settings and the analysis helper live under `packaging/duet-chatgpt/`.
Only the public package includes `mcp.json` and the optional run analysis.
The [Duet Worker](../workers/duet-mcp/README.md) serves the tools and the four
listing pages. Its tests run separately from the Python suite.

To check a run, select the run and request analysis of its summary.
To compare two runs, authorize both summaries. The local exporter assigns
revision numbers separately within each run. It excludes file contents, paths,
hashes, tasks, replies and peer handles. It does not infer a passed check from
agreement. The tools accept runs with a turn limit from 2 to 64.
The server checks consistency and explains which turn first differed.
Only the local helper records agreement and the final outcome.

The [OpenAI submission guide](https://developers.openai.com/plugins/deploy/submission)
requires the remote server in the initial submission ZIP. Verify domain
ownership, scan both tools, and run the five positive and three negative
review cases in the host. Include a reviewer-accessible demo recording.

[Publication materials](publication/duet-chatgpt/README.md) track the listing and
the HTML source under `site/`. The public build includes website,
support, privacy, and terms URLs. Verify the deployed pages before uploading.
Host acceptance and publisher attestations remain separate from ZIP validation.

## Install privately

For a local desktop installation, this repository's existing marketplace
lists `duet-chatgpt` beside `duet`. Open the checkout in the ChatGPT desktop
app, restart the app, then open Plugins. Choose the **Volkan Duet** repository
source and install **Duet** with the subtitle **Review with two native agents**.
The other Duet entry uses the command line. Follow OpenAI's
[local marketplace instructions](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually)
if the repository source is not visible. This route makes the local source
discoverable; it does not upload the package to a web or mobile account.

For an account installation, give the private ZIP to Plugin Creator in
ChatGPT Work and ask it to save the package privately. Saving requires the
host's supported account creation tool. If that tool is unavailable, account
installation remains pending. Do not create an MCP server to replace it.

After installation, choose **Duet** (`duet-chatgpt`) in a Work chat and send:

```text
Use Duet. Spawn two native ChatGPT subagents, one reviewer and
one coder. Use only ChatGPT's internal models. Review the supplied files and
implement the fixes I have authorized. Alternate up to six peer turns.
```

Supply the actual files and acceptance criteria. For review-only work,
replace the implementation sentence with `Review only; do not edit files.`

## Execution and evidence

The coordinator creates two fresh peer contexts and pins their native
handles. The reviewer starts, and only one peer turn runs at a time. Each
peer receives the latest full partner reply. Neither peer may create agents.
These are workflow instructions, not host-enforced tool restrictions.

The state helper enforces distinct pinned handles, turn order, a fixed
turn limit, and terminal stop reasons. It accepts agreement only after two
consecutive successful peer approvals for the same input fingerprint.
Each approval needs a substantive rationale before a standalone sentinel.
Start the final approval paragraph at the left margin. Put the sentinel last.
Keep both lines outside lists, quotes, and code blocks. A bare sentinel or a rationale
after the sentinel does not count. The CLI has separate approval rules.

Before each turn, freeze and fingerprint the task, artifact, source,
configuration, dependencies, fixtures, target, commands, and check results.
Use stable relative names. Give the peer the snapshot and its fingerprint.
Record this fingerprint even if the turn times out. A peer that edits the
inputs must leave approval to subsequent turns.

The coordinator checks the peer's stated fingerprint against the snapshot
and current inputs before accepting an approval. Check the final files
against both approvals before reporting agreement. The helper compares
the supplied fingerprints. It cannot authenticate a peer or its claims.
If an approval fails this check, the coordinator stops before recording it.
The report lists the private reply file, actual calls, and recorded turns.

Checks and finding dispositions remain separate from agreement. Preserve
unresolved findings, per-peer assessments, and evidence provenance. Report
executed checks separately from peer claims and unrun acceptance checks.

The private run directory contains `state.json`, including the task, native
handles, and full replies. Keep it with the task's private artifacts. The
`status` command excludes those contents. Render a readable record with
`transcript`; it reads the authoritative state without changing it.

The helper does not execute agents or cancel them. User stops require a
native cancellation request when available. Errors and timeouts end this
version's run. If a required check fails, use `stop --reason verification_failed`.
This replaces `converged` or `max_turns` without reopening turns.
A stale `.control.lock` blocks writes. Inspect the owning coordinator before
removing it. Do not steal a live lock.

Saved state does not restore native peer memory. A continuation after losing
handles requires a new run and fresh contexts. Identify its earlier evidence
as inherited and reset approval votes.

This package does not provide CLI worktrees, process-group cleanup, enforced
subprocess timeouts, CLI schema-1 status, central metrics, or backend adapters.
The existing [CLI plugin](CODEX_PLUGIN.md) remains the route for that workflow.

## Validation

Run the local gates against this checkout:

```sh
make ci
make package-check
make plugin-check
make chatgpt-plugin
make chatgpt-plugin-public
```

`make ci` includes native-control regression tests, a subprocess control-plane
smoke test, and private package validation. Package tests inspect the exported
ZIP and reject unexpected files, symlinks, and missing references.
`make package-check` also extracts the built source distribution and runs its
full unit suite. `MANIFEST.in` includes the helpers and native plugin resources
used by those tests, so test collection does not depend on the checkout.
These checks do not establish successful installation or native inference
inside ChatGPT.

After installation, run this acceptance task in ChatGPT Work:

```text
Use Duet with two native ChatGPT subagents and internal models
only. Create clamp.py with clamp(value, lower, upper). Return the nearest
bound outside the interval, return value inside it, and raise ValueError
when lower exceeds upper. Add and run focused tests. Alternate the reviewer
and coder for at most six peer turns, then show the transcript, actual model
settings when exposed, check output, fingerprints, and stop reason.
```

Confirm two distinct native handles, reviewer-first alternation, independent
review of actual files, passing checks, and a matching-revision approval pair.
Also check a review-only request and a host without native subagents. The
former must preserve files; the latter must report `capability_unavailable`.
Record installation and these host results before calling the plugin verified
in ChatGPT.
