#!/usr/bin/env python3
"""afk_hook.py -- while you are away, a command that would wait for your
approval is refused at once, with a hint naming a route that needs none.

A Claude Code PreToolUse hook for the Bash and PowerShell tools, installed and
registered by `afk.py install`. It does nothing unless the flag file ARMED
exists in its home folder (`afk.py arm` sets it, `afk.py morning` clears it).
With the flag set, each part of a command (split on && || ; | and newlines,
outside quotes) is matched against the Bash(...) ask rules of the user's
settings and of the project the session works in (found from the session's
cwd), and for the PowerShell tool its PowerShell(...) rules too: a part that
matches is blocked (exit 2, the hint on stderr, a line in blocks.jsonl).
Everything else passes to the normal rules.

The splitting is best effort: it does not follow escaped quotes, a lone `&`,
`$(...)` or backticks, or prefixes such as `sudo`, `env` or `VAR=1`. A part it
misses is not blocked, and then waits at the usual prompt.

It only ever blocks. A hook's "allow" cannot override an ask rule (Claude
Code's permissions documentation), so commands that should run unattended are
lifted from the ask list for the night by `afk.py arm --level ...` instead.

It fails open: any fault (bad input, unreadable settings, a bug) is logged to
faults.log and the call proceeds, because a hook that fails closed would stall
the very run it exists to keep moving. Standard library only.

Environment: REPOKIT_AFK_HOME (the folder holding ARMED, the logs and
afk_policy.json; default: this file's folder), REPOKIT_AFK_USER_SETTINGS (the
user settings file; default ~/.claude/settings.json), REPOKIT_AFK_SETTINGS
(exact settings files to read instead, separated by the path separator; for
tests).
"""
import datetime
import json
import os
import re
import sys
import traceback

HOME = os.environ.get("REPOKIT_AFK_HOME") or os.path.dirname(os.path.abspath(__file__))
FLAG = os.path.join(HOME, "ARMED")
BLOCKS = os.path.join(HOME, "blocks.jsonl")
FAULTS = os.path.join(HOME, "faults.log")
POLICY = os.path.join(HOME, "afk_policy.json")
TOOLS = ("Bash", "PowerShell")

# The route for each kind of command, by its first word(s); the policy file's
# "routes" can replace any of these hints by name.
DELETE = ("rm", "rmdir", "del", "erase", "rd", "remove-item", "ri", "unlink", "shred")
COPY = ("cp", "copy", "copy-item", "xcopy", "robocopy", "mv", "move", "move-item", "ren", "rename", "rename-item")
ROUTES = [
    ("delete", lambda w: w[0] in DELETE,
     "delete with a recoverable delete of your own (for example `dz safedel --yes <path>`) as a call of its own"),
    ("mkdir", lambda w: w[0] in ("mkdir", "md"),
     "make the file with the Write tool, which creates its folders (mkdir runs unprompted only at a level that lifts it)"),
    ("git-add", lambda w: w[:2] == ["git", "add"],
     "stage by path with `git -C <repo> add -- <paths>`, not after a cd"),
    ("git-commit", lambda w: w[:2] == ["git", "commit"],
     "commit only if your instructions license unattended commits, in the form they name; otherwise leave a draft"),
    ("copy", lambda w: w[0] in COPY,
     "write the file with the Write tool, or do the copy in a script file run with `python -I`"),
]
OTHERWISE = "it waits for approval and nobody is there: note it for later and carry on with other work"


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def project_root(cwd):
    """The git work tree containing cwd (a .git folder or file), or None."""
    d = os.path.abspath(cwd) if cwd else None
    while d:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        d = None if parent == d else parent
    return None


def settings_files(cwd):
    given = os.environ.get("REPOKIT_AFK_SETTINGS")
    if given is not None:
        return [p for p in given.split(os.pathsep) if p]
    files = [os.environ.get("REPOKIT_AFK_USER_SETTINGS")
             or os.path.join(os.path.expanduser("~"), ".claude", "settings.json")]
    root = project_root(cwd)
    if root:
        files += [os.path.join(root, ".claude", "settings.json"), os.path.join(root, ".claude", "settings.local.json")]
    return files


