import { mkdir, readFile, writeFile } from "node:fs/promises";

// The dashboard accepts a single ES module. Embed only the four public pages.
const root = new URL("../../", import.meta.url);
const source = await readFile(new URL("worker.mjs", import.meta.url), "utf8");
const lines = [source];
for (const path of ["/", "/privacy/", "/support/", "/terms/"]) {
  const html = await readFile(new URL("site" + path + "index.html", root), "utf8");
  lines.push(`pages.set(${JSON.stringify(path)}, ${JSON.stringify(html)});`);
}
const output = new URL("dist/duet-mcp/", root);
await mkdir(output, { recursive: true });
await writeFile(new URL("worker.mjs", output), lines.join("\n") + "\n");
