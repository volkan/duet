import assert from "node:assert/strict";
import test from "node:test";
import worker from "./worker.mjs";
import { scenarioHtml } from "./scenario-ui.mjs";

const protocol = "2026-07-28";
const prefix = "io.modelcontextprotocol/";

async function rpc(method, args = {}, modern = false, overrides = {}) {
  const headers = { "Content-Type": "application/json", Accept: "application/json" };
  let params = args;
  if (modern) {
    headers["MCP-Protocol-Version"] = protocol;
    headers["Mcp-Method"] = method;
    const target = method === "resources/read" ? args.uri : args.name;
    if (target) headers["Mcp-Name"] = target;
    params = { ...args, _meta: { [prefix + "protocolVersion"]: protocol, [prefix + "clientCapabilities"]: {} } };
  }
  const response = await worker.fetch(new Request("https://duet.example/mcp", {
    method: "POST",
    headers: { ...headers, ...overrides },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
  }), {});
  return { status: response.status, ...await response.json() };
}

async function call(name, args, modern = false) {
  const reply = await rpc("tools/call", { name, arguments: args }, modern);
  assert.equal(reply.status, 200);
  assert.equal(reply.error, undefined);
  const { result } = reply;
  assert.equal(result.content[0].type, "text");
  if (result.structuredContent !== undefined) {
    assert.deepEqual(JSON.parse(result.content[1].text), result.structuredContent);
  }
  return result;
}

const discussion = {
  constraints: [1, 2],
  options: [
    { id: 1, checks: [{ constraint: 1, status: "fail" }] },
    { id: 2, checks: [{ constraint: 1, status: "met" }] },
    { id: 3, checks: [{ constraint: 1, status: "met" }, { constraint: 2, status: "met" }] },
    { id: 4, checks: [{ constraint: 1, status: "met" }, { constraint: 2, status: "unknown" }] },
  ],
  objections: [{ id: 1, option: 1 }, { id: 2, option: 2 }, { id: 3, option: 3 }, { id: 4, option: 4 }],
  replies: [
    { id: 1, objection: 2, status: "resolved" },
    { id: 2, objection: 3, status: "resolved" },
    { id: 3, objection: 3, status: "disputed" },
    { id: 4, objection: 4, status: "open" },
    { id: 5, objection: 4, status: "resolved" },
  ],
};

test("discussion classifies missing and unknown checks and keeps disagreement visible", async () => {
  const result = await call("check_discussion", discussion, true);
  assert.equal(result.resultType, "complete");
  assert.deepEqual(result.structuredContent, {
    failed_options: [1], incomplete_options: [2, 4], eligible_options: [3], all_failed: false,
    open_objections: [1, 4], disputed_objections: [3], orphan_replies: [], issues: [],
  });
  assert.match(result.content[0].text, /Disputed objections: 3/);
});

test("discussion reports every option failed and supports objections without constraints", async () => {
  const result = await call("check_discussion", { ...discussion, options: [discussion.options[0]],
    objections: [], replies: [] });
  assert.equal(result.structuredContent.all_failed, true);
  assert.match(result.content[0].text, /Every option has a failed constraint/);

  const objectionsOnly = await call("check_discussion", {
    constraints: [], options: [{ id: 64, checks: [] }], objections: [{ id: 64, option: 64 }], replies: [],
  });
  assert.deepEqual(objectionsOnly.structuredContent.eligible_options, []);
  assert.match(objectionsOnly.content[0].text, /No hard constraints were assessed/);
  assert.deepEqual(objectionsOnly.structuredContent.open_objections, [64]);
  assert.equal(objectionsOnly.structuredContent.all_failed, false);
});

test("discussion reports broken links and duplicate IDs without accepting ambiguous checks", async () => {
  const { structuredContent: result } = await call("check_discussion", {
    constraints: [1, 1],
    options: [
      { id: 1, checks: [{ constraint: 1, status: "met" }, { constraint: 1, status: "fail" }] },
      { id: 2, checks: [{ constraint: 1, status: "met" }, { constraint: 2, status: "fail" }] },
      { id: 3, checks: [] },
      { id: 3, checks: [] },
    ],
    objections: [{ id: 1, option: 1 }, { id: 2, option: 4 }, { id: 2, option: 2 }],
    replies: [
      { id: 1, objection: 1, status: "resolved" },
      { id: 1, objection: 3, status: "resolved" },
      { id: 2, objection: 2, status: "resolved" },
    ],
  });
  assert.deepEqual(result.incomplete_options, [1, 2, 3]);
  assert.deepEqual(result.failed_options, []);
  assert.deepEqual(result.eligible_options, []);
  assert.deepEqual(result.open_objections, [1, 2]);
  assert.deepEqual(result.orphan_replies, [1]);
  assert.deepEqual(result.issues, [
    { code: "duplicate_constraint", id: 1, related_id: null },
    { code: "duplicate_option", id: 3, related_id: null },
    { code: "duplicate_check", id: 1, related_id: 1 },
    { code: "unknown_constraint", id: 2, related_id: 2 },
    { code: "duplicate_objection", id: 2, related_id: null },
    { code: "duplicate_reply", id: 1, related_id: null },
    { code: "unknown_option", id: 2, related_id: 4 },
    { code: "unknown_objection", id: 1, related_id: 3 },
  ]);
});

