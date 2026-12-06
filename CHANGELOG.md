# Changelog

## 0.3.0 (unreleased)

Improvements found by running Mandatum for real: twelve recorded sessions building a
game, two outside reviews, and the cost measurement.

- **A git push lock.** `mandatum init` installs a `pre-push` hook (`mandatum lock install`
  for existing projects). A push from a Claude Code shell goes through only if the gate
  allowed it or asked the owner about it in the same tool call; the gate leaves a ticket
  in `.git/` naming the remote, the full ref, the object and whether it may force. The
  next tool call removes it, so a push the owner declined cannot run later from a script,
  and one push run uses up that remote's tickets. Bulk pushes (`--tags`, `--all`) are
  covered only within their namespace and never for a delete. Pushes from the owner's own
  terminal are never stopped. This closes the main gap of a hook that reads command text:
  a push from inside a script. The visible ways around it (`--no-verify`,
  `core.hooksPath` in any spelling, another git config file through `GIT_CONFIG_GLOBAL`,
  `HOME` or `include.path`, unsetting or emptying `CLAUDECODE`, `env -i`, editing the
  hook, its tickets, `.git/config` or `~/.gitconfig`) reach the OWNER gate.
  `push.followTags` and mirror remotes are covered, and bundled short flags (`-fu`) are
  read as the flags they contain. `mandatum doctor` reports
  the lock. Two reviews with fresh context found eighteen defects in drafts of this
  release (among them a declined push a script could still send, and inline code that
  could delete a control file while counted as a read); all are fixed and each is pinned
  by a test.
- **Push options.** `git push -o ci.skip origin main:main` no longer reads `ci.skip` as the
  remote, in the gate's question as in the lock.
- **A hole closed.** A heredoc piped into a shell (`cat <<'EOF' | sh`) was not checked:
  removing the heredoc also removed the rest of its opening line, `| sh` included. Its
  commands are now classified like any shell input.
- **Two false alarms from a real session gone.** A heredoc fed to an interpreter
  (`python3 - <<'EOF'`) is no longer also read as shell input for a shell elsewhere on
  the line; that misreading turned a `/**` comment into the path `/`. Inline code that
  only reads a control file (`python3 -c "...json.load(open('.mandatum/config.json'))"`)
  is a read. Only code built from a short list of known reads counts (`open()` with at
  most a read mode and an encoding, `json.load`, `.read()`, `print`, `readFileSync`, and
  variables it assigns, with no import but `import json`); anything else asks, as before.
- **Records keep personal data out.** `handoff`, `journal`, `decision` and `amend` refuse
  text holding an e-mail address, a home or temporary path, or a secret, since the
  records are published with the project (`--allow-personal` overrides). In a `--check`
  result, paths are shortened to `~/` and `<tmp>`, and addresses and secrets are replaced
  by `<redacted>`. A handoff note that starts with a
  date no longer shows the date twice.
- **Charter amendments without hand edits.** `mandatum amend "<old>" "<new>" "<why>"`
  records an exact proposed edit of the approved charter; the owner applies it with
  `mandatum amend apply <P-id>`, which puts the edit and a dated amendment entry in the
  charter. Applying is gated (OWNER) and the question shows the exact edit; proposing is
  not. Once the charter is approved, the proposals file can only change through
  `mandatum amend`.
- **JavaScript and TypeScript calls in the code graph.** A call to a function defined at
  the top of the same file, or imported from one by name, becomes an INFERRED `calls`
  edge; comments, strings and method calls are skipped. On the Duskline game repository
  this took the graph from 0 call edges to 445, so `mandatum graph callers` now answers
  on TypeScript projects.
- **Skills.** The refuter runs in the foreground and the session waits for its report
  (in headless runs Claude Code stops background agents a few minutes after the last
  turn, which once lost a review). The audit checks what the records say about the
  running system against the running system. `/mandatum:start` has a light size: a
  charter of four sections, no phase docs, at most two questions. The brief says records
  hold no e-mail address or local path.

## 0.2.0 (2026-11-30)

- `mandatum graph build` maps the tracked code and documents into a graph: files,
  classes, functions, Markdown sections and SQL tables, joined by `defines`, `imports`,
  `inherits`, `calls`, `references` and `mentions`. Every edge says whether it is stated
  in the source (EXTRACTED) or resolved by Mandatum (INFERRED), with the file and line as
  evidence. Python is read through its syntax tree; JavaScript, TypeScript, Go, Rust,
  Ruby and Java through patterns. Outputs a JSON graph, a one-minute report (hubs,
  subsystems) and a self-contained interactive viewer. `mandatum graph explain`, `path`
  and `callers` answer "where is it and what uses it" without reading files. Standard
  library only; deterministic. Ideas from Graphify (Apache-2.0), which the skills point
  to when it is installed.
- `/mandatum:build` writes only what the task needs: before new code it asks whether the
  change needs to exist, whether the repository, the standard library, the platform or
  an installed dependency already does it, and whether it can be one line. It never cuts
  validation, error handling, security or accessibility, leaves a test behind risky
  logic, marks deliberate shortcuts and ends with what it did not check.
- `/mandatum:review` reviews a change past the diff (callers, a real data flow) and ranks
  what to fix. `/mandatum:audit` maps a whole repository and gives one verdict on what to
  fix first.
- `mandatum debt` collects `shortcut:` comments into `.mandatum/DEBT.md`.
- Ideas for the last four from Ponytail (MIT), rewritten in Mandatum's own words.

Measured with the same protocol as 0.1.2 (three small tasks, 18 runs, the same records
required of both arms): 45% less than plain Claude Code asked in a follow-up for the same
records, against 40% for 0.1.2, with every task passing and every record kept. No
session in that measurement used the graph, so its effect is not part of the figure.

