# Debugging

Fixes made before the cause is known tend to move the failure somewhere harder to see.
The order below is slower for the first ten minutes and faster for everything after.

## 1. Reproduce

Get a command that fails every time, or measure how often it fails. Write the command
down. If it cannot be reproduced, say so and gather more evidence (logs, the exact input,
the environment) before changing anything.

## 2. Read what it actually says

Read the whole error, the first error and not only the last, and the stack. Check the
obvious environmental causes before theorising:

- Which code actually ran? An editable install, a stale build or a cached module can
  point at another revision.
- Which directory was the command run in? Which branch is checked out?
- Did the check itself run? An empty result from a filter is not a pass, and a command
  piped into another reports the second one's exit code.

## 3. Find where it goes wrong

Narrow it: bisect the history, halve the input, or trace a value from where it is right
to where it is wrong. Compare with a case that works and list every difference.

## 4. State the cause in one sentence

"X happens because Y, which I can see in Z." If you cannot write that sentence, you are
not ready to fix it. Write the failing test that captures the cause.

## 5. Change one thing

Make the smallest change that addresses the stated cause. Run the failing test, then the
whole suite. If it did not work, undo the change before trying the next idea, so that
attempts do not pile up.

## 6. After three failed fixes, stop

Three fixes that each revealed a new problem somewhere else mean the design is wrong, not
the line. Stop, write down what was tried and what each attempt showed, and raise it with
the owner as a design question.

## Alarms worth knowing

- Results that should differ and are identical (several seeds, several configurations):
  something upstream is constant, often a silent NaN, a cache, or a seed that is not
  being passed.
- A perfect score: suspect leakage or a check that tests nothing.
- A test that passes without the code it tests: it is not testing that code.
- An improvement right after you changed the evaluation: you changed the ruler.

## Record it

A bug that cost more than an hour gets a journal entry: symptom, cause, fix, and how it
could have been caught earlier. If the process should have caught it, add a line to
`.mandatum/INCIDENTS.md`.
