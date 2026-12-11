#!/usr/bin/env python3
"""afk.py -- leave Claude Code sessions working while you are away, safely.

    python -I afk.py install                    once per machine: the hook and the files
    python -I afk.py enroll [--project DIR]     once per project (default: the project of the current folder)
    python -I afk.py unenroll [--project DIR]
    python -I afk.py arm [--level LEVEL]        before you leave (default level: full)
    python -I afk.py morning                    when you are back
    python -I afk.py status
    python -I afk.py snapshot                   a snapshot of every enrolled repository, by hand
    python -I afk.py uninstall                  remove the hook's registration (files are kept)

Three parts, one flag:
- afk_snapshot.py takes a snapshot of every enrolled repository when you arm
  and again at morning (unchanged trees write nothing), through a temporary
  index, so the state you left can be restored byte for byte. morning lists
  the commits made since arm, the files added and deleted, and the files
  more than one of those commits changed (where sessions may have written
  over each other), and diffs the two snapshots.
- afk_hook.py, while armed, refuses at once any command an ask rule would hold
  for your approval, with a hint naming a route that needs none. Nothing stalls.
- The levels (afk_policy.json, an ordered list) say what runs unprompted while
  you are away. A hook cannot override an ask rule (Claude Code's permissions
  documentation), so `arm --level L` LIFTS the ask rules of every class the
  level unlocks from your user settings for the night, and `morning` puts the
  file back exactly as it was.

Everything lives in one folder outside every repository, where sessions are
not meant to write (deny Edit and Write on it in your settings): by default
${CLAUDE_USER_DIR:-~/claude}/hooks/afk, or REPOKIT_AFK_HOME. A project enrols
itself and the extra repositories its settings name:

    [tool.repokit-common.afk]
    repos = ["private"]

Settings are only ever edited with a byte copy first (kept in
settings-backups/), an atomic write that must parse, and a read-back.

Environment for tests: REPOKIT_AFK_HOME, REPOKIT_AFK_USER_SETTINGS (the settings
file to read and edit).

Exit codes: 0 done; 1 a step failed; 2 refused (nothing changed).
"""
import argparse
import datetime
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import afk_snapshot  # noqa: E402
from repokit_config import no_window_flags  # noqa: E402

USER_DIR = pathlib.Path(os.environ.get("CLAUDE_USER_DIR") or pathlib.Path.home() / "claude")
HOME = pathlib.Path(os.environ.get("REPOKIT_AFK_HOME") or USER_DIR / "hooks" / "afk")
USER_SETTINGS = pathlib.Path(os.environ.get("REPOKIT_AFK_USER_SETTINGS")
                             or pathlib.Path.home() / ".claude" / "settings.json")
FLAG = HOME / "ARMED"
HISTORY = HOME / "armed-history"
BACKUPS = HOME / "settings-backups"
PROJECTS = HOME / "projects.json"
POLICY = HOME / "afk_policy.json"
BLOCKS = HOME / "blocks.jsonl"
FAULTS = HOME / "faults.log"
FILES = ["afk.py", "afk_hook.py", "afk_snapshot.py", "repokit_config.py"]
DEFAULT_POLICY = "afk_policy.default.json"
PREFIX = afk_snapshot.PREFIX


def say(msg=""):
    print(msg, flush=True)


def stamp(t=None):
    return datetime.datetime.fromtimestamp(t or time.time()).strftime("%Y%m%d-%H%M%S")


def sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


# ---- settings, edited with care --------------------------------------------

def backup_settings(why):
    BACKUPS.mkdir(parents=True, exist_ok=True)
    dest = BACKUPS / f"settings.json.{stamp()}-{why}"
    n = 1
    while dest.exists():
        n += 1
        dest = BACKUPS / f"settings.json.{stamp()}-{why}-{n}"
    shutil.copy2(USER_SETTINGS, dest)
    if sha(dest) != sha(USER_SETTINGS):
        raise OSError(f"the settings backup {dest} does not match the original")
    return dest


