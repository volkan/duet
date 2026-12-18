import assert from "node:assert/strict";
import test from "node:test";
import worker from "./worker.mjs";

const url = "https://duet.example/mcp";
const defaultHeaders = {
  accept: "application/json, text/event-stream",
  "content-type": "application/json",
};

function event(method, params, id = 1) {
  return { jsonrpc: "2.0", id, method, params };
}

function post(body, headers = {}) {
  const requestHeaders = new Headers(defaultHeaders);
  for (const [name, value] of Object.entries(headers)) {
    if (value === null) requestHeaders.delete(name);
    else requestHeaders.set(name, value);
  }
  const request = new Request(url, {
    method: "POST",
    headers: requestHeaders,
    body: typeof body === "string" || body instanceof Uint8Array || body instanceof ReadableStream
      ? body : JSON.stringify(body),
    duplex: "half",
  });
  return worker.fetch(request, {});
}

async function rpc(method, params, id) {
  const response = await post(event(method, params, id));
  assert.equal(response.status, 200);
  return response.json();
}

async function tool(name, args) {
  const payload = await rpc("tools/call", { name, arguments: args });
  assert.equal(payload.error, undefined);
  assert.equal(payload.result.content[0].type, "text");
  return payload.result;
}

function turn(number, revision = 1, proposed = true, outcome = "success") {
  return {
    turn: number,
    role: number % 2 ? "reviewer" : "coder",
    outcome,
    revision,
    approval_proposed: proposed,
  };
}

function run(history = [], finishedReason = null, verification = "unknown", turnLimit = 6) {
  return {
    schema_version: 1,
    turn_limit: turnLimit,
    history,
    finished_reason: finishedReason,
    verification,
  };
}

async function audit(summary) {
  const result = await tool("audit_duet_run", { run: summary });
  assert.equal(result.isError, undefined);
  return result.structuredContent;
}

function init(protocolVersion) {
  return event("initialize", {
    protocolVersion,
    clientInfo: { name: "test-client", version: "1.0" },
    capabilities: {},
  }, "init");
}

test("initialization negotiates current and prior protocols without sessions", async () => {
  for (const [requested, expected] of [
    ["2025-11-25", "2025-11-25"],
    ["2025-06-18", "2025-06-18"],
    ["2025-03-26", "2025-03-26"],
    ["9999-12-31", "2025-11-25"],
  ]) {
    const response = await post(init(requested));
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("mcp-protocol-version"), expected);
    assert.equal(response.headers.get("mcp-session-id"), null);
    assert.equal(response.headers.get("cache-control"), "no-store");
    const payload = await response.json();
    assert.equal(payload.id, "init");
    assert.equal(payload.result.protocolVersion, expected);
    assert.deepEqual(payload.result.capabilities, { tools: {}, resources: {} });
    assert.deepEqual(payload.result.serverInfo, { name: "duet-audit", version: "1.1.0" });
  }

  const notification = await post({ jsonrpc: "2.0", method: "notifications/initialized" }, {
    "MCP-Protocol-Version": "2025-06-18",
  });
  assert.equal(notification.status, 202);
  assert.equal(await notification.text(), "");
  assert.equal(notification.headers.get("mcp-protocol-version"), "2025-06-18");
  assert.deepEqual(await rpc("ping", undefined, 0), { jsonrpc: "2.0", id: 0, result: {} });
});

