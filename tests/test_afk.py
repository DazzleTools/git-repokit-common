"""Tests for afk.py: install, enrol, snapshot, arm, morning, uninstall.

These commands edit a user's Claude Code settings, so every test is
structurally unable to reach the real ones:
- an autouse fixture points REPOKIT_AFK_HOME and REPOKIT_AFK_USER_SETTINGS at
  tmp_path before anything runs, and every afk.py call is a child process
  that inherits them;
- a module fixture checks the real ~/.claude/settings.json byte for byte at
  the end.
Commits made in the throwaway repositories pass -c commit.gpgsign=false, so
no signing prompt can fire.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AFK = ROOT / "afk.py"
ASK = ["Bash(mkdir:*)", "Bash(mkdir :*)", "Bash(md:*)", "Bash(rm:*)", "Bash(rm -rf:*)", "Bash(Remove-Item:*)",
       "Bash(cp:*)", "Bash(Copy-Item:*)", "Bash(robocopy:*)", "Bash(git commit:*)", "Bash(git add:*)"]
OTHER_HOOK = {"matcher": "Bash", "hooks": [{"type": "command", "command": "python -I other_guard.py"}]}
REAL_SETTINGS = Path.home() / ".claude" / "settings.json"


@pytest.fixture(scope="module", autouse=True)
def real_settings_untouched():
    before = REAL_SETTINGS.read_bytes() if REAL_SETTINGS.exists() else None
    yield
    after = REAL_SETTINGS.read_bytes() if REAL_SETTINGS.exists() else None
    assert after == before, "the real user settings were changed by the tests"


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    home = tmp_path / "afk-home"
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"permissions": {"allow": ["Bash(ls:*)"], "ask": ASK},
                                    "hooks": {"PreToolUse": [OTHER_HOOK]}}, indent=4), encoding="utf-8")
    monkeypatch.setenv("REPOKIT_AFK_HOME", str(home))
    monkeypatch.setenv("REPOKIT_AFK_USER_SETTINGS", str(settings))
    monkeypatch.delenv("REPOKIT_AFK_SETTINGS", raising=False)
    return {"home": home, "settings": settings, "original": settings.read_bytes()}


def afk(*args):
    p = subprocess.run([sys.executable, "-I", str(AFK), *args], capture_output=True, text=True, errors="replace",
                       timeout=180, env=dict(os.environ))
    return p.returncode, p.stdout + p.stderr


def git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          env=dict(os.environ, **(env or {}))).stdout.strip()


def make_repo(path):
    path.mkdir(parents=True)
    git(path, "init", "-q")
    (path / "a.txt").write_bytes(b"one\n")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "base")
    return path


@pytest.fixture
def project(tmp_path):
    proj = make_repo(tmp_path / "proj")
    (proj / ".gitignore").write_text("private/\n", encoding="utf-8")
    make_repo(proj / "private")
    (proj / ".repokit-common.toml").write_text('[tool.repokit-common.afk]\nrepos = ["private"]\n', encoding="utf-8")
    return proj


def hook(home, cmd, cwd):
    payload = json.dumps({"session_id": "night", "tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": cmd}})
    return subprocess.run([sys.executable, "-I", str(home / "afk_hook.py")], input=payload.encode(),
                          capture_output=True, env=dict(os.environ)).returncode


def ask_now(sandbox):
    return json.loads(sandbox["settings"].read_text(encoding="utf-8"))["permissions"]["ask"]


def ready(project):
    """installed and enrolled; no snapshot yet: arm takes the first one"""
    assert afk("install")[0] == 0
    assert afk("enroll", "--project", str(project))[0] == 0


def commit(repo, name, text, message):
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", "--", name)
    git(repo, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false",
        "commit", "-q", "-m", message)


def armed(*args):
    """arm as a test's setup step: it must succeed, and when it does not the
    failure shows arm's own output, not a later step's confusion."""
    code, out = afk("arm", *args)
    assert code == 0, f"setup: arm exited {code}:\n{out}"
    return out


def snapshot_refs(repo):
    return git(repo, "for-each-ref", "--format=%(refname)", "refs/afk-snapshots/").split()


def test_install_registers_once_and_schedules_nothing(sandbox):
    code, out = afk("install")
    home = sandbox["home"]
    assert code == 0, out
    assert all((home / n).is_file() for n in ("afk.py", "afk_hook.py", "afk_snapshot.py", "repokit_config.py",
                                              "afk_policy.json"))
    data = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    commands = [h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]]
    assert sum("afk_hook.py" in c for c in commands) == 1 and "python -I other_guard.py" in commands
    assert str(home / "afk_hook.py") in next(c for c in commands if "afk_hook.py" in c)
    backups = list((home / "settings-backups").glob("settings.json.*-install"))
    assert len(backups) == 1 and backups[0].read_bytes() == sandbox["original"]
    assert "one when you arm and one at morning" in out
    code, out = afk("install")
    assert code == 0 and "already registered" in out
    data = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    assert sum("afk_hook.py" in h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]) == 1


def test_no_scheduler_is_called_or_offered():
    for name in ("afk.py", "afk_snapshot.py"):
        source = (ROOT / name).read_text(encoding="utf-8").lower()
        assert not any(word in source for word in ("schtasks", "crontab", "every 15")), f"{name} still schedules"
    code, out = afk("install", "--no-schedule")
    assert code == 2 and "unrecognized arguments: --no-schedule" in out


def test_install_keeps_an_edited_policy(sandbox):
    afk("install")
    policy = sandbox["home"] / "afk_policy.json"
    policy.write_text(policy.read_text(encoding="utf-8").replace('"full"]', '"full", "beyond"]'), encoding="utf-8")
    edited = policy.read_bytes()
    code, out = afk("install")
    assert code == 0 and "kept as it is" in out and policy.read_bytes() == edited


def test_install_refuses_without_user_settings(sandbox):
    sandbox["settings"].unlink()
    code, out = afk("install")
    assert code == 2 and "no user settings" in out


def test_uninstall_removes_only_the_hook(sandbox, project):
    ready(project)
    armed()
    code, out = afk("uninstall")
    assert code == 2 and "armed" in out
    afk("morning")
    code, out = afk("uninstall")
    assert code == 0
    data = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    commands = [h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]]
    assert commands == ["python -I other_guard.py"]
    assert (sandbox["home"] / "projects.json").is_file(), "uninstall keeps the files"


def test_enroll_finds_the_configured_repositories_and_snapshot_covers_them(sandbox, project):
    afk("install")
    code, out = afk("enroll", "--project", str(project))
    assert code == 0
    enrolled = json.loads((sandbox["home"] / "projects.json").read_text(encoding="utf-8"))["projects"]
    assert [Path(r).resolve() for r in enrolled[0]["repos"]] == [project.resolve(), (project / "private").resolve()]
    assert afk("snapshot")[0] == 0
    for repo in (project, project / "private"):
        assert git(repo, "for-each-ref", "refs/afk-snapshots/")
    afk("unenroll", "--project", str(project))
    assert json.loads((sandbox["home"] / "projects.json").read_text(encoding="utf-8"))["projects"] == []


def test_arm_refuses_until_everything_holds(sandbox, project):
    code, out = afk("arm")
    assert code == 2 and "not installed" in out
    afk("install")
    registered = sandbox["settings"].read_bytes()
    sandbox["settings"].write_bytes(sandbox["original"])  # installed files, but the hook unregistered
    code, out = afk("arm")
    assert code == 2 and "not registered" in out
    sandbox["settings"].write_bytes(registered)
    code, out = afk("arm")
    assert code == 2 and "nothing is enrolled" in out
    afk("enroll", "--project", str(project))
    code, out = afk("arm", "--level", "warp")
    assert code == 2 and "unknown level" in out
    assert not (sandbox["home"] / "ARMED").exists()
    afk("morning")


def test_arm_with_no_snapshot_yet_takes_the_first_one(sandbox, project):
    ready(project)
    assert snapshot_refs(project) == [] and snapshot_refs(project / "private") == []
    code, out = afk("arm", "--level", "blocks-only")
    assert code == 0 and "ARMED" in out, out
    assert len(snapshot_refs(project)) == 1 and len(snapshot_refs(project / "private")) == 1
    state = json.loads((sandbox["home"] / "ARMED").read_text(encoding="utf-8"))
    assert state["heads"][str(project)] == git(project, "rev-parse", "HEAD")
    afk("morning")


def test_arm_on_an_unchanged_tree_reuses_the_newest_snapshot(sandbox, project):
    ready(project)
    assert afk("snapshot")[0] == 0
    before = snapshot_refs(project)
    armed("--level", "blocks-only")
    assert snapshot_refs(project) == before, "an unchanged tree writes no new snapshot"
    state = json.loads((sandbox["home"] / "ARMED").read_text(encoding="utf-8"))
    assert state["snapshots"][str(project)] == before[0]
    code, out = afk("morning")
    assert code == 0 and "nothing changed in the working tree since arm time" in out and "commits since arm: none" in out


def test_arm_full_lifts_the_rules_and_morning_restores_them(sandbox, project):
    ready(project)
    before = sandbox["settings"].read_bytes()
    code, out = afk("arm")
    assert code == 0, out
    lifted = sorted(set(ASK) - set(ask_now(sandbox)))
    assert lifted == sorted(["Bash(mkdir:*)", "Bash(mkdir :*)", "Bash(md:*)", "Bash(cp:*)", "Bash(Copy-Item:*)"])
    assert "Bash(robocopy:*)" in ask_now(sandbox) and "Bash(rm:*)" in ask_now(sandbox)
    state = json.loads((sandbox["home"] / "ARMED").read_text(encoding="utf-8"))
    assert state["level"] == "full" and Path(state["settings"]["backup"]).read_bytes() == before
    home = sandbox["home"]
    assert hook(home, "mkdir -p build/gen-x/tools/fixture", project) == 0
    assert hook(home, "rm -rf build", project) == 2
    (project / "a.txt").write_bytes(b"one\ntwo, written while away\n")
    commit(project, "night-notes.md", "what the night's session found\n", "note: the night's findings")
    (project / "draft.md").write_text("an uncommitted draft\n", encoding="utf-8")
    code, out = afk("morning")
    assert code == 0, out
    assert "blocked 1 command" in out and "rm -rf build" in out
    assert "a.txt" in out and "changed since arm time" in out
    assert "commits since arm: 1" in out and "note: the night's findings" in out
    assert "files added since arm: 2" in out and "night-notes.md" in out and "draft.md" in out
    assert "/recap-catchmeup" in out
    assert sandbox["settings"].read_bytes() == before and "restored byte for byte" in out
    assert not (home / "ARMED").exists() and list((home / "armed-history").glob("ARMED.*"))


def test_morning_lists_deletions_and_files_several_commits_changed(sandbox, project):
    ready(project)
    armed("--level", "blocks-only")
    commit(project, "shared.md", "first session's line\n", "note: the first session")
    commit(project, "solo.md", "only one commit\n", "note: a lone change")
    commit(project, "shared.md", "second session's line\n", "note: the second session")
    commit(project, "shared.md", "third\n", "note: a third")
    commit(project, "also.md", "one\n", "note: twice, once")
    commit(project, "also.md", "two\n", "note: twice, twice")
    (project / "a.txt").unlink()  # deleted while away, not committed: the snapshots see it
    code, out = afk("morning")
    assert code == 0, out
    section = out.split("files changed by more than one commit since arm", 1)[1].split("files added", 1)[0]
    assert "(read these first for collisions): 2" in section, out
    assert section.index("shared.md  (3 commits:") < section.index("also.md  (2 commits:"), "most commits first"
    assert "solo.md" not in section, "a file one commit changed is not a candidate collision"
    assert "files deleted since arm: 1" in out and "\n    a.txt" in out


def test_morning_says_when_history_was_rewritten_while_armed(sandbox, project):
    ready(project)
    commit(project, "b.txt", "two\n", "second commit")
    armed("--level", "blocks-only")
    arm_head = git(project, "rev-parse", "HEAD")
    git(project, "reset", "-q", "--hard", "HEAD~1")  # a throwaway repository under tmp_path
    code, out = afk("morning")
    assert code == 0 and "no longer descends from the arm-time HEAD" in out and arm_head[:12] in out, out


def test_a_settings_change_while_armed_is_never_overwritten(sandbox, project):
    ready(project)
    armed()
    night = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    night["permissions"]["allow"].append("Bash(echo:*)")
    night["permissions"]["ask"].append("Bash(mkdir:*)")  # one lifted rule put back by hand at night
    sandbox["settings"].write_text(json.dumps(night, indent=2), encoding="utf-8")
    code, out = afk("morning")
    after = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    assert code == 0 and "not as the lift left them" in out
    assert "Bash(echo:*)" in after["permissions"]["allow"] and all(r in after["permissions"]["ask"] for r in ASK)
    assert len(after["permissions"]["ask"]) == len(set(after["permissions"]["ask"])), "no rule added twice"
    copies = list((sandbox["home"] / "settings-backups").glob("settings.json.*-before-merge*"))
    assert copies and "Bash(echo:*)" in copies[0].read_text(encoding="utf-8"), "the night's file is copied before the merge"


def test_a_project_that_still_asks_stops_the_arm_and_restores_the_settings(sandbox, project):
    ready(project)
    (project / ".claude").mkdir()
    (project / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"ask": ["Bash(mkdir:*)"]}}),
                                                       encoding="utf-8")
    before = sandbox["settings"].read_bytes()
    code, out = afk("arm")
    assert code == 2 and "after the lift" in out and "put back" in out
    assert sandbox["settings"].read_bytes() == before and not (sandbox["home"] / "ARMED").exists()


def test_blocks_only_lifts_nothing(sandbox, project):
    ready(project)
    before = sandbox["settings"].read_bytes()
    code, out = afk("arm", "--level", "blocks-only")
    assert code == 0 and "nothing lifted" in out and sandbox["settings"].read_bytes() == before
    assert hook(sandbox["home"], "mkdir -p x", project) == 2
    afk("morning")
    assert sandbox["settings"].read_bytes() == before


def run_child(body, command="arm"):
    """afk inside a child Python with one function replaced, to stage an
    interruption at an exact point; the child inherits the sandbox paths."""
    code = f"import sys, os\nsys.path.insert(0, {str(ROOT)!r})\nimport afk\n{body}\nsys.exit(afk.main([{command!r}]))\n"
    return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, errors="replace",
                          timeout=180, env=dict(os.environ))


def test_a_crash_right_after_the_settings_write_is_undone_by_morning(sandbox, project):
    ready(project)
    child = run_child("real = afk.write_settings\n"
                      "def crash(data):\n    real(data)\n    os._exit(9)  # the process dies: no handler runs\n"
                      "afk.write_settings = crash")
    assert child.returncode == 9, child.stdout + child.stderr
    assert "Bash(mkdir:*)" not in ask_now(sandbox), "setup: the lift was written, then the process died"
    state = json.loads((sandbox["home"] / "ARMED").read_text(encoding="utf-8"))
    assert state["settings"] and state["settings"]["removed"], "the plan was in the flag before the settings were written"
    code, out = afk("morning")
    assert code == 0, out
    assert all(r in ask_now(sandbox) for r in ASK) and not (sandbox["home"] / "ARMED").exists()


def test_ctrl_c_after_the_lift_puts_the_settings_back_at_once(sandbox, project):
    ready(project)
    before = sandbox["settings"].read_bytes()
    child = run_child("real = afk.hook_verdict\n"
                      "def stop(tool, cmd, cwd=None):\n"
                      "    if 'afk-check' in cmd:  # the checks that run after the lift\n"
                      "        raise KeyboardInterrupt\n"
                      "    return real(tool, cmd, cwd)\n"
                      "afk.hook_verdict = stop")
    assert child.returncode != 0 and "FAILED while lifting (KeyboardInterrupt" in child.stdout, child.stdout + child.stderr
    assert sandbox["settings"].read_bytes() == before
    assert not (sandbox["home"] / "ARMED").exists() and (sandbox["home"] / "ARMED.failed").exists()


def test_a_corrupt_flag_refuses_to_disarm_until_a_copy_is_named(sandbox, project):
    ready(project)
    armed()
    flag = sandbox["home"] / "ARMED"
    flag.write_text('{"armed_at": 17', encoding="utf-8")  # cut off mid-write
    code, out = afk("morning")
    newest = sorted((sandbox["home"] / "settings-backups").glob("settings.json.*-arm*"))[-1]
    assert code == 2 and "cannot be read" in out and str(newest) in out
    assert flag.exists() and "Bash(mkdir:*)" not in ask_now(sandbox), "nothing disarmed, nothing guessed"
    code, out = afk("morning", "--use-backup", str(newest))
    assert code == 0, out
    assert all(r in ask_now(sandbox) for r in ASK) and not flag.exists()


def test_morning_restores_before_anything_else_can_fail(sandbox, project):
    ready(project)
    before = sandbox["settings"].read_bytes()
    armed()
    child = run_child("def broken(*a, **k):\n"
                      "    raise ValueError('the block log cannot be read')  # fails before the per-repository loop\n"
                      "afk._since = broken", command="morning")
    assert child.returncode != 0, child.stdout + child.stderr
    assert sandbox["settings"].read_bytes() == before, "the settings came back although the report failed"
    assert (sandbox["home"] / "ARMED").exists(), "not disarmed: morning can be run again"
    code, out = afk("morning")
    assert code == 0 and not (sandbox["home"] / "ARMED").exists()
    assert sandbox["settings"].read_bytes() == before


@pytest.mark.parametrize("night_shape", [None, "not a list", 5])
def test_morning_merges_back_into_odd_permission_shapes(sandbox, project, night_shape):
    ready(project)
    armed()
    night = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    if night_shape is None:
        night["permissions"] = None  # the whole table nulled while armed
    else:
        night["permissions"]["ask"] = night_shape  # ask replaced by something that is not a list
    sandbox["settings"].write_text(json.dumps(night, indent=2), encoding="utf-8")
    code, out = afk("morning")
    assert code == 0 and "not as the lift left them" in out, out
    after = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    lifted = ["Bash(mkdir:*)", "Bash(mkdir :*)", "Bash(md:*)", "Bash(cp:*)", "Bash(Copy-Item:*)"]
    assert isinstance(after["permissions"]["ask"], list) and all(r in after["permissions"]["ask"] for r in lifted)
    assert not (sandbox["home"] / "ARMED").exists()


def test_a_broken_repository_never_stops_the_restore(sandbox, project):
    ready(project)
    before = sandbox["settings"].read_bytes()
    armed()
    os.replace(project / "private", project.parent / "private-moved")
    code, out = afk("morning")
    assert code == 0 and "FAILED" in out, out
    assert sandbox["settings"].read_bytes() == before and not (sandbox["home"] / "ARMED").exists()


def test_a_settings_file_with_a_byte_order_mark(sandbox, project):
    ready(project)
    with_bom = b"\xef\xbb\xbf" + sandbox["settings"].read_bytes()
    sandbox["settings"].write_bytes(with_bom)
    code, out = afk("arm")
    assert code == 0 and "Bash(mkdir:*)" not in ask_now(sandbox), out
    code, out = afk("morning")
    assert code == 0 and sandbox["settings"].read_bytes() == with_bom


def test_odd_permission_shapes_read_as_no_rules_and_are_repaired_on_write():
    sys.path.insert(0, str(ROOT))
    import afk as module  # pure functions only: nothing is read or written
    assert module.ask_list({}) == []
    assert module.ask_list({"permissions": None}) == []
    assert module.ask_list({"permissions": {"ask": "Bash(rm:*)"}}) == [], "a string where a list belongs"
    assert module.ask_list({"permissions": {"ask": None}}) == []
    assert module.ask_list({"permissions": {"ask": ["Bash(rm:*)", 7]}}) == ["Bash(rm:*)", "7"]
    data = {"permissions": None, "other": 1}
    module.set_ask_list(data, ["Bash(rm:*)"])
    assert data == {"permissions": {"ask": ["Bash(rm:*)"]}, "other": 1}


def test_status_reports_without_changing_anything(sandbox, project):
    ready(project)
    before = sandbox["settings"].read_bytes()
    code, out = afk("status")
    assert code == 0 and "not armed" in out and "registered" in out and "no snapshot yet (arm takes one)" in out
    afk("snapshot")
    code, out = afk("status")
    assert code == 0 and "newest snapshot" in out and "taken" in out
    assert sandbox["settings"].read_bytes() == before
