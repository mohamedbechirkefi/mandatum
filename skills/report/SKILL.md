---
name: report
description: Write documents whose every number and claim can be traced - reports, papers, READMEs, landing-page copy, articles and release notes - drafted while the work happens, with a claims register, source-bound figures and prose free of machine mannerisms. Use when writing or revising any document that states results or makes claims to outside readers, when the user asks for a "report", "write-up", "paper", "README", "article", "post", "summary of results", or when a phase with a written output is being closed.
---

# Report

A document is where a project's mistakes become public. The rules here keep three things
true: every number can be followed back to raw data, every claim has stated evidence and
a stated limit, and the text reads as written by someone who understood the work.

## Write as the work happens

Draft each section in the phase that produces it: the method before the experiment
runs, the protocol before the data exists, results from the stored result files. Writing
after the fact reconstructs motives and loses the dead ends. A phase with a written
output is not closed while that writing is owed.

## Numbers

1. **Derive, then render.** A script reads raw results and writes a result file (CSV or
   JSON). The document takes its figures from that file. Nothing is typed in from memory
   or from a terminal.
2. **Exact values, rounded once.** Compute differences and ratios from unrounded values
   and round only for presentation. A percentage computed from two rounded figures is a
   different number.
3. **Bind each paragraph to its source.** Put `<!-- src: results/file.csv -->` (or
   `% src: ...` in LaTeX) directly above a paragraph or table that states figures.
4. **Trace before showing anyone.** `mandatum trace` must end in `TRACE PASS`. See
   `/mandatum:verify` for what the trace can and cannot show.
5. **Regenerate the words with the numbers.** When a result changes, every sentence and
   caption that states it is re-read. Stale prose around a fresh table is the commonest
   error in a revised report.
6. **Numerals that are not results** (two typefaces, three phases) are written as words,
   so they are not mistaken for results by a reader or by the trace.
7. **Uncertainty travels with the value.** A mean without its spread, its number of runs
   and how they were paired is not reportable. One seed supports no conclusion.

## Claims

Before a claim is published it gets a row in `.mandatum/CLAIMS.md`: the claim as worded,
the evidence (journal entry, result file, test), where it appears, and its limit. The
limit column is never empty. No row, no claim.

- State the comparison fairly: the same budget, data and number of attempts on both
  sides. A weakened baseline invalidates the result.
- Report negative results and what did not work. Leaving them out is a claim that they
  did not happen.
- Do not claim what was not run. "Designed to" and "expected to" are not results; if a
  head-to-head has not been run, say that it has not.
- When evidence changes, update or withdraw the row first, then the text.

## Structure and depth

A report stands alone: a reader with no access to the repository can follow it. Keep
internal ids, file paths and session jargon out of the body; put provenance in an
appendix. A result paragraph runs in this order: what was observed, how large it is and
how sure, what it means, where it stops being true.

Depth comes from that fourth sentence and from the method, not from length. If the owner
set a depth in the charter's quality bar, meet it with content.

## Prose

Readers notice machine mannerisms at once and discount everything near them.

- No em dashes. No "not X but Y" constructions in series. No stacked triplets. No filler
  adverbs. No bold run-in labels starting paragraphs.
- Say the thing. Cut the sentence that announces what the next sentence will say.
- Define a term once and use the same term afterwards.
- Approvals and decisions are summarised formally ("the owner approved the protocol on
  12 March"), never pasted from chat.

`mandatum prose <files>` counts the mechanical tells from `prose.banned` in the config
and ends in `PROSE PASS` or `PROSE FAIL`. A pass means the listed phrases are absent. It
does not mean the text is good or true: a filter that flags nothing has read nothing.
Read the text.

## Render pass

For anything typeset (PDF, slides, a web page), read the rendered output page by page:
clipped tables, headings stranded at the foot of a page, figures far from their
reference, links that are not clickable, tables that should break across pages.
Reproduce every figure from its stored data before rendering it.

## Translations and copies

When a document exists in more than one language or format, numbers and claims are
identical across them, and they are released together. Comparing two copies cannot
detect an error they share, so trace each against the sources.
