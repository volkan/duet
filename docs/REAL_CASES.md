# What changed after a second review

In one case, an agent caught a fix that exposed sensitive values.
In another, two more turns added nothing. These five cases come from
one developer's work audit dated 5 September 2026.

These summaries omit project names, paths, code, and dialogue.
The original transcripts and repositories were unavailable for review.

## A fix exposed sensitive values

An agent replaced a pattern that could take too long to match.
It reported that it had finished the fix.
The reviewer traced an ordinary input through the new pattern.
It matched nothing, so the output exposed a value in full.
A new test accepted that output.

The first agent corrected the pattern and the test while keeping the
runtime limit. Both agents agreed after five turns. The audit records
tests by the first agent but no captured reproduction of the defect.

## A release tag contained two incompatible libraries

One agent rejected an explanation for a failure. It said no reachable
commit contained both versions. The other found the pair in earlier
commits and a release tag.

The first agent withdrew its objection. The audit records the history
and tag checks. Both agents agreed after five turns.

## A blocking comment became optional

A reviewer flagged unused declarations. The other agent said they
followed a shared template. The reviewer accepted the explanation.
Both agents agreed after five turns. The audit lacks a trace of that
comparison, so the change in priority remains unverified.

## When another turn did not help

- **No time to confirm a correction.** The agents disputed line numbers
  and the target branch. An objection on turn five of six left time
  to fix the draft. The reviewer had no turn left to check it.
- **No new finding.** Two more turns on an approved dependency lock file
  repeated earlier points. Neither agent changed the result.

## Limits

None of these cases includes a check run by Duet itself. Some agents
ran their own checks. The audit cannot confirm human acceptance, merges,
or deployment. It cannot rank models or measure time saved or how often
a second review helps.

See the [audit counts and method](USAGE_EVIDENCE.md).
The [recorded demo](demos/README.md) uses a separate public example.