## 0.1.2 (2026-11-30)

A measurement showed that resuming a project under 0.1.1 cost 22% more tokens than
plain Claude Code on three small tasks (18 runs). Most of it was round trips, not
records. This version keeps every record and step and cuts the round trips. Measured the
same way, it costs about the same as plain Claude Code given only the task, and 40% less
than plain Claude Code asked, in a follow-up, for the same records (handoff with a test
result, journal entries, check against the charter). Three small tasks on one project
and one model: a measurement of these tasks, not of every project.

- `mandatum handoff "<note>"` records the new handoff in one call (archiving the old one
  and dating the entry). `mandatum handoff` with no note still archives only.
- `mandatum journal <slug> --body -` writes a whole entry in one call: the date and commit
  are stamped above the text, and any template section the text lacks is named.
- The session brief tells Claude that the status file and the charter's state are
  already in front of it, so it does not read them, `config.json` or `grants.json` again
  unless the task changes them, reads each source file once, and records with the two
  commands above.
- Two false alarms from 0.1.1 are gone. Filling in a new journal entry (`cat > .mandatum/
  journal/...`) and rewriting the status file no longer ask; deleting a record, and
  overwriting the append-only logs (decisions, handoffs, incidents), still do. Reading a
  control file (`cat .mandatum/config.json`) beside other commands no longer reaches
  OWNER; writing it from a script still does.
- The brief carries a project map: each tracked text file with its line count and where
  its top-level definitions or headings start (`brief.map_chars`, default 3000, `0` turns
  it off). A session opens the lines a task touches instead of reading whole files to
  find them.
- The brief asks for economy where it costs nothing in the record: open only the lines
  a task needs, keep command output short, make related edits in one step, run the full
  suite once at the end, and keep the final report short, since the handoff and the
  journal hold the detail. The brief is shorter than before with all eight rules.
- `mandatum handoff --check "<command>" "<note>"` runs the final verification and records
  its exit code and last line in the handoff, in one call. The recorded evidence comes
  from the check itself, not from the session's account of it.
- Removing a folder the same command created with `mktemp` (`d=$(mktemp -d); ...;
  rm -r "$d"`) no longer asks.

## 0.1.1 (2026-11-30)

- The question for a single named push now says what it would publish, read from the
  local repository without fetching: the commit each source names and its subject, the
  destination, the commits the remote does not have as of the last fetch (up to five
  listed), whether the push is a fast-forward, and the checked-out branch. Tags and
  force pushes are described too. When git cannot answer, the question is unchanged.
- Allow rules and standing grants cover a command part by part. Before, a rule or a
  prefix grant for one command also let through anything chained after it.
- Wrappers no longer hide a command: `timeout`, `nice -n`, `sudo -u`, `env -i`, `stdbuf`
  and others with their options, secret runners that run a command after `--` (`op run`,
  `doppler run`, `dotenv`, `infisical run`) and environment runners (`poetry run`,
  `pipenv run`, `bundle exec` and others).
- The hook protects itself: writing Claude Code's settings files, changing installed
  plugins or this plugin's files, `claude plugin disable` or `uninstall`, and starting a
  session that skips permission checks reach the OWNER gate.
- A command with many `<<` (shift operators in inline code) no longer slows the hook
  towards its time limit, and a command over 200,000 characters is put to the owner
  without being read.
- More publishing and deploying commands are recognised: monorepo forms (`pnpm --filter
  x publish`, `npm -w x publish`), `changeset`, `lerna`, `semantic-release`, `np`,
  `docker compose push`, `docker image push`, `podman push`; `kubectl` and `helm` with
  options before the subcommand, and the command run by `kubectl exec ... --`; the
  `aws`, `gcloud`, `az` and `gsutil` command lines judged by their verb; `cdk`, `sam`,
  `serverless`, `tofu`, `terragrunt`, `pulumi destroy`, `railway`, `heroku`, `surge`;
  paid compute (`sky launch`, `vastai`, `replicate run`); Hugging Face, Kaggle, `dvc
  push`, `wandb sync`; Maven, Gradle, NuGet, pub, VS Code extensions, CocoaPods, Hex;
  `git lfs push`, `git subtree push`, `git annex copy --to`, and `git send-email`
  (CONTACT); more `gh` subcommands that change things (`run cancel`, `run rerun`,
  `label`, `issue transfer`, `release delete-asset`, `cache delete` and others).
- Formatters and fixers that rewrite files, and patches, reach FREEZE when they touch a
  frozen path. Symbolic links to frozen paths are resolved.
- Every spelling of a git discard asks: `git checkout <file>` without `--`, `git branch
  --delete --force`, `-Df`, `-M`, and deleting or moving a tag.
- Deleting or overwriting the project's own record (`.mandatum/STATUS.md`,
  `DECISIONS.md`, the journal and the other records) asks at DESTRUCTIVE. Appending does
  not.
- `release-check` reads the commits about to be published, so a secret committed and
  removed later is still reported, and it recognises Hugging Face, Stripe, npm, GitLab
  and PyPI tokens and Slack webhooks.
- Fewer false alarms: copying a control file elsewhere, a request to `[::1]` or to
  `localhost:3000` written without a scheme, and `git fetch` before a push.

## 0.1.0 (2026-11-30)

First public release.

- Eleven skills: start, continue, phase, build, verify, decide, release, design, report,
  closeout, grant.
- One agent: refuter.
- Three hooks: session brief, owner gates before tool use, closeout reminder at stop.
- Command-line tool `mandatum`: init, status, decision, journal, gate, handoff, grant,
  check, trace, release-check, prose, doctor.
- Protocol for a head-to-head evaluation, written and not yet run.
