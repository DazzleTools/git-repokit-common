"""Independent red-green audit of the v0.4.5 AFK review fixes, and of the
suite fixes (shared git-shell lookup, collect_ignore private).

Each mutant reverts one BEHAVIOUR (never an API), runs only the tests that
claim to detect it, then restores the file and checks it by hash. A mutant
whose anchor text is not found exactly once is reported, never applied.

Safety (global rule 1b): every AFK test runs afk.py as a child process with
REPOKIT_AFK_HOME / REPOKIT_AFK_USER_SETTINGS / REPOKIT_AFK_SCHTASKS pointed at
tmp_path (tests/test_afk.py's autouse `sandbox`). The scheduler-guard mutant is
safe because scheduler_command() only builds an argument list and the test
calls it directly. The real ~/.claude/settings.json is hashed before and after.

Run from the repo root:  python tests/one-offs/thinking/afk-review-redgreen/redgreen.py
"""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
REAL = Path.home() / ".claude" / "settings.json"
TA, TH = "tests/test_afk.py::", "tests/test_afk_hook.py::"
PC = "tests/test_pre_commit_hook.py::test_hook_blocks_when_it_cannot_list_staged_files"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None


def between(text, start, end_incl):
    """The text from `start` up to and including `end_incl`, found once."""
    i = text.index(start)
    j = text.index(end_incl, i) + len(end_incl)
    return text[i:j]


afk_src = (ROOT / "afk.py").read_text(encoding="utf-8")
corrupt_block = between(afk_src, "    except ValueError as e:\n        newest = ", "        state = {}\n")

MUTANTS = [
    # name, file, [(old, new)], tests that should go RED
    ("A1 plan written after the edit (record-after-write)", "afk.py",
     [("            write_flag(state)  # the plan is on disk before the settings are touched\n", "")],
     [TA + "test_a_crash_right_after_the_settings_write_is_undone_by_morning"]),
    ("A2 only Exception caught after the lift (Ctrl-C escapes)", "afk.py",
     [("        except BaseException as e:  # Ctrl-C", "        except Exception as e:  # Ctrl-C")],
     [TA + "test_ctrl_c_after_the_lift_puts_the_settings_back_at_once"]),
    ("A3 restore ignores a written-but-unrecorded lift", "afk.py",
     [('    if current == record.get("original_sha"):\n',
       '    if current == record.get("original_sha") or not record.get("written_sha"):\n')],
     [TA + "test_a_crash_right_after_the_settings_write_is_undone_by_morning"]),
    ("A4a one repo's error stops morning (per-repo catch neutralised)", "afk.py",
     [("        except Exception as e:\n            say(f\"\\n--- {repo}: FAILED",
       "        except ZeroDivisionError as e:\n            say(f\"\\n--- {repo}: FAILED")],
     [TA + "test_a_broken_repository_never_stops_the_restore"]),
    ("A4b restore moved back to the end of morning", "afk.py",
     [('    if state.get("settings"):\n        # First, before any report: nothing below may leave the rules lifted.\n'
       '        # If this raises, the flag stays and morning can be run again.\n'
       '        say("--- the settings: " + restore(state["settings"]))\n', ""),
      ("    HISTORY.mkdir(parents=True, exist_ok=True)\n    kept = HISTORY",
       '    if state.get("settings"):\n        say("\\n--- the settings: " + restore(state["settings"]))\n'
       "    HISTORY.mkdir(parents=True, exist_ok=True)\n    kept = HISTORY")],
     [TA + "test_a_broken_repository_never_stops_the_restore",
      TA + "test_morning_restores_before_anything_else_can_fail"]),
    ("A4c both (the pre-fix morning)", "afk.py",
     [('    if state.get("settings"):\n        # First, before any report: nothing below may leave the rules lifted.\n'
       '        # If this raises, the flag stays and morning can be run again.\n'
       '        say("--- the settings: " + restore(state["settings"]))\n', ""),
      ("    HISTORY.mkdir(parents=True, exist_ok=True)\n    kept = HISTORY",
       '    if state.get("settings"):\n        say("\\n--- the settings: " + restore(state["settings"]))\n'
       "    HISTORY.mkdir(parents=True, exist_ok=True)\n    kept = HISTORY"),
      ("        except Exception as e:\n            say(f\"\\n--- {repo}: FAILED",
       "        except ZeroDivisionError as e:\n            say(f\"\\n--- {repo}: FAILED")],
     [TA + "test_a_broken_repository_never_stops_the_restore"]),
    ("A5 corrupt flag read as empty (the pre-fix behaviour)", "afk.py",
     [(corrupt_block, "    except ValueError as e:\n        state = {}\n")],
     [TA + "test_a_corrupt_flag_refuses_to_disarm_until_a_copy_is_named"]),
    ("A6 merge-back adds a rule twice", "afk.py",
     [('    back = [r for r in dict.fromkeys(record.get("removed", [])) if r not in ask]\n',
       '    back = list(record.get("removed", []))\n')],
     [TA + "test_a_settings_change_while_armed_is_never_overwritten"]),
    ("A7 merge-back takes no copy first", "afk.py",
     [('    copy = backup_settings("before-merge")\n', "    copy = None\n")],
     [TA + "test_a_settings_change_while_armed_is_never_overwritten"]),
    ("A8 settings read without utf-8-sig", "afk.py",
     [('read_text(encoding="utf-8-sig"))\n\n\ndef ask_list', 'read_text(encoding="utf-8"))\n\n\ndef ask_list')],
     [TA + "test_a_settings_file_with_a_byte_order_mark"]),
    ("A9 scheduler guard off (builds a list only; nothing runs)", "afk.py",
     [('    if os.environ.get("PYTEST_CURRENT_TEST") and not', '    if False and not')],
     [TA + "test_the_real_scheduler_is_never_called_under_pytest"]),
    ("A10 a null permissions crashes ask_list", "afk.py",
     [('    perms = data.get("permissions") if isinstance(data.get("permissions"), dict) else {}\n',
       '    perms = data.get("permissions")\n')],
     ["tests/test_afk.py", "tests/test_afk_hook.py"]),  # both AFK files: is any test feeding a null/odd permissions?
    ("H1 hook reads settings without utf-8-sig", "afk_hook.py",
     [('open(path, encoding="utf-8-sig") as fh:', 'open(path, encoding="utf-8") as fh:')],
     [TH + "test_a_byte_order_mark_does_not_hide_the_rules"]),
    ("H2 unreadable settings not logged", "afk_hook.py",
     [('            log(FAULTS, f"{now()} unreadable settings, their ask rules not applied: {path}: {e}")\n',
       "            pass\n")],
     [TH + "test_unreadable_settings_are_logged_not_silently_skipped"]),
    ("H3 `x *` read as exact", "afk_hook.py",
     [('            elif body.endswith(" *"):\n', "            elif False:\n")],
     [TH + "test_a_trailing_space_star_rule_is_a_prefix_rule"]),
    ("H4a PowerShell rules never read", "afk_hook.py",
     [('    kinds = ("Bash", "PowerShell") if tool == "PowerShell" else ("Bash",)\n', '    kinds = ("Bash",)\n')],
     [TH + "test_powershell_rules_apply_to_the_powershell_tool_only"]),
    ("H4b PowerShell rules applied to Bash too", "afk_hook.py",
     [('    kinds = ("Bash", "PowerShell") if tool == "PowerShell" else ("Bash",)\n',
       '    kinds = ("Bash", "PowerShell")\n')],
     [TH + "test_powershell_rules_apply_to_the_powershell_tool_only"]),
    ("H5 decide() drops the tool name", "afk_hook.py",
     [('ask_rules(payload.get("cwd") or os.getcwd(), payload.get("tool_name"))',
       'ask_rules(payload.get("cwd") or os.getcwd())')],
     [TH + "test_powershell_rules_apply_to_the_powershell_tool_only"]),
    ("S1 shared lookup ignores launcher=False (always the launcher)", "tests/_shells.py",
     [('            order = (("bin",), ("usr", "bin")) if launcher else (("usr", "bin"),)\n',
       '            order = (("bin",), ("usr", "bin"))\n')],
     [PC]),
    ("S2 stand-in test without the shell's own folder on PATH", "tests/test_pre_commit_hook.py",
     [("PATH=os.pathsep.join([str(shim), str(Path(sh).parent),", "PATH=os.pathsep.join([str(shim),")],
     [PC]),
]


