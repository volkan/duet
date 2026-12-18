import { scenarioHtml } from "./scenario-ui.mjs";

const pages = new Map();
const MAX_TURNS = 64;
const MAX_BODY_BYTES = 32 * 1024;
const MAX_BATCH = 8;
const BURST = 60;
const WINDOW_MS = 10000;
const MODERN_PROTOCOL = "2026-07-28";
const LEGACY_PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26"];
const [LATEST_LEGACY_PROTOCOL, , DEFAULT_PROTOCOL] = LEGACY_PROTOCOLS;
const PROTOCOLS = [MODERN_PROTOCOL, ...LEGACY_PROTOCOLS];
const META_PREFIX = "io.modelcontextprotocol/";
const VERSION_KEY = META_PREFIX + "protocolVersion";
const SERVER_INFO = { name: "duet-audit", version: "1.1.0" };
const CAPABILITIES = { tools: {}, resources: {} };
const DISCOVERY_CACHE = { ttlMs: 0, cacheScope: "public" };
const ROLES = ["reviewer", "coder"];
const MANUAL_STOPS = ["user_stop", "capability_unavailable", "verification_failed"];
const OUTCOME_STOPS = { timeout: "timeout", error: "peer_error" };
const LIMIT_STOPS = ["converged", "max_turns"];
const FINISHED_REASONS = [...MANUAL_STOPS, ...Object.values(OUTCOME_STOPS), ...LIMIT_STOPS, null];
const VERIFICATION = ["passed", "failed", "unknown"];

function objectSchema(properties) {
  return { type: "object", properties, required: Object.keys(properties), additionalProperties: false };
}

const turnNumber = { type: "integer", minimum: 1, maximum: MAX_TURNS };
const runSchema = objectSchema({
  schema_version: { type: "integer", const: 1 },
  turn_limit: { ...turnNumber, minimum: 2 },
  history: {
    type: "array",
    maxItems: MAX_TURNS,
    items: objectSchema({
      turn: turnNumber,
      role: { type: "string", enum: ROLES },
      outcome: { type: "string", enum: ["success", ...Object.keys(OUTCOME_STOPS)] },
      revision: {
        ...turnNumber,
        description: "Number assigned within this run in order of first appearance, starting at 1. Reuse it for the same revision.",
      },
      approval_proposed: { type: "boolean" },
    }),
  },
  finished_reason: { type: ["string", "null"], enum: FINISHED_REASONS },
  verification: {
    type: "string",
    enum: VERIFICATION,
    description: "Status reported from local checks. Use unknown if there is no local check evidence.",
  },
});

const optionalTurn = { ...turnNumber, type: ["integer", "null"] };
const auditSchema = objectSchema({
  consistent: { type: "boolean" },
  turn_limit: runSchema.properties.turn_limit,
  observed_turns: { type: "integer", minimum: 0, maximum: MAX_TURNS },
  issues: { type: "array", items: {
    ...objectSchema({ code: { type: "string" }, turn: turnNumber }), required: ["code"],
  } },
  revision_change_turns: { type: "array", items: turnNumber },
  approval: objectSchema({
    converged_on_turn: optionalTurn,
    pending_turn: optionalTurn,
    resets: { type: "array", items: objectSchema({ turn: turnNumber, reason: { type: "string" } }) },
  }),
  finish: objectSchema({
    reported: runSchema.properties.finished_reason,
    inferred_from_turns: runSchema.properties.finished_reason,
    terminal_turn: optionalTurn,
    verification_override: { type: "boolean" },
  }),
  verification: runSchema.properties.verification,
});
const comparisonSchema = objectSchema({
  left: auditSchema, right: auditSchema,
  comparison_skipped: { type: "boolean" },
  first_turn_difference: { type: ["object", "null"], properties: {
    turn: turnNumber, differences: { type: "array", items: { type: "object" } },
  } },
});
const MAX_DISCUSSION_ID = 64;
const discussionId = { type: "integer", minimum: 1, maximum: MAX_DISCUSSION_ID };
const discussionList = (items) => ({ type: "array", items, maxItems: MAX_DISCUSSION_ID });
const checkStatuses = { type: "string", enum: ["met", "fail", "unknown"] };
const replyStatuses = { type: "string", enum: ["resolved", "open", "disputed"] };
const discussionInput = objectSchema({
  constraints: discussionList(discussionId),
  options: {
    ...discussionList(objectSchema({
      id: discussionId,
      checks: discussionList(objectSchema({ constraint: discussionId, status: checkStatuses })),
    })),
    minItems: 1,
  },
  objections: discussionList(objectSchema({ id: discussionId, option: discussionId })),
  replies: discussionList(objectSchema({ id: discussionId, objection: discussionId, status: replyStatuses })),
});
const discussionOutput = objectSchema({
  failed_options: discussionList(discussionId),
  incomplete_options: discussionList(discussionId),
  eligible_options: discussionList(discussionId),
  all_failed: { type: "boolean" },
  open_objections: discussionList(discussionId),
  disputed_objections: discussionList(discussionId),
  orphan_replies: discussionList(discussionId),
  issues: {
    type: "array",
    items: objectSchema({
      code: { type: "string", enum: [
        "duplicate_constraint", "duplicate_option", "duplicate_check", "duplicate_objection",
        "duplicate_reply", "unknown_constraint", "unknown_option", "unknown_objection",
      ] },
      id: discussionId,
      related_id: { ...discussionId, type: ["integer", "null"] },
    }),
  },
});

