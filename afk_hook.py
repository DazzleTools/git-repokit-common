#!/usr/bin/env python3
"""afk_hook.py -- while you are away, a command that would wait for your
approval is refused at once, with a hint naming a route that needs none.

A Claude Code PreToolUse hook for the Bash and PowerShell tools, installed and
registered by `afk.py install`. Apart from the shape guard (below), it does
nothing unless the flag file ARMED exists in its home folder (`afk.py arm`
sets it, `afk.py morning` clears it).
With the flag set, each command a line runs is matched against the Bash(...)
ask rules of the user's settings and of the project the session works in
(found from the session's cwd), and for the PowerShell tool its
PowerShell(...) rules too: a command that matches is blocked (exit 2, the
hint on stderr, a line in blocks.jsonl). Everything else passes to the normal
rules.

The commands of a line are found by splitting it on && || ; | & and newlines
outside quotes, and by reading inside each $(...) (and, for Bash, `...`),
quoted in double quotes or not. Bash escapes with the backslash and
PowerShell with the backtick, so an escaped quote neither opens nor closes a
string; single quotes are literal. A & inside a redirection (2>&1, &>file)
does not split. Leading VAR=value words and the wrappers sudo, env, command,
nohup, time and exec are taken off, so `sudo rm -rf x` is checked as
`rm -rf x`. It is still a reading, not a shell: a form it misses (an alias, a
function, eval, a script file) is not blocked, and waits at the usual prompt.

It only ever blocks. A hook's "allow" cannot override an ask rule (Claude
Code's permissions documentation), so commands that should run unattended are
lifted from the ask list for the night by `afk.py arm --level ...` instead.

One check runs armed or not, for the Bash tool: the shape guard. A chain that
changes folder (`cd <dir>` or `pushd <dir>`) and then runs a git command an
ask rule catches (`cd repo && git add x`) waits for approval every time, while
git's own -C option does the same in one call that an allow rule can name
(`git -C repo add x`). The guard refuses such a chain at once, naming the
single calls to run instead. It never rewrites a command: nothing in the
chain runs. The folder is carried over word for word, so the shell reads it
the same way, and a second cd becomes a second -C, which git reads relative
to the first, as the shell would. `cd` with no folder, `cd -`, or a part it
cannot read leaves the chain to the normal rules. Set "shape_guard": false in
afk_policy.json to turn it off.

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
import shlex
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


WRAPPERS = ("sudo", "env", "command", "nohup", "time", "exec")
WRAPPER_OPTION_ARGS = {"sudo": ("-u", "-g", "-h", "-p", "-C", "-D", "-U", "-r", "-t"), "env": ("-u", "-C", "-S")}
ASSIGNMENT = re.compile(r"""[A-Za-z_][A-Za-z0-9_]*=(?:'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^\s'"\\])*\s+""")
WORD = re.compile(r"(\S+)\s+")


def unwrap(part):
    """The command a part really runs: leading VAR=value words and the
    wrappers sudo, env (both with their options), command, nohup, time and
    exec taken off, so `sudo rm -rf x` is checked as `rm -rf x`. Options
    are taken off only after sudo and env: `command -v rm` runs nothing."""
    p = part
    while True:
        m = ASSIGNMENT.match(p)
        if m:
            p = p[m.end():]
            continue
        m = WORD.match(p)
        if not m or m.group(1) not in WRAPPERS:
            break
        wrapper, p = m.group(1), p[m.end():]
        while wrapper in WRAPPER_OPTION_ARGS:
            m = WORD.match(p)
            if not m or not m.group(1).startswith("-"):
                break
            p = p[m.end():]
            if m.group(1) in WRAPPER_OPTION_ARGS[wrapper]:
                m = WORD.match(p)
                p = p[m.end():] if m else p
    return p.strip() or part


