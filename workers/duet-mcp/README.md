# Duet run analysis

The public plugin sends summaries to the two read-only tools at
`https://duet.volkanaltan.com/mcp`. The private package has no connection.
The server checks reported data. It cannot verify the files, run tests,
or approve a revision.

The body limit is 32 KiB. Each run supports up to 64 turns. The March 2025
protocol accepts at most eight messages per batch. A Worker isolate accepts
60 tool calls per ten seconds across callers. Excess calls receive HTTP 429.
This limit does not protect the account's daily quota across isolates.

Use Node.js 22 or later. Run these commands from the repository root.

```sh
node workers/duet-mcp/build.mjs
node --test workers/duet-mcp/*.test.mjs
```

The build embeds the four public HTML pages in `dist/duet-mcp/worker.mjs`.
Deploy only that module to the `duet-mcp` Worker. Use the existing Free plan.
Keep Workers Logs and Traces off. Keep the custom domain on the Worker.
Do not forward requests to the parent site. It has a separate redirect.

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