const SCENARIO_SCALE = 1000;
const SCENARIO_LIMIT = 1_000_000_000;
const scenarioNumber = { type: "number", minimum: -SCENARIO_LIMIT, maximum: SCENARIO_LIMIT, multipleOf: 0.001 };
const scenarioUnit = { type: "string", enum: ["seconds", "minutes", "hours", "days", "points", "items", "EUR", "USD", "TRY"] };
const scenarioWinner = { type: "string", enum: ["left", "right", "tie"] };
const scenarioInput = objectSchema({
  left_base: scenarioNumber,
  right_base: scenarioNumber,
  left_unit: scenarioUnit,
  right_unit: scenarioUnit,
  variable_unit: scenarioUnit,
  lower: scenarioNumber,
  upper: scenarioNumber,
  value: scenarioNumber,
  prefer: { type: "string", enum: ["lower", "higher"] },
});
const scenarioOutput = objectSchema({
  ...scenarioInput.properties,
  left_total: { ...scenarioNumber, minimum: -2 * SCENARIO_LIMIT, maximum: 2 * SCENARIO_LIMIT },
  right_total: scenarioNumber,
  winner: scenarioWinner,
  difference: { ...scenarioNumber, minimum: 0, maximum: 3 * SCENARIO_LIMIT },
  threshold: { ...scenarioNumber, minimum: -2 * SCENARIO_LIMIT, maximum: 2 * SCENARIO_LIMIT },
  threshold_in_range: { type: "boolean" },
  ranges: {
    type: "array", minItems: 1, maxItems: 3,
    items: objectSchema({ lower: scenarioNumber, upper: scenarioNumber, winner: scenarioWinner }),
  },
});

const scenarioResource = {
  uri: "ui://duet/compare-scenarios/v1.html",
  name: "compare-scenarios",
  title: "Scenario comparison",
  mimeType: "text/html;profile=mcp-app",
};
const appDomain = "https://duet.volkanaltan.com";
const scenarioContent = {
  uri: scenarioResource.uri,
  mimeType: scenarioResource.mimeType,
  text: scenarioHtml,
  _meta: {
    ui: { domain: appDomain, csp: { connectDomains: [], resourceDomains: [], frameDomains: [] } },
    "openai/widgetDomain": appDomain,
    "openai/widgetCSP": { connect_domains: [], resource_domains: [], frame_domains: [], redirect_domains: [] },
  },
};

