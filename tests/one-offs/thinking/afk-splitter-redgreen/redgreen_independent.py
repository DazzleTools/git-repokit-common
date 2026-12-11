"""Independent red-green for 0.4.8 (the AFK shape guard + command splitting).
The author's runs are redgreen_splitter.json beside this and
afk-shape-guard-redgreen/redgreen_shape_guard.json. Each mutant reverts one
behaviour, runs the hook's test file, restores the file and checks it by hash.
The hook tests feed afk_hook.py JSON on stdin with a sandbox AFK home; no
mutant can touch real settings.

Run from the repo root:
    python tests/one-offs/thinking/afk-splitter-redgreen/redgreen_independent.py
"""
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
REAL = Path.home() / ".claude" / "settings.json"
TESTS = ["tests/test_afk_hook.py"]

MUTANTS = [
    ("j1 the shape guard only while armed", "afk_hook.py",
     "    guard = tool == \"Bash\" and pol.get(\"shape_guard\", True) is not False",
     "    guard = armed and tool == \"Bash\" and pol.get(\"shape_guard\", True) is not False"),
    ("j2 the policy toggle ignored", "afk_hook.py",
     "pol.get(\"shape_guard\", True) is not False",
     "True"),
    ("j3 wrappers no longer unwrapped (sudo rm passes)", "afk_hook.py",
     "    return [unwrap(p) for p in cleaned if p]",
     "    return [p for p in cleaned if p]"),
    ("j4 the unarmed fast path never looks for cd", "afk_hook.py",
     '    return "cd " in low or "pushd " in low',
     "    return False"),
]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def run():
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS],
                       cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=600)
    tail = [l for l in (r.stdout + r.stderr).splitlines() if "passed" in l or "failed" in l or "error" in l.lower()]
    return ("GREEN" if r.returncode == 0 else "RED"), (tail[-1] if tail else "")


real_before = sha(REAL)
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
    print(f"{verdict:5} {name}  ({detail})", flush=True)
print("RESTORED:", *run())
print("real settings untouched:", sha(REAL) == real_before)
