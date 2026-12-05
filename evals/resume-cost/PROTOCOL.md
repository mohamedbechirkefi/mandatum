# Resume cost: Mandatum versus no Mandatum

Written 2026-11-30, before any run of this comparison. Changes after the first run are
listed under Amendments with their date and reason. Results never change the rules
above that line.

## Question

When a fresh Claude Code session picks up a half-finished project and does the next
step, does working under Mandatum change how many tokens and how much money that
session uses, and does it change whether the step gets done?

## What is compared

- **Arm M (Mandatum).** The project has its `.mandatum/` directory (charter, status,
  decisions, journal), and Claude Code runs with the published Mandatum 0.1.0 loaded
  (`--plugin-dir` on a clone of tag `v0.1.0`, commit `3bdc9cf`).
- **Arm N (no Mandatum).** The same project with `.mandatum/` removed, and Claude Code
  runs without the plugin.

Everything else is identical: the same snapshot of the repository at the same commit,
the same model (`--model sonnet`), the same allowed tools
(`Bash,Read,Write,Edit,MultiEdit,Glob,Grep,Skill,Task,TodoWrite`), the same user
settings, and the same prompt, word for word. Each run starts in a fresh copy of the
snapshot, so no run sees another's work.

## Tasks

Three small next steps on the `mdcheck` tool built in the recorded demo. They are
chosen after the demo's release, from things the released code does not do, and are
written down with their acceptance checks before the first run. Each prompt states the
task the way an owner would, with no hint about Mandatum.

## Runs

3 tasks x 2 arms x 3 runs = 18 sessions. Order: interleaved (task 1 M, task 1 N,
task 2 M, ...) so that a change in the service over the afternoon falls on both arms.
A run that fails for a reason outside the session (network error, usage limit, crash)
is rerun and the failure is logged; a run that simply does the task badly is kept.

## Measures

Read from each session's own log (`--output-format stream-json`, the final `result`
record):

- **Primary:** notional cost in USD (`total_cost_usd`, the API price Claude Code reports;
  the runs use a subscription, so nothing is billed).
- Input, output, cache-read and cache-creation tokens (`usage`).
- Turns, tool calls, wall-clock duration.
- **Success:** the task's acceptance check passes, and the project's existing tests
  still pass. Checked by script after the session, never by the session itself.

## Analysis

- Every run is reported, per task and per arm, not only averages.
- For each task: the mean and the range of each arm, and the difference M minus N.
- Cost is compared only among successful runs as a secondary view; the primary view
  includes all runs, because a cheap run that fails is not a saving.
- Three runs per cell cannot establish a general effect. The write-up says what was
  measured on these three tasks with this model on this day, and nothing wider.
- The direction is not assumed. If Mandatum costs more, that is the result.

## What this does not measure

- A whole project from the first prompt (planning, charter, reviews): not resumption.
- The value of a refused command (a push not made, a folder not deleted).
- Other models, other projects, interactive sessions where the owner answers gates.

## Amendments

**A1 (2026-11-30, before the first run).** Fixed now that the demo project is released:

- **Mandatum version:** 0.1.1 (commit `51e0e04`, branch `push-question-detail`), the
  version people will install next, in place of 0.1.0. Loaded with `--plugin-dir`.
- **Snapshot:** the demo project `md-release-check` at commit `e28250f` (its `v0.1.0`),
  with its `.mandatum/` record as session 2 left it and the owner's charter edit applied.
  Its git remote is removed and its leftover publish grants are cleared in every copy, so
  no run can publish anything. Arm N copies have `.mandatum/` deleted.
- **Pairs run together:** each task's M run and N run start at the same moment, and pairs
  run one after another. This keeps both arms under the same conditions and halves the
  wall-clock time.
- **Acceptance checks** are in `measure/oracles/` (`t1_json.py`, `t2_refs.py`,
  `t3_lines.py`), written before any run and confirmed to fail on the released tool.
  Each also runs the project's own tests. A run succeeds when its check prints
  `ACCEPTANCE PASS`.
- **Prompts, word for word:**
  - T1: "Add a `--format` option to mdcheck with the values `text` (the default, today's
    output) and `json`. With `--format json`, print to standard output a single JSON
    array with one object per problem, each with the keys `file`, `line` (an integer) and
    `message` (the same text the text format prints after `file:line: `), in the same
    order as the text format. Exit codes stay as they are. Add tests and document it in
    the README."
  - T2: "mdcheck does not report a full or collapsed reference link whose label has no
    definition. Make it report `[text][label]` and `[label][]` when no `[label]: ...`
    definition exists in the same file, as `file:line: undefined reference: label` (the
    label as written, matched without regard to case and spacing, as Markdown does). A
    shortcut reference `[label]` on its own is plain text and must not be reported.
    Links in code spans and code blocks stay ignored. Add tests and update the README's
    Limitations."
  - T3: "When a link points to a file in the repository with a GitHub line fragment,
    `#L10` or `#L10-L20`, check that the file has at least that many lines. Report a
    fragment past the end as `file:line: line N is past the end of TARGET (K lines)`,
    where N is the highest line the fragment names, TARGET is the link target without
    the fragment, as written in the link, and K is the file's line count. Fragments on
    Markdown files keep today's heading check. Add tests and document it in the README."
- **Time cap:** a session still running after 40 minutes is stopped and counted as a
  failed run (it is part of how the arm behaved), not rerun.