test("discovery advertises the four read-only tools with closed schemas", async () => {
  const { result } = await rpc("tools/list");
  assert.deepEqual(result.tools.map(x => x.name), ["audit_duet_run", "compare_duet_runs", "check_discussion", "compare_scenarios"]);

  const [auditTool, comparisonTool] = result.tools;
  for (const discovered of result.tools) {
    assert.deepEqual(discovered.annotations, {
      readOnlyHint: true,
      destructiveHint: false,
      idempotentHint: true,
      openWorldHint: false,
    });
    assert.equal(discovered.inputSchema.additionalProperties, false);
    assert.equal(discovered.outputSchema.type, "object");
  }
  assert.deepEqual(auditTool.inputSchema.required, ["run"]);
  assert.deepEqual(comparisonTool.inputSchema.required, ["left", "right"]);
  const schema = auditTool.inputSchema.properties.run;
  assert.equal(schema.additionalProperties, false);
  assert.deepEqual(schema.required, ["schema_version", "turn_limit", "history", "finished_reason", "verification"]);
  assert.equal(schema.properties.schema_version.const, 1);
  assert.equal(schema.properties.history.maxItems, 64);
  assert.equal(schema.properties.history.items.additionalProperties, false);
  assert.deepEqual(schema.properties.history.items.required,
    ["turn", "role", "outcome", "revision", "approval_proposed"]);
  assert.deepEqual(comparisonTool.inputSchema.properties, { left: schema, right: schema });
});

test("same-revision approval takes precedence over reaching the turn limit", async () => {
  const data = await audit(run([turn(1), turn(2)], "converged", "unknown", 2));
  assert.equal(data.consistent, true);
  assert.deepEqual(data.finish, {
    reported: "converged",
    inferred_from_turns: "converged",
    terminal_turn: 2,
    verification_override: false,
  });
  assert.deepEqual(data.approval, { converged_on_turn: 2, pending_turn: null, resets: [] });
  assert.equal(data.verification, "unknown");
});

test("revision changes and ordinary replies clear pending approvals", async () => {
  const data = await audit(run([turn(1), turn(2, 2), turn(3, 2, false), turn(4, 1), turn(5, 1)], "converged"));
  assert.equal(data.consistent, true);
  assert.deepEqual(data.revision_change_turns, [2, 4]);
  assert.deepEqual(data.approval.resets, [
    { turn: 2, reason: "revision_changed" },
    { turn: 3, reason: "no_approval" },
  ]);
  assert.equal(data.approval.converged_on_turn, 5);
  const active = await audit(run([turn(1), turn(2, 2)]));
  assert.equal(active.approval.converged_on_turn, null);
  assert.equal(active.approval.pending_turn, 2);
});

test("verification failure can replace convergence and max turns", async () => {
  for (const [history, inferred] of [
    [[turn(1), turn(2)], "converged"],
    [[turn(1), turn(2, 2)], "max_turns"],
  ]) {
    const data = await audit(run(history, "verification_failed", "failed", 2));
    assert.equal(data.consistent, true);
    assert.equal(data.finish.reported, "verification_failed");
    assert.equal(data.finish.inferred_from_turns, inferred);
    assert.equal(data.finish.verification_override, true);
    assert.equal(data.verification, "failed");
  }
  const conflict = await audit(run([turn(1), turn(2)], "verification_failed", "passed", 2));
  assert.equal(conflict.consistent, false);
  assert.deepEqual(conflict.issues, [{ code: "verification_status_conflict" }]);
});

test("timeout and peer error are distinct and take precedence over other stop reasons", async () => {
  for (const [outcome, reason] of [["timeout", "timeout"], ["error", "peer_error"]]) {
    const first = await audit(run([turn(1, 1, false, outcome)], reason));
    assert.equal(first.consistent, true);
    assert.equal(first.finish.terminal_turn, 1);
    const history = [turn(1), turn(2, 1, false, outcome)];
    const correct = await audit(run(history, reason, "unknown", 2));
    assert.equal(correct.finish.inferred_from_turns, reason);
    assert.deepEqual(correct.approval.resets, [{ turn: 2, reason: "unsuccessful_turn" }]);
    const override = await audit(run(history, "verification_failed", "failed", 2));
    assert.equal(override.finish.verification_override, false);
    assert.deepEqual(override.issues, [{ code: "finished_reason_mismatch" }]);
  }
});

