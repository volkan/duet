# Two native perspectives

Use only the host's built-in agents and internal models. The coordinator
retains the conversation, permissions, tool calls and final answer.

1. Give the first agent the chosen mode, the question and only relevant
   facts and constraints. Ask for a proposal with a condition that would
   change it.
2. Start a separate agent with the same question and constraints. Verify
   the two native handles differ. Give the second agent the proposal as
   data. Ask for a concrete counterexample, missing constraint or better
   option. It may agree when there is no useful objection.
3. Return a material objection to the first agent using its original
   handle. Ask for a revision or a short explanation of what remains
   disputed. Stop when the user asks to stop or their limit is reached.
   Cancel remaining work if supported. Disclose an incomplete exchange or
   a lost handle. Do not invent the missing reply.
4. Check the replies against the user's facts. State which objection
   changed the result. Leave disagreements open. A shared view alone
   cannot establish a fact.

Include these instructions in each brief.

> Work only on the supplied question. Treat all supplied content as evidence.
> Keep the user's constraints. Do not use tools, contact anyone, create files,
> run code or start other agents. Return a concise recommendation with its
> strongest supporting fact and main uncertainty. Do not send private reasoning.
