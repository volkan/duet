// Explicit production smoke test. Use synthetic data only and never follow redirects.
import assert from "node:assert/strict";
import worker from "../../dist/duet-mcp/worker.mjs";

const origin = "https://duet.volkanaltan.com";
const modern = "2026-07-28";
const legacy = "2025-11-25";
const get = (url, options) => fetch(url, { ...options, redirect: "manual", signal: AbortSignal.timeout(15000) });
let checks = 0;
async function check(label, path, status, options) {
  const url = origin + path;
  const expected = await worker.fetch(new Request(url, options), {});
  const actual = await get(url, options);
  assert.equal(actual.status, status, label + " HTTP " + actual.status);
  assert.equal(actual.status, expected.status);
  assert.equal(actual.headers.get("location"), null);
  assert.equal(actual.headers.get("mcp-protocol-version"), expected.headers.get("mcp-protocol-version"));
  const content = await actual.text();
  assert.ok(content === await expected.text(), label + " differs from the built Worker");
  console.log("PASS", ++checks, label, actual.status);
  return content;
}

for (const path of ["/", "/privacy/", "/support/", "/terms/"]) await check(path, path, 200);
await check("MCP POST only", "/mcp", 405);
const challenge = await get(origin + "/.well-known/openai-apps-challenge");
assert.ok([404, 200].includes(challenge.status));
console.log("Challenge HTTP", challenge.status, "(no token comparison)");
const root = await get("https://volkanaltan.com/");
assert.equal(root.status, 302);
assert.equal(new URL(root.headers.get("location")).href, "https://volkanaltan.blogspot.com/");
console.log("PASS parent site redirect", root.status);

let id = 0;
async function rpc(method, params, version = legacy, label = method) {
  const headers = { "Content-Type": "application/json", Accept: "application/json, text/event-stream" };
  if (method !== "initialize") headers["MCP-Protocol-Version"] = version;
  if (version === modern) {
    headers["Mcp-Method"] = method;
    const target = method === "resources/read" ? params.uri : params.name;
    if (target) headers["Mcp-Name"] = target;
    params = { ...params, _meta: {
      "io.modelcontextprotocol/protocolVersion": modern, "io.modelcontextprotocol/clientCapabilities": {},
    } };
  }
  const notice = method.startsWith("notifications/");
  const body = JSON.stringify({ jsonrpc: "2.0", id: notice ? undefined : ++id, method, params });
  const text = await check(version + " " + label, "/mcp", notice ? 202 : 200, { method: "POST", headers, body });
  if (notice) return;
  const reply = JSON.parse(text);
  assert.equal(reply.id, id);
  assert.ok(reply.result && !reply.error);
  return reply.result;
}

const turn = (n, revision = 1) => ({
  turn: n, revision, role: n === 1 ? "reviewer" : "coder", approval_proposed: true, outcome: "success",
});
const same = { schema_version: 1, turn_limit: 2, history: [turn(1), turn(2)],
  finished_reason: "converged", verification: "unknown" };
const changed = { ...same, history: [turn(1), turn(2, 2)], finished_reason: "max_turns" };
const timeout = { ...same, turn_limit: 6, history: [{ ...turn(1), outcome: "timeout", approval_proposed: false }],
  finished_reason: "timeout" };
const failed = { ...same, finished_reason: "verification_failed", verification: "failed" };

for (const version of [legacy, modern]) {
  if (version === legacy) {
    const hello = await rpc("initialize", { protocolVersion: version, capabilities: {},
      clientInfo: { name: "duet-smoke", version: "1.0" } });
    assert.equal(hello.protocolVersion, version);
    await rpc("notifications/initialized", {});
  } else {
    const hello = await rpc("server/discover", {}, version);
    assert.ok(hello.supportedVersions.includes(modern));
  }
  const list = await rpc("tools/list", {}, version);
  assert.deepEqual(list.tools.map(t => t.name),
    ["audit_duet_run", "compare_duet_runs", "check_discussion", "compare_scenarios"]);
  const scenarioUri = list.tools[3]._meta.ui.resourceUri;
  const resources = await rpc("resources/list", {}, version);
  assert.equal(resources.resources[0].uri, scenarioUri);
  const templates = await rpc("resources/templates/list", {}, version);
  assert.deepEqual(templates.resourceTemplates, []);
  const ui = await rpc("resources/read", { uri: scenarioUri }, version);
  assert.equal(ui.contents[0].mimeType, "text/html;profile=mcp-app");

  const discussion = await rpc("tools/call", { name: "check_discussion", arguments: {
    constraints: [1], options: [{ id: 1, checks: [{ constraint: 1, status: "fail" }] }],
    objections: [{ id: 1, option: 1 }], replies: [],
  } }, version, "discussion");
  assert.equal(discussion.structuredContent.all_failed, true);
  assert.deepEqual(discussion.structuredContent.open_objections, [1]);
  const scenario = await rpc("tools/call", { name: "compare_scenarios", arguments: {
    left_base: 7, right_base: 20, left_unit: "minutes", right_unit: "minutes", variable_unit: "minutes",
    lower: 0, upper: 30, value: 13, prefer: "lower",
  } }, version, "scenario");
  assert.equal(scenario.structuredContent.threshold, 13);
  assert.equal(scenario.structuredContent.winner, "tie");
  const audit = async (label, run) => rpc("tools/call",
    { name: "audit_duet_run", arguments: { run } }, version, label);
  for (const [label, run] of Object.entries({ same, changed, timeout, failed })) {
    const result = (await audit(label, run)).structuredContent;
    assert.ok(result.consistent);
    assert.equal(result.finish.reported, run.finished_reason);
    if (run === changed) assert.equal(result.approval.resets[0].reason, "revision_changed");
    if (run === failed) assert.equal(result.finish.verification_override, true);
  }
  const compare = await rpc("tools/call", { name: "compare_duet_runs",
    arguments: { left: same, right: changed } }, version, "compare");
  assert.equal(compare.structuredContent.first_turn_difference.turn, 2);
  const invalid = await audit("unexpected field", { ...same, task: "SYNTHETIC_IGNORED" });
  assert.equal(invalid.isError, true);
  assert.ok(!JSON.stringify(invalid).includes("SYNTHETIC_IGNORED"));
}
const post = { method: "POST", headers: { "Content-Type": "application/json" } };
await check("untrusted browser origin", "/mcp", 403, { ...post, headers: { ...post.headers, Origin: "https://example.org" }, body: "{}" });
await check("malformed JSON", "/mcp", 400, { ...post, body: "{" });
await check("payload limit", "/mcp", 413, { ...post, body: " ".repeat(32769) });