def read_settings(path=None):
    """The settings as JSON; utf-8-sig, so a file saved with a byte-order mark
    reads like any other."""
    return json.loads(pathlib.Path(path or USER_SETTINGS).read_text(encoding="utf-8-sig"))


def ask_list(data):
    """The settings' permissions.ask as a list of strings, whatever shape the
    file is in (missing, null, not a list)."""
    perms = data.get("permissions") if isinstance(data.get("permissions"), dict) else {}
    ask = perms.get("ask")
    return [str(r) for r in ask] if isinstance(ask, list) else []


def set_ask_list(data, ask):
    if not isinstance(data.get("permissions"), dict):
        data["permissions"] = {}
    data["permissions"]["ask"] = ask


def write_settings(data):
    tmp = USER_SETTINGS.with_name(USER_SETTINGS.name + ".afk-tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    json.loads(tmp.read_text(encoding="utf-8"))  # it must parse before it replaces anything
    os.replace(tmp, USER_SETTINGS)


def hook_command():
    return f'python -I "{HOME / "afk_hook.py"}"'


def hook_registered(data=None):
    try:
        data = data if data is not None else read_settings()
    except (OSError, ValueError) as e:
        return False, f"cannot read {USER_SETTINGS}: {e}"
    for group in (data.get("hooks") or {}).get("PreToolUse") or []:
        for h in group.get("hooks") or []:
            if "afk_hook.py" in str(h.get("command") or ""):
                return True, f"registered for {group.get('matcher')!r} in {USER_SETTINGS}"
    return False, f"no PreToolUse hook in {USER_SETTINGS} runs afk_hook.py (run: afk.py install)"


# ---- the policy ---------------------------------------------------------------

def policy():
    return json.loads(POLICY.read_text(encoding="utf-8-sig"))


def lifted_rules(pol, level):
    levels = pol["levels"]
    if level not in levels:
        raise ValueError(f"unknown level {level!r}; the levels are {levels}")
    rank = levels.index(level)
    rules = []
    for c in pol["classes"].values():
        if levels.index(c["unlocked_at"]) <= rank:
            rules += [r for r in c["ask_rules"] if r not in rules]
    return rules


# ---- projects -----------------------------------------------------------------

def projects():
    try:
        return json.loads(PROJECTS.read_text(encoding="utf-8-sig")).get("projects", [])
    except (OSError, ValueError):
        return []


def save_projects(items):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = PROJECTS.with_name("projects.json.tmp")
    tmp.write_text(json.dumps({"projects": items}, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, PROJECTS)


def repos():
    out = []
    for p in projects():
        out += [r for r in p.get("repos", []) if r not in out]
    return out


# ---- the hook, tried --------------------------------------------------------------

def hook_verdict(tool, cmd, cwd=None):
    """The installed hook's exit code for one command, armed in a scratch
    folder, reading the ask rules it really reads (after any lift)."""
    with tempfile.TemporaryDirectory(prefix="afk-check-") as tmp:
        (pathlib.Path(tmp) / "ARMED").write_text("", encoding="utf-8")
        env = dict(os.environ, REPOKIT_AFK_HOME=tmp)
        payload = json.dumps({"session_id": "afk-check", "tool_name": tool, "cwd": cwd or str(HOME),
                              "tool_input": {"command": cmd}})
        return subprocess.run([sys.executable, "-I", str(HOME / "afk_hook.py")], input=payload.encode("utf-8"),
                              capture_output=True, env=env, timeout=30, creationflags=no_window_flags()).returncode


CANNED = [("Bash", "rm -rf build && echo done", 2), ("PowerShell", "Remove-Item -Recurse -Force build", 2),
          ("Bash", "git status", 0)]


# ---- install / uninstall -------------------------------------------------------------

def install():
    HOME.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copy2(HERE / name, HOME / name)
    if not POLICY.exists():
        shutil.copy2(HERE / DEFAULT_POLICY, POLICY)
        say(f"  the policy: {POLICY} (the default; edit it to widen a level)")
    else:
        say(f"  the policy: {POLICY} (kept as it is)")
    say(f"  copied {', '.join(FILES)} into {HOME}")
    if not USER_SETTINGS.exists():
        say(f"afk: REFUSED: no user settings at {USER_SETTINGS}")
        return 2
    data = read_settings()
    ok, why = hook_registered(data)
    if ok:
        say(f"  the hook: already {why}")
    else:
        backup = backup_settings("install")
        groups = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
        groups.append({"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": hook_command(), "timeout": 5}]})
        write_settings(data)
        ok, why = hook_registered()
        if not ok:
            shutil.copy2(backup, USER_SETTINGS)
            say(f"afk: FAILED: the hook did not read back as registered; the settings were put back ({backup})")
            return 1
        say(f"  the hook: {why} (copy of the settings before: {backup})")
    bad = [f"{tool} `{cmd}` exited {got}, expected {want}" for tool, cmd, want in CANNED
           if (got := install_check(tool, cmd)) != want]
    if bad:
        say("afk: FAILED: the installed hook does not behave: " + "; ".join(bad))
        return 1
    say("  snapshots: one when you arm and one at morning, of every enrolled repository")
    say("installed. Next: `afk.py enroll` in each project, then deny Edit and Write on "
        f"{HOME} in your settings so a session cannot disarm itself.")
    return 0