const annotations = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false };
const tools = [
  {
    name: "audit_duet_run",
    description: "Check turn order, approval resets and the stop reason in a minimal Duet run summary. Report local verification status separately. Use only a summary prepared locally and authorized for this check.",
    inputSchema: objectSchema({ run: runSchema }),
    outputSchema: auditSchema,
    annotations,
  },
  {
    name: "compare_duet_runs",
    description: "Find the first turn difference between two minimal Duet run summaries. Compare their stop reasons and reported verification status. Revision numbers describe patterns within each run. Use only summaries prepared locally and authorized for this check.",
    inputSchema: objectSchema({ left: runSchema, right: runSchema }),
    outputSchema: comparisonSchema,
    annotations,
  },
  {
    name: "check_discussion",
    description: "Check options against supplied constraints and list open or disputed objections. Use only request-local numbers and status codes. The result reflects the supplied classifications.",
    inputSchema: discussionInput,
    outputSchema: discussionOutput,
    annotations,
  },
  {
    name: "compare_scenarios",
    description: "Compare left base plus the variable with right base in the same unit. Report the preferred side and whether the tie point lies in the interval. Use only supplied numeric values.",
    inputSchema: scenarioInput,
    outputSchema: scenarioOutput,
    annotations,
    _meta: { ui: { resourceUri: scenarioResource.uri }, "openai/outputTemplate": scenarioResource.uri },
  },
];

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function matches(value, schema) {
  if ("const" in schema) return value === schema.const;
  if (schema.enum) return schema.enum.includes(value);
  switch (schema.type) {
    case "object":
      return isObject(value) && Object.keys(value).length === schema.required.length
        && schema.required.every(key => Object.hasOwn(value, key) && matches(value[key], schema.properties[key]));
    case "array":
      return Array.isArray(value) && value.length >= (schema.minItems ?? 0)
        && value.length <= schema.maxItems && value.every(item => matches(item, schema.items));
    case "integer":
      return Number.isInteger(value) && value >= schema.minimum && value <= schema.maximum;
    case "number":
      return Number.isFinite(value) && value >= schema.minimum && value <= schema.maximum
        && Math.round(value * SCENARIO_SCALE) / SCENARIO_SCALE === value;
    case "boolean":
      return typeof value === "boolean";
    default:
      return false;
  }
}

function audit(run) {
  const issues = [];
  const resets = [];
  const revisionChanges = [];
  const seenRevisions = new Set();
  let inferred = null;
  let terminalTurn = null;
  let convergedTurn = null;
  let pending = null;
  let previous = null;

  for (const [index, entry] of run.history.entries()) {
    const turn = index + 1;
    const correctSequence = entry.turn === turn && entry.role === ROLES[index % ROLES.length];
    if (entry.turn !== turn) issues.push({ code: "unexpected_turn_number", turn });
    if (entry.role !== ROLES[index % ROLES.length]) issues.push({ code: "unexpected_role", turn });
    if (!seenRevisions.has(entry.revision)) {
      if (entry.revision !== seenRevisions.size + 1) issues.push({ code: "unexpected_revision_ordinal", turn });
      seenRevisions.add(entry.revision);
    }
    const revisionChanged = previous !== null && previous.revision !== entry.revision;
    if (revisionChanged) revisionChanges.push(turn);
    previous = entry;
    if (entry.approval_proposed && entry.outcome !== "success") {
      issues.push({ code: "approval_on_unsuccessful_turn", turn });
    }
    if (inferred !== null) {
      issues.push({ code: "turn_after_terminal", turn });
      continue;
    }

    const approval = correctSequence && entry.outcome === "success" && entry.approval_proposed;
    if (pending && (!approval || revisionChanged)) {
      let reason = "no_approval";
      if (revisionChanged) reason = "revision_changed";
      if (entry.outcome !== "success") reason = "unsuccessful_turn";
      if (!correctSequence) reason = "invalid_sequence";
      resets.push({ turn, reason });
    }
    if (entry.outcome !== "success") {
      inferred = OUTCOME_STOPS[entry.outcome];
    } else if (pending && approval && !revisionChanged) {
      inferred = "converged";
      convergedTurn = turn;
    } else if (turn >= run.turn_limit) {
      inferred = "max_turns";
    }
    pending = approval ? turn : null;
    if (inferred !== null) terminalTurn = turn;
  }

  // The local controller permits verification failure to replace only a normal terminal result.
  const override = run.finished_reason === "verification_failed" && LIMIT_STOPS.includes(inferred);
  const supportedReason = inferred === null ? MANUAL_STOPS.includes(run.finished_reason) : override;
  if (run.finished_reason !== inferred && !supportedReason) {
    issues.push({ code: "finished_reason_mismatch" });
  }
  if ((run.finished_reason === "verification_failed" && run.verification === "passed")
      || (LIMIT_STOPS.includes(run.finished_reason) && run.verification === "failed")) {
    issues.push({ code: "verification_status_conflict" });
  }
  return {
    consistent: issues.length === 0,
    turn_limit: run.turn_limit,
    observed_turns: run.history.length,
    issues,
    revision_change_turns: revisionChanges,
    approval: {
      converged_on_turn: convergedTurn,
      pending_turn: inferred === null && run.finished_reason === null ? pending : null,
      resets,
    },
    finish: {
      reported: run.finished_reason,
      inferred_from_turns: inferred,
      terminal_turn: terminalTurn,
      verification_override: override,
    },
    verification: run.verification,
  };
}