test("open runs and explicit stops can occur before any turn or normal terminal result", async () => {
  for (const reason of [null, "user_stop", "capability_unavailable", "verification_failed"]) {
    const result = await audit(run([], reason));
    assert.equal(result.consistent, true);
    assert.deepEqual(result.finish, {
      reported: reason,
      inferred_from_turns: null,
      terminal_turn: null,
      verification_override: false,
    });
  }
  const inProgress = await audit(run([turn(1)]));
  assert.equal(inProgress.approval.pending_turn, 1);
  const stopped = await audit(run([turn(1)], "user_stop"));
  assert.equal(stopped.approval.pending_turn, null);
});

test("audit flags bad sequencing, revision ordinals and turns after termination", async () => {
  const history = [turn(2, 3), turn(2, 1, true, "error"), turn(3, 2)];
  const data = await audit(run(history));
  assert.equal(data.consistent, false);
  assert.deepEqual(data.issues, [
    { code: "unexpected_turn_number", turn: 1 },
    { code: "unexpected_role", turn: 1 },
    { code: "unexpected_revision_ordinal", turn: 1 },
    { code: "unexpected_revision_ordinal", turn: 2 },
    { code: "approval_on_unsuccessful_turn", turn: 2 },
    { code: "unexpected_revision_ordinal", turn: 3 },
    { code: "turn_after_terminal", turn: 3 },
    { code: "finished_reason_mismatch" },
  ]);
  assert.equal(data.approval.converged_on_turn, null);
});

test("compare finds the first run-local revision pattern difference and reports both outcomes", async () => {
  const result = await tool("compare_duet_runs", {
    left: run([turn(1), turn(2)], "converged", "passed", 2),
    right: run([turn(1), turn(2, 2)], "verification_failed", "failed", 2),
  });
  const { first_turn_difference: first, left, right } = result.structuredContent;
  assert.deepEqual(first, { turn: 2, differences: [{ field: "revision", left: 1, right: 2 }] });
  assert.equal(left.finish.reported, "converged");
  assert.equal(right.finish.reported, "verification_failed");
  assert.equal(right.finish.inferred_from_turns, "max_turns");
  assert.equal(left.verification, "passed");
  assert.equal(right.verification, "failed");
  assert.match(result.content[0].text, /patterns within each run/);
});

test("noncanonical labels cannot create a spurious difference", async () => {
  const result = await tool("compare_duet_runs", {
    left: run([turn(1), turn(2, 2), turn(3)]),
    right: run([turn(1, 2), turn(2), turn(3, 2)]),
  });
  assert.equal(result.structuredContent.comparison_skipped, true);
  assert.equal(result.structuredContent.first_turn_difference, null);
  assert.equal(JSON.parse(result.content[1].text).right.issues[0].code, "unexpected_revision_ordinal");
});

test("compare distinguishes an added turn from differing end metadata", async () => {
  const left = run([turn(1)], "user_stop");
  const sharedTurns = await tool("compare_duet_runs", {
    left,
    right: { ...left, finished_reason: "capability_unavailable", verification: "passed", turn_limit: 2 },
  });
  assert.equal(sharedTurns.structuredContent.first_turn_difference, null);
  assert.equal(sharedTurns.structuredContent.right.finish.reported, "capability_unavailable");
  assert.equal(sharedTurns.structuredContent.right.turn_limit, 2);

  const extraTurn = await tool("compare_duet_runs", { left, right: run([turn(1), turn(2)], "converged") });
  assert.deepEqual(extraTurn.structuredContent.first_turn_difference, {
    turn: 2, differences: [{ field: "recorded", left: false, right: true }],
  });
});

