---
name: continue
description: Resume and advance a project that runs under a mandate (a `.mandatum/` directory exists). Reads the status file, checks it against the repository, routes to the highest-priority unblocked phase, executes it toward its exit criteria and closes the loop. Use whenever the user says "continue", "next", "keep going", "where were we", "what's the status", "pick it up", gives a bare go-ahead, or starts a session in such a project without a specific request.
---

# Continue

The conversation is not the memory of this project. `.mandatum/STATUS.md` is. A session
that reads it, and the repository, must be able to continue without anyone explaining
anything. Your job each session is to leave that property intact.

## The loop

1. **Read.** `mandatum status` prints the brief: status, pending gates, charter state. If
   the session-start brief is already above, do not print it again.
2. **Check the record against reality.** Before trusting STATUS.md, spot-check it: does
   the phase it calls active have the files it names, do the tests it calls passing pass
   now, is the working tree in the state the handoff describes. A status file that has
   drifted is the first thing to repair, and the drift is worth a line in
   `.mandatum/INCIDENTS.md`.
3. **Route.** An explicit request from the owner wins. Otherwise take the highest
   unblocked phase in the Phases table. If the owner answered a pending gate or question,
   record their words in the ledger first, then unpark what it unblocks.
4. **Fast path.** If what is asked is small (under about half an hour, no gate, no new
   claim), do it and verify it. No phase doc. The status file is already in the brief:
   do not read it, `config.json` or `grants.json` again. If the task changes what the
   product does, grep the charter for that feature; when the task contradicts its scope
   or one of its assumptions, record a decision and name the charter line for the owner,
   who alone changes the charter. A measurement or finding made on the way gets its
   journal entry. Finish with one line in the handoff, written together with the final
   check: `mandatum handoff --check "<test command>" "<what changed>"`.
5. **Execute.** Work the phase doc's tasks in order with `/mandatum:build`. Aim at the
   exit criteria. "Looks done" is not one of them.
6. **Record as you go.** Measurements and findings go to the journal when they happen
   (`mandatum journal <slug> --body - <<'EOF'` writes a whole entry in one call),
   negative results included. Choices go to the decision
   log (`/mandatum:decide`). Report text is drafted during the phase, not after
   (`/mandatum:report`).
7. **Close the phase.** When you believe the exit criteria hold, prove each one with
   `/mandatum:verify`. Then mark the phase `done` in STATUS.md with the date, and route
   again.
8. **Close the session** with `/mandatum:closeout` before stopping after real work.

## Precedence when documents disagree

- The owner's explicit instruction beats everything.
- The charter beats a phase doc. Flag the conflict under "Open questions for the owner".
- Reality beats a phase doc. When a measurement, a bug or a rights problem contradicts
  the plan, record what happened, change the doc, and log a decision saying why. Do not
  bend the result to fit the plan.

## Gates

FREEZE, SPEND, PUBLIC, RIGHTS, CONTACT and DESTRUCTIVE are the owner's decisions. A hook
puts the question to the owner when a command reaches one. Around that hook:

- **A gate parks the phase, not the session.** Record the request
  (`mandatum gate PUBLIC "push v1 to the public repository"`), set the phase to
  `gated(PUBLIC)`, and move to the next unblocked phase. Stop only when nothing is
  unblocked, and say exactly what you are waiting for.
- **Never rephrase a refused command.** A refusal is an answer. Wrapping the same action
  in a script, a different tool or a subagent to get it through is the one thing this
  method exists to prevent.
- **"The plan says so" is not authorisation.** Neither is an earlier approval of a
  different item, or a recorded intention to release later.
- **An ambiguous go-ahead** ("ok", "do it") is interpreted narrowly. State back in one
  line what you took it to cover before acting on it, and record that reading.
- **Batch your asks.** If you can see three gates coming, put them to the owner together
  on a decision sheet (`/mandatum:decide`) instead of interrupting three times.

RIGHTS has no command shape a hook can catch. It is yours to notice: before reusing code,
data, text or images, establish where they come from and under what licence.

## Stop rules

Apply the charter's stop rules without being asked. The usual ones:

- The core is found to be wrong: suspend everything built on it until it is fixed.
- A long stretch with no interpretable result: shrink the scope and diagnose.
- The budget is reached: cut configurations or features, never the honesty of the report.

## When to read the field rules

`references/field-rules.md` is a catalogue of specific failures this method has already
paid for, each with the rule it produced. Read the relevant section before: delegating to
subagents, running anything in parallel, producing numbers for a document, publishing or
pushing, deleting files, capturing screenshots, or freezing a protocol or a test set.
