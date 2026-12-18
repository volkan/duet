# Duet MCP Worker

The public Duet plugin uses four read-only tools at
`https://duet.volkanaltan.com/mcp`. The private package has no connection.

- `check_discussion` takes request-local IDs, links and status codes. Use IDs
  from 1 to 64 within each list. Send at least one option and one constraint
  or objection. A missing check counts as unknown. One failed constraint
  makes an option fail. An option qualifies when it meets all supplied
  constraints and its check links are valid. A discussion with only
  objections has no constraint assessment.
- `compare_scenarios` compares the left base plus a variable with the right
  base. The card and text label the left side A and the right side B.
  Supply both bases, their units, the variable unit, both bounds, the
  current variable value and a preference for a lower or higher total.
- `audit_duet_run` checks a supplied run summary.
- `compare_duet_runs` compares two supplied run summaries.

An objection stays open when it has no reply or an open reply. A disputed
reply records a disputed objection. Each unresolved objection appears in one
of the two lists. A resolved reply records the caller's classification.
The Worker reports duplicate IDs and links with unknown targets in the issue
list. It treats duplicate options and ambiguous constraint links as
incomplete when they cannot establish a classification. An objection with
an invalid option link stays unresolved. The orphan list shows replies
that point to unknown objections. Keep the mapping from
request-local IDs to discussion text in ChatGPT.

Scenario inputs range from −1,000,000,000 to 1,000,000,000 with up to three
decimal places. Use one unit for all three quantities. The supported units
are `seconds`, `minutes`, `hours`, `days`, `points`, `items`, `EUR`, `USD`,
and `TRY`. The result includes the absolute difference and each preferred
side over inclusive intervals at 0.001-unit increments. The result always includes the tie point. If `threshold_in_range` is false,
one option wins throughout the interval. The card disables **Show tie**.

The scenario tool returns a text result and links to the versioned
`ui://duet/compare-scenarios/v1.html` resource. The card updates the comparison
locally over the returned interval. The fixed resource needs no external
connections or assets. Clients can list and read it over both the modern and
legacy MCP protocols. [OpenAI MCP Apps UI guide](https://developers.openai.com/plugins/build/chatgpt-ui)

The two run tools check reported data. They cannot verify files, run tests, or
approve revisions. Each run supports up to 64 turns. The body limit is 32 KiB.
The March 2025 protocol accepts at most eight messages per batch. A Worker
isolate accepts 60 tool calls per ten seconds across callers. Excess calls
receive HTTP 429. This limit does not protect the daily quota across isolates.

Use Node.js 22 or later. Run these commands from the repository root.

```sh
node workers/duet-mcp/build.mjs
node --test workers/duet-mcp/*.test.mjs
```

The build embeds the four public HTML pages and the scenario card in
`dist/duet-mcp/worker.mjs`. Deploy only that module to the `duet-mcp` Worker.
Use the existing Free plan. Keep Workers Logs and Traces off. Keep the custom
domain on the Worker. Do not forward requests to the parent site. It has a
separate redirect.

After an approved deployment, run `node workers/duet-mcp/live.mjs`.
It calls the production endpoint with synthetic inputs and compares responses
with the local build. It also checks the four pages and original site redirect.
Check the published privacy notice and the parent site's redirect. Check CPU
time and errors in Workers metrics. If a release breaks the service, use the
last verified version in Deployments after obtaining rollback approval.

For domain verification, use the address shown in the OpenAI portal.
Set the Worker variable `OPENAI_CHALLENGE` to the exact verification text
when the portal provides it for this hostname. Keep it out of the repository
and ZIP. The verification path returns 404 until configured.
