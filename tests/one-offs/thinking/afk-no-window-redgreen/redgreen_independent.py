"""Independent red-green for the 0.4.6 no-window fix (the author's own run
is redgreen_no_window.json beside this). Each mutant reverts one behaviour,
runs only the three new tests, restores the file and checks it by hash.

Run from the repo root:
    python tests/one-offs/thinking/afk-no-window-redgreen/redgreen_independent.py
"""
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
T = "tests/test_afk_snapshot.py::"
TESTS = [T + "test_every_git_call_asks_for_no_console_window",
         T + "test_the_flag_is_create_no_window_on_windows_only",
         T + "test_every_subprocess_call_in_the_afk_tools_passes_creationflags"]

MUTANTS = [
    ("i1 the flag is 0 on Windows too", "repokit_config.py",
     'return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0',
     "return 0"),
    ("i2 repokit_config._git drops the flag", "repokit_config.py",
     "capture_output=True, text=True, env=sanitized_git_env(),\n                           creationflags=no_window_flags())",
     "capture_output=True, text=True, env=sanitized_git_env())"),
    ("i3 afk.py's first hook self-check drops the flag", "afk.py",
     "capture_output=True, env=env, timeout=30, creationflags=no_window_flags()).returncode\n\n\nCANNED",
     "capture_output=True, env=env, timeout=30).returncode\n\n\nCANNED"),
]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run():
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS],
                       cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=300)
    tail = [l for l in (r.stdout + r.stderr).splitlines() if "passed" in l or "failed" in l]
    return ("GREEN" if r.returncode == 0 else "RED"), (tail[-1] if tail else "")


for name, rel, old, new in MUTANTS:
    path = ROOT / rel
    original, h = path.read_bytes(), sha(path)
    text = original.decode("utf-8")
    if text.count(old) != 1:
        print(f"NOT APPLIED {name}: anchor found {text.count(old)}x")
        continue
    try:
        path.write_bytes(text.replace(old, new).encode("utf-8"))
        verdict, detail = run()
    finally:
        path.write_bytes(original)
    assert sha(path) == h, f"{rel} NOT RESTORED"
    print(f"{verdict:5} {name}  ({detail})")

print("RESTORED:", *run())
