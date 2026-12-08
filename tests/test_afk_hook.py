"""Tests for afk_hook.py, the PreToolUse hook that refuses ask-rule commands
while armed.

The hook only reads its input: nothing named in a test command is ever run.
Each test runs it as Claude Code would (a JSON payload on stdin, the verdict
in the exit code), with its home folder (flag, logs, policy) and settings in
tmp_path.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "afk_hook.py"
ASK = ["Bash(rm:*)", "Bash(rm -rf:*)", "Bash(rmdir:*)", "Bash(mkdir:*)", "Bash(Remove-Item:*)", "Bash(git add:*)",
       "Bash(git add .)", "Bash(git commit:*)", "Bash(git push)", "Bash(git push:*)", "Bash(cp:*)",
       "mcp__some_server__delete"]


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


@pytest.fixture
def settings(tmp_path):
    s = tmp_path / "settings.json"
    s.write_text(json.dumps({"permissions": {"ask": ASK}}), encoding="utf-8")
    return s


def run(home, settings_value, command=None, tool="Bash", raw=None, cwd=None, extra_env=None):
    env = dict(os.environ, REPOKIT_AFK_HOME=str(home))
    env.pop("REPOKIT_AFK_SETTINGS", None)
    if settings_value is not None:
        env["REPOKIT_AFK_SETTINGS"] = settings_value
    env.update(extra_env or {})
    payload = {"session_id": "test", "hook_event_name": "PreToolUse", "tool_name": tool,
               "tool_input": {"command": command}}
    if cwd:
        payload["cwd"] = str(cwd)
    data = raw if raw is not None else json.dumps(payload).encode("utf-8")
    p = subprocess.run([sys.executable, "-I", str(HOOK)], input=data, capture_output=True, timeout=30, env=env)
    return p.returncode, p.stderr.decode("utf-8", "replace")


def arm(home):
    (home / "ARMED").write_text("{}", encoding="utf-8")


def test_the_flag_decides(home, settings):
    assert run(home, str(settings), "rm -rf x; mkdir -p x")[0] == 0
    arm(home)
    code, err = run(home, str(settings), "rm -rf x; mkdir -p x")
    assert code == 2 and "recoverable delete" in err
    blocks = (home / "blocks.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(blocks) == 1 and json.loads(blocks[0])["command"] == "rm -rf x; mkdir -p x"


@pytest.mark.parametrize("cmd", [
    "git -C /work/repo -c commit.gpgsign=false commit -F notes/message.txt",
    "git -C /work/repo add -- scripts/a.py tests/b.py",
    "dz safedel --yes build/old",
    'echo "done && rm -rf x"',
    "rmtool --list",
])
def test_forms_that_never_match_an_ask_rule_pass(home, settings, cmd):
    arm(home)
    assert run(home, str(settings), cmd)[0] == 0


@pytest.mark.parametrize("cmd, hint", [
    ("cd /work/repo && git add .", "git -C <repo> add --"),
    ("git commit -m wip", "license unattended commits"),
    ("mkdir -p build/x", "Write tool"),
    ("git push", "note it for later"),
    ("ls build || rmdir build", "recoverable delete"),
])
def test_blocked_commands_name_a_route(home, settings, cmd, hint):
    arm(home)
    code, err = run(home, str(settings), cmd)
    assert code == 2 and hint in err


def test_powershell_any_case_and_other_tools(home, settings):
    arm(home)
    assert run(home, str(settings), "Remove-Item -Recurse -Force build", tool="PowerShell")[0] == 2
    assert run(home, str(settings), "remove-item build", tool="PowerShell")[0] == 2
    assert run(home, str(settings), "Get-ChildItem build", tool="PowerShell")[0] == 0
    assert run(home, str(settings), "rm -rf x", tool="Edit")[0] == 0


def test_it_fails_open(home, settings, tmp_path):
    arm(home)
    assert run(home, str(settings), raw=b"{not json")[0] == 0
    assert "Traceback" in (home / "faults.log").read_text(encoding="utf-8")
    assert run(home, str(settings), raw=b"\xff\xfe garbage")[0] == 0
    bad = tmp_path / "bad.json"
    bad.write_text("{ broken", encoding="utf-8")
    assert run(home, str(bad) + os.pathsep + str(settings), "rm -rf x")[0] == 2
    assert run(home, str(tmp_path / "missing.json"), "rm -rf x")[0] == 0


def test_the_project_of_the_sessions_cwd_adds_its_own_ask_rules(home, tmp_path):
    arm(home)
    user = tmp_path / "user.json"
    user.write_text(json.dumps({"permissions": {"ask": ["Bash(rm:*)"]}}), encoding="utf-8")
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    (proj / ".claude").mkdir()
    (proj / ".claude" / "settings.local.json").write_text(json.dumps({"permissions": {"ask": ["Bash(make deploy:*)"]}}),
                                                           encoding="utf-8")
    (proj / "src").mkdir()
    env = {"REPOKIT_AFK_USER_SETTINGS": str(user)}
    assert run(home, None, "make deploy prod", cwd=proj / "src", extra_env=env)[0] == 2
    assert run(home, None, "make deploy prod", cwd=tmp_path, extra_env=env)[0] == 0
    assert run(home, None, "rm -rf x", cwd=tmp_path, extra_env=env)[0] == 2


def test_a_byte_order_mark_does_not_hide_the_rules(home, tmp_path):
    arm(home)
    s = tmp_path / "bom.json"
    s.write_bytes(b"\xef\xbb\xbf" + json.dumps({"permissions": {"ask": ["Bash(rm:*)"]}}).encode("utf-8"))
    assert run(home, str(s), "rm -rf x")[0] == 2


def test_unreadable_settings_are_logged_not_silently_skipped(home, tmp_path):
    arm(home)
    bad = tmp_path / "bad.json"
    bad.write_text("{ broken", encoding="utf-8")
    run(home, str(bad), "rm -rf x")
    assert "unreadable settings" in (home / "faults.log").read_text(encoding="utf-8")


def test_odd_permission_shapes_do_not_crash_the_hook(home, tmp_path):
    arm(home)
    odd_shapes = ({"permissions": None}, {"permissions": {"ask": "Bash(rm:*)"}}, [1, 2], {"permissions": {"ask": None}},
                  {"permissions": {"ask": 5}})  # a number: not iterable, the shape a guard must catch
    for i, data in enumerate(odd_shapes):
        (tmp_path / f"odd{i}.json").write_text(json.dumps(data), encoding="utf-8")
    real = tmp_path / "real.json"
    real.write_text(json.dumps({"permissions": {"ask": ["Bash(rm:*)"]}}), encoding="utf-8")
    odd = [str(tmp_path / f"odd{i}.json") for i in range(len(odd_shapes))]
    assert run(home, os.pathsep.join(odd + [str(real)]), "rm -rf x")[0] == 2, "odd files are passed over; the good one still applies"
    assert not (home / "faults.log").exists() or "Traceback" not in (home / "faults.log").read_text(encoding="utf-8")


def test_a_trailing_space_star_rule_is_a_prefix_rule(home, tmp_path):
    arm(home)
    s = tmp_path / "star.json"
    s.write_text(json.dumps({"permissions": {"ask": ["Bash(git push *)"]}}), encoding="utf-8")
    assert run(home, str(s), "git push origin main")[0] == 2
    assert run(home, str(s), "git pushy")[0] == 0


def test_powershell_rules_apply_to_the_powershell_tool_only(home, tmp_path):
    arm(home)
    s = tmp_path / "ps.json"
    s.write_text(json.dumps({"permissions": {"ask": ["PowerShell(Remove-Item *)"]}}), encoding="utf-8")
    assert run(home, str(s), "Remove-Item -Recurse build", tool="PowerShell")[0] == 2
    assert run(home, str(s), "Remove-Item -Recurse build", tool="Bash")[0] == 0


def test_the_policy_can_replace_a_route(home, settings):
    arm(home)
    (home / "afk_policy.json").write_text(json.dumps({"routes": {"delete": "use the project's trash script"}}),
                                         encoding="utf-8")
    code, err = run(home, str(settings), "rm -rf build")
    assert code == 2 and "use the project's trash script" in err