test("unknown checks prevent eligibility and replies cannot close invalid objection links", async () => {
  const { structuredContent: result } = await call("check_discussion", {
    constraints: [1],
    options: [
      { id: 1, checks: [{ constraint: 1, status: "met" }, { constraint: 2, status: "met" }] },
      { id: 2, checks: [{ constraint: 1, status: "fail" }, { constraint: 2, status: "met" }] },
    ],
    objections: [{ id: 1, option: 3 }],
    replies: [{ id: 1, objection: 1, status: "resolved" }],
  });
  assert.deepEqual(result.eligible_options, []);
  assert.deepEqual(result.incomplete_options, [1]);
  assert.deepEqual(result.failed_options, [2]);
  assert.deepEqual(result.open_objections, [1]);
  assert.deepEqual(result.issues, [
    { code: "unknown_constraint", id: 1, related_id: 2 },
    { code: "unknown_constraint", id: 2, related_id: 2 },
    { code: "unknown_option", id: 1, related_id: 3 },
  ]);
});

test("discussion declines text, invalid IDs, status codes and empty input", async () => {
  const marker = "DUMMY_PRIVATE_DISCUSSION";
  for (const invalid of [
    { ...discussion, conversation: marker },
    { ...discussion, constraints: [marker] },
    { ...discussion, constraints: Array(65).fill(1) },
    { ...discussion, options: [{ id: 65, checks: [] }] },
    { ...discussion, options: [] },
    { ...discussion, options: [{ id: 1, checks: [{ constraint: 1, status: marker }] }] },
    { ...discussion, objections: [{ id: 1.2, option: 1 }] },
    { ...discussion, replies: [{ id: 1, objection: 1, status: "resolved", text: marker }] },
    { ...discussion, constraints: [], objections: [], replies: [] },
  ]) {
    const result = await call("check_discussion", invalid);
    assert.equal(result.isError, true);
    assert.equal(result.structuredContent, undefined);
    assert.ok(!JSON.stringify(result).includes(marker));
  }
});

const scenario = {
  left_base: 7, right_base: 20, left_unit: "minutes", right_unit: "minutes", variable_unit: "minutes",
  lower: 0, upper: 30, value: 13, prefer: "lower",
};

test("scenario returns exact totals, tie threshold and inclusive intervals", async () => {
  const result = await call("compare_scenarios", scenario, true);
  assert.equal(result.resultType, "complete");
  assert.deepEqual(result.structuredContent, {
    ...scenario, left_total: 20, right_total: 20, difference: 0, threshold: 13, threshold_in_range: true, winner: "tie",
    ranges: [
      { lower: 0, upper: 12.999, winner: "left" },
      { lower: 13, upper: 13, winner: "tie" },
      { lower: 13.001, upper: 30, winner: "right" },
    ],
  });
  assert.match(result.content[0].text, /A and B tie when the variable is 13 minutes/);

  const higher = (await call("compare_scenarios", { ...scenario, prefer: "higher", value: 11 })).structuredContent;
  assert.equal(higher.winner, "right");
  assert.equal(higher.left_total, 18);
  assert.equal(higher.difference, 2);
  assert.deepEqual(higher.ranges.map(range => range.winner), ["right", "tie", "left"]);
});

test("scenario handles decimal equality, endpoint equality and single-point intervals", async () => {
  for (const [bounds, ranges] of [
    [{ lower: 1.001, upper: 1.005 }, [
      { lower: 1.001, upper: 1.001, winner: "tie" }, { lower: 1.002, upper: 1.005, winner: "right" },
    ]],
    [{ lower: 0.999, upper: 1.001 }, [
      { lower: 0.999, upper: 1, winner: "left" }, { lower: 1.001, upper: 1.001, winner: "tie" },
    ]],
    [{ lower: 1.001, upper: 1.001 }, [{ lower: 1.001, upper: 1.001, winner: "tie" }]],
  ]) {
    const args = { ...scenario, left_base: 0.1, right_base: 1.101, value: 1.001, ...bounds };
    const { structuredContent: result } = await call("compare_scenarios", args);
    assert.equal(result.threshold, 1.001);
    assert.equal(result.left_total, 1.101);
    assert.equal(result.winner, "tie");
    assert.deepEqual(result.ranges, ranges);
  }
});

