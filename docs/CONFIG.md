# Configuration

Everything is in `.mandatum/config.json`. Missing keys take the defaults below.

If the file exists and cannot be parsed, Mandatum cannot know this project's frozen
paths, custom rules or allow rules. Until the file parses again:

- the hook asks you (gate OWNER) before every file write and before every shell command
  that is not plainly a read (`ls`, `cat`, `grep`, `git status`, `git diff` and the like
  still pass in silence);
- the built-in rules still run with the default settings, so the refused pushes stay
  refused;
- `mandatum check` gives the same answer as the hook, and `mandatum doctor` prints the
  parse error.

The same happens when a key that should be an object or a list holds something else.

The file controls the gates, so changing it is itself gated (OWNER): Claude can propose
an edit and you are asked to confirm it.

```json
{
  "gates": {
    "FREEZE": "ask", "SPEND": "ask", "PUBLIC": "ask",
    "CONTACT": "ask", "DESTRUCTIVE": "ask", "OWNER": "ask"
  },
  "push": { "named_refs_only": true },
  "frozen": [],
  "allow": [],
  "custom": [],
  "safe_delete": ["node_modules", "__pycache__", "..."],
  "brief": { "max_chars": 6000, "map_chars": 3000 },
  "closeout": { "mode": "block", "min_files": 3, "remind_minutes": 45 },
  "trace": {
    "docs": [], "sources": [],
    "min_decimals": 1, "integer_min_digits": 4, "strict": false
  },
  "release": {
    "branch": "",
    "identity": { "name": "", "email": "" },
    "max_file_mb": 20,
    "allow_emails": []
  },
  "prose": { "banned": ["..."] },
  "graph": { "max_files": 5000 }
}
```

## gates

One mode per gate:

- `ask`: you are asked each time, with the reason. A standing grant can cover it.
- `deny`: refused unless a standing grant covers it. Useful when nobody is watching.
- `off`: commands that would have asked at this gate pass without a question. Commands
  that are refused outright are not affected: the push rules below, and any `custom`
  rule with `"verdict": "deny"`, still refuse with the gate off.

## push

`named_refs_only` (default `true`) refuses a push that names no ref at all (`git push`,
`git push origin`) or whose source is `HEAD` or `@` (`git push origin HEAD`,
`git push origin HEAD:main`): what those publish depends on the branch that happens to
be checked out. A push that names the branch, with one side or both (`git push origin
main`, `git push origin main:main`, `git push --tags`), is not refused: it reaches the
PUBLIC gate and asks, like any push. Pushes chained with a command that changes
something and pushes inside loops are refused regardless of this setting. A push behind
commands that only read (`cd`, `echo`, `git status`) is not a chain in this sense: it
asks like any push.

The question for a push that reaches the PUBLIC gate says what it would publish. The hook
reads it from the local repository, without fetching: the commit each source names, its
destination, the commits the remote does not have as of the last fetch, whether the
remote would need a force push to take it, and the branch that is checked out. The hook
sees a command before any of it runs, so this is the state at the moment of the question,
which is why a push must run as its own command.

## frozen

Paths that must not change without your word: a held-out test set, a registered
protocol, a released artifact. Entries are globs relative to the project root; a
trailing slash covers a directory.

```json
"frozen": ["data/test/", "protocol.md", "results/final/*.csv"]
```

The FREEZE gate is reached by the file tools (Write, Edit, MultiEdit, NotebookEdit) on
a frozen path, and by a
shell command that the hook can see writing to, moving, deleting or extracting over a
frozen path. That covers: redirects (`>`, `>>`, `>|`), `rm`, `mv`, `cp` onto it, `tee`,
`sed -i`, `perl -pi`, output flags such as `curl -o` and `wget -O`, `git rm`, `git mv`,
`git checkout` and `git restore` of the path, and a move or delete of a directory above
it. Unpacking an archive (`tar -x -C <dir>`, `unzip -d <dir>`) into a frozen directory,
or into a directory that holds a frozen path, asks as well; unpacking into the project
root does not. A `cd` earlier on the same command line is followed, and paths are
compared without regard to letter case.

