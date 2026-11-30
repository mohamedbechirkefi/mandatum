# Changelog

## Unreleased

- The question for a single named push now says what it would publish, read from the
  local repository without fetching: the commit each source names and its subject, the
  destination, the commits the remote does not have as of the last fetch (up to five
  listed), whether the push is a fast-forward, and the checked-out branch. Tags and
  force pushes are described too. When git cannot answer, the question is unchanged.

## 0.1.0 (2026-11-30)

First public release.

- Eleven skills: start, continue, phase, build, verify, decide, release, design, report,
  closeout, grant.
- One agent: refuter.
- Three hooks: session brief, owner gates before tool use, closeout reminder at stop.
- Command-line tool `mandatum`: init, status, decision, journal, gate, handoff, grant,
  check, trace, release-check, prose, doctor.
- Protocol for a head-to-head evaluation, written and not yet run.
