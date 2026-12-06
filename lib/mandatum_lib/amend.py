"""Charter amendments: the session proposes an exact edit, the owner applies it.

Once the charter is approved, editing it asks the owner, even for a one-word fix. A
proposal records the exact text to replace, the replacement and the reason, so the owner
can accept it with one command instead of making the edit by hand. Applying it changes
the charter and adds a dated entry under Amendments; the gate puts `mandatum amend apply`
to the owner like any other edit of the approved charter.
"""
import json
import os
import re

from . import state

FILE = "amendments.json"


def _path(root):
    return state.path(root, "sheets", FILE)


def load(root):
    try:
        with open(_path(root), encoding="utf-8") as fh:
            items = json.load(fh)
        return items if isinstance(items, list) else []
    except (OSError, ValueError):
        return []


def _save(root, items):
    p = _path(root)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(items, fh, indent=2)
        fh.write("\n")


def _charter(root):
    return state.read(state.path(root, "CHARTER.md"))


def propose(root, old, new, why):
    """Record a proposal; returns its id. The old text must occur exactly once."""
    text = _charter(root)
    if not old or text.count(old) != 1:
        raise ValueError("the text to replace must appear exactly once in CHARTER.md (it "
                         "appears %d times)" % text.count(old) if old else
                         "give the exact text to replace")
    if old == new:
        raise ValueError("the replacement is the same as the text")
    items = load(root)
    nums = [int(i["id"][2:]) for i in items if re.match(r"^P-\d+$", i.get("id", ""))]
    pid = "P-%03d" % ((max(nums) + 1) if nums else 1)
    items.append({"id": pid, "date": state.today(), "old": old, "new": new, "why": why,
                  "status": "proposed"})
    _save(root, items)
    return pid


def apply(root, pid):
    """Apply a proposal: replace the text, add a dated amendment entry. Returns its id."""
    items = load(root)
    item = next((i for i in items if i.get("id") == pid), None)
    if item is None:
        raise ValueError("no proposal %s; `mandatum amend list` shows them" % pid)
    if item.get("status") != "proposed":
        raise ValueError("%s is already %s" % (pid, item.get("status")))
    p = state.path(root, "CHARTER.md")
    text = state.read(p)
    if text.count(item["old"]) != 1:
        raise ValueError("the charter changed since %s was proposed: its text no longer "
                         "appears exactly once" % pid)
    text = text.replace(item["old"], item["new"])
    nums = [int(n) for n in re.findall(r"\*\*A-(\d+)\b", text)]
    aid = "A-%d" % ((max(nums) + 1) if nums else 1)
    entry = "**%s (%s, applied by the owner from proposal %s).** %s Replaced `%s` with `%s`." % (
        aid, state.today(), pid, item["why"].strip().rstrip(".") + ".",
        item["old"].replace("`", "'"), item["new"].replace("`", "'"))
    m = re.search(r"^## Amendments[^\n]*\n", text, re.M)
    if m is None:
        text = text.rstrip("\n") + "\n\n## Amendments\n\n" + entry + "\n"
    else:
        nxt = re.search(r"^## ", text[m.end():], re.M)
        end = m.end() + nxt.start() if nxt else len(text)
        body = text[m.end():end].strip()
        body = "" if body in ("", "(none)") else body + "\n\n"
        text = text[:m.end()] + "\n" + body + entry + "\n\n" + text[end:].lstrip("\n")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text.rstrip("\n") + "\n")
    item["status"] = "applied as %s (%s)" % (aid, state.today())
    _save(root, items)
    return aid
