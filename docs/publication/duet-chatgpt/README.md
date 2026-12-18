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
the public privacy notice before review. Verify both discussion tools and the
two legacy run tools. Record the new conversation workflow for the reviewer.

## Listing

Use **Duet** with the subtitle **Explore ideas and trade-offs** in Productivity.
Keep the technical identifier `duet-chatgpt`. The [private manifest](../../../plugins/duet-chatgpt/plugin.json)
defines these shared fields. Follow [OpenAI's naming guidelines](https://openai.com/brand/#plugins).

The [public settings](../../../packaging/duet-chatgpt/openai.json) supply the
connected description, three prompts, review cases, release notes, country
targeting and commerce declaration. The public listing describes Debate,
Brainstorm, Challenge and Decision. Only the connected package advertises
an interactive view.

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

We submitted Duet 0.2.0 to OpenAI on 2026-12-18. Its synthetic run checks
apply to that version only. The 0.3.0 source is a separate candidate.
Keep its pages, Worker and video separate from the active review.
See [package versions](../../CHATGPT_PLUGIN.md#choose-a-package).

Review the published privacy, terms, and support pages before a future submission.
The [Worker build](../../../workers/duet-mcp/README.md) embeds the HTML pages.
The GitHub Pages copy has a separate deployment through `.github/workflows/pages.yml`.

Install and run the [ChatGPT acceptance checks](../../CHATGPT_PLUGIN.md#validation)
against the packaged version. The portal's identity checks and policy
attestations must be completed by the authorized publisher. Check the dashboard
for the current upload and review status.