test("scenario reports the tie outside the interval without changing the winning side", async () => {
  for (const [args, expected] of [
    [{ ...scenario, left_base: 35, right_base: 48, lower: 0, upper: 10, value: 10 }, {
      left_total: 45, difference: 3, winner: "left", threshold: 13,
    }],
    [{ ...scenario, lower: -30, upper: -10, value: -11.001 }, {
      left_total: -4.001, difference: 24.001, winner: "left", threshold: 13,
    }],
    [{ ...scenario, left_base: 1_000_000_000, right_base: -1_000_000_000,
      upper: 1_000_000_000, value: 1_000_000_000 }, {
      left_total: 2_000_000_000, difference: 3_000_000_000, winner: "right", threshold: -2_000_000_000,
    }],
  ]) {
    const result = await call("compare_scenarios", args);
    assert.deepEqual(result.structuredContent, {
      ...args, ...expected, right_total: args.right_base, threshold_in_range: false,
      ranges: [{ lower: args.lower, upper: args.upper, winner: expected.winner }],
    });
    assert.ok(result.content[0].text.includes("tie at " + expected.threshold + " minutes is outside the range"));
    assert.match(result.content[0].text, /wins throughout the supplied interval/);
  }
});

test("scenario requires explicit values, same units, a valid interval and limited precision", async () => {
  const marker = "DUMMY_PRIVATE_SCENARIO";
  for (const bad of [
    { left_base: undefined }, { right_base: null }, { value: undefined }, { value: "13" },
    { variable_unit: "hours" }, { right_unit: "hours" }, { prefer: "closest" }, { left_unit: marker },
    { value: 31 }, { lower: 13.1 }, { upper: -1 }, { lower: -1_000_000_001 }, { left_base: 1.0011 },
    { value: Infinity }, { formula: marker },
  ]) {
    const result = await call("compare_scenarios", { ...scenario, ...bad });
    assert.equal(result.isError, true);
    assert.equal(result.structuredContent, undefined);
    assert.ok(!JSON.stringify(result).includes(marker));
  }
});

test("only scenarios advertise a fixed HTML resource over both protocols", async () => {
  const expectedUri = "ui://duet/compare-scenarios/v1.html";
  const expectedType = "text/html;profile=mcp-app";
  for (const modern of [false, true]) {
    const { result: { tools } } = await rpc("tools/list", {}, modern);
    assert.deepEqual(tools.filter(tool => tool._meta?.ui?.resourceUri).map(tool => tool.name), ["compare_scenarios"]);
    const scenarioTool = tools.find(tool => tool.name === "compare_scenarios");
    assert.equal(scenarioTool._meta.ui.resourceUri, expectedUri);
    assert.equal(scenarioTool._meta["openai/outputTemplate"], expectedUri);
    const discussionTool = tools.find(tool => tool.name === "check_discussion");
    for (const tool of [scenarioTool, discussionTool]) {
      assert.equal(tool.annotations.readOnlyHint, true);
      assert.equal(tool.annotations.openWorldHint, false);
      for (const schema of [tool.inputSchema, tool.outputSchema]) assertClosed(schema);
    }

    const { result: { resources } } = await rpc("resources/list", {}, modern);
    assert.equal(resources.length, 1);
    assert.equal(resources[0].uri, expectedUri);
    assert.equal(resources[0].mimeType, expectedType);
    const { result: { resourceTemplates } } = await rpc("resources/templates/list", {}, modern);
    assert.deepEqual(resourceTemplates, []);

    const { result } = await rpc("resources/read", { uri: expectedUri }, modern);
    assert.equal(result.resultType, modern ? "complete" : undefined);
    assert.equal(result.contents.length, 1);
    const [content] = result.contents;
    assert.equal(content.uri, expectedUri);
    assert.equal(content.mimeType, expectedType);
    assert.equal(content.text, scenarioHtml);
    assert.equal(content._meta.ui.domain, "https://duet.volkanaltan.com");
    assert.equal(content._meta["openai/widgetDomain"], content._meta.ui.domain);
    assert.deepEqual(content._meta.ui.csp, { connectDomains: [], resourceDomains: [], frameDomains: [] });
    assert.deepEqual(content._meta["openai/widgetCSP"],
      { connect_domains: [], resource_domains: [], frame_domains: [], redirect_domains: [] });

    const unknown = await rpc("resources/read", { uri: "file:///DUMMY_PRIVATE_PATH" }, modern);
    assert.equal(unknown.error.code, modern ? -32602 : -32002);
    assert.ok(!JSON.stringify(unknown).includes("DUMMY_PRIVATE_PATH"));
  }
  const badHeader = await rpc("resources/read", { uri: expectedUri }, true, { "Mcp-Name": expectedUri + "?query" });
  assert.equal(badHeader.status, 400);
  assert.equal(badHeader.error.code, -32020);
});

function assertClosed(schema) {
  if (schema.type === "object") {
    assert.equal(schema.additionalProperties, false);
    assert.deepEqual(schema.required, Object.keys(schema.properties));
    for (const child of Object.values(schema.properties)) assertClosed(child);
  }
  if (schema.type === "array") assertClosed(schema.items);
}