function firstDifference(left, right) {
  for (let index = 0; index < Math.max(left.length, right.length); index++) {
    const a = left[index];
    const b = right[index];
    if (!a || !b) {
      return { turn: index + 1, differences: [{ field: "recorded", left: Boolean(a), right: Boolean(b) }] };
    }
    // Canonical ordinals encode the repetition pattern independently in each run.
    const differences = runSchema.properties.history.items.required
      .filter(field => a[field] !== b[field])
      .map(field => ({ field, left: a[field], right: b[field] }));
    if (differences.length > 0) return { turn: index + 1, differences };
  }
  return null;
}

function toolResponse(data, text) {
  const content = [{ type: "text", text }, { type: "text", text: JSON.stringify(data) }];
  return { content, structuredContent: data };
}

function auditResult(run) {
  const data = audit(run);
  const summary = data.consistent ? "The supplied run summary is consistent."
    : "The supplied run summary contains inconsistencies.";
  const rec = data.finish.reported ?? "in progress";
  const inferred = data.finish.inferred_from_turns ?? "none";
  const resets = data.approval.resets.map(({ turn, reason }) => `${turn} (${reason})`).join(", ");
  return toolResponse(data, `${summary} Reported finish is ${rec}. Turn history indicates ${inferred}. `
    + (resets ? `Approval reset at ${resets}. ` : "")
    + `Reported local verification is ${data.verification}. This audit uses the supplied summary only.`);
}

function compareResult(left, right) {
  const data = { left: audit(left), right: audit(right), comparison_skipped: false, first_turn_difference: null };
  if ([data.left, data.right].some(side => side.issues.some(issue => issue.code === "unexpected_revision_ordinal"))) {
    return toolResponse({ ...data, comparison_skipped: true },
      "Cannot compare revision patterns. Number each run independently from 1 in order of first appearance.");
  }
  const first = firstDifference(left.history, right.history);
  data.first_turn_difference = first;
  const difference = first ? `First turn difference at position ${first.turn} (${first.differences.map(x => x.field).join(", ")}).`
    : "The supplied turn summaries match.";
  return toolResponse(data, `${difference} Reported finish is ${left.finished_reason ?? "in progress"} on the left `
    + `and ${right.finished_reason ?? "in progress"} on the right. Reported local verification is ${left.verification} `
    + `and ${right.verification}, respectively. Revision comparisons describe patterns within each run.`);
}

function indexDiscussion(items, identify, duplicateCode, issues, relatedId = null) {
  const index = new Map();
  for (const item of items) {
    const id = identify(item);
    if (!index.has(id)) {
      index.set(id, item);
    } else if (index.get(id) !== null) {
      issues.push({ code: duplicateCode, id, related_id: relatedId });
      index.set(id, null);
    }
  }
  return index;
}

function classifyOptions(constraints, options, data) {
  const { issues } = data;
  for (const [id, option] of options) {
    if (option === null) {
      data.incomplete_options.push(id);
      continue;
    }
    const checks = indexDiscussion(option.checks, check => check.constraint, "duplicate_check", issues, id);
    const unknownConstraints = Array.from(checks.keys()).filter(constraint => !constraints.has(constraint));
    for (const constraint of unknownConstraints) {
      issues.push({ code: "unknown_constraint", id, related_id: constraint });
    }
    const statuses = Array.from(constraints, ([constraint, entry]) =>
      entry === null ? undefined : checks.get(constraint)?.status);
    if (statuses.includes("fail")) data.failed_options.push(id);
    else if (unknownConstraints.length || statuses.some(status => status !== "met")) {
      data.incomplete_options.push(id);
    } else if (constraints.size > 0) {
      data.eligible_options.push(id);
    }
  }
  data.all_failed = options.size === data.failed_options.length;
}