def run(tests, timeout=420):
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-x", *tests],
                           cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return "HANG", "timed out -- a guard may have stopped guarding"
    out = r.stdout + r.stderr
    lines = [l for l in out.splitlines() if l.startswith("E ") or "passed" in l or "failed" in l or "error" in l.lower()]
    return ("GREEN" if r.returncode == 0 else "RED"), " | ".join(lines[-4:])[:400]


def main():
    real_before = sha(REAL)
    results = []
    only = sys.argv[1:]  # optional name prefixes, e.g. A10 S2
    for name, rel, edits, tests in MUTANTS:
        if only and not any(name.startswith(p + " ") for p in only):
            continue
        path = ROOT / rel
        original = path.read_bytes()
        h = sha(path)
        text = original.decode("utf-8")
        bad = [old for old, _ in edits if text.count(old) != 1]
        if bad:
            results.append((name, "NOT APPLIED", f"anchor found {text.count(bad[0])}x: {bad[0][:60]!r}"))
            continue
        for old, new in edits:
            text = text.replace(old, new)
        try:
            path.write_bytes(text.encode("utf-8"))
            verdict, detail = run(tests)
        finally:
            path.write_bytes(original)
        assert sha(path) == h, f"{rel} NOT RESTORED"
        results.append((name, verdict, detail))
        print(f"{verdict:6} {name}\n       {detail}", flush=True)
    base, detail = run(sorted({t for name, _, _, ts in MUTANTS for t in ts
                               if not only or any(name.startswith(p + " ") for p in only)}))
    print(f"\nRESTORED TREE: {base}  {detail}")
    print("real settings untouched:", sha(REAL) == real_before)
    print("\nSUMMARY")
    for name, verdict, _ in results:
        print(f"  {verdict:11} {name}")


if __name__ == "__main__":
    main()