def ask_rules(cwd, tool="Bash"):
    """[(prefix, exact)] from the ask rules that apply to this tool: Bash(...)
    rules always, and PowerShell(...) rules for the PowerShell tool. `x:*` and
    `x *` are prefix rules (Claude Code reads both the same); anything else is
    exact. A missing file is normal (most projects have no settings); a file
    that exists but cannot be read is logged to faults.log, never silently
    skipped, since zero rules would mean nothing is blocked."""
    kinds = ("Bash", "PowerShell") if tool == "PowerShell" else ("Bash",)
    rules = []
    for path in settings_files(cwd):
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8-sig") as fh:  # utf-8-sig: a byte-order mark must not hide the rules
                data = json.load(fh)
        except (OSError, ValueError) as e:
            log(FAULTS, f"{now()} unreadable settings, their ask rules not applied: {path}: {e}")
            continue
        perms = data.get("permissions") if isinstance(data, dict) and isinstance(data.get("permissions"), dict) else {}
        ask = perms.get("ask") if isinstance(perms.get("ask"), list) else []
        for rule in ask:
            m = re.fullmatch(r"(Bash|PowerShell)\((.*)\)", str(rule).strip(), re.S)
            if not m or m.group(1) not in kinds:
                continue
            body = m.group(2).strip()
            if body.endswith(":*"):
                rules.append((body[:-2].strip(), False))
            elif body.endswith(" *"):
                rules.append((body[:-2].strip(), False))
            else:
                rules.append((body, True))
    return rules


def parts(command):
    """The command split on && || ; | and newlines, outside quotes."""
    out, cur, quote, i = [], [], None, 0
    while i < len(command):
        c = command[i]
        if quote:
            cur.append(c)
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
            cur.append(c)
        elif command.startswith(("&&", "||"), i):
            out.append("".join(cur))
            cur = []
            i += 1
        elif c in ";|\n\r":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return [p.strip().lstrip("({").strip() for p in out if p.strip().lstrip("({").strip()]


def matches(part, rules):
    """The first ask rule the part matches, or None. A prefix rule matches the
    prefix followed by the end or a space; case is ignored."""
    low = part.lower()
    for prefix, exact in rules:
        p = prefix.lower()
        if exact:
            if low == p:
                return prefix
        elif low == p or low.startswith(p + " ") or (p.endswith(" ") and low.startswith(p)):
            return prefix
    return None


def route(part, custom):
    words = part.lower().split()
    for name, test, hint in ROUTES:
        if words and test(words + [""]):
            return custom.get(name, hint)
    return custom.get("otherwise", OTHERWISE)


def custom_routes():
    try:
        with open(POLICY, encoding="utf-8-sig") as fh:
            routes = json.load(fh).get("routes") or {}
        return {k: str(v) for k, v in routes.items()} if isinstance(routes, dict) else {}
    except (OSError, ValueError):
        return {}


def decide(payload):
    """(blocked, message) for one hook payload."""
    if payload.get("tool_name") not in TOOLS or not os.path.exists(FLAG):
        return False, ""
    command = (payload.get("tool_input") or {}).get("command") or ""
    rules = ask_rules(payload.get("cwd") or os.getcwd(), payload.get("tool_name"))
    for part in parts(command):
        rule = matches(part, rules)
        if rule is not None:
            return True, (f"Blocked by the AFK hook (nobody is there to approve it): `{part[:120]}` matches the "
                          f"ask rule `{rule}`. Route: {route(part, custom_routes())}.")
    return False, ""


def log(path, line):
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        blocked, message = decide(payload)
        if blocked:
            log(BLOCKS, json.dumps({"when": now(), "session": payload.get("session_id"), "tool": payload.get("tool_name"),
                                    "cwd": payload.get("cwd"), "command": (payload.get("tool_input") or {}).get("command"),
                                    "message": message}))
            sys.stderr.write(message + "\n")
            return 2
        return 0
    except Exception:  # fail open: a stall costs the night; a fault here must not
        log(FAULTS, f"{now()} {traceback.format_exc().strip()}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
