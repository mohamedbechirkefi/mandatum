---
name: decide
description: Record a decision so a later session knows what was chosen and why, put pending choices to the owner on a single decision sheet they can answer with letters, and file gate requests. Use when a real alternative was rejected, when the plan changes, when the owner approves or refuses something, when several questions for the owner have piled up, when the user asks "what do you need from me", "what's blocked", "what are my options", or when work reaches a gate.
argument-hint: "[title of the decision]"
---

# Decide

Code and history show what was done. They do not show what was rejected, or who had the
authority to choose. Six weeks later that is the part everyone needs, and the
conversation that held it is gone.

## What deserves a record

Record it when a reasonable person could have chosen otherwise and the choice constrains
later work: an architecture or library choice, a scope cut, a change to a phase doc or
an exit criterion, a default taken on the owner's behalf that would be costly if wrong,
and every answer the owner gives at a gate. Do not record routine edits.

## Writing one

```
mandatum decision "Use SQLite instead of Postgres for the first version"
```

This appends a skeleton to `.mandatum/DECISIONS.md` and prints its id (`D-NNN`). Always
take the id from the command: it allocates under a lock, and hand-numbering collides
when two sessions are open. Then fill the skeleton:

- **Context**: the situation and the evidence, with paths to the journal entry or
  measurement.
- **Decision**: one sentence, in the present tense.
- **Why (alternatives rejected)**: each alternative and the reason it lost. This is the
  section that earns the record.
- **Consequences**: what this makes easy, what it makes hard, how to undo it.
- **Gate and authority**: who decided. If the owner did, quote their words exactly and
  give the date. If you took a default, say so.
- **Links**: phase, journal entries, files.

The log is append-only. To change a decision, write a new one that supersedes it by id.

## Reading the owner's words

Authority comes only from what the owner actually said. Quote it; do not upgrade it.

- "Looks good" about a draft is not approval to publish it.
- Approval of one item does not extend to the next similar item.
- A short go-ahead after a long list covers what you can defend as its plain meaning.
  State your reading back in one line before acting, and record that reading.
- Silence is not an answer. An unanswered question stays open.

## The decision sheet

When more than a couple of questions are waiting, do not drip them into the
conversation. Write one sheet from `.mandatum/templates/decision-sheet.md` into
`.mandatum/sheets/<date>-<slug>.md`, with today's date in place of `{date}`:

- **Part A, blocking**: each with what it unblocks, lettered options, the recommended
  one first, the cost and reversibility of each, and what stays parked if unanswered.
- **Part B, gates reached**: exactly what would be done, in words narrow enough that
  approving it cannot be stretched.
- **Part C, defaults taken**: choices already made because they were cheap to reverse,
  with how to reverse each. The owner answers only if one is wrong.
- **Part D, for information**: findings that change the picture and need no decision.

A good sheet can be answered in a minute ("A1 a, A2 b, B all yes except B3"). Give a
recommendation for every item; an owner handed a neutral menu has to redo your analysis.
When the answers arrive, record each as a decision with the owner's words, update the
gate ledger, and unpark what they unblock.

## Gate requests

```
mandatum gate PUBLIC "Push v0.3 to the public repository, branch main"
```

This adds a row to the gate ledger in STATUS.md. Then set the phase to `gated(PUBLIC)`
and route to other work. Word the item as the exact action; a vague item produces a
vague approval that cannot safely be acted on.

## Incidents

When the process itself caught something, missed something, or cost real overhead, add a
dated line to `.mandatum/INCIDENTS.md`: what happened, what caught or missed it, what
changes. A quiet session adds nothing. This log is how the method improves instead of
only accumulating rules.