def install_check(tool, cmd):
    """install's check of the copied hook: armed in a scratch folder, against
    a canned ask list (the user's own rules are not involved)."""
    with tempfile.TemporaryDirectory(prefix="afk-install-check-") as tmp:
        canned = pathlib.Path(tmp) / "ask.json"
        canned.write_text(json.dumps({"permissions": {"ask": ["Bash(rm:*)", "Bash(rm -rf:*)", "Bash(Remove-Item:*)"]}}),
                          encoding="utf-8")
        (pathlib.Path(tmp) / "ARMED").write_text("", encoding="utf-8")
        env = dict(os.environ, REPOKIT_AFK_HOME=tmp, REPOKIT_AFK_SETTINGS=str(canned))
        payload = json.dumps({"session_id": "afk-install-check", "tool_name": tool, "tool_input": {"command": cmd}})
        return subprocess.run([sys.executable, "-I", str(HOME / "afk_hook.py")], input=payload.encode("utf-8"),
                              capture_output=True, env=env, timeout=30, creationflags=no_window_flags()).returncode


def uninstall():
    if FLAG.exists():
        say("afk: REFUSED: armed; run morning first")
        return 2
    if USER_SETTINGS.exists():
        data = read_settings()
        groups = (data.get("hooks") or {}).get("PreToolUse") or []
        kept = []
        removed = 0
        for g in groups:
            hooks = [h for h in g.get("hooks") or [] if "afk_hook.py" not in str(h.get("command") or "")]
            removed += len(g.get("hooks") or []) - len(hooks)
            if hooks:
                kept.append(dict(g, hooks=hooks))
        if removed:
            backup = backup_settings("uninstall")
            data["hooks"]["PreToolUse"] = kept
            write_settings(data)
            say(f"  the hook's registration removed (copy of the settings before: {backup})")
        else:
            say("  the hook was not registered")
    say(f"uninstalled. The files in {HOME} are kept (projects, logs, backups); remove them yourself if you want.")
    return 0


# ---- enrol ----------------------------------------------------------------------

def enroll(project_dir, add=True):
    start = pathlib.Path(project_dir or os.getcwd()).resolve()
    found = afk_snapshot.project_repos(start)
    root = str(found[0])
    items = [p for p in projects() if p.get("root") != root]
    if add:
        if afk_snapshot.text(afk_snapshot.git(found[0], ["rev-parse", "--is-inside-work-tree"], check=False)) != "true":
            say(f"afk: REFUSED: {root} is not a git work tree")
            return 2
        items.append({"root": root, "repos": [str(r) for r in found]})
        save_projects(items)
        say(f"enrolled {root}: {len(found)} repositor{'y' if len(found) == 1 else 'ies'} ({', '.join(str(r) for r in found)})")
    else:
        save_projects(items)
        say(f"unenrolled {root}")
    return 0