test("both tools reject unapproved arguments without returning their keys or values", async () => {
  const marker = "DUMMY_PRIVATE_DATA";
  const valid = run([turn(1)]);
  const cases = [
    null, [], {}, { run: valid, [marker]: marker }, { run: { ...valid, [marker]: marker } },
    { run: { ...valid, history: [{ ...turn(1), [marker]: marker }] } },
    { run: { ...valid, history: [{ ...turn(1), outcome: marker }] } },
    { run: { ...valid, history: [{ ...turn(1), turn: 1.5 }] } },
    { run: { ...valid, history: [{ ...turn(1), approval_proposed: "true" }] } },
    { run: { ...valid, history: [{ ...turn(1), revision: "a".repeat(64) }] } },
    { run: { ...valid, history: Array(65).fill(turn(1)) } },
    { run: { ...valid, schema_version: 2 } }, { run: { ...valid, turn_limit: 1 } },
    { run: { ...valid, turn_limit: 65 } }, { run: { ...valid, verification: marker } },
    { run: { ...valid, finished_reason: marker } },
    { run: { ...valid, history: [{ ...turn(1), role: marker }] } },
    { run: { ...valid, history: [{ ...turn(1), revision: 65 }] } },
    { run: { ...valid, history: [{ ...turn(1), turn: 0 }] } },
  ];
  for (const args of cases) {
    const result = await tool("audit_duet_run", args);
    assert.equal(result.isError, true);
    assert.equal(result.structuredContent, undefined);
    assert.doesNotMatch(JSON.stringify(result), new RegExp(marker));
  }
  const result = await tool("compare_duet_runs", { left: valid, right: { ...valid, [marker]: marker } });
  assert.equal(result.isError, true);
  assert.doesNotMatch(JSON.stringify(result), new RegExp(marker));
});

test("MCP rejects unsupported routes, origins, media and versions", async () => {
  for (const method of ["GET", "DELETE", "OPTIONS"]) {
    const response = await worker.fetch(new Request(url, { method }), {});
    assert.equal(response.status, 405);
    assert.equal(response.headers.get("allow"), "POST");
  }

  const ping = event("ping");
  for (const origin of ["https://other.example", "null"]) {
    const response = await post(ping, { Origin: origin });
    assert.equal(response.status, 403);
    assert.equal(response.headers.get("access-control-allow-origin"), null);
  }
  assert.equal((await post(ping, { Origin: "https://duet.example" })).status, 200);
  assert.equal((await post(ping, { Accept: "text/event-stream" })).status, 406);
  assert.equal((await post(ping, { Accept: "application/json;q=0, */*;q=1" })).status, 406);
  assert.equal((await post(ping, { "Content-Type": "text/plain" })).status, 415);
  assert.equal((await post(ping, { "Content-Encoding": "gzip" })).status, 415);
  assert.equal((await post(ping, { "MCP-Protocol-Version": "1900-01-01" })).status, 400);
});

test("stream byte cap holds with misleading length metadata and counts UTF-8 bytes", async () => {
  const cap = 32 * 1024;
  const ping = JSON.stringify(event("ping"));
  assert.equal((await post(ping.padEnd(cap))).status, 200);
  assert.equal((await post(ping.padEnd(cap + 1), { "Content-Length": "10" })).status, 413);
  assert.equal((await post(ping, { "Content-Length": String(cap + 1) })).status, 413);
  const unicode = { ...event("ping"), params: { padding: "ü".repeat(17000) } };
  assert.ok(JSON.stringify(unicode).length < cap);
  assert.equal((await post(unicode)).status, 413);

  let cancelled = false;
  const chunk = new Uint8Array(cap / 2);
  const stream = new ReadableStream({
    pull(controller) { controller.enqueue(chunk); },
    cancel() { cancelled = true; },
  });
  assert.equal((await post(stream)).status, 413);
  assert.equal(cancelled, true);
});

test("JSON-RPC errors use bounded messages and distinguish protocol errors", async () => {
  for (const body of ["{", new Uint8Array([0xff])]) {
    const response = await post(body);
    assert.equal(response.status, 400);
    assert.deepEqual(await response.json(), {
      jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" },
    });
  }
  for (const body of [[], { ...event("ping"), id: null }, { jsonrpc: "2.0" }]) {
    const response = await post(body);
    assert.equal(response.status, 400);
    assert.equal((await response.json()).error.code, -32600);
  }
  assert.equal((await rpc("unknown-method")).error.code, -32601);
  assert.equal((await rpc("tools/call", { name: "unknown-tool" })).error.code, -32602);
  assert.equal((await rpc("tools/list", { cursor: "unknown-cursor" })).error.code, -32602);
  assert.equal((await rpc("initialize", { protocolVersion: "2025-11-25" })).error.code, -32602);
});

