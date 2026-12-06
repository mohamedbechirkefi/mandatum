---
name: start
description: Set up a project to run under a mandate. Sizes the work, reads what already exists, asks the owner only the questions whose answers change the outcome, gives an honest assessment of the idea, proposes an architecture, and writes the charter, phase map and on-disk state that let any later session continue. Use when the user wants to start a product, study, tool or large feature ("let's build X", "new project", "plan this properly", "architect this", "is this worth building"), wants work that will span several sessions, or wants an existing repository brought under control.
argument-hint: "[what you want to build]"
---

# Start a mandate

A mandate is an agreement: the owner holds the intent, the standard and every commitment
that is hard to undo; you do the work and stop at those commitments. This skill writes
that agreement down once, so that it never has to be re-explained to a later session.

Request: $ARGUMENTS

## 1. Size it before anything else

Most complaints about planning tools come from running the full ceremony on small work.
Decide the size out loud, in one line, and let the owner correct it.

| Size | Looks like | What you set up |
| --- | --- | --- |
| S | Under half a day, no gate reached, nothing published | Nothing. Do the work, verify it (`/mandatum:verify`), stop. |
| Light | A day or two, one deliverable, but it publishes something or should survive a new session | A light charter: end state, out of scope, one stop rule, the gates that apply. No phase docs; the STATUS phases table holds the steps |
| M | Days, a few phases, one deliverable | Charter of one page, three to five phases |
| L | Weeks, measurements or public claims, many sessions | Full charter, phase docs, journal, claims register |

The owner can ask for light whatever the size ("keep it light"). For light, ask at most
two questions in one round, skip the refuter on the charter, and keep the charter to the
four sections above plus its Status and Amendments lines; the rest of this skill applies
in proportion.

If the project already has an approved `.mandatum/CHARTER.md`, this is not a start: use
`/mandatum:continue`. A `.mandatum/` with no charter, or with a draft one, is a start that
was not finished: carry on here from the step it reached.

## 2. Look before you ask

Read the repository, its README, tests, recent history and any plan the owner already
wrote. A question the repository could have answered costs the owner's patience and
teaches them the interview is filler. If the owner supplied a written plan, save it
verbatim under `.mandatum/` and treat it as the source for the charter; do not paraphrase
it out of existence.

## 3. Ask few questions, and only the ones that change the outcome

Budget: one round for M, at most two for L, at most four questions per round, asked
together. A question earns its place only if different answers would lead to a different
end state, scope boundary, constraint or gate. For everything else, take the sensible
default and write it in the charter's "Assumptions taken without asking" table with the
cost if it is wrong. The owner can then correct a line instead of sitting an exam.

The questions that usually earn their place:

1. **End state.** What exists and is true when this is finished, in a form a stranger
   could check?
2. **Audience and bar.** Who is it for, and what existing thing should it be as good as?
   A named reference is worth more than adjectives.
3. **Out of scope.** What should nobody build by accident?
4. **Constraints.** Money, deadline, stack, data rights, privacy, the identity used for
   commits and releases.
5. **Outward-facing.** What may leave this machine, and what never may?
6. **Stop conditions.** What result would make the owner shrink or drop the project?

Offer options with a recommended one first whenever the choice can be enumerated.

## 4. Assess the idea honestly

Before designing anything, say what you think of it: who already does this, what the
riskiest assumption is, what the cheapest test of that assumption would be, and what you
would cut. If the idea is weak as stated, say so and say what would make it stronger. The
owner decides; your job is to make sure they decide with the unflattering facts in view.
Do not promise outcomes you cannot control (adoption, acceptance, revenue).

## 5. Architect by measurement where you can

Where a real choice exists, lay out two or three approaches with their costs and what
each makes hard to undo, and recommend one. When the choice turns on a fact (will it be
fast enough, does the library do this, does the data exist), do not argue it: make the
first phase a spike that measures it. Record the choice with `/mandatum:decide`.

## 6. Write the state

Run `mandatum init --name "<project>"` (skip it if `.mandatum/` is already there), copy
`.mandatum/templates/CHARTER.md` to `.mandatum/CHARTER.md`, put today's date in place of
`{date}`, and fill it:

- **End state** lines are observable: a command that passes, a page that loads, a number
  with a bound. "Works well" is not an end state.
- **Phase map**: order phases so the riskiest unknown is tested first. Give each phase a
  one-line exit. A phase that cannot fail its exit is not a phase.
- **Stop rules** are written now, while nobody is tempted to bend them.
- **Invariants**: only the ones that apply. Common ones are listed in
  `/mandatum:continue` (reference: field rules).

Mirror the phase map into the Phases table of `.mandatum/STATUS.md`.

Then propose `.mandatum/config.json` settings that match the charter: frozen paths, spend
patterns, the release branch and identity. That file controls the gates, so the owner is
asked to confirm the write. That is intended.

## 7. Have it attacked, then get it approved

For M and L, give the draft charter to the `refuter` agent before showing it as final. A
charter is the document every later session trusts most, so its errors are the most
expensive ones. Fix what survives your check of the refuter's findings.

Show the owner the charter. When they approve, set `Status: approved (<date>)` on its
`Status:` line and record the approval with `mandatum decision "Approve the charter"`.
From then on the charter changes only through a dated entry under Amendments that the
owner accepts. A hook asks the owner before any direct edit of the approved charter; it
does not check the form of the amendment, so that part is yours.

Write the first phase doc with `/mandatum:phase`, write the handoff in STATUS.md, and
either begin or stop, as the owner prefers.

## Adopting an existing repository

Characterise before changing. Run the existing checks and record what passes and what
fails today in a journal entry (`mandatum journal baseline`). A failing check you
inherited is a finding to record, never something to fix silently on the way past. Make
"characterise" the first phase if the repository has no trustworthy tests.
