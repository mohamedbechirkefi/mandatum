# Field rules

Each rule below was written after something went wrong on a real project run with this
method. The failure is given first because a rule without its failure reads as ceremony
and gets skipped. Read the section that matches what you are about to do.

Contents: commitments before observations; verification; numbers and documents; git and
release; parallel work and subagents; shell and tooling; screenshots and interfaces.

## Commitments before observations

The idea behind most of this file: anything you commit to after seeing the result is
shaped by the result. Write the expectation, the threshold and the test first.

1. **A decision rule written after reading the outputs scored perfectly on those outputs
   and zero on held-out data.** A rule tuned on what you have seen is an estimate until it
   is run once on data frozen beforehand.
2. **A rejection criterion said "meaningful difference" with no number.** Every threshold
   that will decide something is given a number before the data exists.
3. **A draft protocol waited on a measurement that waited on the frozen protocol.**
   Distinguish the draft from the freeze: drafting can proceed in parallel with measuring;
   the frozen version carries measured values and never placeholders.
4. **A baseline turned out weak after the comparison was frozen.** It was not retuned.
   Diagnose it, report it as a limit, and let the reader discount the result.
5. **Architecture and stack arguments went in circles.** Settle them by measurement: a
   short spike with a number at the end beats a long comparison of opinions.

## Verification

6. **A review by a fresh agent found dozens of defects in plans the author had already
   checked, including a deadlock between two phases and false statements about a system
   the plan depended on.** Have plans attacked before executing them, and check every
   statement about an external system against that system's code or documentation.
7. **A hand-written test corpus disagreed with the engine, and the corpus was wrong.**
   When two sources disagree, neither is aligned to the other automatically. Each
   disagreement is investigated and its resolution is journaled.
8. **A characterisation test failed because its assumption had gone stale.** Extend or
   correct the check with a recorded reason. Never relax or delete a failing check to get
   to green.
9. **Three "independent" random seeds returned identical results because a silent NaN
   collapsed them.** Identical results from runs that should differ are an alarm. Failures
   halt loudly.
10. **An identifier computed in a pilot was published as the production one.** Re-derive
    hashes, counts and identifiers from the production artifact at the time of writing.
11. **A plan was scored correct by a checker, and the application could not execute it.**
    A score supports a claim only after the thing has been run end to end.
12. **A forbidden-phrase filter passed eighteen texts that were false.** A filter that
    flags nothing has read nothing. Prose needs a reader; "no hits" is not "checked".
13. **A check that the author ran on its own work passed layout and prose defects the
    owner saw at once.** Self-review, even adversarial, shares the author's blind spots.
    Say plainly what only a person has not yet looked at.

## Numbers and documents

14. **A cost table divided a five-run total by three, and another row was typed in from a
    pilot.** Every number in a document comes from a result file that derives it from raw
    data, and the paragraph names that file. `mandatum trace` checks it.
15. **A percentage was computed from two already-rounded values.** Derive from exact
    values and round once, at presentation.
16. **A generated caption still described the previous numbers.** Prose that states
    numbers is regenerated or re-read whenever the numbers change. A translation check
    cannot see staleness that both languages share.
17. **Reproducing a figure from its data file exposed an early return that had skipped
    writing some records.** Reproduce from the stored data before rendering anything.
18. **A number audit tripped on font weights and a licence version.** Write numerals that
    are not results as words, or put them where the audit does not look (code spans).
19. **A rendered report had clipped tables, headings stranded at the foot of a page, raw
    chat quoted as approvals, and references that were not links.** Read the rendered
    output page by page. Summarise approvals formally. Make tables breakable and
    references clickable.
20. **A report at half the needed depth read as stitched notes.** A report is a
    standalone document: no internal paths or ids in the body. A result paragraph runs
    observation, magnitude with uncertainty, interpretation, limit. Padding is not depth.
21. **Machine mannerisms in prose were noticed immediately by readers.** No em dashes, no
    "not X but Y" constructions in series, no stacked triplets, no filler adverbs, no bold
    run-in labels. `mandatum prose` counts the mechanical ones.