function classifyObjections(discussion, options, data) {
  const { issues } = data;
  const objections = indexDiscussion(discussion.objections, record => record.id, "duplicate_objection", issues);
  const replies = indexDiscussion(discussion.replies, record => record.id, "duplicate_reply", issues);
  const statuses = new Map(Array.from(objections.keys(), id => [id, new Set()]));
  const orphans = new Set();
  const invalidTargets = new Set();
  for (const { id, option } of discussion.objections) {
    if (!options.has(option)) issues.push({ code: "unknown_option", id, related_id: option });
    if (!options.get(option)) invalidTargets.add(id);
  }
  for (const { id, objection, status } of discussion.replies) {
    const objectionStatuses = statuses.get(objection);
    if (objectionStatuses === undefined) {
      orphans.add(id);
      issues.push({ code: "unknown_objection", id, related_id: objection });
    } else {
      objectionStatuses.add(replies.get(id) !== null || status === "disputed" ? status : "open");
    }
  }
  for (const [id, objectionStatuses] of statuses) {
    if (objectionStatuses.has("disputed")) data.disputed_objections.push(id);
    else if (invalidTargets.has(id) || objections.get(id) === null
        || objectionStatuses.has("open") || !objectionStatuses.has("resolved")) {
      data.open_objections.push(id);
    }
  }
  data.orphan_replies = [...orphans];
}

function discussionResult(discussion) {
  const issues = [];
  const constraints = indexDiscussion(discussion.constraints, id => id, "duplicate_constraint", issues);
  const options = indexDiscussion(discussion.options, option => option.id, "duplicate_option", issues);
  const data = {
    failed_options: [], incomplete_options: [], eligible_options: [], all_failed: false,
    open_objections: [], disputed_objections: [], orphan_replies: [], issues,
  };
  classifyOptions(constraints, options, data);
  classifyObjections(discussion, options, data);
  const statusList = (ids) => ids.join(", ") || "none";
  const constraintsSummary = constraints.size === 0 ? "No hard constraints were assessed. "
    : `Failed options: ${statusList(data.failed_options)}. Incomplete options: ${statusList(data.incomplete_options)}. `
      + `Eligible options: ${statusList(data.eligible_options)}. `;
  return toolResponse(data, constraintsSummary
    + (data.all_failed ? "Every option has a failed constraint. " : "")
    + `Open objections: ${statusList(data.open_objections)}. Disputed objections: ${statusList(data.disputed_objections)}. `
    + `Orphan replies: ${statusList(data.orphan_replies)}. `
    + (issues.length ? `Found ${issues.length} duplicate IDs or invalid links. Check the structured issue list. ` : "")
    + "The result reflects the supplied classifications.");
}

function preferredSide(left, right, prefer) {
  if (left === right) return "tie";
  return (left < right) === (prefer === "lower") ? "left" : "right";
}

function scenarioResult(args) {
  const scaled = (value) => Math.round(value * SCENARIO_SCALE);
  const unscaled = (value) => value / SCENARIO_SCALE;
  const leftBase = scaled(args.left_base);
  const rightTotal = scaled(args.right_base);
  const leftTotal = leftBase + scaled(args.value);
  const lower = scaled(args.lower);
  const upper = scaled(args.upper);
  const threshold = rightTotal - leftBase;
  const winner = preferredSide(leftTotal, rightTotal, args.prefer);
  const ranges = [];
  function addRange(start, end) {
    if (start > end) return;
    ranges.push({
      lower: unscaled(start), upper: unscaled(end),
      winner: preferredSide(leftBase + start, rightTotal, args.prefer),
    });
  }
  const inRange = lower <= threshold && threshold <= upper;
  if (inRange) {
    addRange(lower, threshold - 1);
    addRange(threshold, threshold);
    addRange(threshold + 1, upper);
  } else {
    addRange(lower, upper);
  }
  const data = {
    ...args,
    left_total: unscaled(leftTotal),
    right_total: unscaled(rightTotal),
    winner,
    difference: unscaled(Math.abs(leftTotal - rightTotal)),
    threshold: unscaled(threshold),
    threshold_in_range: inRange,
    ranges,
  };
  const unit = args.variable_unit;
  const scenarioLabel = { left: "A", right: "B", tie: "tie" };
  const verdict = winner === "tie" ? "A and B tie." : `Option ${scenarioLabel[winner]} wins.`;
  const equality = inRange ? `A and B tie when the variable is ${data.threshold} ${unit}.`
    : `The tie at ${data.threshold} ${unit} is outside the range. `
      + `Option ${scenarioLabel[winner]} wins throughout the supplied interval.`;
  const intervals = inRange ? " " + ranges.map(range =>
    `${range.lower} to ${range.upper} ${unit}: ${scenarioLabel[range.winner]}.`).join(" ") : "";
  return toolResponse(data, `A: ${data.left_total} ${unit}. B: ${data.right_total} ${unit}. `
    + `Difference: ${data.difference} ${unit}. ${verdict} ${equality}${intervals}`);
}

