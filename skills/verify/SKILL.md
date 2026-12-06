---
name: verify
description: Prove that work is done before saying so - run the check, read its own result line, try to break the claim, trace every number to its source, and state plainly what was not verified. Use before claiming a task, fix, phase or release is complete, before closing a phase, before committing, whenever the user asks "is it done", "does it work", "are you sure", "check this", and whenever a subagent reports success. To review a change or a whole repository, use /mandatum:review or /mandatum:audit.
---

# Verify

"Done" is a claim, and a claim needs evidence produced now, by you, that would have come
out differently if the claim were false.

## Evidence rules

1. **Run it fresh.** A result from earlier in the session, or from before your last edit,
   is about different code.
2. **The check's own verdict is the result.** Read the suite's summary line or the exit
   code. An empty search, a quiet log or a truncated tail is not a pass.
3. **Do not launder the exit code.** `check | tail` reports whether `tail` worked. Run
   the gate command bare, or capture its status explicitly.
4. **Know what ran.** Confirm the test count is what you expect, that the run imported
   the code you edited, and that nothing was skipped or deselected silently.
5. **Quote, do not paraphrase.** When reporting, give the command and its literal last
   lines.
6. **A check that cannot fail proves nothing.** If you are not sure a test exercises the
   change, break the code on purpose, watch the test fail, and restore it.

## Try to refute it

Spend a few minutes as someone who wants the claim to be false:

- Which input was not tried? Empty, huge, malformed, concurrent, repeated.
- Does it work from a clean checkout, or only in this working tree with its leftovers?
- Was the thing run end to end, or only scored by a checker? A score supports a claim
  only after an execution has.
- Are results that should differ suspiciously identical? Is a score suspiciously perfect?
- Does the document, README or status line still describe what the code now does?

For anything that closes a phase, supports a public claim or is hard to undo, use the
`refuter` agent as well, in the foreground, and wait for its report. Give it the artifact
and the bar, not your conclusion. Then check each of its findings yourself before acting:
refuters produce false positives with the same confidence as true ones.

## Numbers

Every figure that appears in a document must be found in a result file, and the result
file must be derived from raw data by a script that can be run again. The tool below
checks part of that: numbers with a decimal point, percentages, and integers of four or
more digits. It does not check smaller integers ("41 of 87 games"), and it skips years,
dates, versions and section numbers. Check the small counts by reading.

```
mandatum trace --docs "paper/*.md" --sources "results/**/*.csv" "results/**/*.json"
```

The last line is `TRACE PASS` or `TRACE FAIL` with the unmatched figures listed. Bind a
paragraph to its source with a comment directly above it, `<!-- src: results/table.csv -->`,
so that a figure is only accepted from the file it is supposed to come from. With
`--strict`, figures in unbound paragraphs fail.

Know the limit: the trace matches by value. It shows that a figure exists in a source,
not that it is the right figure for the sentence. Bindings narrow that gap; reading the
sentence against the table closes it.

Figures the tool flags that are genuinely not results (a price quoted from a source, a
port number, a sample size fixed by the protocol) go in `.mandatum/trace-allow.txt` with
a reason on the same line. Entries without a reason are ignored.

## Closing a phase

Go through the exit criteria one at a time. For each, record in the phase doc: the
command, the literal result, the date. A criterion met "in spirit" is not met; either
meet it, or take the change to the owner as a revision of the criterion.

## Report what is not verified

End every verification with two short lists:

- **Verified now:** what you ran and saw.
- **Not verified:** what rests on a subagent's report, on an earlier run, on reasoning
  without a run, or on something only a person can judge (how a page looks on a real
  phone, whether prose reads well, whether an outside reader would be convinced).

Self-review shares the author's blind spots, even when it is adversarial. Saying so
plainly is part of the result, and it tells the owner exactly where to look.
