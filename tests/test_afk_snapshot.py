"""Tests for afk_snapshot.py: snapshots through a temporary index.

Every test builds throwaway repositories under tmp_path, made like a Windows
working copy (core.autocrlf=true), and passes --repo explicitly; restore
always passes --to. No real repository is touched.
"""
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import afk_snapshot as snap  # noqa: E402


def git(repo, *args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env=e).stdout.decode().strip()


def make_repo(path, commit=True):
    path.mkdir(parents=True)
    git(path, "init", "-q")
    git(path, "config", "core.autocrlf", "true")
    (path / ".gitignore").write_bytes(b"build/\n")
    (path / "crlf.txt").write_bytes(b"line one\r\nline two\r\n")
    (path / "lf.txt").write_bytes(b"lf one\nlf two\n")
    if commit:
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "base")
    return path


def cli(*args):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = snap.main(list(args))
    return code, buf.getvalue()


def refs(repo):
    return git(repo, "for-each-ref", "--format=%(refname)", snap.PREFIX).split()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def work(tmp_path):
    """A repository with work in progress of every kind."""
    r = make_repo(tmp_path / "work")
    (r / "crlf.txt").write_bytes(b"line one\r\nCHANGED\r\n")
    (r / "lf.txt").write_bytes(b"lf one\nCHANGED by a tool\n")
    (r / "staged.txt").write_bytes(b"staged\r\n")
    git(r, "add", "staged.txt")
    (r / "untracked.txt").write_bytes(b"never added\n")
    (r / "build").mkdir()
    (r / "build" / "ignored.bin").write_bytes(b"ignored")
    return r


def test_snapshot_under_a_held_index_lock_leaves_the_index_alone(work):
    index, lock = work / ".git" / "index", work / ".git" / "index.lock"
    before, status, head = digest(index), git(work, "status", "--porcelain"), git(work, "rev-parse", "HEAD")
    lock.write_bytes(b"")
    control = subprocess.run(["git", "-C", str(work), "add", "lf.txt"], capture_output=True)
    assert control.returncode != 0, "control: a plain git add must fail under the lock"
    code, out = cli("save", "--repo", str(work))
    assert code == 0 and "saved" in out
    assert digest(index) == before and lock.read_bytes() == b""
    lock.unlink()
    assert (git(work, "status", "--porcelain"), git(work, "rev-parse", "HEAD")) == (status, head)
    names = git(work, "ls-tree", "-r", "--name-only", refs(work)[0]).split()
    assert "untracked.txt" in names and "staged.txt" in names and "build/ignored.bin" not in names
    assert git(work, "log", "-1", "--format=%an <%ae>", refs(work)[0]) == "afk-snapshot <afk-snapshot@localhost>"


def test_unchanged_tree_writes_no_ref_but_records_the_run(work):
    cli("save", "--repo", str(work))
    first = refs(work)
    beat = work / ".git" / snap.HEARTBEAT
    first_beat = json.loads(beat.read_text(encoding="utf-8"))
    time.sleep(1.1)
    code, out = cli("save", "--repo", str(work))
    assert code == 0 and "unchanged" in out and refs(work) == first
    rec = json.loads(beat.read_text(encoding="utf-8"))
    assert rec["result"] == "unchanged" and rec["checked_at"] > first_beat["checked_at"] and rec["snapshot"] == first[0]
    assert not (work / snap.HEARTBEAT).exists(), "the run record lives in the git directory, never the working tree"
    assert snap.last_run(work) == rec["checked_at"]
    (work / "lf.txt").write_bytes(b"changed again\n")
    cli("save", "--repo", str(work))
    assert len(refs(work)) == 2


def test_clobbered_files_restore_byte_identical(work, tmp_path):
    originals = {n: (work / n).read_bytes() for n in ("crlf.txt", "lf.txt", "staged.txt", "untracked.txt")}
    cli("save", "--repo", str(work))
    ref = refs(work)[0]
    for n in originals:
        (work / n).write_bytes(b"CLOBBERED\n")
    dest = tmp_path / "restored"
    code, out = cli("restore", ref, ".", "--repo", str(work), "--to", str(dest))
    assert code == 0
    assert {n: (dest / n).read_bytes() for n in originals} == originals
    assert (work / "lf.txt").read_bytes() == b"CLOBBERED\n", "restore writes only into its scratch folder"
    code, out = cli("restore", ref, "lf.txt", "--repo", str(work), "--to", str(dest))
    assert code == 2 and "never overwrites" in out
    code, out = cli("restore", "20000101-000000", "lf.txt", "--repo", str(work), "--to", str(tmp_path / "x"))
    assert code == 2 and "searched" in out
    code, out = cli("restore", ref, "nope.txt", "--repo", str(work), "--to", str(tmp_path / "y"))
    assert code == 2 and "not in" in out