test("legacy batches return one event per request and omit notifications", async () => {
  const notice = { jsonrpc: "2.0", method: "notifications/initialized" };
  const batch = [event("ping"), notice, event("tools/list", {}, 2)];
  const reply = await post(batch);
  assert.equal(reply.headers.get("content-type"), "text/event-stream");
  const events = (await reply.text()).trim().split("\n\n").map(line => JSON.parse(line.slice(6)));
  assert.deepEqual(events.map(item => item.id), [1, 2]);
  assert.equal(events[1].result.tools.length, 4);
  assert.equal((await post([notice])).status, 202);
  assert.equal((await post(batch, { "MCP-Protocol-Version": "2025-11-25" })).status, 400);
  assert.equal((await post(Array(9).fill(event("ping")))).status, 413);
});

test("an isolated tool burst is bounded without blocking discovery", async () => {
  const isolated = (await import("./worker.mjs?burst")).default;
  const call = event("tools/call", { name: "audit_duet_run", arguments: { run: run() } });
  const send = body => isolated.fetch(new Request(url, {
    method: "POST", headers: defaultHeaders, body: JSON.stringify(body),
  }), {});
  for (let i = 0; i < 60; i++) assert.equal((await send(call)).status, 200);
  const blocked = await send(call);
  assert.equal(blocked.status, 429);
  assert.equal(blocked.headers.get("retry-after"), "10");
  assert.equal((await send(event("tools/list"))).status, 200);
});

test("challenge responds only on its GET path and preserves the exact configured value", async () => {
  const origin = "https://duet.example";
  const path = "/.well-known/openai-apps-challenge";
  const env = { OPENAI_CHALLENGE: " dummy-test-challenge\n" };
  const response = await worker.fetch(new Request(origin + path), env);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-type"), "text/plain; charset=utf-8");
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(await response.text(), env.OPENAI_CHALLENGE);

  for (const [request, bindings] of [
    [new Request(origin + path), {}],
    [new Request(origin + path), { OPENAI_CHALLENGE: "" }],
    [new Request(origin + path, { method: "POST" }), env],
    [new Request(origin + "/"), env],
  ]) {
    const missing = await worker.fetch(request, bindings);
    assert.equal(missing.status, 404);
    assert.equal(await missing.text(), "Not found");
  }
});

const modernProtocol = "2026-07-28";
const metaPrefix = "io.modelcontextprotocol/";

function modernPost(method, params = {}, headers = {}, meta = {}) {
  const request = event(method, {
    ...params,
    _meta: {
      [metaPrefix + "protocolVersion"]: modernProtocol,
      [metaPrefix + "clientCapabilities"]: {},
      ...meta,
    },
  });
  const nameHeader = params.name === undefined ? {} : { "Mcp-Name": params.name };
  return post(request, {
    "MCP-Protocol-Version": modernProtocol,
    "Mcp-Method": method,
    ...nameHeader,
    ...headers,
  });
}

