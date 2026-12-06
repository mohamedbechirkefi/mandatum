#!/usr/bin/env python3
"""PreToolUse hook: stop at the owner's gates.

Reads the tool call on stdin. Outside a Mandatum project it does nothing. Inside one it
asks the owner (or denies) when a shell command or a file write reaches a gate.

It never takes the session down: every path exits 0. When something in here fails while a
.mandatum/ directory is in sight, it asks the owner instead of letting the action through.
Input that is not a tool call, and any failure outside a project, passes in silence.
"""
import json
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib")
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


def emit(decision, reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": reason,
    }}))


def in_project(start):
    """True when `start` or a directory above it holds .mandatum/. Uses nothing from the
    library, so it still answers when the library itself is what failed."""
    try:
        here = os.path.abspath(start)
        while True:
            if os.path.isdir(os.path.join(here, ".mandatum")):
                return True
            parent = os.path.dirname(here)
            if parent == here:
                break
            here = parent
        env = os.environ.get("CLAUDE_PROJECT_DIR")
        return bool(env) and os.path.isdir(os.path.join(env, ".mandatum"))
    except Exception:
        return False


def run(event, cwd):
    sys.path.insert(0, LIB)
    from mandatum_lib import state
    from mandatum_lib.cli import decide, findings_for

    root = state.find_root(cwd)
    if root is None:
        try:  # outside a project, still remove the push tickets of the last tool call
            from mandatum_lib import pushlock
            pushlock.on_tool_call(None, cwd, "allow")
        except Exception:
            pass
        return
    tool = event.get("tool_name")
    data = event.get("tool_input")
    if not isinstance(data, dict):
        data = {}
    cfg, err = state.load_config(root)
    if tool == "Bash":
        command = data.get("command")
        command = command if isinstance(command, str) else ""
        findings = findings_for(root, cfg, err, cwd, command=command)
    else:
        command = None
        target = data.get("file_path") or data.get("notebook_path")
        target = target if isinstance(target, str) else ""
        findings = findings_for(root, cfg, err, cwd, target=target)
    decision, reason = decide(root, cfg, findings, command)
    try:  # the git push lock: this call's push tickets replace any earlier call's
        from mandatum_lib import pushlock
        pushing = command and any(f.rule == "git-push" for f in findings)
        pushlock.on_tool_call(command if pushing else None, cwd, decision)
    except Exception:
        pass
    if decision != "allow":
        emit(decision, reason)


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(event, dict):
        return
    if event.get("tool_name") != "Bash" and event.get("tool_name") not in WRITE_TOOLS:
        return
    cwd = event.get("cwd")
    try:
        if not isinstance(cwd, str) or not cwd:
            cwd = os.getcwd()
        run(event, cwd)
    except Exception as exc:  # a broken guard must not become an open door
        if isinstance(cwd, str) and in_project(cwd):
            emit("ask", "Mandatum's gate hook failed (%s: %s), so it is asking the owner instead "
                 "of letting this through unchecked. `mandatum doctor` reports the setup."
                 % (type(exc).__name__, exc))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
