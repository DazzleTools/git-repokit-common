"""Independent red-green for 0.4.7 (the AFK timer removal + the morning audit).
The author's own runs are the redgreen_*.json files beside this and in
afk-morning-audit-redgreen/. Each mutant reverts one behaviour, runs only the
tests named, restores the file and checks it by hash. Every test runs afk.py in
the autouse sandbox (REPOKIT_AFK_HOME / REPOKIT_AFK_USER_SETTINGS under
tmp_path); no mutant can reach a scheduler, since no scheduler code remains.

Run from the repo root:
    python tests/one-offs/thinking/afk-047-redgreen/redgreen_independent.py
"""
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
REAL = Path.home() / ".claude" / "settings.json"
T = "tests/test_afk.py::"

MUTANTS = [
    ("i1 arm refuses without an earlier snapshot (the old pre-check, in spirit)", "afk.py",
     "    if reasons:\n        say(\"afk: REFUSED, nothing set: \" + \"; \".join(reasons))",
     "    if not all(afk_snapshot.snapshots(r) for r in repos()):\n        reasons.append(\"no snapshot\")\n"
     "    if reasons:\n        say(\"afk: REFUSED, nothing set: \" + \"; \".join(reasons))",
     [T + "test_arm_with_no_snapshot_yet_takes_the_first_one"]),
    ("i2 arm records no HEAD", "afk.py",
     '"heads": {r: afk_snapshot.head(r) for r in repos()}, ',
     "",
     [T + "test_arm_full_lifts_the_rules_and_morning_restores_them"]),
    ("i3 morning lists no deletions", "afk.py",
     'say(f"  files deleted since arm: {len(deleted)}" + "".join(f"\\n    {f}" for f in deleted))',
     "pass",
     [T + "test_morning_lists_deletions_and_files_several_commits_changed"]),
    ("i4 a file one commit changed counts as a collision", "afk.py",
     "for p, s in touched.items() if len(s) > 1)",
     "for p, s in touched.items() if len(s) > 0)",
     [T + "test_morning_lists_deletions_and_files_several_commits_changed"]),
    ("i5 install offers a crontab line again", "afk.py",
     'say("  snapshots: one when you arm and one at morning, of every enrolled repository")',
     'say("  the snapshot timer: add this line with `crontab -e`")',
     [T + "test_no_scheduler_is_called_or_offered"]),
]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def run(tests):
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests],
                       cwd=ROOT, capture_output=True, text=True, errors="replace", timeout=600)
    tail = [l for l in (r.stdout + r.stderr).splitlines() if "passed" in l or "failed" in l or "error" in l.lower()]
    return ("GREEN" if r.returncode == 0 else "RED"), (tail[-1] if tail else "")


real_before = sha(REAL)
for name, rel, old, new, tests in MUTANTS:
    path = ROOT / rel
    original, h = path.read_bytes(), sha(path)
    text = original.decode("utf-8")
    if text.count(old) != 1:
        print(f"NOT APPLIED {name}: anchor found {text.count(old)}x")
        continue
    try:
        path.write_bytes(text.replace(old, new).encode("utf-8"))
        verdict, detail = run(tests)
    finally:
        path.write_bytes(original)
    assert sha(path) == h, f"{rel} NOT RESTORED"
    print(f"{verdict:5} {name}  ({detail})", flush=True)
print("RESTORED:", *run(sorted({t for *_, ts in MUTANTS for t in ts})))
print("real settings untouched:", sha(REAL) == real_before)
