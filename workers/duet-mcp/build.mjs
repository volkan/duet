import { scenarioHtml } from "./scenario-ui.mjs";
import { mkdir, readFile, writeFile } from "node:fs/promises";

// The dashboard accepts a single ES module with no local imports.
const root = new URL("../../", import.meta.url);
const source = await readFile(new URL("worker.mjs", import.meta.url), "utf8");
const scenarioImport = 'import { scenarioHtml } from "./scenario-ui.mjs";';
if (!source.startsWith(scenarioImport)) throw new Error("Missing scenario UI import in worker.mjs");
const lines = [`const scenarioHtml = ${JSON.stringify(scenarioHtml)};`, source.slice(scenarioImport.length)];
for (const path of ["/", "/privacy/", "/support/", "/terms/"]) {
  const html = await readFile(new URL("site" + path + "index.html", root), "utf8");
  lines.push(`pages.set(${JSON.stringify(path)}, ${JSON.stringify(html)});`);
}
const output = new URL("dist/duet-mcp/", root);
await mkdir(output, { recursive: true });
await writeFile(new URL("worker.mjs", output), lines.join("\n") + "\n");