function response(body, status, headers = {}) {
  return new Response(body, {
    status,
    headers: {
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      ...headers,
    },
  });
}

function plain(body, status, headers) {
  return response(body, status, { "Content-Type": "text/plain; charset=utf-8", ...headers });
}

function rpc(id, result, protocol) {
  return response(JSON.stringify({ jsonrpc: "2.0", id, ...result }), 200, {
    "Content-Type": "application/json",
    "MCP-Protocol-Version": protocol,
  });
}

function rpcError(id, code, message, protocol, status = 200, data) {
  return response(JSON.stringify({ jsonrpc: "2.0", id, error: { code, message, data } }), status, {
    "Content-Type": "application/json",
    "MCP-Protocol-Version": protocol,
  });
}

async function readJson(request) {
  if (Number(request.headers.get("Content-Length")) > MAX_BODY_BYTES) return { tooLarge: true };
  const reader = request.body?.getReader();
  if (!reader) return { invalid: true };

  const bytes = new Uint8Array(MAX_BODY_BYTES);
  let length = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (length + value.byteLength > MAX_BODY_BYTES) {
        void reader.cancel().catch(() => {});
        return { tooLarge: true };
      }
      bytes.set(value, length);
      length += value.byteLength;
    }
    const source = new TextDecoder("utf-8", { fatal: true, ignoreBOM: false }).decode(bytes.subarray(0, length));
    return { value: JSON.parse(source) };
  } catch {
    return { invalid: true };
  } finally {
    reader.releaseLock();
  }
}

function acceptsJson(header) {
  if (header === null) return true;
  const qualities = new Map();
  for (const entry of header.toLowerCase().split(",")) {
    const [range, ...params] = entry.split(";").map(part => part.trim());
    const quality = params.find(part => part.startsWith("q="));
    qualities.set(range, quality === undefined ? 1 : Number(quality.slice(2)));
  }
  return (qualities.get("application/json") ?? qualities.get("application/*") ?? qualities.get("*/*") ?? 0) > 0;
}

function isImplementation(info) {
  return isObject(info) && typeof info.name === "string" && info.name.length > 0
    && typeof info.version === "string" && info.version.length > 0;
}

function initialize(params) {
  if (!params || typeof params.protocolVersion !== "string" || !params.protocolVersion
      || !isObject(params.capabilities) || !isImplementation(params.clientInfo)) return null;
  return {
    protocolVersion: LEGACY_PROTOCOLS.includes(params.protocolVersion) ? params.protocolVersion : LATEST_LEGACY_PROTOCOL,
    capabilities: CAPABILITIES,
    serverInfo: SERVER_INFO,
  };
}

function decodeHeaderName(value) {
  if (value === null || !/^[\x09\x20-\x7e]+$/.test(value)) return null;
  if (!value.startsWith("=?base64?") || !value.endsWith("?=")) return value;
  const encoded = value.slice(9, -2);
  if (!/^[A-Za-z0-9+/]+={0,2}$/.test(encoded) || encoded.length % 4 !== 0) return null;
  try {
    const bytes = Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
  } catch {
    return null;
  }
}

