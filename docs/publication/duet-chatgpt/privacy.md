# Duet privacy notice

Publisher: Volkan Altan.

This notice describes the Duet plugin. ChatGPT and connected
tools have their own data handling and account settings.

## Discussion and scenario tools

The private skill works with text without an MCP connection. If you request two native agents,
the host processes their inputs under your ChatGPT account and workspace settings.

The connected public plugin sends structured inputs to the publisher’s service at
duet.volkanaltan.com, hosted by Cloudflare. The read-only `check_discussion` tool receives
short numeric IDs scoped to the request, links, and assessment status codes for options,
constraints, objections, and replies. The read-only `compare_scenarios` tool receives two base
numbers, units, range limits, direction, and the current amount. A supported host can update a
decision slider locally.

Do not send conversation text, names, locations, file data, paths, or persistent identifiers to
these tools. If sending the structured inputs is unclear, Duet asks first. You can continue without
a tool result.

If you authorize another connected tool, its data practices apply. Information in a GitHub support
issue is visible through GitHub’s public issue system. Send only information needed to describe the problem.

## Legacy run analysis

For old runs only, the public plugin can check one run or compare two runs when requested.
A summary contains the format version, turn limit, turn numbers, roles, outcomes, approval flags,
and run-local revision numbers. It also includes the stop reason and reported verification status.
Keep task text, files, paths, replies, fingerprints, credentials, and peer handles out of summaries.

The service processes tool inputs in memory to return results.
It does not save inputs, call a model, or write request logs.
Cloudflare processes network information such as IP addresses and request
times to deliver and protect the service. Its own retention practices apply
to that information. See the [Cloudflare privacy policy](https://www.cloudflare.com/privacypolicy/).

## Retention and user controls

For legacy runs, the helper sets no expiration. Run records remain in the selected directory
until you delete them or host controls remove them. Delete exported transcripts
separately when you no longer need them.

ChatGPT conversations remain in your account until you delete them or an
applicable workspace policy removes them. OpenAI schedules deleted chats for
permanent deletion within 30 days, subject to its stated exceptions. Files
saved separately in Library or Space may require separate deletion. See
[OpenAI's chat and file retention details](https://help.openai.com/en/articles/8983778-chat-and-file-retention-in-chatgpt).

Select only the files needed for the task. Review exported artifacts before
sharing them. Remove credentials, private task text, peer replies, and native
session handles from public support reports.

## Support

Use the [Duet issue tracker](https://github.com/volkan/duet/issues) for package
problems or questions about this notice. Do not include private task records
in a public issue.
