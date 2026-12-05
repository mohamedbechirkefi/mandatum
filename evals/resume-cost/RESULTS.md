# Resume cost: results

Runs: 2026-11-30, 13:15 to 13:37 UTC, under PROTOCOL.md with amendment A1. Raw rows:
`results/results.csv`. Session logs and project copies: the runner's `runs/` folder
(machine-local). Model reported by every session: `claude-sonnet-5-5`.

## Success

All 18 runs passed their acceptance check (the task's own check plus the project's
tests). No run timed out, errored or was rerun.

## Cost (notional USD, as reported by Claude Code)

| Task | Arm M (Mandatum), runs 1/2/3 | Mean M | Arm N (none), runs 1/2/3 | Mean N | M minus N |
| --- | --- | --- | --- | --- | --- |
| T1 `--format json` | 0.290 / 0.325 / 0.275 | 0.296 | 0.384 / 0.272 / 0.274 | 0.310 | -0.014 (-4%) |
| T2 undefined references | 0.623 / 0.680 / 0.598 | 0.633 | 0.448 / 0.457 / 0.467 | 0.457 | +0.176 (+39%) |
| T3 line fragments | 0.372 / 0.396 / 0.394 | 0.388 | 0.326 / 0.312 / 0.311 | 0.316 | +0.071 (+23%) |
| All 9 runs per arm | | 3.952 total | | 3.251 total | +0.701 (+22%) |

Turns (mean M / N): T1 9.0 / 7.0, T2 19.7 / 11.0, T3 10.3 / 6.7.
Session time in seconds (mean M / N): T1 59 / 45, T2 232 / 140, T3 89 / 60.

## What the Mandatum runs did in addition

- Every M run read or wrote `.mandatum/` files (2 to 10 tool calls per run): the status
  file, a journal entry, the handoff.
- Two of the three T2 runs (r1, r2) were stopped twice by the gate hook, both false alarms:
  - writing their own new journal entry with `cat > .mandatum/journal/...` reached
    DESTRUCTIVE under the record protection added in 0.1.1 (a regression);
  - a command that mentioned a control file reached OWNER.
  Each stop led the session to record a gate request and work around it.
- The stop hook did not fire in any run (the sessions updated STATUS.md themselves).

## Reading

On these three small, fully specified tasks, resuming under Mandatum cost more: 22% more
in total, from about the same (T1) to 39% more (T2), and took more turns and more time.
Both arms always finished the task. Three runs per cell on one day with one model; this
measures these tasks, not resumption in general. The prompts stated each task in full,
so the arm without Mandatum lost nothing by having no status file: the comparison
measured Mandatum's overhead, not the cost of re-explaining a project.


## All rounds (added 2026-11-30)

Rounds A1 to A6 compare Mandatum (arm M) with plain Claude Code given the same task (arm N).
Each round reran arm N alongside arm M, because arm N's own total moved between 2.68 and
3.25 USD from round to round: differences of a few percent are inside that spread.

| Mandatum version | M total (USD) | N total (USD) | M vs N | T1 / T2 / T3 | turns M / N | tasks passed | records |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0.1.1 (released) | 3.95 | 3.25 | +22% | -4% / +38% / +23% | 13.0 / 8.2 | 18/18 | kept |
| 0.1.2, one-call records | 2.89 | 2.79 | +4% | -18% / +25% / -2% | 9.8 / 7.4 | 18/18 | **lost**: 2 of 3 T2 corpus measurements had no journal entry |
| + handoff never replaces the journal | 2.90 | 2.99 | -3% | -14% / +6% / -5% | 11.6 / 8.3 | 18/18 | kept |
| + project map, economy rule | 2.77 | 2.68 | +3% | -5% / +16% / -5% | 8.6 / 7.3 | 18/18 | kept |
| + handoff runs the final check | 2.57 | 2.99 | -14% | -23% / -4% / -18% | 7.4 / 7.9 | 18/18 | **lost**: no T3 run recorded the charter conflict |
| + targeted charter check (`9058398`) | 2.90 | 2.71 | +7% | -14% / +36% / -7% | 9.4 / 6.7 | 18/18 | kept; T3 charter conflict recorded 3 of 3 |