function validateModernRequest(message, headers) {
  const { id, method, params } = message;
  const protocol = headers.get("MCP-Protocol-Version");
  const metadata = params?._meta;
  const invalidHeaders = () => rpcError(id, -32020, "Missing, malformed or mismatched MCP headers", MODERN_PROTOCOL, 400);
  if (!protocol || !/^\d{4}-\d{2}-\d{2}$/.test(protocol) || metadata?.[VERSION_KEY] !== protocol
      || headers.get("Mcp-Method") !== method || !/^[\x21-\x7e]+$/.test(method)) return invalidHeaders();

  const nameFromBody = method === "resources/read" ? params.uri : params.name;
  if (["tools/call", "resources/read", "prompts/get"].includes(method)
      && (typeof nameFromBody !== "string" || !nameFromBody
        || decodeHeaderName(headers.get("Mcp-Name")) !== nameFromBody)) return invalidHeaders();

  if (protocol !== MODERN_PROTOCOL) {
    return rpcError(id, -32022, "Unsupported protocol version", MODERN_PROTOCOL, 400, {
      supported: PROTOCOLS,
      requested: protocol,
    });
  }
  const clientInfo = metadata[META_PREFIX + "clientInfo"];
  if (!isObject(metadata[META_PREFIX + "clientCapabilities"])
      || (clientInfo !== undefined && !isImplementation(clientInfo))) {
    return rpcError(id, -32602, "Invalid request metadata", MODERN_PROTOCOL, 400);
  }
  return null;
}

function toolError(text) {
  return { isError: true, content: [{ type: "text", text }] };
}

function callTool(params) {
  if (!params) return null;
  const tool = tools.find(candidate => candidate.name === params.name);
  if (!tool) return null;
  const args = params.arguments;
  if (!matches(args, tool.inputSchema)) {
    const runTool = tool.name === "audit_duet_run" || tool.name === "compare_duet_runs";
    const type = runTool ? "summary" : "input";
    return toolError(`Invalid ${type}. Supply only the required fields in the tool's input schema.`);
  }
  switch (tool.name) {
    case "audit_duet_run":
      return auditResult(args.run);
    case "compare_duet_runs":
      return compareResult(args.left, args.right);
    case "check_discussion":
      return args.constraints.length || args.objections.length ? discussionResult(args)
        : toolError("Supply at least one constraint or objection.");
    case "compare_scenarios":
      if (args.left_unit !== args.right_unit || args.left_unit !== args.variable_unit) {
        return toolError("Supply the same unit for both sides and the variable.");
      }
      if (args.lower > args.upper || args.value < args.lower || args.value > args.upper) {
        return toolError("Supply an ordered interval that includes the variable value.");
      }
      return scenarioResult(args);
    default:
      return null;
  }
}

// A local burst guard, shared only by calls in this isolate. It stores no caller IDs.
let remaining = BURST;
let resetAt = 0;
function reserveCalls(count) {
  const now = Date.now();
  if (now >= resetAt) {
    resetAt = now + WINDOW_MS;
    remaining = BURST;
  }
  if (remaining < count) return false;
  remaining -= count;
  return true;
}

async function dispatch(message, headers) {
  const batch = Array.isArray(message);
  const items = batch ? message : [message];
  const protocol = headers.get("MCP-Protocol-Version") ?? DEFAULT_PROTOCOL;
  if (batch && (!items.length || protocol !== DEFAULT_PROTOCOL
      || items.some(item => item?.params?._meta?.[VERSION_KEY] !== undefined))) {
    return rpcError(null, -32600, "Invalid Request", DEFAULT_PROTOCOL, 400);
  }
  if (items.length > MAX_BATCH) return plain("Too many messages", 413);
  const count = items.filter(item => item?.method === "tools/call").length;
  if (count && !reserveCalls(count)) return plain("Too many tool calls", 429, { "Retry-After": "10" });
  if (!batch) return handleRpc(message, headers);
  const events = [];
  for (const item of items) {
    const reply = handleRpc(item, headers);
    if (reply.status !== 202) events.push("data: " + await reply.text() + "\n\n");
  }
  if (!events.length) return response(null, 202);
  return response(events.join(""), 200, {
    "Content-Type": "text/event-stream", "MCP-Protocol-Version": DEFAULT_PROTOCOL,
  });
}

