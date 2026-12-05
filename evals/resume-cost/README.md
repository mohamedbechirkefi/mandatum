# Resume cost: what Mandatum costs against plain Claude Code

A measurement of the tokens and money a fresh Claude Code session spends to pick up a
half-finished project and do its next step, with and without Mandatum. Run on
2026-11-30, under a protocol written before the first run.

**Result.** On these three small tasks, Mandatum 0.1.1 cost 22% more than plain Claude
Code given the same task. Plain Claude Code also produces less: no handoff, no journal
entry, no check against the charter. When it is asked for those records in a follow-up
message, Mandatum costs 40% less (0.1.2) and 45% less (0.2.0), with every task passed
and every record kept in both arms.

| File | What it holds |
| --- | --- |
| [PROTOCOL.md](PROTOCOL.md) | The question, arms, tasks, checks and rules, written before any run, with amendments A1 to A8 dated and explained |
| [RESULTS.md](RESULTS.md) | Every round, including the two that saved money by losing a record, and the correction of a double-counted cost |
| [oracles/](oracles/) | The scripts that decide whether a task passed. They run after the session, never inside it |
| [results/](results/) | One row per session: cost, tokens, turns, time, pass or fail, and for the equal-output rounds the three record checks |

The rounds and their files:

| Round | File | Arms |
| --- | --- | --- |
| 0.1.1, as released | `results.csv` | M (Mandatum) and N (plain, same task) |
| 0.1.2 iterations, in order | `results-0.1.2.csv`, then `b`, `c`, `d`, `e` | M and N |
| 0.1.2 equal output (A7) | `results-equal.csv` | M and P (plain, same task plus the follow-up asking for the records) |
| 0.2.0 equal output (A8) | `results-equal-020.csv` | M and P |

The two `*-as-first-computed.csv` files are kept on purpose. They add the cost of arm P's
task message to the cost reported after its follow-up, but Claude Code reports a resumed
session's cost cumulatively, so the task was counted twice. RESULTS.md explains the
correction.

**Setup.** Claude Code headless (`claude -p`), `--model sonnet` in every run, the same
allowed tools in every arm, a fresh copy of the project per run, arms interleaved. Costs
are the notional API prices Claude Code reports; the runs used a subscription. The
project is [md-release-check](https://github.com/mohamedbechirkefi/md-release-check) at
`v0.1.0`; the three tasks and their acceptance checks are in PROTOCOL.md.

**Not included.** The session logs and per-run project copies stayed on the machine that
ran them, and the runner script was not kept. The `log` column names where each log was.

**Limits.** Three runs per cell, three small and fully specified tasks, one project, one
model, one day. This measures these tasks, not long projects, other models or
interactive sessions. In the 0.2.0 round no session used `mandatum graph`, so none of the
saving is the graph's.