def test_size_limit_and_nested_repositories_are_left_out_and_named(work):
    cli("save", "--repo", str(work))
    (work / "big.bin").write_bytes(b"x" * 300_000)
    make_repo(work / "nested")
    code, out = cli("save", "--repo", str(work), "--max-mb", "0.2")
    assert "unchanged" in out and "left out: big.bin" in out and "left out: nested/" in out
    (work / "small.txt").write_bytes(b"a small change\n")
    code, out = cli("save", "--repo", str(work), "--max-mb", "0.2")
    newest = snap.snapshots(work)[0][0]
    names = git(work, "ls-tree", "-r", "--name-only", newest).split()
    body = git(work, "log", "-1", "--format=%b", newest)
    assert "big.bin" not in names and "left out: big.bin" in body
    assert not any(n.startswith("nested") for n in names) and "nested/ (a nested repository)" in body


def test_dry_run_writes_no_ref_object_or_run_record(work):
    cli("save", "--repo", str(work))
    beat = work / ".git" / snap.HEARTBEAT
    before_refs, before_objects, before_beat = refs(work), git(work, "count-objects", "-v"), beat.read_bytes()
    (work / "dry.txt").write_bytes(b"dry run\n")
    code, out = cli("save", "--repo", str(work), "--dry-run")
    assert code == 0 and "DRY RUN" in out
    assert refs(work) == before_refs and git(work, "count-objects", "-v") == before_objects
    (work / "dry.txt").unlink()
    code, out = cli("save", "--repo", str(work), "--dry-run")
    assert "unchanged" in out and beat.read_bytes() == before_beat


def test_a_repository_with_no_commit_yet(tmp_path):
    u = make_repo(tmp_path / "unborn", commit=False)
    code, out = cli("save", "--repo", str(u))
    assert code == 0 and len(refs(u)) == 1
    assert git(u, "log", "-1", "--format=%P", refs(u)[0]) == ""


def test_prune_keeps_two_days_then_one_a_day_to_fourteen(tmp_path):
    p = make_repo(tmp_path / "prune")
    now = time.time()
    tree = git(p, "rev-parse", "HEAD^{tree}")
    ages = [1, 30, 47, 50, 52, 24 * 5, 24 * 5 + 2, 24 * 13, 24 * 15, 24 * 40]
    for h in ages:
        when = int(now - h * 3600)
        c = git(p, "commit-tree", tree, "-m", f"age {h}", env={"GIT_COMMITTER_DATE": f"{when} +0000"})
        git(p, "update-ref", f"{snap.PREFIX}age-{h:04d}", c)
    code, out = cli("prune", "--repo", str(p), "--dry-run", "--now", str(now))
    assert code == 0 and len(refs(p)) == len(ages)
    keep, drop = snap.prune_plan(snap.snapshots(p), now)
    import datetime
    expected, days = [1, 30, 47], set()
    for h in sorted(x for x in ages if 48 < x <= 24 * 14):
        day = datetime.datetime.fromtimestamp(int(now - h * 3600)).date()
        if day not in days:
            expected.append(h)
            days.add(day)
    assert sorted(int(x.rsplit("-", 1)[1]) for x in keep) == sorted(expected)
    assert {24 * 15, 24 * 40} <= {int(x.rsplit("-", 1)[1]) for x in drop}
    cli("prune", "--repo", str(p), "--now", str(now))
    assert sorted(refs(p)) == sorted(keep)


# ---- no console window per git call: the timer runs under pythonw, which has no console ----

def test_every_git_call_asks_for_no_console_window(tmp_path, monkeypatch):
    import repokit_config
    repo = make_repo(tmp_path / "r")
    seen, real = [], subprocess.run

    def spy(*args, **kwargs):
        seen.append(kwargs.get("creationflags", "not passed"))
        return real(*args, **kwargs)
    monkeypatch.setattr(subprocess, "run", spy)
    snap.git(repo, ["rev-parse", "HEAD"])
    repokit_config._git(repo, "--show-toplevel")
    want = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    assert seen == [want, want]


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
def test_the_flag_is_create_no_window_on_windows_only(monkeypatch, platform):
    import repokit_config
    monkeypatch.setattr(repokit_config.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(repokit_config.sys, "platform", platform)
    assert repokit_config.no_window_flags() == (0x08000000 if platform == "win32" else 0)


def test_every_subprocess_call_in_the_afk_tools_passes_creationflags():
    import ast
    missing = []
    for name in ("afk.py", "afk_snapshot.py", "repokit_config.py"):
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                    and node.func.attr in ("run", "Popen", "call", "check_call", "check_output")
                    and not any(k.arg == "creationflags" for k in node.keywords)):
                missing.append(f"{name}:{node.lineno}")
    assert not missing, f"a subprocess call without creationflags opens a window from the timer: {missing}"


def test_a_folder_that_is_not_a_work_tree_is_refused(tmp_path):
    code, out = cli("save", "--repo", str(tmp_path / "not-a-repo"))
    assert code == 2 and "REFUSED" in out


def test_the_project_and_its_configured_repositories(tmp_path):
    proj = make_repo(tmp_path / "proj")
    make_repo(proj / "private")
    (proj / ".repokit-common.toml").write_text('[tool.repokit-common.afk]\nrepos = ["private", "absent"]\n',
                                                encoding="utf-8")
    found = snap.project_repos(proj)
    assert [p.resolve() for p in found] == [proj.resolve(), (proj / "private").resolve()]