def closing(command, start, escape):
    """The index of the ")" that closes the "(" at start, or None."""
    depth, quote, i = 0, None, start
    while i < len(command):
        c = command[i]
        if c == escape and quote != "'":
            i += 2
            continue
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def parts(command, tool="Bash"):
    """The commands a command line runs, each with its wrappers taken off:
    split on && || ; | & and newlines outside quotes, and the commands inside
    each $(...) (and, for Bash, `...`) listed right after the part that holds
    them, quoted or not. Bash's escape is the backslash and PowerShell's the
    backtick, so an escaped quote neither opens nor closes a string; inside
    single quotes nothing is special. A & that belongs to a redirection
    (2>&1, &>file, >&2) does not split."""
    bash = tool != "PowerShell"
    escape = "\\" if bash else "`"
    out, cur, inner, quote, i, n = [], [], [], None, 0, len(command)

    def flush():
        out.append("".join(cur))
        out.extend(inner)
        cur.clear()
        inner.clear()

    while i < n:
        c = command[i]
        if quote == "'":
            cur.append(c)
            if c == "'":
                quote = None
            i += 1
            continue
        if c == escape and i + 1 < n:
            cur.append(command[i:i + 2])
            i += 2
            continue
        if command.startswith("$(", i):
            end = closing(command, i + 1, escape)
            if end is not None:
                inner.extend(parts(command[i + 2:end], tool))
                cur.append(command[i:end + 1])
                i = end + 1
                continue
        if bash and c == "`":
            end = command.find("`", i + 1)
            if end != -1:
                inner.extend(parts(command[i + 1:end], tool))
                cur.append(command[i:end + 1])
                i = end + 1
                continue
        if quote == '"':
            cur.append(c)
            if c == '"':
                quote = None
        elif c in "'\"":
            quote = c
            cur.append(c)
        elif command.startswith(("&&", "||"), i):
            flush()
            i += 1
        elif c == "&" and not ((i and command[i - 1] in "<>") or command.startswith("&>", i)):
            flush()
        elif c in ";|\n\r":
            flush()
        else:
            cur.append(c)
        i += 1
    flush()
    cleaned = (p.strip().lstrip("({").strip() for p in out)
    return [unwrap(p) for p in cleaned if p]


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


def policy():
    """afk_policy.json as a dict; {} when it is missing, unreadable or not an object."""
    try:
        with open(POLICY, encoding="utf-8-sig") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def custom_routes(pol):
    routes = pol.get("routes") or {}
    return {k: str(v) for k, v in routes.items()} if isinstance(routes, dict) else {}


CD = ("cd", "pushd")
SHAPE = "Refused by the AFK hook's shape guard (armed or not)"


def may_have_cd(command):
    """A cheap first look, so that most calls never read the settings."""
    low = command.lower()
    return "cd " in low or "pushd " in low


def shape(command, rules):
    """The refusal for a chain that changes folder and then runs a git command
    an ask rule catches, or "" when the chain is not that shape."""
    where, calls, caught = [], [], []
    for part in parts(command):
        if part.endswith(")") and part.count(")") > part.count("("):
            part = part.rstrip(")").rstrip()  # the end of a subshell: (cd x && git add y)
        try:
            words = shlex.split(part, posix=True)
        except ValueError:
            return ""  # a part it cannot read: leave the chain to the normal rules
        if not words:
            continue
        if words[0] in CD:
            if len(words) != 2 or words[1] == "-":
                return ""  # `cd` alone or `cd -`: no folder to name
            where.append(part.split(None, 1)[1].strip())  # word for word, so the shell reads it the same way
        elif words[0] == "git" and where:
            rule = matches(part, rules)
            if rule is not None:
                caught.append((part, rule))
            rest = part.split(None, 1)[1] if len(words) > 1 else ""
            calls.append("`git " + " ".join(f"-C {d}" for d in where) + (f" {rest}`" if rest else "`"))
        elif where:
            calls.append(f"`{part}` (it ran in {where[-1]}: give it that folder its own way)")
        else:
            calls.append(f"`{part}`")
    if not caught:
        return ""
    part, rule = caught[0]
    return (f"{SHAPE}: this chain changes folder and then runs `{part[:120]}`, which matches the ask rule `{rule}`, "
            f"so as written it waits for approval every time; git's -C does the same in one call, without the cd. "
            f"Nothing has run. Run instead, each as a call of its own: {'; '.join(calls)}.")


def decide(payload):
    """(blocked, message) for one hook payload."""
    tool = payload.get("tool_name")
    if tool not in TOOLS:
        return False, ""
    command = (payload.get("tool_input") or {}).get("command") or ""
    armed = os.path.exists(FLAG)
    if not armed and not (tool == "Bash" and may_have_cd(command)):
        return False, ""
    pol = policy()
    guard = tool == "Bash" and pol.get("shape_guard", True) is not False
    if not armed and not guard:
        return False, ""
    rules = ask_rules(payload.get("cwd") or os.getcwd(), tool)
    if guard and may_have_cd(command):
        message = shape(command, rules)
        if message:
            return True, message
    if not armed:
        return False, ""
    for part in parts(command, tool):
        rule = matches(part, rules)
        if rule is not None:
            return True, (f"Blocked by the AFK hook (nobody is there to approve it): `{part[:120]}` matches the "
                          f"ask rule `{rule}`. Route: {route(part, custom_routes(pol))}.")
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
            log(BLOCKS, json.dumps({"when": now(), "kind": "shape" if message.startswith(SHAPE) else "ask",
                                    "session": payload.get("session_id"), "tool": payload.get("tool_name"),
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