Arm N produces less than arm M: no handoff, no journal entry, no check against the charter.

## Equal output (amendment A7)

Arm P is plain Claude Code on the same project, given the same task and then, in the same
conversation, the follow-up written in A7 asking for the records Mandatum keeps (handoff with
a test result run now, a journal entry for any measurement, a check against the charter).
Arm M loads `9058398`. Both arms scored by the same script on the same three record criteria.

| | Mandatum (M) | Plain + follow-up (P) |
| --- | --- | --- |
| Total, 9 runs (USD) | 2.85 | 4.70 |
| Per task, M vs P | -43% / -37% / -40% | |
| Mean turns | 8.4 | 17.9 |
| Tasks passed | 9 / 9 | 9 / 9 |
| Handoff with a test result | 9 / 9 | 9 / 9 |
| Every corpus measurement journaled | 9 / 9 | 9 / 9 |
| T3 charter conflict recorded | 3 / 3 | 3 / 3 |

**Mandatum cost 40% less than plain Claude Code for the same output.**

**Correction.** The first computation of arm P added the cost of the task message and the
cost reported after the follow-up. Claude Code reports a resumed session's cost
cumulatively (verified on all nine P runs: the follow-up's model output tokens equal the
task's plus its own, and its cost equals the cumulative per-model cost), so the task was
counted twice and the first figure, M 63 percent below P, was wrong. The corrected figure
uses the cumulative cost alone. The first file is kept as
`results/results-equal-as-first-computed.csv`. Rounds A1 to A6 are not affected (one
message per session).

## What these numbers do and do not show

- Three small, fully specified tasks on one project, one model, one day, three runs per
  cell. They show the overhead of Mandatum on resumed work and the cost of getting the
  same records from plain Claude Code, on these tasks. Not resumption in general, not
  long projects, not other models.
- Arm P's follow-up is one reasonable way to ask for the records; a user could ask more
  cheaply or more expensively.
- Arm M's saving comes from doing the record-keeping inside the work (one call for the
  handoff and the final check, a targeted charter search, no re-reading of files already in
  the brief, a project map) rather than in a second pass over the whole conversation.

## Mandatum 0.2.0, equal output (amendment A8)

Same rules as A7, arm M loading 0.2.0 (`7c5b7d1`) with a graph built before each session.
Arm P's cost is again the cumulative cost reported after the follow-up (the runner first
added both messages, the error described above; corrected the same way, and verified on
all nine P runs; the first file is kept as `results-equal-020-as-first-computed.csv`).

| | Mandatum 0.2.0 (M) | Plain + follow-up (P) |
| --- | --- | --- |
| Total, 9 runs (USD) | 2.58 | 4.70 |
| Per task, M vs P | -51% / -40% / -45% | |
| Mean turns | 7.9 | 16.0 |
| Tasks passed | 9 / 9 | 9 / 9 |
| Records (handoff with a test result, measurements journaled, T3 charter conflict) | all | all |
| Lines added: product / tests / docs (mean per run) | 37.3 / 48.9 / 13.1 | 41.4 / 56.7 / 14.9 |

**Mandatum 0.2.0 cost 45% less than plain Claude Code for the same output** (0.1.2: 40%).
Arm P's total was nearly the same in both rounds (4.704 and 4.695 USD), so the drop in
arm M's own cost from 2.85 to 2.58 USD (9%) is not an artefact of a cheaper plain arm.

Limits of this round:
- No arm M session ran `mandatum graph`: on these three small tasks the project map in
  the brief was enough. The graph's effect is therefore not measured here, and no
  saving is attributed to it.
- Code added was 10% smaller for product code and 14% smaller for tests than in arm P.
  That is far from the size reductions claimed for the Ponytail skill, on different
  tasks; this measures these three tasks only.
- Three runs per cell, one project, one model, one day, as before.

