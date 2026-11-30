#!/usr/bin/env python3
"""SessionStart hook: put the project's recorded state in front of the model.

Runs at startup, resume, clear and after compaction, so "continue" works from the files
and not from whatever the conversation still remembers. Silent outside a Mandatum project.

It never takes the session down: every path exits 0. If the brief cannot be built inside
a project, the model is told to read the status file itself.
"""
import json
import os
import sys

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib")


def in_project(start):
    """True when `start` or a directory above it holds .mandatum/ (no library needed)."""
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


def brief(cwd):
    sys.path.insert(0, LIB)
    from mandatum_lib import state

    root = state.find_root(cwd)
    if root is None:
        return None
    cfg, err = state.load_config(root)
    text = state.brief(root, cfg)
    if err:
        text = ("WARNING: %s. Until the owner repairs the file, every file write and every "
                "command that changes something asks the owner; `mandatum doctor` shows the "
                "error.\n\n%s" % (err.split(";")[0], text))
    return text


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        event = {}
    cwd = event.get("cwd") if isinstance(event, dict) else None
    try:
        if not isinstance(cwd, str) or not cwd:
            cwd = os.getcwd()
        text = brief(cwd)
    except Exception as exc:
        if not (isinstance(cwd, str) and in_project(cwd)):
            return
        text = ("This project has a .mandatum/ directory but its state could not be read (%s: "
                "%s). Read .mandatum/STATUS.md yourself before doing anything."
                % (type(exc).__name__, exc))
    if text is None:
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart",
        "additionalContext": "<mandatum-brief>\n%s\n</mandatum-brief>" % text,
    }}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
