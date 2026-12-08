"""Tests for afk.py: install, enrol, snapshot, arm, morning, uninstall.

These commands edit a user's Claude Code settings and create a scheduled
task, so every test is structurally unable to reach the real ones:
- an autouse fixture points REPOKIT_AFK_HOME, REPOKIT_AFK_USER_SETTINGS and
  REPOKIT_AFK_SCHTASKS at tmp_path before anything runs, and every afk.py
  call is a child process that inherits them;
- the scheduler is a stub that only records its arguments;
- a module fixture checks the real ~/.claude/settings.json byte for byte at
  the end.
"""
import json
import os
import subprocess
import sys
import time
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
    stub = tmp_path / "schtasks-stub.cmd"
    stub.write_text('@echo %*>>"%~dp0schtasks-calls.txt"\r\n@exit /b 0\r\n', encoding="utf-8")
    monkeypatch.setenv("REPOKIT_AFK_HOME", str(home))
    monkeypatch.setenv("REPOKIT_AFK_USER_SETTINGS", str(settings))
    monkeypatch.setenv("REPOKIT_AFK_SCHTASKS", str(stub))
    monkeypatch.delenv("REPOKIT_AFK_SETTINGS", raising=False)
    return {"home": home, "settings": settings, "original": settings.read_bytes(),
            "calls": tmp_path / "schtasks-calls.txt"}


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
    """installed, enrolled, snapshotted"""
    assert afk("install")[0] == 0
    assert afk("enroll", "--project", str(project))[0] == 0
    assert afk("snapshot")[0] == 0


def test_install_registers_once_and_schedules_the_timer(sandbox):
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
    if sys.platform == "win32":
        call = sandbox["calls"].read_text(encoding="utf-8", errors="replace")
        assert "/Create" in call and "repokit-afk-snapshot" in call and "afk.py" in call and "snapshot" in call
        assert "/MO 15" in call
    code, out = afk("install")
    assert code == 0 and "already registered" in out
    data = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    assert sum("afk_hook.py" in h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]) == 1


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


def test_uninstall_removes_only_the_hook_and_the_timer(sandbox, project):
    ready(project)
    assert afk("arm")[0] == 0
    code, out = afk("uninstall")
    assert code == 2 and "armed" in out
    afk("morning")
    code, out = afk("uninstall")
    assert code == 0
    data = json.loads(sandbox["settings"].read_text(encoding="utf-8"))
    commands = [h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]]
    assert commands == ["python -I other_guard.py"]
    assert (sandbox["home"] / "projects.json").is_file(), "uninstall keeps the files"
    if sys.platform == "win32":
        assert "/Delete" in sandbox["calls"].read_text(encoding="utf-8", errors="replace")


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
    code, out = afk("arm")
    assert code == 2 and "no snapshot" in out
    old = int(time.time() - 45 * 60)  # an old snapshot, and no run since: a stopped timer
    for repo in (project, project / "private"):
        c = git(repo, "commit-tree", git(repo, "rev-parse", "HEAD^{tree}"), "-m", "old",
                env={"GIT_COMMITTER_DATE": f"{old} +0000"})
        git(repo, "update-ref", "refs/afk-snapshots/20000101-000000", c)
    code, out = afk("arm")
    assert code == 2 and "last ran 45 min ago" in out
    afk("snapshot")
    # The vault repository is quiet: its tree equals the old snapshot's, so no
    # new snapshot is written -- only the run record. That must count as alive.
    assert git(project / "private", "for-each-ref", "--format=%(refname)", "refs/afk-snapshots/").split() == \
        ["refs/afk-snapshots/20000101-000000"]
    code, out = afk("arm", "--level", "warp")
    assert code == 2 and "unknown level" in out
    assert not (sandbox["home"] / "ARMED").exists()
    code, out = afk("arm", "--level", "blocks-only")
    assert code == 0 and "ARMED" in out, "a quiet repository (an old snapshot, a fresh run record) must arm"
    afk("morning")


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
    code, out = afk("morning")
    assert code == 0, out
    assert "blocked 1 command" in out and "rm -rf build" in out
    assert "a.txt" in out and "changed since arm time" in out
    assert sandbox["settings"].read_bytes() == before and "restored byte for byte" in out
    assert not (home / "ARMED").exists() and list((home / "armed-history").glob("ARMED.*"))


def test_a_settings_change_while_armed_is_never_overwritten(sandbox, project):
    ready(project)
    afk("arm")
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
    afk("arm")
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
    afk("arm")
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
    afk("arm")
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
    afk("arm")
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


def test_the_real_scheduler_is_never_called_under_pytest(monkeypatch):
    monkeypatch.delenv("REPOKIT_AFK_SCHTASKS")
    sys.path.insert(0, str(ROOT))
    import afk as module  # builds the command only; nothing is run
    with pytest.raises(OSError, match="refusing to call the real scheduler"):
        module.scheduler_command("create")


def test_status_reports_without_changing_anything(sandbox, project):
    ready(project)
    before = sandbox["settings"].read_bytes()
    code, out = afk("status")
    assert code == 0 and "not armed" in out and "registered" in out and "last run" in out
    assert sandbox["settings"].read_bytes() == before