function handleRpc(message, headers) {
  const headerProtocol = headers.get("MCP-Protocol-Version");
  const requestedProtocol = headerProtocol ?? DEFAULT_PROTOCOL;
  let protocol = PROTOCOLS.includes(requestedProtocol) ? requestedProtocol : MODERN_PROTOCOL;
  if (!isObject(message) || message.jsonrpc !== "2.0" || typeof message.method !== "string"
      || !message.method || (Object.hasOwn(message, "id")
        && typeof message.id !== "string" && !Number.isFinite(message.id))) {
    return rpcError(null, -32600, "Invalid Request", protocol, 400);
  }
  const { id, method, params } = message;
  if (!Object.hasOwn(message, "id")) {
    return response(null, 202, { "MCP-Protocol-Version": protocol });
  }
  if (params !== undefined && !isObject(params)) {
    return rpcError(id, -32602, "Invalid params", protocol);
  }
  const modern = !LEGACY_PROTOCOLS.includes(protocol) || params?._meta?.[VERSION_KEY] !== undefined;
  if (modern) {
    const invalid = validateModernRequest(message, headers);
    if (invalid) return invalid;
    protocol = MODERN_PROTOCOL;
  }
  let result;
  switch (method) {
    case "initialize":
      if (modern) break;
      result = initialize(params);
      if (result) protocol = result.protocolVersion;
      break;
    case "ping":
      if (!modern) result = {};
      break;
    case "server/discover":
      if (modern && Object.keys(params).length === 1) {
        result = { supportedVersions: PROTOCOLS, capabilities: CAPABILITIES, ...DISCOVERY_CACHE };
      }
      break;
    case "tools/list":
      if (params?.cursor === undefined) result = modern ? { tools, ...DISCOVERY_CACHE } : { tools };
      break;
    case "tools/call":
      result = callTool(params);
      break;
    case "resources/list":
      if (params?.cursor === undefined) result = { resources: [scenarioResource] };
      break;
    case "resources/templates/list":
      if (params?.cursor === undefined) result = { resourceTemplates: [] };
      break;
    case "resources/read":
      if (typeof params?.uri !== "string" || !params.uri) break;
      if (params.uri !== scenarioResource.uri) {
        return rpcError(id, modern ? -32602 : -32002, "Resource not found", protocol);
      }
      result = { contents: [scenarioContent] };
      break;
    default:
      break;
  }
  if (!result) {
    const handled = ["tools/list", "tools/call", "resources/list", "resources/templates/list", "resources/read"]
      .includes(method)
      || (modern ? method === "server/discover" : method === "initialize");
    return handled ? rpcError(id, -32602, "Invalid params", protocol)
      : rpcError(id, -32601, "Method not found", protocol, modern ? 404 : 200);
  }
  if (modern) {
    const cache = method.startsWith("resources/") ? DISCOVERY_CACHE : {};
    result = { ...result, ...cache, resultType: "complete", _meta: { [META_PREFIX + "serverInfo"]: SERVER_INFO } };
  }
  return rpc(id, { result }, protocol);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (pages.has(url.pathname) && ["GET", "HEAD"].includes(request.method)) {
      return response(request.method === "GET" ? pages.get(url.pathname) : null, 200, {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        "Referrer-Policy": "no-referrer",
      });
    }
    if (url.pathname === "/.well-known/openai-apps-challenge" && request.method === "GET") {
      const challenge = env?.OPENAI_CHALLENGE;
      return typeof challenge === "string" && challenge !== ""
        ? plain(challenge, 200) : plain("Not found", 404);
    }
    if (url.pathname !== "/mcp") return plain("Not found", 404);
    const origin = request.headers.get("Origin");
    if (origin !== null && origin !== url.origin) return plain("Forbidden origin", 403);
    if (request.method !== "POST") return plain("Method not allowed", 405, { Allow: "POST" });
    if (!acceptsJson(request.headers.get("Accept"))) return plain("JSON response required", 406);
    const type = request.headers.get("Content-Type")?.split(";", 1)[0].trim().toLowerCase();
    const encoding = request.headers.get("Content-Encoding")?.toLowerCase();
    if (type !== "application/json" || (encoding && encoding !== "identity")) {
      return plain("Expected uncompressed application/json", 415);
    }
    const body = await readJson(request);
    if (body.tooLarge) return plain("Request body exceeds 32 KiB", 413);
    if (body.invalid) return rpcError(null, -32700, "Parse error", DEFAULT_PROTOCOL, 400);
    return dispatch(body.value, request.headers);
  },
};
