# Delegating to subagents

A subagent starts with nothing except your brief, and returns only a summary. Both
handoffs lose detail, and its mistakes arrive in the same confident voice as its
findings. Delegation is worth that cost for independent work that can run in parallel,
and for a review that should not share your assumptions. It is not worth it for a few
tool calls you could make yourself.

## The brief

Use `.mandatum/templates/brief.md`. Every heading matters:

- **Goal**: what must be true at the end and what it is for. An agent that knows the
  purpose makes better small choices than one following steps.
- **Already established**: facts with file paths, and what has been ruled out. Point at
  files instead of pasting them.
- **Scope**: the paths it may change. Everything else is read-only.
- **Done means**: the exact command and the result that counts.
- **Not allowed**: no commits, pushes, deletions outside scope, network sends or
  unnamed installs; no killing processes it did not start; no `git reset`, `clean` or
  `stash`. If it reaches one of these, it stops and reports.
- **Report back**: paths changed, the check's literal last lines, what was not verified,
  anything that contradicts the brief.

Gate hooks run inside subagents too. A subagent cannot approve a gate, and its report of
an approval is not one.

## Keeping agents out of each other's way

- Give each agent its own files. If two must touch the same area, run them one after the
  other or give each a git worktree.
- Give each its own build directory and port when they run servers or builds.
- Commits are made by you, with explicit paths, after you have looked at the diff.
- Never run a timing measurement while other agents are working on the machine.
- Cap the count. More than a handful at once costs more in review than it saves.

## What comes back is a claim

Before recording anything a subagent reported as fact:

1. Read the diff, not the summary.
2. Re-run the check named in "Done means" yourself and read its own PASS line or exit
   code.
3. Check any number in the report against the file it came from.
4. In the handoff, separate "re-run by me" from "reported by an agent, not re-run".

If the report says a write or a command was refused and the agent got it done another
way, treat that as an incident: undo it if possible, and tell the owner.

## Review by a fresh agent

The `refuter` agent exists for review that does not start from your conclusion. Give it
the artifact and the standard it must meet, not your opinion of it. An agent handed your
hypothesis tends to return it confirmed. Ask it to find what is wrong; then check each
finding yourself, because refuters also produce confident false positives.

Run it in the foreground and wait for its report before you commit, close a phase or
end the session. In an unattended run (`claude -p`), Claude Code stops background agents
a few minutes after the last turn, so a refuter sent to the background can be cut off
and its review lost with the work still uncommitted. Whoever runs unattended sessions
can lift that limit with `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0`.

## Cost

Use a smaller model for mechanical work (running a suite, collecting files, applying a
defined edit) and the strongest one for design, review and anything ambiguous. Say in
the handoff roughly how much was delegated when it was a lot; the owner pays for it.
