<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.png">
    <img src="assets/banner-light.png" alt="Mandatum. Claude does the work. You keep the decisions." width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/mohamedbechirkefi/mandatum/actions/workflows/tests.yml"><img src="https://github.com/mohamedbechirkefi/mandatum/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-C8402F" alt="MIT licence"></a>
  <img src="https://img.shields.io/badge/version-0.2.0-12100E" alt="version 0.2.0">
  <img src="https://img.shields.io/badge/python-standard%20library%20only-4C9A6A" alt="Python, standard library only">
</p>

<p align="center">
  <a href="https://mohamedbechirkefi.github.io/mandatum/"><b>Try it in your browser</b></a> ·
  <a href="#install">Install</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#gates">Gates</a> ·
  <a href="#evidence-and-limits">Limits</a>
</p>

**Mandatum is a Claude Code plugin that stops Claude before anything you cannot undo,
and lets any new session pick up exactly where the last one ended.** A hook outside the
model checks every command and file write; plain files in your repository hold the
plan, the decisions and the handoff.

<p align="center">
  <img src="assets/demo-gates.gif" alt="A terminal session: git status is allowed, a named push waits for the owner, a bare git push is refused" width="820">
</p>

## Install

Inside Claude Code:

```
/plugin marketplace add mohamedbechirkefi/mandatum
/plugin install mandatum@mandatum
```

Or from a terminal:

```
claude plugin marketplace add mohamedbechirkefi/mandatum
claude plugin install mandatum@mandatum
```

It needs Claude Code, git, and `python3` on the PATH. There is nothing else to install:
the plugin uses the Python standard library only.

Installing it changes nothing in your existing projects. Mandatum is opt-in per
project: where there is no `.mandatum/` directory here or in a parent directory, its
hooks start and exit at once, with nothing added to the context and nothing asked.

## Try it in 30 seconds

