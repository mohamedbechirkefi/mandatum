# Mandatum and Superpowers

Written on 2026-11-29 against Superpowers version 7.0.2 (commit `22f0b46`), read from a
local clone of its public repository, and Mandatum version 0.1.0. Both are MIT
licensed. Superpowers moves quickly; check its repository for what has changed since.

This page compares what each plugin contains. It does not report outcomes: **no
head-to-head run has been made**, so nothing here shows that either one produces better
work. The protocol for such a run is in [evals/README.md](../evals/README.md).

## Different jobs

Superpowers is a library of working methods for a software task: brainstorm a design,
write a plan, implement it with test-driven development and subagents, review it,
finish the branch. Its unit is the task or the plan.

Mandatum is a governance layer for a project that runs over many sessions: a charter,
phases with exit criteria, state on disk, an owner's gates enforced by hooks, and an
evidence trail. Its unit is the project.

They can be installed side by side. A reasonable setup uses Mandatum for the charter,
state, gates and release, and Superpowers' test-driven development and subagent loop
inside a phase.

## What each contains

| | Superpowers 7.0.2 | Mandatum 0.1.0 |
| --- | --- | --- |
| Skills | Fifteen | Eleven |
| Hooks | One, at session start, which loads its entry skill | Three: session start, before tool use, and stop |
| Enforcement outside the model | None; every rule is an instruction | Gates on pushes, deletions, spending, frozen paths and its own controls are decided by hook code |
| State across sessions | Specs and plans saved under `docs/superpowers/`; a per-plan ledger lets plan execution resume | Project-level status file, gate ledger, decision log, journal, claims register and handoff archive, kept on disk; the status file and the pending gates are loaded at every session start |
| "Done" | Verification-before-completion skill; a completion contract per task | The same discipline, plus phase-level exit criteria written before the work and checked one by one |
| Owner approvals | Asked for by instruction at defined points | Asked for by hook at the action itself; standing grants for routine ones |
| Decision records | Decisions made while executing a plan go in that plan's ledger | Append-only project log with rejected alternatives and who had authority, ids allocated under a lock |
| Numbers in documents | Not covered | Trace tool that checks decimals, percentages and integers of four or more digits against result files |
| Release checks | Finishing-a-branch skill (merge, pull request, keep or discard) | Scan of tracked files for secrets and personal data, identity and branch checks, named-ref push rules |
| Design and report writing | Not covered | A skill each |
| Scope | Software development | Software, studies, data work, documents |
| Helper code | Shell and Node scripts for its harnesses | Python command-line tool, standard library only, usable without Claude |
| Subagents | Detailed implementer and reviewer loop with a capped fix loop | Briefing template, isolation rules and one adversarial reviewer agent |
| Agents supported | Sixteen install targets listed in its README, with Windows handling | Claude Code only; Windows untested |

## Where Superpowers is ahead

This list is not a courtesy. These are real advantages, and several matter more to most
users than anything Mandatum adds.

- **Evidence that its skills work.** Its skill behaviour is tested with an evaluation
  harness kept in a companion repository, and its test directory covers many agent
  harnesses. Mandatum's skills have not been tuned on graded runs at all.
- **Maturity and reach.** Its repository showed about 330,000 stars on the day this page
  was written, it releases often, and it works across many coding agents. Mandatum is a
  first release by one author, used on one platform.
- **The subagent development loop.** A fresh implementer per task, a reviewer, and a
  fix loop capped at five rounds with escalation to a stronger model is more developed
  than anything in Mandatum's `build` skill.
- **Test-driven development and debugging depth.** Its skills on these are longer,
  older and more battle-tested.
- **Zero configuration.** It works in any repository with no setup. Mandatum asks a
  project to opt in and to keep a directory of state.
- **Self-diagnosis.** It ships a skill for diagnosing its own misbehaviour.

## Where Mandatum does something Superpowers does not

- **A hook, not a sentence, stands in front of irreversible actions.** A push, a
  recursive delete or a write to a frozen file is put to the owner by code that runs
  whether or not the model remembered the instruction. This is a guard rail and not a
  sandbox; the README states what it misses.
- **A project survives the conversation.** A new session is given the status file at
  start and can continue from one word, including knowing what is waiting on the owner
  and what was not verified last time.
- **Sizing and a question budget.** The start skill decides first whether the work
  needs any ceremony, asks only questions whose answers change the outcome, and records
  the defaults it took so they can be corrected afterwards. Small changes bypass the
  process by design.
- **An evidence trail.** Journal entries with the expectation written before the run,
  a claims register where every claim has a stated limit, and a mechanical check that
  numbers in a document exist in result files.
- **Release hygiene as a tool.** A scan of what is actually tracked, runnable in CI.
- **Work that is not code.** Studies, reports and interfaces are first-class.

## What would settle it

A controlled run: the same tasks, the same model, the same budget, with no plugin, with
Superpowers and with Mandatum, scored on criteria fixed in advance. That protocol is
written and has not been run. Until it has, the honest summary is that the two plugins
solve different problems, Superpowers has evidence and adoption behind it, and
Mandatum has enforcement and continuity that Superpowers does not attempt.
