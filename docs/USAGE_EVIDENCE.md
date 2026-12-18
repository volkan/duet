# How one developer used Duet

In 35 of 128 work records with a project task, one developer checked
existing claims. The audit of 5 September 2026 suggests a use to test
with others. Can a second agent catch mistakes in a review before
someone shares it?

The records cover two computers and one person. They cannot establish
adoption, correctness, time saved, or willingness to pay.

## Scope and method

We inspected personal files and counted work records from an anonymized
export. We read the export code without running it. We could not check
the work transcripts, command logs, or repositories. The [cases](REAL_CASES.md)
come from the supplied work audit.

The comparison includes substantive personal tasks and work records
with a project task. It includes attempts that ended before a reply.
We excluded five work attempts with no task evidence from this group,
despite the export's broader label. We kept each audit's other categories.

| Measure | Personal | Work | Total |
|---|---:|---:|---:|
| Retained artifact records | 49 | 137 | 186 |
| Records with project-task evidence | 27 | 128 | 155 |
| Dry-run records | 10 | 4 | 14 |
| Retained harness-test records | 6 | 0 | 6 |
| Unclassified or without task evidence | 6 | 5 | 11 |
| Recorded agreements on project tasks | 20 | 88 | 108 |
| Project-task records with recorded harness checks | 3 | 1 | 4 |
| Passing harness checks on project tasks | 7 | 2 | 9 |

The four record types sum to 186. The last three rows count outcomes
within project tasks. The export excluded seven work test fixtures.

The 108 agreements record how runs ended. They do not prove success.
Agents can also run checks that Duet does not record.

No run ID or state fingerprint matched across computers.
No nonempty transcript fingerprint matched either. The audit ignored
empty transcripts and kept all records.

Copies with edits can escape this check. Repeat tasks count separately.
The totals cannot establish unique runs or projects.

The personal search had limits and found stale links. We had no access
to the work filesystem. The audits grouped projects differently.

The source files stay private. This report omits names, paths, prompts,
transcripts, identity mappings, and fingerprints. Readers cannot
reproduce the audit from this repository.

## What the history suggests

The work audit grouped the 128 project tasks as follows.

| Task category | Records |
|---|---:|
| Code or diff review | 61 |
| Verification of existing claims | 35 |
| Design or plan review | 21 |
| Investigation | 5 |
| Duet development | 6 |

The [five cases](REAL_CASES.md) show how a challenge changed a fix,
a rebuttal, or a priority. They also show a dispute left open and a
review with no new finding. The audit cannot show how often this happens
or whether anyone used, posted, merged, or deployed the work.

The audit found 25 cases where an agent proposed agreement and the next
reply did not. It classified 23 events in 22 records as objections and
two as adapter errors. It used markers to find proposals, then text rules
and selected readings to classify replies. We could not check each reply.

An objection alone proves no defect. The personal audit did not
extract events the same way.
There is no combined rate.

Six objections came on turn five of six. One turn remained, but agreement
needs two approvals in a row. More turns would allow another check
without ensuring agreement. The audit did not vary roles, order, and
budgets independently, so it cannot rank providers.

We omitted earlier sample rates because we could not recover the sample,
selection rule, or scoring method. Elapsed time cannot show hours saved
or billed cost.

## Product priorities and implementation status

The audit led to three parts of the [review workflow](FINDINGS.md).

- `review.md` and `--report` show each claim's ID, assessments, evidence,
  checks, gaps, and last open objection.
- `--continue --resolve` keeps the original stop reason and finding IDs.
  It starts a new run with two turns by default.
- Optional `--feedback` records fixed choices about usefulness and decisions.
  The stats separate run types. Acceptance alone cannot prove correctness.

The [public example](../examples/review-evidence/README.md) and
[demo](demos/README.md) cover a defect, a refuted claim, and an open
requirement. The [proposed opt-in pilot](launch/validation-plan.md)
still needs participants. It would track edits to comments, decisions on findings, and repeat use.
Participants could respond without sharing code or transcripts.
