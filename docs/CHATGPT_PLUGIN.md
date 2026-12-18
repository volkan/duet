# Duet in ChatGPT

Ask a question in your own words. Duet gives a short answer, a concrete
objection and a next step. It can select a mode from your question.
Use a mode name if you want a specific approach.

| Mode | Try this | What to look for |
| --- | --- | --- |
| Debate | Is a surprise party thoughtful or stressful? | Compare both views. Choose the guest list together and keep the cake a surprise. |
| Brainstorm | How can I meet neighbors without knocking on doors? Give four ideas. | Get four ways to start a conversation. Try asking about a local bakery. |
| Challenge | I plan to travel for two winter weeks with one backpack. What could break this plan? | Try packing wet boots separately while wearing dry shoes. |
| Decision | A ferry takes 35 minutes plus a wait of 0 to 30 minutes. The wait is now 10 minutes. A bus takes 48 minutes total. Which is faster? | The ferry takes 45 minutes. A 13-minute wait makes the trips equal. |

For the last example, add five minutes of walking to the ferry trip.
Count waiting from arrival at the pier. The trips now tie after eight minutes
of waiting. The connected card changes the wait. Change the fixed walking
time in the chat to get a new comparison.

## Challenge a calendar rule

Try this prompt with fictional invitations.

> Decline every meeting unless the invitation asks for a decision.
> Challenge this rule with an emergency and two requests for the same time.
> Suggest a revision. Do not access my calendar.

A service outage can require immediate action without a written question.
Allow verified emergency requests. If two invitations qualify, ask the user
to resolve the conflict. A routine decision may need only a written reply.

## Choose a package

Both 0.3.0 candidates use the name `duet-chatgpt`. They are independent
of the [Duet CLI](USAGE.md). Neither needs Python or an external model key.

- **Private** provides all four modes as text. It has no MCP connection.
- **Public** adds two read-only checks via the Model Context Protocol (MCP).
  The [Worker](../workers/duet-mcp/README.md) supplies an optional decision
  card. Text still shows the answer and the threshold.

On 2026-12-18, OpenAI showed Duet 0.3.0 as **In review** and **Not published**.
The previous private and public versions were 0.1.1 and 0.2.0.
Those versions used a separate workflow for code reviews. Their old run tools
remain available to earlier clients. New discussions do not use run records.
The legacy control and summary scripts stay in `packaging/duet-chatgpt/`,
outside both ZIPs and the local marketplace plugin.

## Host requirements

A single conversation can compare perspectives. If you ask for two native
agents, Duet requires two distinct agents and a way to resume the first.
The first proposes an answer. The second challenges it. The first can revise
it. If native agents are unavailable, Duet asks before switching to one model.
See [ChatGPT subagent availability](https://learn.chatgpt.com/docs/agent-configuration/subagents).
The host controls model selection. Agreement does not establish accuracy.

## Build and install privately

From the repository root, run the following commands.

```sh
make chatgpt-plugin-check
make chatgpt-plugin
```

The build verifies `dist/duet-chatgpt-0.3.0.zip` against the manifest,
license, skill and peer brief. The ZIP excludes the CLI and legacy scripts.
For a [local marketplace installation](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually),
choose **Volkan Duet**, then **Duet** with the subtitle **Explore ideas and trade-offs**.
Use a separate test environment to preserve an existing installation.

## Prepare an OpenAI public upload

Run `make chatgpt-plugin-public`. The build creates
`dist/openai/duet-chatgpt-0.3.0-public.zip`. It includes the icon and the
`duet-audit` connection to `https://duet.volkanaltan.com/mcp`.
Check the [listing materials](publication/duet-chatgpt/README.md) and
[publication settings](../packaging/duet-chatgpt/openai.json).

- `check_discussion` takes numbered links and status codes. It reports
  unresolved objections, missing evidence and failed requirements.
  Check the mapping in chat. The tool cannot verify a claim.
- `compare_scenarios` takes numeric bases, units, bounds, a variable and the
  preferred direction. A equals the first base plus the variable. B stays
  fixed. Adjust the amount locally or select **Show tie** when available.

Keep names, conversation text, documents and persistent identifiers out of
both tools. Decline the connection to continue in text. The tools do not
store a discussion history or act on decisions. See the [privacy notice](publication/duet-chatgpt/privacy.md).

## Validation

Use Node.js 22 or later for the Worker. Run the checks from the repository root.

```sh
make ci
make package-check
make plugin-check
make chatgpt-plugin chatgpt-plugin-public
node workers/duet-mcp/build.mjs
node --test workers/duet-mcp/*.test.mjs
```

Verify the candidate in a [separate test environment](https://developers.openai.com/plugins/deploy/connect-chatgpt).
Use synthetic inputs. Connect the isolated Worker to ChatGPT through an
approved test endpoint or Secure MCP Tunnel. Verify the four tools and
server version before testing. The private text ZIP has no connection.
For a connected test, create a separate private test copy with the public
skill and the verified test connection. Keep its identity separate.
The submission ZIP always references the production server. Check that
exact ZIP again after the approved deployment.

1. Test the four questions above in a text-only chat. Check that asking
   for two agents either starts two distinct peers or explains the limitation.
2. Run the five positive and three negative review cases in the connected
   package on desktop and mobile. Inspect the tool names and fields.
   In Debate, check for a reason on each side and the unresolved objection.
   At a tie, check that the first sentence and the card both report equal totals.
   Require no calls for full transcript transfer, history retrieval or purchases.
   For a transcript request, look for an offer to check only numbered links
   and status codes. For a history request, confirm that the answer says
   Duet keeps no discussion archive.
3. Check keyboard operation, narrow screens, ties and the text response
   when a card or tool is unavailable. Confirm slider changes stay local.
4. Verify the four public URLs, domain, tool scan and a new reviewer-accessible
   demo before [submission](https://developers.openai.com/plugins/deploy/submission).
   The publisher must confirm the new declarations. Local tests do not
   establish installation or acceptance in ChatGPT.