test("modern clients discover the tools and call the run tools without a handshake", async () => {
  const discovery = await modernPost("server/discover", {}, {}, {
    [metaPrefix + "clientInfo"]: { name: "test-client", version: "2.0" },
  });
  assert.equal(discovery.status, 200);
  assert.equal(discovery.headers.get("mcp-protocol-version"), modernProtocol);
  assert.equal(discovery.headers.get("mcp-session-id"), null);
  const { result: versionInfo } = await discovery.json();
  assert.equal(versionInfo.resultType, "complete");
  assert.deepEqual(versionInfo.supportedVersions, [modernProtocol, "2025-11-25", "2025-06-18", "2025-03-26"]);
  assert.deepEqual(versionInfo.capabilities, { tools: {}, resources: {} });
  assert.deepEqual(versionInfo._meta[metaPrefix + "serverInfo"], { name: "duet-audit", version: "1.1.0" });
  assert.equal(versionInfo.ttlMs, 0);
  assert.equal(versionInfo.cacheScope, "public");

  const listed = await modernPost("tools/list");
  const { result: inventory } = await listed.json();
  assert.deepEqual(inventory.tools.map(x => x.name), ["audit_duet_run", "compare_duet_runs", "check_discussion", "compare_scenarios"]);
  assert.equal(inventory.resultType, "complete");
  assert.equal(inventory.ttlMs, 0);

  const first = run([turn(1), turn(2)], "converged");
  const auditCall = await modernPost("tools/call", {
    name: "audit_duet_run", arguments: { run: first },
  }, { "Mcp-Name": "=?base64?" + btoa("audit_duet_run") + "?=" });
  assert.equal(auditCall.status, 200);
  const { result: audited } = await auditCall.json();
  assert.equal(audited.resultType, "complete");
  assert.equal(audited.structuredContent.approval.converged_on_turn, 2);

  const comparisonCall = await modernPost("tools/call", {
    name: "compare_duet_runs", arguments: { left: first, right: run([turn(1), turn(2, 2)]) },
  });
  assert.equal(comparisonCall.status, 200);
  const { result: compared } = await comparisonCall.json();
  assert.equal(compared.resultType, "complete");
  assert.equal(compared.structuredContent.first_turn_difference.turn, 2);

  const ping = await modernPost("ping");
  assert.equal(ping.status, 404);
  assert.equal((await ping.json()).error.code, -32601);
});

test("modern clients get explicit errors for header and metadata mismatches", async () => {
  for (const [headers, metadata] of [
    [{ "MCP-Protocol-Version": null }, {}],
    [{ "MCP-Protocol-Version": "2025-11-25" }, {}],
    [{ "Mcp-Method": "tools/list" }, {}],
    [{ "Mcp-Method": null }, {}],
    [{ "Mcp-Name": null }, {}],
    [{ "Mcp-Name": "compare_duet_runs" }, {}],
    [{ "Mcp-Name": "=?base64?%?=" }, {}],
    [{}, { [metaPrefix + "protocolVersion"]: "1999-12-31" }],
  ]) {
    const response = await modernPost("tools/call", { name: "audit_duet_run", arguments: { run: run() } },
      headers, metadata);
    assert.equal(response.status, 400);
    assert.equal((await response.json()).error.code, -32020);
  }

  for (const metadata of [
    { [metaPrefix + "clientCapabilities"]: undefined },
    { [metaPrefix + "clientCapabilities"]: [] },
    { [metaPrefix + "clientInfo"]: { name: "test-client" } },
  ]) {
    const response = await modernPost("tools/list", {}, {}, metadata);
    assert.equal(response.status, 400);
    assert.equal((await response.json()).error.code, -32602);
  }

  const unsupported = "1999-12-31";
  const versionError = await modernPost("server/discover", {}, { "MCP-Protocol-Version": unsupported }, {
    [metaPrefix + "protocolVersion"]: unsupported,
  });
  assert.equal(versionError.status, 400);
  const { error } = await versionError.json();
  assert.equal(error.code, -32022);
  assert.equal(error.data.requested, unsupported);
  assert.ok(error.data.supported.includes(modernProtocol));
});

test("normal finishes conflict with verification failure until the local reason is overridden", async () => {
  for (const [history, inferred] of [
    [[turn(1), turn(2)], "converged"],
    [[turn(1), turn(2, 2)], "max_turns"],
  ]) {
    const data = await audit(run(history, inferred, "failed", 2));
    assert.equal(data.consistent, false);
    assert.deepEqual(data.issues, [{ code: "verification_status_conflict" }]);
  }
});
