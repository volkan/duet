# Duet publication materials

The Markdown files in this folder supply the content for the Duet site in
`site/`. Check the published pages against the version you plan to submit.

The publisher confirmed these values on 2026-10-26:

- Publisher name: Volkan Altan. The portal must verify the selected identity.
- Countries: all countries supported by OpenAI, encoded as `publication.countries: []`.
- Commerce: no payments or purchases, encoded as `review.commerce: false`.

The public package uses `https://duet.volkanaltan.com/` for the site and its
support, privacy, and terms pages.

The [OpenAI submission reference](https://developers.openai.com/plugins/deploy/submission)
requires the MCP connection in the initial public ZIP. Verify the domain and
the public privacy notice before review. Record the two tools in ChatGPT and
verify that reviewers can access the demo.

## Listing

Name: Duet

Subtitle: Review with two native agents

Publisher: Volkan Altan

Category: Developer Tools

Description: Review code or drafts with a reviewer and a coder in ChatGPT Work.
The agents take turns and track findings and checks. Duet records agreement
only when both agents approve the same revision in consecutive turns and
explain their decisions. The local Python helper records each turn without
making network or model calls. Requires native subagents and Python file execution.
On request, Duet can check one run summary or compare two summaries.
Only the public package connects to the analysis service.

Keep the stable package identifier `duet-chatgpt` separate from the display
name. Follow [OpenAI's plugin naming guidelines](https://openai.com/brand/#plugins).

The three starter prompts, release notes, confirmed country targeting,
and no-commerce declaration are maintained in
[`packaging/duet-chatgpt/openai.json`](../../../packaging/duet-chatgpt/openai.json).

## Icon

The generated icon is
[`packaging/duet-chatgpt/assets/icon.png`](../../../packaging/duet-chatgpt/assets/icon.png).
It is a 1024 × 1024 PNG, below the portal limit of 1 MiB. The public ZIP uses it for both `logo`
and `composerIcon`. The white paired speech mark remains clear on its blue
background in light and dark surroundings. No separate dark variant is included.

Built-in image generation produced the icon. The prompt was:

```text
Create a square app-directory icon for the independent developer workflow
Duet. Two equal white rounded speech-bubble silhouettes form a balanced
interlocking pair on a vivid blue background matching #2563EB. Keep the
mark flat, minimal, centered, and legible at 48 pixels. Use no text, arrows,
watermark, or OpenAI or ChatGPT logo.
```

## Publication status

We submitted Duet 0.2.0 to OpenAI on 2026-12-18.
See the [package guide](../../CHATGPT_PLUGIN.md#choose-a-package) for the recorded status.

We ran five positive and three negative synthetic cases through a separate
private ChatGPT MCP connection. These cases differ from the three review prompts.
The full public ZIP still needs a native workflow test in ChatGPT Work.

Review the published privacy, terms, and support pages before a future submission.
The [Worker build](../../../workers/duet-mcp/README.md) embeds the HTML pages.
The GitHub Pages copy has a separate deployment through `.github/workflows/pages.yml`.

Install and run the [ChatGPT acceptance task](../../CHATGPT_PLUGIN.md#validation)
against the packaged version. The portal's identity checks and policy
attestations must be completed by the authorized publisher. Check the dashboard
for the current upload and review status.
