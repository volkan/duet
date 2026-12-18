# Finding reports and human feedback

Open `review.md` in the run directory to see which claims both agents
support, which they dispute, and what they checked.

## Start a review

Both `review` and `codex-review` enable reports. Use `--finding-reports`
for other tasks or `finding_reports: true` in YAML or JSON.

```sh
duet --finding-reports --task 'Check the claims in review.md against the code'
duet --recipe review --no-finding-reports
```

CLI flags override config and saved settings. `--no-metrics` still
allows local reports. Each successful turn saves valid assessments in
`state.json` and updates `review.md` atomically. A report write failure
leaves the state intact.

Failed calls supply no assessments. Duet counts missing or invalid blocks
and never infers findings from prose. A first claim gives agents
something to check. It does not count as a vote.

## Inspect the result

```sh
duet --report RUN_DIR_OR_ID
duet --report RUN_DIR_OR_ID --json
```

These commands read local state and print Markdown or JSON. They change
no files and run no saved commands or agents. Invalid or unreadable
state returns 3. A run without structured findings returns 0 and
reports them unavailable.

Each ID keeps its first claim, latest assessments, evidence gaps,
and last open objection. Check which turns came from earlier runs.
Only matching assessments give `supported` or `refuted`.
Other findings stay `unresolved`.

| Reason | Latest assessments |
|---|---|
| `single_assessment` | Only one agent gave a valid assessment. |
| `disputed` | One agent supports the claim and the other refutes it. |
| `open` | Both replied and at least one marks it unresolved. |

Check the stop reason and the recorded `verify` results separately.
A passing check need not cover every claim.

Execution limits list denied tool calls by agent and slot for this run.
Checks that needed those tools did not run. Counts include successful
loop and forced turns and `review-kickoff` without a slot. They exclude
seed extraction, tool names, and inputs. For inherited limits, check
the source report.

### JSON fields

Schema 1 uses `kind: "duet.finding.report"`.

| Field | Contents |
|---|---|
| `findings` | ID, claim, disposition, `assessments`, `missing_evidence_slots`, `last_open_objection`, and `unresolved_reason` (`null` for resolved claims) |
| `unresolved_reasons` | Counts for all three reasons, including zeros |
| `events` | Valid updates in order |
| `structured_turns`, `executed_checks`, `summary`, `available`, `truncated` | Coverage and limits |
| `execution_limits` | `agent`, `slot`, and `denied_tool_calls` for agents with denials |

Inspect reports before sharing. They can contain private text, code
references, paths, and commands. These stay outside central metrics.
Markdown renders supplied text literally and IDs as inline code.
JSON and `--resolve` keep the exact ID.

## Continue an unresolved finding

```sh
duet --continue RUN_DIR_OR_ID --resolve L1
duet --continue RUN_DIR_OR_ID --resolve L1 --resolve P2 --turns 4
```

Replace `RUN_DIR_OR_ID` with a run directory or ID. Select only findings
marked `unresolved`. Duet starts a new run with two turns by default.
Set `--turns` to at least two.

The new run inherits IDs and
assessments. The original stop reason stays intact. The
[normal stop rules](USAGE.md#stop-conditions-and-force-prompt) still apply.

For a real run, Duet prints counts and a command with up to five IDs
in report order. It shows how many it omitted. The command quotes
the run directory and passes its parent as `--runs-dir`.
Without that option the run can land in `./runs` instead.

Duet prints no command for a dry run, a complete review with no open
findings, or an incomplete history. Dry runs and unknown paths use
`<run>` in report examples. After moving a run, regenerate the examples
with `duet --report`. For an incomplete history, start a fresh review.

The command omits `--trust-state`. [Inspect saved settings](USAGE.md#continue-a-run)
before you allow Duet to replay commands or wider permissions.

## Record an optional human outcome

```sh
duet --feedback RUN_DIR_OR_ID --usefulness useful --decision corrected_comment
duet --stats
duet --stats --json
```

`--usefulness` accepts `useful`, `mixed`, `not_useful`, or `unknown`.
`--decision` accepts `accepted_finding`, `rejected_finding`, `corrected_comment`,
`no_change`, or `not_applied`. Select both values to match your
experience.
Neither choice proves technical correctness.

Each new response replaces the previous one for that run.
A per-run lock asks simultaneous writers to retry.

Duet writes `feedback.json` locally. With collection on, it also writes
`~/.duet/metrics/feedback/<UUID>.json`. Both contain only an opaque ID,
time, run type, and the two labels. Duet uploads nothing.

`DUET_METRICS=0` or saved `metrics_enabled: false` keeps new feedback
local and preserves earlier records. If the central write fails,
the local record survives. Repeat the command to retry.

[Stats](METRICS.md#reading-comparisons-responsibly) separate feedback
from timing and usage. These answers cannot measure overall acceptance
or time saved.

## Structured reply contract

````text
```duet-findings
{"findings":[{"id":"L1","claim":"The empty input path fails.","disposition":"unresolved","evidence":["reader.py:12"],"objection":"An empty-input check is still missing."}]}
```
````

Use exactly one top-level triple-backtick block labelled `duet-findings`. Keep
LGTM rationale and the sentinel outside it. An empty `findings` array means no
updates. Duet rejects a malformed block in full.

A block can contain up to 64 KiB and 50 unique IDs. Claims, objections,
and each of up to eight evidence strings are limited to 2,000 characters.

An ID has 1 to 32 ASCII characters. Start with a letter or digit, then use
letters, digits, `.`, `_`, or `-`. Agents use `L<n>` or `P<n>` for claims that
they introduce. IDs are case-sensitive.

An agent reuses a valid ID that the
task, the kickoff, or the other agent gives to a claim. When a label is not a
valid ID, such as `#1`, the agent assigns `L<n>` or `P<n>` and names the label
in the claim. Reports show when history reaches the 1,000-event limit
and Duet cuts it short.

Try the [public example](../examples/review-evidence/README.md) to repeat the checks.
It covers a defect, a refuted comment, and an open requirement.
The expected results do not measure agent performance.