Code formatters and fixers that rewrite files in place (`prettier --write`, `black`,
`ruff format`, `ruff check --fix`, `eslint --fix`, `gofmt -w`, `cargo fmt` and others)
reach FREEZE when they are run on a frozen path or on a directory that holds one. A patch
(`patch`, `git apply`, `git am`) reaches it when the patch file changes a frozen path;
the hook reads the patch to find out, and a patch it cannot read counts as touching
everything. A symbolic link to a frozen path, and a second spelling of the same
directory (`/tmp` and `/private/tmp` on macOS), are resolved for the file tools and for
the paths a command names.

It is a pattern match on the command text, not a watch on the file. A script that opens
the file itself (`python3 -c "open('protocol.md', 'w')"`) and a path built from a
variable are not seen. The README lists the known limits.

## allow

Regular expressions for commands that should pass a gate without asking. Use this for
actions that reach a gate and are routine in your project. Refused commands (the push
rules, `custom` rules with `"verdict": "deny"`) are not affected by `allow`.

```json
"allow": ["^gh issue comment "]
```

Without this entry, `gh issue comment 12 --body done` asks at the PUBLIC gate; with it,
the command passes. Requests to `localhost` never reach a gate, so they need no entry.

A rule covers a command part by part. When a command chains several parts that each
reach a gate (`gh issue comment 12 --body done && rm -rf build`), every one of them must
match a rule, or the command asks: a rule written for one command does not let through
what is chained after it. A heredoc fed to a shell beside other parts is never covered
by a rule, because its contents cannot be judged part by part.

## custom

Your own rules. Each has a `pattern` (regular expression over the command), a `gate`,
a `reason` shown when it fires, and an optional `verdict` (`ask` by default, or `deny`).

```json
"custom": [
  { "pattern": "\\bmake\\s+deploy\\b", "gate": "PUBLIC", "reason": "deploys the site" },
  { "pattern": "\\bprod\\b.*\\bmigrate\\b", "gate": "DESTRUCTIVE",
    "reason": "runs a migration on production", "verdict": "deny" }
]
```

## safe_delete

A recursive delete (`rm -r`, `rm -rf`) reaches the DESTRUCTIVE gate. Two cases are let
through without a question:

- the target's last path component is a name in `safe_delete`. These are directories a
  command rebuilds: dependencies and caches. The default list is `node_modules`,
  `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.cache`, `.turbo`,
  `.parcel-cache`, `.next`, `.nuxt`, `.svelte-kit`, `.wrangler`, `.venv`, `venv`, `.tox`,
  `.nox`, `dist`, `target`, `htmlcov`, `.coverage` and `.DS_Store`;
- the target is inside the system temporary directories (`/tmp`, `/var/folders`) and is
  not the project or a directory holding it.

`build`, `out` and `coverage` are not on the list, because they often hold results.
Setting `safe_delete` replaces the default list; it does not add to it. To let
`rm -rf build` pass, copy the default list and add `"build"`. An empty list makes every
recursive delete outside the temporary directories ask.

A frozen path inside a deleted directory still reaches FREEZE, whatever this list says.

## spend

Optional. `spend.patterns` replaces the default list of commands that reach the SPEND
gate (cloud instance creation, `terraform apply`, `pulumi up`, `modal run`, `modal deploy`,
`sbatch`).
Add the commands that cost money in your project: a paid API client, a training
launcher, a data purchase script.

```json
"spend": { "patterns": ["\\bpython3? scripts/call_api\\.py\\b", "\\bsbatch\\b"] }
```

## brief

`max_chars` (default 6000) is how much of `STATUS.md` the session start hook loads into
context. A longer file is cut there with a note telling Claude to read the rest, so a
short status file is the one that arrives whole.

`map_chars` (default 3000) caps the project map in the brief: each tracked text file with
its line count and, for longer files, the line where each top-level definition or
heading starts (Python, JavaScript and TypeScript, Go, Rust, Ruby, Markdown). It lets a
session open the lines a task touches instead of reading whole files to find them. `0`
turns the map off.