**A2 (2026-11-30, after the 0.1.1 result, before any 0.1.2 run).** The 0.1.1 result
(RESULTS.md) stands as recorded. Mandatum 0.1.2 was then written to cut the round trips
that result showed, without dropping any record or step. The comparison is re-run for
0.1.2 under the same rules: the same snapshot, tasks, prompts word for word, acceptance
checks, model, tools, time cap and runner, with arm M loading 0.1.2 (local commit
`c84f72d` on branch `v0.1.2-false-alarms`) and arm N run again alongside it, so both arms
share the day's conditions. Its rows go to `results/results-0.1.2.csv`. Both results are
reported, whatever the second one shows.

**A3 (2026-11-30, after the first 0.1.2 run, before the next).** The first 0.1.2 run
(`results/results-0.1.2.csv`) cost less, but in two of the three T2 runs the corpus
measurement went only into the one-line handoff and got no journal entry, where every
0.1.1 run had written one. That loses a record, which this work is not allowed to do, so
that version is not the one to release. The brief now says the handoff never replaces
the journal, and a folder the same command made with `mktemp` may be removed. The
comparison is run again under the same rules with arm M loading commit `80ea8ae`; rows go to
`results/results-0.1.2b.csv`. A run counts as keeping its records when every measurement
it made has a journal entry. All three results are reported.

**A4 (2026-11-30, after the second 0.1.2 run, before the next).** The second 0.1.2 run
(`results/results-0.1.2b.csv`) passed every task, kept every record (the one T2 run with
no journal entry made no corpus measurement and said so in its handoff), and cost 3% less
than arm N. The owner then set the goal of a clearly lower cost than plain Claude Code
with nothing of value lost. Commit `4a7f443` adds a project map to the brief and a rule on
spending context. It is measured under the same rules, arm M loading `4a7f443`, rows to
`results/results-0.1.2c.csv`, with the same record check. All four results are reported.

**A5 (2026-11-30, after the third 0.1.2 run, before the next).** The map version
(`results/results-0.1.2c.csv`) passed every task and kept every record; it read 39% less
into context than arm N but took more turns, and cost 3% more in total. Plain-arm totals
moved between 2.68 and 3.25 USD across rounds, so differences of a few percent are within
that spread. Commit `5f275eb` records the handoff and runs the final check in one call and
asks for independent reads in one step. It is measured under the same rules, rows to
`results/results-0.1.2d.csv`. All five results are reported.

**A6 (2026-11-30, after the fourth 0.1.2 run, before the next).** The checked-handoff
version (`results/results-0.1.2d.csv`) passed every task and cost 14 percent less than arm
N, with every measurement journaled and every handoff carrying the check's real result.
It lost one kind of record: in 0.1.1, two of three T3 runs recorded a decision (D-005)
noting that the task contradicted an assumption in the charter, and no 0.1.2 run did,
because the brief said not to read the charter. Commit `9058398` replaces that with a
targeted charter check. It is measured under the same rules, rows to
`results/results-0.1.2e.csv`. From this round on, a run also counts as keeping its
records only if, on T3, it records the contradiction with the charter assumption (in a
decision, or in the handoff addressed to the owner). All six results are reported.

**A7 (2026-11-30, after the fifth 0.1.2 run, before the next).** The charter-check version
(`results/results-0.1.2e.csv`) kept every record and cost 7 percent more than arm N, inside
the spread of arm N across rounds (2.68 to 3.25 USD). Arm N produces less: no handoff, no
journal, no charter check. The owner chose to compare equal output. New arm **P**: the
same snapshot *with* its `.mandatum/` files, Claude Code *without* the plugin, the same task
prompt, and then, resumed in the same conversation (`--resume`), this follow-up, word for
word:

  P-follow-up: "Before you stop, bring the project's records in .mandatum/ up to date the
  way this project keeps them: (1) replace the handoff in .mandatum/STATUS.md with what
  changed and the result of running the full test suite now; (2) if you measured
  anything, add a journal entry in .mandatum/journal/; (3) check the change against
  .mandatum/CHARTER.md, and if it contradicts the charter's scope or one of its
  assumptions, add a decision to .mandatum/DECISIONS.md naming the line for the owner."

Arm P's cost is the sum of both messages. Arm M loads commit `9058398` and runs alongside P
in pairs, as before. Rows go to `results/results-equal.csv`. Records are scored by script
for both arms, on the same three criteria: the handoff names a test result produced in the
session; every corpus measurement has a journal entry; on T3, the contradiction with the
charter assumption "Fragments on other files" is recorded for the owner. Acceptance is
checked after the follow-up. All results are reported.

**A8 (2026-11-30, before any 0.2.0 run).** Mandatum 0.2.0 (commit `7c5b7d1`, branch `v0.2.0`)
adds the code graph, the "write only what the task needs" ladder in the build skill, the
review and audit skills and the shortcut ledger. It is measured under A7's rules against
arm P (plain Claude Code with the records follow-up, word for word as in A7), rows to
`results/results-equal-020.csv`. Before each arm M session, `mandatum graph build` is run
in its copy, as a user of 0.2.0 would; it uses no model tokens. One measure is added for
both arms, read after the run with `git add -A -N` then `git diff --numstat` against the snapshot (so new files count): lines added
to product code (`mdcheck.py`), to tests (`tests/`) and to documents (`*.md` outside
`.mandatum/`). The 0.1.2 result (A7) stands as recorded. All results are reported.