**In the browser, with nothing installed.** The
[playground](https://mohamedbechirkefi.github.io/mandatum/#playground) runs the real
classifier on any command you type and shows the verdict.

**In a terminal, without Claude.** The gate is an ordinary command-line tool:

```
git clone https://github.com/mohamedbechirkefi/mandatum && cd mandatum
bin/mandatum check 'git commit -m wip && git push origin main:main'
```

```
No .mandatum/ here: using default settings.
DENY: Mandatum blocked this command: a push chained after other commands: if an earlier
step fails or changes the branch, the push publishes something else. Run the push as
its own command.
  - PUBLIC push-in-chain [deny]
  - PUBLIC git-push [ask]
```

The long line is wrapped here. The last two lines name the rules that matched.

**On a repository you are about to publish.** From its root:

```
/path/to/mandatum/bin/mandatum release-check
```

It scans the files git tracks for personal addresses, home directory paths, secrets
and env files, and ends in one `RELEASE-CHECK PASS` or `RELEASE-CHECK FAIL` line.

## Quick start

In the project you want to run this way:

```
/mandatum:start a CLI that syncs two folders, with a public release at the end
```

Claude sizes the work, reads the repository, and asks a few questions, eight at the
very most: only those whose answers change the outcome. It tells you what it honestly thinks of
the idea, proposes an architecture, and writes a charter and a phase map for your
approval. Every default it took without asking is listed in the charter, so you
correct a line instead of answering twenty questions.

From then on, any session starts with one word:

```
continue
```

<p align="center">
  <img src="assets/demo-resume.gif" alt="A terminal: mandatum init creates the project files, then mandatum status prints the brief a new session starts from" width="820">
</p>

The status file is already in context when the session opens (its first 6000
characters, so keep it short). Claude checks it against
the repository, takes the highest-priority unblocked phase, works toward its exit
criteria, journals what it measures, and writes a handoff before stopping.

Small changes skip all of it. The session brief says so in as many words: under about
half an hour, no gate, no new claim, just do it and verify it.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/how-it-works-dark.png">
    <img src="assets/how-it-works-light.png" alt="Every tool call passes through the gate hook, which allows it, asks the owner, or refuses it; state is read from and written to files in .mandatum" width="820">
  </picture>
</p>

Mandatum has two halves, and the documentation keeps them apart because you can rely
on them to different degrees.

**Enforced by hooks.** This is code that runs outside the model, on every call.

| Hook | What it does |
| --- | --- |
| Gate, before every shell command and file write | Classifies the action. At a gate it asks you, with the reason. Three push shapes are refused outright. |
| Session start | Loads the working rules and the status file into context, so no session starts cold. |
| Stop | If three or more files are newer than the status file, it stops the session from ending and asks for the handoff, at most once every 45 minutes. |

**Instructed by skills.** The model follows them and nothing forces it: the interview,
the charter, phase plans, journaling, decision records, verification, the design bar,
report rules. Each rule is stated with the failure that produced it, because a model
that understands the failure applies the rule to cases the text did not anticipate.
The catalogue is in [field-rules.md](skills/continue/references/field-rules.md).

## Gates

| Gate | Reached by | Default |
| --- | --- | --- |
| PUBLIC | `git push`, GitHub writes through `gh`, package publishes, deploys, image pushes, uploads, HTTP requests that send data, copies to another machine | ask |
| DESTRUCTIVE | recursive or pattern deletes, `git reset --hard`, `git clean`, force-push, `git filter-branch` and `git filter-repo`, branch force-deletes, killing processes by name, database drops, volume prunes, `rsync --delete` | ask |
| FREEZE | a write, move, delete or extraction the hook can see touching a path you listed as frozen: a test set, a protocol, a released artifact | ask |
| SPEND | commands matching spend patterns: cloud instances, `terraform apply`, batch jobs, and the ones you add | ask |
| CONTACT | sending e-mail from the command line | ask |
| OWNER | changes to the mandate's own controls: the config, the grants, the approved charter | ask |
| RIGHTS | reuse of material whose licence is not established. No command shape exists for this, so it is instructed and not enforced. | n/a |

Each gate can be set to `ask`, `deny` or `off`, and you can add your own rules. See
[docs/CONFIG.md](docs/CONFIG.md).

Three push shapes are refused, not asked, because each comes from a real incident:

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/fig-three-pushes-dark.png">
    <img src="assets/fig-three-pushes-light.png" alt="Refused: a push with no ref named, a push chained with a command that changes something, a push inside a loop" width="820">
  </picture>
</p>

The chain rule looks at the company the push keeps. Next to a command that changes
something (`git commit`, `npm test`, a checkout) the push is refused, whichever comes
first. Behind commands that only read (`cd`, `echo`, `git status`) it is not a chain in
this sense, and it asks like any push.

A single push that names its remote and both sides of the ref still asks every time,
unless you have given that exact command a standing grant:

```
/mandatum:grant add "git push origin main:main" --gate PUBLIC
```

Grants are narrow (exact text by default) and can expire or carry a use count. Only you
can create them: the model cannot invoke that skill, and a direct write to the grants
file reaches the OWNER gate.

When you decline a gate or are away, the phase is parked and the session is not: the
request goes into a ledger in the status file, and Claude moves to other unblocked
work.

### The push lock

The gate hook reads a command's text, so a push made from inside a script, or put
together at run time, can get past it. `mandatum init` also installs a git `pre-push` hook
(`mandatum lock install` adds it to a project set up earlier). Git runs it for every
push, however it was started:

- A push from your own terminal always goes through.
- A push from a Claude Code shell (Claude Code sets `CLAUDECODE` there) goes through only
  if the gate allowed that exact push, or asked you about it, in the same tool call. The
  gate leaves a ticket in `.git/` naming the remote, the full ref, the commit and whether
  it may force; the next tool call removes it, so a push you declined cannot be run later
  from a script, and one push run uses up that remote's tickets.
- Anything else is refused by git, with a message that says how to make the push
  visible.

The visible ways around it (`--no-verify`, `core.hooksPath` in any spelling, another git
config file through `GIT_CONFIG_GLOBAL`, `HOME` or `include.path`, unsetting or emptying
`CLAUDECODE`, `env -i`, editing the hook, its tickets, `.git/config` or `~/.gitconfig`)
reach the OWNER gate. An existing `pre-push` hook is
never overwritten; `mandatum lock install` prints the one line that chains the lock into
it.

## What ends up on disk

```
.mandatum/
  CHARTER.md       end state, scope, quality bar, constraints, stop rules, phase map
  STATUS.md        phase states, gate ledger, open questions, current handoff
  DECISIONS.md     append-only: what was chosen, what was rejected, who decided
  phases/          one executable doc per phase: tasks, acceptance, exit criteria
  journal/         one entry per measurement or finding, negative results included
  CLAIMS.md        every public claim, its evidence and its limit
  INCIDENTS.md     where the process itself caught or missed something
  HANDOFFS.md      archive of past handoffs
  sheets/          decision sheets: pending choices you can answer with letters
  config.json      gates, frozen paths, spend patterns, release identity
  grants.json      your standing approvals
  templates/       the blank forms the skills fill in
  trace-allow.txt  numbers exempt from the trace, each with its reason
```

`mandatum init` creates everything except the charter, which `/mandatum:start` writes
with you. All of it is plain text, almost all Markdown and JSON, meant to be committed
and read by people. The hooks keep their own markers in `.mandatum/.runtime/`, which is
git-ignored.

## Skills

| Skill | Use it to |
| --- | --- |
| `/mandatum:start` | Size the work, interview briefly, assess the idea, write the charter and phase map |
| `/mandatum:continue` | Resume from the status file and advance the next unblocked phase |
| `/mandatum:phase` | Write one phase's plan: tasks with acceptance checks, exit criteria that can fail |
| `/mandatum:build` | Implement: write only what the task needs, expectation before output, pin before changing, safe delegation, debugging |
| `/mandatum:verify` | Prove "done": fresh run, the check's own verdict, an attempt to refute, traced numbers |
| `/mandatum:decide` | Record decisions, file gate requests, batch questions onto one decision sheet |
| `/mandatum:release` | Scan what is tracked, check identity and licence, push one named ref, read it back |
| `/mandatum:design` | Hold an interface to a design plan, measured screenshots and your verdict |
| `/mandatum:report` | Write documents whose numbers and claims trace to evidence |
| `/mandatum:closeout` | End a session: journal, decisions, status, handoff |
| `/mandatum:review` | Review a change like the person paged when it breaks: read past the diff, rank what to fix |
| `/mandatum:audit` | Audit a whole repository: map it, go deep where the map points, one verdict on what to fix first |
| `/mandatum:grant` | Owner only: standing approvals for a gate |

One agent ships with it: `refuter`, a reviewer with fresh context and no edit tools,
instructed to change nothing. Its only job is to show, with evidence, that a plan, a
diff or a claim is wrong.

## The command-line tool

The plugin puts `mandatum` on the PATH of Claude's shell. It also runs on its own as
`bin/mandatum` and needs nothing but Python.

| Command | Purpose |
| --- | --- |
| `mandatum init [--name N] [--no-lock]` | Create `.mandatum/` (never overwrites) and install the git push lock |
| `mandatum lock [install]` | Show or install the git push lock |
| `mandatum amend "<old>" "<new>" "<why>"` | Propose an exact edit of the approved charter; `amend list` shows proposals and `amend apply <P-id>` (gated, the owner's) applies one with a dated amendment entry |
| `mandatum status` | Print the session brief and status |
| `mandatum decision "<title>"` | Append a decision skeleton with the next free id, allocated under a lock |
| `mandatum journal <slug> [--body -]` | Create a journal entry stamped with date and commit, or write a whole one in one call |
| `mandatum gate <GATE> "<item>"` | Record a pending gate request in the ledger |
| `mandatum handoff [--check "<cmd>"] ["<note>"]` | Archive the current handoff; with a note, write the new one in the same call; with `--check`, run the verification first and record its exit code and last line |

`handoff`, `journal`, `decision` and `amend` refuse text that holds an e-mail address, a
home or temporary path of this machine, or a secret, because the records are published
with the project. `--allow-personal` records it anyway, when that is the owner's call.
| `mandatum check <command>` | Dry run: what would the gate hook decide? |
| `mandatum trace --docs ... --sources ...` | Check that the numbers in a document exist in a result file |
| `mandatum release-check` | Scan tracked files for addresses, home paths, secrets, env files; check the tree, and the branch and commit identity when you have set them |
| `mandatum prose <files>` | Count banned phrases |
| `mandatum graph build\|explain\|path\|callers` | Map the code and ask where a name is and what uses it (see below) |
| `mandatum grant add\|list\|revoke` | Standing approvals (gated) |
| `mandatum debt [word]` | Collect `shortcut:` comments into `.mandatum/DEBT.md`, so deliberate shortcuts get revisited |
| `mandatum doctor` | Report the setup |

`trace`, `release-check` and `prose` each end in a single PASS or FAIL line and a
matching exit code, so they can run in CI without Claude.

<p align="center">
  <img src="assets/demo-release-check.gif" alt="mandatum release-check reports a token and a home path in tracked files, then passes once they are removed" width="820">
</p>

<p align="center">
  <img src="assets/demo-trace.gif" alt="mandatum trace reports a number that no result file contains" width="820">
</p>

## Map the codebase

`mandatum graph build` reads the project's tracked files and writes a graph of them to
`.mandatum/graph/` (outside a project, to `mandatum-graph/` in the current directory):

- `graph.json`: files, classes, functions, Markdown headings and SQL tables, and the
  edges between them (defines, imports, inherits, calls, references, mentions);
- `GRAPH.md`: a one-minute report with the counts, the most connected nodes, the
  subsystems and where to start reading;
- `graph.html`: a viewer in one file that works offline. Search a name, click a node to
  see its edges with their evidence, filter by kind and confidence, zoom and pan.

Then ask it instead of reading files:

```
mandatum graph explain load_config      # where it is, and every edge in and out
mandatum graph callers classify_command # who calls, imports, inherits or links to it
mandatum graph path cmd_check decide    # the shortest chain between two names
```

A name that several nodes share is listed, not guessed; give its file to pick one
(`mandatum graph explain state.py:brief`) or its line (`state.py:425`).

Every edge says whether the source states it (EXTRACTED: an import line, a class
statement, a Markdown link, a foreign key) or Mandatum resolved it by name (INFERRED:
calls, inheritance from another file, names in backticks), and names the file and line
it comes from.

What is exact and what is not: Python is read with its own syntax tree (`ast`), so its
definitions, imports and inheritance are exact; its calls are resolved by name within
the module and through imports, so a call through a variable is not seen. JavaScript,
TypeScript, Go, Rust, Ruby and Java are read with patterns, not syntax trees: imports
with a path that resolves to a tracked file, and definitions that start a line. It
uses the standard library only and makes no network request. Files over 1 MB are
skipped and at most 5000 files are read (`graph.max_files`). The session brief says
when a graph is built, and `graph/` is git-ignored inside `.mandatum/`.

Ideas from Graphify (Apache-2.0). When a `graphify-out/graph.json` is present,
`mandatum graph build` says so: Graphify's own `explain`, `path` and `query` give
richer results for other languages and for media.

## Evidence and limits

What has been checked:

- The library, command-line tool and hooks have a test suite (standard `unittest`, no
  dependencies): `python3 -m unittest discover -s tests`. The hooks are tested by
  feeding them the JSON a real session would send.
- The plugin's own repository passes its own `release-check` and `prose` checks, and CI
  runs both on every change.
- A reviewer with fresh context attacked the documentation against the code before the
  first release. Its findings were fixed in the code or stated here as limits.
- Before 0.1.1, a second reviewer searched the gate for commands it should stop and did
  not (wrapped commands, monorepo publishes, cloud command lines, ways to switch the hook
  off). The fifteen kinds it found are fixed and each is pinned by a test.
- **Cost was measured.** On three small tasks, a fresh session resuming a project with
  Mandatum 0.1.1 cost 22% more than plain Claude Code given the same task. Asked for the
  same records (handoff with a test result, journal entry, charter check), plain Claude
  Code cost more: Mandatum 0.2.0 came out 45% cheaper, every task passed and every record
  kept. Protocol, every round and the raw rows: [evals/resume-cost/](evals/resume-cost/).

What has not:

- **No controlled comparison of quality has been run.** There is no measured evidence yet that
  projects run with Mandatum turn out better than projects run with another workflow or
  with none. A protocol for that comparison is written down in
  [evals/README.md](evals/README.md) before any run, so that the result cannot shape the
  criteria. Until it runs, treat "better" as the author's experience, not a finding.
- The skills have not been tuned on graded evaluations.
- It has been used on macOS. Linux is covered by CI. Windows is untested.
- It supports Claude Code only.

Known limits of the design:

- **The gate hook is a guard rail, not a sandbox.** It reads the text of a command. It
  recognises common indirect forms (a push inside `bash -c`, behind `ssh host '...'`, in
  a heredoc fed to a shell) and asks about a push inside an interpreter one-liner, but a
  command assembled at run time (`$(echo git) push`) or a program that deletes files as
  a side effect will pass unnoticed. Pushes are the exception: the git push lock refuses
  a push from Claude Code that the gate did not see, however it was started. It catches
  mistakes and drift. It does not contain an adversary. Use Claude Code's own
  permissions and sandboxing for that.
- **The push lock has the same limit at its edges.** A script the gate never sees can
  still unset `CLAUDECODE` or pass `--no-verify`; only the visible forms are asked. A
  ticket lasts until the next tool call, so a script run inside the very command the gate
  cleared could reuse it for that exact push. Any tool call clears every ticket, so two
  commands run in parallel, or two sessions on one machine, can see a push refused; run
  the push again on its own.
- **Frozen paths are matched in the command text.** A script that opens the file
  itself and a path built from a variable are not seen.
  [docs/CONFIG.md](docs/CONFIG.md) lists what is.
- **Only Claude Code's own tools pass through the hook.** It watches the shell and the
  file tools (Write, Edit, MultiEdit, NotebookEdit). A file written through an MCP
  server's tool does not reach it.
- **A command longer than 200,000 characters is not read.** The hook asks the owner
  about it instead, so that checking it cannot outlast the hook's time limit.
- **History rewrites are only partly gated.** `git filter-branch`, `git filter-repo`,
  `git reset --hard` and a force push ask. `git rebase` and `git commit --amend` pass.
- **The hooks need `python3`.** On a machine where `python3` is not on the PATH, the
  hooks cannot start and the gates do not apply. `mandatum doctor` reports the setup.
- **The stop hook counts changed files.** It fires when at least three project files
  are newer than the status file, committed or not, and at most once every 45 minutes
  per session. A second stop goes through, and a long session that changed two files
  is not reminded. Both numbers are settings.
- **The number trace matches by value.** It shows that a figure exists in a source
  file, not that it is the right figure for the sentence. By default it checks decimals,
  percentages and integers of four or more digits; shorter integers are skipped unless
  you configure otherwise.
- **Self-review is still self-review.** The refuter agent finds a great deal, and it is
  the same model. The skills tell Claude to say what only a person has not yet checked.
  For a second model's view, copy `agents/refuter.md` into your project's
  `.claude/agents/` under another name with a `model:` line, and ask for that agent by
  name.
- **It costs something.** A charter and phase docs take time to write and are read
  every session, and the cost saving above was measured on small tasks only. The fast path keeps this off small work, but a project that will be
  finished in an afternoon does not need a mandate.
- State files assume one writer at a time.

## How it compares with Superpowers

[Superpowers](https://github.com/obra/superpowers) is one of the most widely used
workflow plugins for coding agents and is very good at what it does. The two overlap
less than it might seem: Superpowers is about how one piece of software work is carried
out; Mandatum is about how a project is governed across sessions, with enforcement for
the irreversible parts. A dated, item-by-item comparison, including what Superpowers
does better, is in [docs/COMPARISON.md](docs/COMPARISON.md). They can be installed
together.

## Credits

Two open source projects shaped 0.2.0. Their ideas are rewritten here in Mandatum's own
words and code; nothing of theirs is copied.

- [Ponytail](https://github.com/dietrichgebert/ponytail) (MIT): the ladder of questions
  before writing code in `/mandatum:build`, the review that reads past the diff, the
  ranked repository audit, and the `shortcut:` ledger.
- [Graphify](https://github.com/Graphify-Labs/graphify) (Apache-2.0): the code knowledge
  graph with every connection marked as read from the source or inferred. When Graphify
  is installed, the skills point to it for the languages and documents it covers better.

## Contributing

Issues and pull requests are welcome. The `main` branch is protected; changes arrive by
pull request. Run the tests before opening one. A new rule in the gate classifier needs
a test that shows the command it catches and a look-alike it leaves alone. A new line
in the field rules needs the failure that produced it. The most useful issue is a
command the gate should have caught and did not.

## Licence

MIT. See [LICENSE](LICENSE).