## closeout

The stop hook. When at least `min_files` project files outside `.mandatum/` are newer
than `STATUS.md`, it stops the session from ending and asks for the handoff. It does
this at most once per `remind_minutes` per session, and never traps the session: a
second stop goes through. Set `mode` to anything other than `block` to turn it off.

What counts as a changed file:

- in a git repository: files git reports as modified or untracked, plus files named in
  commits made since `STATUS.md` was written (the last 200 commits are read), so
  committing the work does not hide it. Ignored files do not count. When the project is
  a subdirectory of the repository, only files under the project count;
- outside git: files with a newer date than `STATUS.md`, found by a scan that skips
  `.git`, `node_modules`, virtual environments and cache directories and stops after
  20000 files.

In both cases a file counts only if its date on disk is newer than `STATUS.md`, so
writing the status after the work is always enough.

## trace

Defaults for `mandatum trace`, so the command can run without arguments.

- `docs`, `sources`: globs for the documents to check and the result files to check
  them against (CSV, JSON, and text formats).
- `min_decimals`: numbers with at least this many decimal places are checked.
- `integer_min_digits`: integers with at least this many digits are checked (`0` turns
  integer checking off).
- `strict`: a number in a paragraph with no source binding fails.

With the defaults, the numbers checked are: every number with a decimal point (`0.731`,
`78.5`), every percentage (`87%`), and every integer of four or more digits (`12,480`).
Integers under four digits are not checked: "41 wins in 87 games" passes untraced
unless you lower `integer_min_digits`. Four-digit numbers from 1900 to 2100 are read as
years and skipped. Dates, clock times, versions, URLs, DOIs, code spans and numbers
that follow a word such as "Section", "Table" or "Figure" are ignored. Exceptions go in
`.mandatum/trace-allow.txt`, one per line with a reason.

## release

Used by `mandatum release-check`.

- `branch`: the branch releases are made from. Empty means not checked.
- `identity`: the `name` and `email` that releases are made under. Each is checked only
  when set. The local git `user.name` and `user.email` must match, and so must the
  author and the committer of every commit about to be published: the commits not yet
  on the upstream branch, or every commit reachable from `HEAD` when no upstream is set
  (a first publication). Commits made on the GitHub site (committer
  `noreply@github.com`) are accepted.
- `max_file_mb`: tracked files larger than this are reported.
- `allow_emails`: addresses that are meant to be public (a contact address in a README).
  A commit author or committer with one of these addresses is also accepted by the
  identity check.

The check reads the files git tracks now. It does not read the content of old commits.

## prose

`banned` is the list of strings `mandatum prose` counts. The default list holds the
long dash character and three stock phrases; see `templates/config.json` for the exact
strings. Add the phrases you do not want in your documents. A pass means the listed strings are absent, nothing more.

## graph

Used by `mandatum graph`. `max_files` (default 5000) caps how many tracked files are
read, in path order; the report says when the cap was reached. The section is optional.
Files over 1 MB are never read, whatever the setting.

## Standing grants

`.mandatum/grants.json` is managed with `mandatum grant` (or `/mandatum:grant`), not by
hand. Each grant names a gate, the command text it matches (`exact`, `prefix` or
`regex`), and optionally an expiry date and a number of uses. `mandatum grant list`
shows each grant with its id; `mandatum grant revoke` takes the id or the exact command
text.

Grants cover a command part by part, like allow rules: in a chain, every part that
reaches a gate needs a grant of its own, and each one used is spent.

`mandatum check <command>` prints what the hook would decide for a shell command, by
the same code path, without running anything or spending a use.

## Outside a project

`mandatum check`, `release-check`, `prose` and `trace` also run in a directory with no
`.mandatum/` here or above. They print `No .mandatum/ here: using default settings.`
first, use the defaults on this page, and end with their usual verdict line.
`mandatum graph` also runs there: its first line says so, and it keeps the graph in
`mandatum-graph/` in the current directory instead of `.mandatum/graph/`. The
commands that write records (`decision`, `journal`, `gate`, `handoff`, `grant`) and
`status` need a project.
