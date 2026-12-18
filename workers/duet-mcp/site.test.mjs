import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import worker from "../../dist/duet-mcp/worker.mjs";

test("the deployment serves only the public pages and preserves the MCP routes", async () => {
  const request = (path, method = "GET") =>
    worker.fetch(new Request("https://duet.volkanaltan.com" + path, { method }), {});
  for (const path of ["/", "/privacy/", "/terms/", "/support/"]) {
    const response = await request(path);
    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type"), /^text\/html/);
    const source = new URL("../../site" + path + "index.html", import.meta.url);
    assert.equal(await response.text(), await readFile(source, "utf8"));
    assert.equal(await (await request(path, "HEAD")).text(), "");
  }
  const home = await (await request("/")).text();
  assert.ok(home.includes("What would change your mind?"));
  for (const mode of ["Debate", "Brainstorm", "Challenge", "Decision"]) {
    assert.ok(home.includes(mode));
  }
  const privacy = await (await request("/privacy/")).text();
  for (const name of ["check_discussion", "compare_scenarios", "Legacy run analysis"]) {
    assert.ok(privacy.includes(name));
  }
  assert.equal((await request("/worker.mjs")).status, 404);
  assert.equal((await request("/.well-known/openai-apps-challenge")).status, 404);
  assert.equal((await request("/mcp")).status, 405);
});