def snapshot():
    failed = 0
    if not repos():
        say("afk: nothing enrolled (run: afk.py enroll in a project)")
        return 0
    for repo in repos():
        try:
            afk_snapshot.save(repo)
            afk_snapshot.prune(repo)
        except (afk_snapshot.GitError, OSError) as e:
            failed += 1
            say(f"{repo}: FAILED: {e}")
    return 1 if failed else 0


# ---- arm / morning / status ---------------------------------------------------------

def write_flag(state):
    """The flag, written atomically: a reader sees the old file or the new one,
    never half of one."""
    tmp = FLAG.with_name("ARMED.tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, FLAG)


def plan_lift(rules):
    """Copies the settings aside and works out which ask rules come out.
    Nothing is edited here: the plan goes into the flag first, so an
    interruption at any later point leaves morning knowing what to undo."""
    backup = backup_settings("arm")
    data = read_settings()
    ask = ask_list(data)
    removed = list(dict.fromkeys(r for r in ask if r in rules))
    record = {"settings": str(USER_SETTINGS), "backup": str(backup), "original_sha": sha(backup),
              "removed": removed, "written_sha": None}
    return data, ask, record


def apply_lift(data, ask, record):
    """Edits the settings as planned and reads them back. Returns a problem, or None."""
    gone = set(record["removed"])
    if gone:
        set_ask_list(data, [r for r in ask if r not in gone])
        write_settings(data)
    record["written_sha"] = sha(USER_SETTINGS)
    if ask_list(read_settings()) != [r for r in ask if r not in gone]:
        return "the settings did not read back as planned"
    return None


def restore(record):
    """Puts the lifted rules back. The exact arm-time bytes when the file is as
    the lift left it; nothing when the lift was never written; otherwise (the
    file changed meanwhile, or the lift was written but not yet recorded) the
    rules are added back to what is there, after a copy of it, without
    duplicates. Returns a sentence for the report."""
    path, backup = pathlib.Path(record["settings"]), pathlib.Path(record["backup"])
    if not backup.exists():
        return f"SETTINGS NOT RESTORED: the backup {backup} is missing; add back by hand: {record.get('removed')}"
    current = sha(path) if path.exists() else None
    if record.get("written_sha") and current == record["written_sha"]:
        tmp = path.with_name(path.name + ".afk-tmp")
        shutil.copy2(backup, tmp)
        os.replace(tmp, path)
        return (f"settings restored byte for byte from {backup}" if sha(path) == record["original_sha"]
                else f"SETTINGS RESTORE MISMATCH: compare {path} with {backup}")
    if current == record.get("original_sha"):
        return "the settings were never changed (the lift had not been written); nothing to restore"
    copy = backup_settings("before-merge")
    data = read_settings(path)
    ask = ask_list(data)
    back = [r for r in dict.fromkeys(record.get("removed", [])) if r not in ask]
    set_ask_list(data, ask + back)
    write_settings(data)
    return (f"the settings were not as the lift left them, so they were not overwritten: {len(back)} lifted rule(s) "
            f"added back to the current file (its copy before: {copy}; the arm-time copy: {backup})")


def arm(now, level):
    if FLAG.exists():
        say(f"afk: REFUSED: already armed ({FLAG}); run morning first")
        return 2
    if not (HOME / "afk_hook.py").is_file() or not POLICY.is_file():
        say(f"afk: REFUSED: not installed in {HOME} (run: afk.py install)")
        return 2
    try:
        rules = lifted_rules(policy(), level)
    except (OSError, ValueError, KeyError) as e:
        say(f"afk: REFUSED: the policy {POLICY}: {e}")
        return 2
    reasons = []
    ok, why = hook_registered()
    say(f"  the hook: {why}")
    if not ok:
        reasons.append("the hook is not registered")
    roots = [p["root"] for p in projects()]
    problems = [f"{tool} `{cmd[:40]}`: exit {got}, expected {want}" for tool, cmd, want in CANNED
                if (got := hook_verdict(tool, cmd, roots[0] if roots else None)) != want]
    say(f"  the hook on {len(CANNED)} canned lines: {'as expected' if not problems else '; '.join(problems)}")
    if problems:
        reasons.append("the hook does not behave")
    if not repos():
        reasons.append("nothing is enrolled (run: afk.py enroll in a project)")
    if reasons:
        say("afk: REFUSED, nothing set: " + "; ".join(reasons))
        return 2
    for repo in repos():  # the last known good state: what morning compares against
        afk_snapshot.save(repo, out=sys.stdout)
    state = {"armed_at": now, "armed_at_text": datetime.datetime.fromtimestamp(now).isoformat(timespec="seconds"),
             "level": level, "snapshots": {r: (afk_snapshot.snapshots(r) or [[None]])[0][0] for r in repos()},
             "heads": {r: afk_snapshot.head(r) for r in repos()}, "settings": None}

    write_flag(state)  # first: if anything below fails, morning still knows what to undo
    if rules:
        record, problem = None, None
        try:
            data, ask, record = plan_lift(rules)
            state["settings"] = record
            write_flag(state)  # the plan is on disk before the settings are touched
            problem = apply_lift(data, ask, record)
            write_flag(state)  # and now the sha of what was written
            if not problem:
                checks = [("Bash", "mkdir -p afk-check", 0)] if any("mkdir" in r for r in rules) else []
                checks.append(("Bash", "rm -rf afk-check", 2))
                bad = [f"{cmd} exited {got}, expected {want}" for tool, cmd, want in checks
                       if (got := hook_verdict(tool, cmd, roots[0] if roots else None)) != want]
                problem = "after the lift, the hook: " + "; ".join(bad) if bad else None
        except BaseException as e:  # Ctrl-C and timeouts included: the rules must come back
            if record is not None:
                say("  " + restore(record))  # if this raises too, the flag stays and morning restores
            if FLAG.exists():
                os.replace(FLAG, FLAG.with_name("ARMED.failed"))
            say(f"afk: FAILED while lifting ({type(e).__name__}: {e}); the settings were put back, nothing is armed")
            if isinstance(e, Exception):
                return 1
            raise
        if problem:
            say("  " + restore(record))
            os.replace(FLAG, FLAG.with_name("ARMED.failed"))
            say(f"afk: REFUSED: {problem}; the settings were put back, nothing is armed")
            return 2
        say(f"  level {level}: lifted {len(record['removed'])} ask rule(s) from {USER_SETTINGS} until morning "
            f"(copy: {record['backup']}): {', '.join(record['removed']) or 'none were present'}")
        held = []
        for root in roots:
            for f in (pathlib.Path(root) / ".claude" / "settings.json", pathlib.Path(root) / ".claude" / "settings.local.json"):
                try:
                    held += [f"{r} in {f}" for r in ask_list(read_settings(f)) if r in rules]
                except (OSError, ValueError):
                    continue
        for h in held:
            say(f"  NOTE: still asked, from a project's own settings (not edited): {h}")
    else:
        say(f"  level {level}: nothing lifted; every ask-rule command is blocked with a route")
    say(f"ARMED at {datetime.datetime.fromtimestamp(now):%H:%M}, level {level}. Run `afk.py morning` when back.")
    return 0


def _since(path, armed_at, parse):
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        x = parse(line)
        if x and x[0] >= armed_at:
            out.append(x)
    return out


def commits_since(repo, arm_head):
    """(report lines, span): the commits made since arm, and the git log range
    that holds them (None when there are none to read). arm_head is the HEAD
    arm recorded: a sha, None (no commit yet at arm), or False (not recorded)."""
    now_head = afk_snapshot.head(repo)
    if arm_head is False:
        return "commits since arm: not recorded at arm time", None
    if now_head is None or arm_head == now_head:
        return "commits since arm: none", None
    if arm_head is None:
        span = [now_head]
    else:
        base = afk_snapshot.text(afk_snapshot.git(repo, ["merge-base", arm_head, now_head], check=False))
        if base != arm_head:
            return (f"commits since arm: HEAD no longer descends from the arm-time HEAD (history rewritten?): "
                    f"at arm {arm_head[:12]}, now {now_head[:12]}"), None
        span = [f"{arm_head}..{now_head}"]
    lines = afk_snapshot.text(afk_snapshot.git(repo, ["log", "--oneline", "--no-decorate", *span],
                                               check=False)).splitlines()
    return f"commits since arm: {len(lines)}" + "".join(f"\n  {line}" for line in lines), span


def files_in_several_commits(repo, span):
    """[(path, [short shas, oldest first])] for every file more than one
    commit in span changed: where two sessions may have written over each
    other, so the first places to read. Most commits first, then by path."""
    out = afk_snapshot.text(afk_snapshot.git(
        repo, ["log", "--reverse", "--no-renames", "--name-only", "--format=%x00%h", *span], check=False))
    touched = {}
    for block in out.split("\0")[1:]:
        sha, *paths = [line for line in block.splitlines() if line.strip()]
        for p in dict.fromkeys(paths):
            touched.setdefault(p, []).append(sha)
    return sorted(((p, s) for p, s in touched.items() if len(s) > 1), key=lambda x: (-len(x[1]), x[0]))


def morning(now, use_backup=None):
    if not FLAG.exists():
        say("afk: not armed; nothing to report")
        return 0
    try:
        state = json.loads(FLAG.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("not a JSON object")
    except ValueError as e:
        newest = sorted(BACKUPS.glob("settings.json.*-arm*"))
        if not use_backup:
            say(f"afk: REFUSED: the flag {FLAG} cannot be read ({e}), so morning cannot tell what was lifted; "
                f"nothing is disarmed. The newest arm-time copy of your settings: "
                f"{newest[-1] if newest else 'none found in ' + str(BACKUPS)}. Run `afk.py morning --use-backup "
                f"<that copy>` to add back every ask rule it has and your settings lack (after a copy), then disarm.")
            return 2
        src = pathlib.Path(use_backup)
        say("--- the settings: " + restore({"settings": str(USER_SETTINGS), "backup": str(src), "original_sha": sha(src),
                                            "removed": ask_list(read_settings(src)), "written_sha": None}))
        state = {}
    else:
        if use_backup:
            say("  --use-backup is not needed: the flag is readable; restoring from its own record")
    armed_at = state.get("armed_at", 0)
    say(f"Armed at {state.get('armed_at_text', '?')} (level {state.get('level', '?')}); "
        f"now {datetime.datetime.fromtimestamp(now):%Y-%m-%dT%H:%M:%S}.")
    if state.get("settings"):
        # First, before any report: nothing below may leave the rules lifted.
        # If this raises, the flag stays and morning can be run again.
        say("--- the settings: " + restore(state["settings"]))

    def block(line):
        try:
            b = json.loads(line)
            return datetime.datetime.fromisoformat(b["when"]).timestamp(), b
        except (ValueError, KeyError):
            return None
    blocks = _since(BLOCKS, armed_at, block)
    say(f"\n--- the hook blocked {len(blocks)} command(s) while armed")
    for _, b in blocks:
        say(f"  {b['when']}  {b.get('tool')}: {str(b.get('command'))[:100]}")

    def fault(line):
        try:
            return datetime.datetime.fromisoformat(line[:19]).timestamp(), line.strip()
        except ValueError:
            return None
    faults = _since(FAULTS, armed_at, fault)
    say(f"\n--- the hook's faults while armed (each let its call through): {len(faults)}")
    for _, f in faults:
        say(f"  {f[:160]}")
    say("\n--- the morning snapshot")
    heads = state.get("heads") or {}
    for repo, start in (state.get("snapshots") or {}).items():
        try:  # one repository's trouble never stops the report, nor the disarm
            afk_snapshot.save(repo)
            say(f"\n--- {repo}")
            report, span = commits_since(repo, heads.get(repo, False))
            say("  " + report.replace("\n", "\n  "))
            if span:
                several = files_in_several_commits(repo, span)
                say(f"  files changed by more than one commit since arm (read these first for collisions): {len(several)}"
                    + "".join(f"\n    {p}  ({len(s)} commits: {' '.join(s)})" for p, s in several))
            rows = afk_snapshot.snapshots(repo)
            end = rows[0][0] if rows else None
            if start and end and start != end:
                added = afk_snapshot.text(afk_snapshot.git(
                    repo, ["diff", "--name-only", "--no-renames", "--diff-filter=A", start, end], check=False)).splitlines()
                say(f"  files added since arm: {len(added)}" + "".join(f"\n    {f}" for f in added))
                deleted = afk_snapshot.text(afk_snapshot.git(
                    repo, ["diff", "--name-only", "--no-renames", "--diff-filter=D", start, end], check=False)).splitlines()
                say(f"  files deleted since arm: {len(deleted)}" + "".join(f"\n    {f}" for f in deleted))
                stat = afk_snapshot.text(afk_snapshot.git(repo, ["diff", "--stat", start, end], check=False))
                say(f"  changed since arm time ({start[len(PREFIX):]} -> {end[len(PREFIX):]}):\n  "
                    + (stat.replace("\n", "\n  ") or "(no difference)"))
            else:
                say("  nothing changed in the working tree since arm time")
            afk_snapshot.prune(repo)
        except Exception as e:
            say(f"\n--- {repo}: FAILED: {type(e).__name__}: {e}")
    say("\nFor the story behind these lists, run /recap-catchmeup in a Claude Code session.")
    HISTORY.mkdir(parents=True, exist_ok=True)
    kept = HISTORY / f"ARMED.{stamp(armed_at or now)}"
    os.replace(FLAG, kept)
    say(f"\nDISARMED: the flag is kept as {kept}")
    return 0


def status():
    say(f"{'ARMED' if FLAG.exists() else 'not armed'} ({HOME})")
    ok, why = hook_registered()
    say(f"  the hook: {why}")
    for repo in repos():
        rows = afk_snapshot.snapshots(repo)
        say(f"  {repo}: " + (f"newest snapshot {rows[0][0][len(PREFIX):]} "
                             f"(taken {datetime.datetime.fromtimestamp(rows[0][1]):%Y-%m-%d %H:%M})"
                             if rows else "no snapshot yet (arm takes one)"))
    if not repos():
        say("  nothing enrolled")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="afk.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("install")
    sub.add_parser("uninstall")
    for name in ("enroll", "unenroll"):
        e = sub.add_parser(name)
        e.add_argument("--project")
    a_ = sub.add_parser("arm")
    a_.add_argument("--level", default="full")
    m = sub.add_parser("morning")
    m.add_argument("--use-backup", help="only when the flag is unreadable: add back the ask rules this copy has")
    for name in ("status", "snapshot"):
        sub.add_parser(name)
    for p in sub.choices.values():
        p.add_argument("--now", type=float, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    now = a.now if a.now is not None else time.time()
    try:
        if a.cmd == "install":
            return install()
        if a.cmd == "uninstall":
            return uninstall()
        if a.cmd in ("enroll", "unenroll"):
            return enroll(a.project, add=a.cmd == "enroll")
        if a.cmd == "arm":
            return arm(now, a.level)
        if a.cmd == "morning":
            return morning(now, a.use_backup)
        if a.cmd == "snapshot":
            return snapshot()
        return status()
    except (OSError, ValueError, afk_snapshot.GitError) as e:
        say(f"afk: FAILED: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