## Git and release

22. **A chain of commands failed after a checkout, and the push at the end of the chain
    published unreleased work to a public branch.** Push named refs
    (`git push origin main:main`), as its own command. Check the current branch after any
    failed chain. The gate hook refuses unnamed and chained pushes for this reason.
23. **Commits appeared under the wrong account.** One identity per project, written in
    the charter and in `release.identity`. Check `git config user.name` before the first
    commit. Never rewrite published history to repair an author.
24. **A loop that pushed many repositories was refused, then retried in other forms.** One
    repository per command. A refused push is not retried in another shape. Afterwards,
    read the remote head back and compare it with the local one.
25. **A file listed in `.gitignore` was already public because it had been committed
    earlier.** Before asking the owner whether something may be published, check what is
    tracked (`git ls-files`) and what a clean clone contains.
26. **A personal address and a home directory path were found in tracked files just
    before release.** Scan what is tracked, not the working tree: `mandatum release-check`.
27. **A licence was assumed permissive.** Read the actual licence of anything reused, and
    of the remote you are publishing to. The choice of licence is the owner's.
28. **An archived repository rejected a push.** Unarchive, push, re-archive, each as its
    own approved step.

## Parallel work and subagents

29. **Two sessions took the same decision id.** Ids come from `mandatum decision`, which
    allocates under a lock. State files have one writer at a time; fold your updates in
    last.
30. **Two agents worked in one tree and one commit swept up the other's unfinished
    line.** Partition files between agents or give each a worktree. Commit explicit paths,
    never `git add -A`, when anyone else is working in the tree.
31. **A test harness overwrote forty-seven screenshots that a review had already cited.**
    Never write into a directory that a review or report cites as evidence. Check
    `git status` before each commit.
32. **Subagents whose report file was refused found another way to write it.** A refused
    write is never worked around. Reports come back as text; the coordinator writes them
    after checking the numbers.
33. **Subagent summaries said "all tests pass"; the first independent re-run showed
    collection errors.** A subagent's report is a claim. Only what the coordinator re-ran
    is verified, and the handoff says which is which.
34. **Tests ran through an editable install that pointed at another revision.** Confirm
    which code a test run actually imported before trusting its result.
35. **Timing measurements taken while other agents were running were useless.** Wall-clock
    measurements run alone, on a quiet machine, by the coordinator.
36. **Agents killed processes and reset work they had not created.** A delegated brief
    says: one scope; no kill, delete, reset, clean or stash outside it; stop if an
    instruction cannot be applied as written.

## Shell and tooling

37. **An empty search result was read as a pass.** The check's own PASS line or exit code
    is the result. The absence of matching output proves nothing.
38. **A type check piped through a filter returned the filter's success.** Do not pipe a
    gate command into something that replaces its exit code.
39. **A cleanup by pattern deleted results, and an application that looked like a stray
    download was load-bearing.** Delete only files listed by name, after looking at them,
    and only ones this session created unless the owner says otherwise.
40. **The system package manager was unusable.** Keep tools the project needs in a
    repository-local directory with pinned versions. Prefer dependency versions that have
    been out for at least two weeks.

## Screenshots and interfaces

41. **A layout defect existed only in full-viewport captures and was nearly "fixed" in
    the product.** A screenshot is a measurement with its own error. Probe the computed
    style and a clipped capture before changing the product.
42. **Captures were taken before animations had finished, and phone layouts were guessed
    from a resized desktop window.** Capture at a real phone width, give animations time
    to finish, and look at the images yourself, twice, critically.
43. **Several products shipped with one shared look and the owner rejected all of
    them.** Each product gets its own design plan before any code: palette, two typefaces,
    wireframe, motion plan, and one memorable thing. See `/mandatum:design`.
44. **A redesign changed a displayed number.** A visual change never alters a number, a
    fixture or an accessible name. The accessibility check must print its own PASS line.
