import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { scenarioHtml } from "./scenario-ui.mjs";

const ferry = {
  left_base: 35, right_base: 48, left_unit: "minutes", right_unit: "minutes", variable_unit: "minutes",
  lower: 0, upper: 30, value: 10, prefer: "lower", threshold: 13, threshold_in_range: true,
};

function openCard(legacy) {
  const events = {};
  const outgoing = [];
  const parent = { postMessage: (data, origin) => outgoing.push({ data, origin }) };
  const window = {
    parent, openai: { toolOutput: legacy }, addEventListener(name, fn) { events[name] = fn; },
  };
  const elements = {};
  for (const [, id] of scenarioHtml.matchAll(/\bid="([^"]+)"/g)) {
    elements[id] = {
      hidden: id === "card",
      addEventListener(name, fn) { this[name] = fn; },
      setAttribute(name, value) { this[name] = value; },
      classList: { toggle(name, enabled) { this[name] = enabled; } },
    };
  }
  const document = { documentElement: { style: {} }, getElementById: id => elements[id] };
  const script = scenarioHtml.match(/<script>([\s\S]*?)<\/script>/)[1];
  runInNewContext(script, {
    document, navigator: { language: "en" }, window, ResizeObserver: class { observe() {} },
  });
  const origin = "https://host.example";
  const send = (payload, overrides) => events.message({
    source: parent, origin, data: { jsonrpc: "2.0", ...payload }, ...overrides,
  });
  const init = (locale = "en") => send({
    id: 1, result: { protocolVersion: "2026-01-26", hostContext: { locale } },
  });
  const result = (data, overrides) => send({
    method: "ui/notifications/tool-result", params: { structuredContent: data },
  }, overrides);
  return { elements, init, result, outgoing, send, events };
}

test("the card waits for the host, ignores unrelated frames and only sends lifecycle events", () => {
  const { elements: e, init, result, outgoing, send } = openCard();
  assert.equal(outgoing[0].data.method, "ui/initialize");
  result(ferry);
  assert.equal(e.card.hidden, true);
  init("tr-TR");
  result(ferry, { source: {} });
  result(ferry, { origin: "https://elsewhere.example" });
  assert.equal(e.card.hidden, true);
  result(ferry);
  assert.equal(e.winner.textContent, "A önde · Fark 3 dk");
  e.tie.onclick();
  assert.equal(e.winner.textContent, "A ve B eşit");
  assert.equal(e.change.value, 13);
  e.change.value = "14";
  e.change.input();
  assert.equal(e.winner.textContent, "B önde · Fark 1 dk");
  e.reset.onclick();
  assert.equal(e.amountA.textContent, "45 dk");
  assert.deepEqual(outgoing.map(x => x.data.method), ["ui/initialize", "ui/notifications/initialized"]);
  assert.equal(outgoing[1].origin, "https://host.example");
  send({ method: "ui/notifications/tool-cancelled", params: {} });
  assert.equal(e.card.hidden, true);
  assert.equal(e.fallback.hidden, false);
});

test("fractional and negative changes, higher preference, no crossover and one-point ranges", () => {
  const { elements: e, init, result } = openCard();
  init();
  result({ ...ferry, left_base: 0.1, right_base: 0.3, value: 0.2, threshold: 0.2, prefer: "higher" });
  assert.equal(e.winner.textContent, "A and B tie");
  assert.equal(e.change.step, 0.001);
  e.change.value = "0.201";
  e.change.input();
  assert.equal(e.winner.textContent, "A leads by 0.001 min");
  result({ ...ferry, lower: -5, upper: -5, value: -5, threshold_in_range: false });
  assert.equal(e.amountA.textContent, "30 min");
  assert.equal(e.tie.disabled, true);
  assert.equal(e.change.disabled, true);
  assert.match(e.summary.textContent, /Tie at 13 min .*outside range/);
});

test("legacy toolOutput updates work and stale or invalid results clear the card", () => {
  const { elements: e, events, init, result, send } = openCard(ferry);
  assert.equal(e.card.hidden, false);
  events["openai:set_globals"]({ detail: { globals: { toolOutput: { ...ferry, value: 13 } } } });
  assert.equal(e.winner.textContent, "A and B tie");
  init();
  for (const invalid of [{ left_base: "35" }, { value: 31 }, { left_unit: "items" }, { threshold: 0 }, { threshold_in_range: false }]) {
    result(ferry);
    assert.equal(e.card.hidden, false);
    result({ ...ferry, ...invalid });
    assert.equal(e.card.hidden, true);
  }
  result(ferry);
  send({ method: "ui/notifications/tool-result", params: { isError: true, structuredContent: ferry } });
  assert.equal(e.card.hidden, true);
});
