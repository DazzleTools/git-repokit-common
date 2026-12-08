#!/usr/bin/env python3
"""afk_snapshot.py -- timed snapshots of a project's working trees, safe beside live sessions.

    python -I afk_snapshot.py save [--repo PATH]... [--max-mb N] [--no-prune] [--dry-run]
    python -I afk_snapshot.py list [--repo PATH]...
    python -I afk_snapshot.py restore REF PATH [--repo PATH] [--to DIR]
    python -I afk_snapshot.py prune [--repo PATH]... [--dry-run]

Without --repo it works on the project this copy belongs to and the extra
repositories its settings name:

    [tool.repokit-common.afk]
    repos = ["private"]     # paths relative to the project root, each its own git repository

save records every file in the working tree (tracked, staged and untracked,
ignores respected) as one commit under refs/afk-snapshots/<stamp>:
- It never touches the real index, the working tree, HEAD or a branch. The
  files go through a temporary index of its own, so it works while another
  process holds the index lock.
- Files are stored as their raw bytes (no line-ending conversion), so a
  restore gives back exactly the bytes that were on disk, CRLF and LF alike.
- Nothing is written when the tree is the same as the newest snapshot's.
- Every save that is not a dry run, unchanged ones included, records its run
  in the git directory's afk-snapshot.last (JSON: checked_at, tree,
  snapshot, result), so a quiet repository can be told from a stopped timer.
- The commit is never signed (a signing prompt would stall an unattended
  run) and carries the identity afk-snapshot <afk-snapshot@localhost>.
- Files over --max-mb (default 100) and nested repositories are left out,
  named in the commit, and named again on every unchanged run.
- Then prune, unless --no-prune.
- --dry-run writes the objects to a scratch folder and no ref.

prune removes snapshot refs only, never objects (it never runs gc): every
snapshot of the last 48 hours is kept, then the newest of each day up to 14
days, and none older.

restore writes PATH (a file, a folder, or "." for everything) as it was in
snapshot REF into a scratch folder (default: a new folder under the system's
temporary folder). It never writes over the live tree and refuses to
overwrite anything.

list: the snapshots, newest first, with the HEAD each was taken on.

Exit codes: 0 done (including "unchanged"); 1 a git step failed; 2 refused.
"""
import argparse
import datetime
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import repokit_config  # noqa: E402

PREFIX = "refs/afk-snapshots/"
IDENTITY = {"GIT_AUTHOR_NAME": "afk-snapshot", "GIT_AUTHOR_EMAIL": "afk-snapshot@localhost",
            "GIT_COMMITTER_NAME": "afk-snapshot", "GIT_COMMITTER_EMAIL": "afk-snapshot@localhost"}
KEEP_ALL_HOURS = 48
KEEP_DAILY_DAYS = 14
HEARTBEAT = "afk-snapshot.last"


class GitError(Exception):
    pass


def git(repo, args, env=None, data=None, check=True):
    """Runs git in repo, in an environment stripped of any hook's repository
    variables (repokit_config.sanitized_git_env); returns stdout as bytes."""
    e = repokit_config.sanitized_git_env()
    e.update(env or {})
    p = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True, env=e,
                       creationflags=repokit_config.no_window_flags())  # no window per git call from the timer
    if check and p.returncode:
        raise GitError(f"git {' '.join(args[:3])} exited {p.returncode}: "
                       f"{p.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return p.stdout


def text(b):
    return b.decode("utf-8", "replace").strip()


def project_repos(start=None):
    """The project's root and the extra repositories its settings name."""
    start = pathlib.Path(start or pathlib.Path(__file__).resolve().parent)
    path, table = repokit_config.load(start)
    root = repokit_config.project_root(start, path)
    afk = table.get("afk", {}) if isinstance(table.get("afk", {}), dict) else {}
    repos = [root]
    for rel in afk.get("repos", []):
        extra = (root / rel).resolve()
        if (extra / ".git").exists():
            repos.append(extra)
    return repos


def head(repo):
    return text(git(repo, ["rev-parse", "--verify", "-q", "HEAD"], check=False)) or None


def snapshots(repo):
    """[(ref, committer unix time, commit, tree)], newest first; within one
    second, by the stamped name (which sorts in time)."""
    out = text(git(repo, ["for-each-ref", "--sort=-refname", "--sort=-committerdate",
                          "--format=%(refname) %(committerdate:unix) %(objectname) %(tree)", PREFIX]))
    rows = []
    for line in out.splitlines():
        ref, when, commit, tree = line.split()
        rows.append((ref, int(when), commit, tree))
    return rows


def working_entries(repo):
    """(entries, skipped): entries are (mode, sha or None, path) for the files
    on disk now; links and gitlinks keep their index entry."""
    index_mode, special = {}, {}
    for rec in git(repo, ["ls-files", "-s", "-z"]).split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, sha, _stage = meta.split()
        index_mode[path] = mode
        if mode in (b"120000", b"160000"):
            special[path] = (mode, sha)
    paths = git(repo, ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--deduplicate"]).split(b"\0")
    entries, skipped = [], []
    for path in dict.fromkeys(p for p in paths if p):
        if path in special:
            entries.append((special[path][0], special[path][1], path))
        elif path.endswith(b"/"):
            skipped.append((path, "a nested repository"))
        elif os.path.isfile(os.path.join(repo, os.fsdecode(path))):
            entries.append((index_mode.get(path, b"100644"), None, path))
    return entries, skipped


def hash_raw(repo, paths, env):
    """Stores each file's raw bytes (no filters, no line-ending conversion);
    returns {path: sha}. A file that vanished meanwhile is left out."""
    try:
        out = git(repo, ["hash-object", "-w", "--no-filters", "--stdin-paths"], env=env,
                  data=b"".join(os.fsdecode(p).encode("utf-8") + b"\n" for p in paths))
        shas = out.split()
        if len(shas) == len(paths):
            return dict(zip(paths, shas))
    except GitError:
        pass
    result = {}  # one at a time, so one vanished file costs only itself
    for p in paths:
        out = git(repo, ["hash-object", "-w", "--no-filters", "--", os.fsdecode(p)], env=env, check=False).strip()
        if out:
            result[p] = out
    return result


def heartbeat(repo, tree, ref, result):
    """Records that a save ran, in the git directory (never the working tree):
    an unchanged tree writes no ref, so the newest ref's age cannot tell a
    quiet repository from a stopped timer; this record can."""
    gitdir = text(git(repo, ["rev-parse", "--absolute-git-dir"]))
    record = {"checked_at": int(time.time()), "tree": tree, "snapshot": ref, "result": result}
    tmp = os.path.join(gitdir, HEARTBEAT + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    os.replace(tmp, os.path.join(gitdir, HEARTBEAT))


def last_run(repo):
    """When this tool last ran on repo: the later of its newest snapshot and
    its run record. (unix time or None)."""
    rows = snapshots(repo)
    best = rows[0][1] if rows else None
    try:
        gitdir = text(git(repo, ["rev-parse", "--absolute-git-dir"]))
        with open(os.path.join(gitdir, HEARTBEAT), encoding="utf-8") as fh:
            checked = int(json.load(fh)["checked_at"])
        best = checked if best is None else max(best, checked)
    except (OSError, ValueError, KeyError, TypeError, GitError):
        pass
    return best


def save(repo, max_mb=100, dry_run=False, out=sys.stdout):
    """Returns (status, ref or None): status is 'saved', 'unchanged' or 'dry-run'."""
    repo = pathlib.Path(repo)
    started = time.time()
    with tempfile.TemporaryDirectory(prefix="afk-snapshot-") as tmp:
        env = dict(IDENTITY)
        env["GIT_INDEX_FILE"] = os.path.join(tmp, "index")  # a unique temporary index: never the real one
        if dry_run:
            gitdir = text(git(repo, ["rev-parse", "--absolute-git-dir"]))
            env["GIT_OBJECT_DIRECTORY"] = os.path.join(tmp, "objects")
            env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = os.path.join(gitdir, "objects")
            os.makedirs(env["GIT_OBJECT_DIRECTORY"])
        entries, skipped = working_entries(repo)
        limit = max_mb * 1024 * 1024
        files = []
        for mode, sha, path in entries:
            if sha is None:
                size = os.path.getsize(os.path.join(repo, os.fsdecode(path)))
                if size > limit:
                    skipped.append((path, f"{size / 1e6:.0f} MB, over --max-mb {max_mb}"))
                    continue
                files.append(path)
        shas = hash_raw(repo, files, env)
        lines = []
        for mode, sha, path in entries:
            sha = sha or shas.get(path)
            if sha is not None:
                lines.append(mode + b" " + sha + b"\t" + path + b"\0")
        git(repo, ["update-index", "-z", "--index-info"], env=env, data=b"".join(lines))
        tree = text(git(repo, ["write-tree"], env=env))
        newest = snapshots(repo)
        if newest and newest[0][3] == tree:
            if not dry_run:
                heartbeat(repo, tree, newest[0][0], "unchanged")
            print(f"{repo}: unchanged since {newest[0][0][len(PREFIX):]} (tree {tree[:12]}); no snapshot written", file=out)
            for p, why in skipped:  # still said: these files have no snapshot at all
                print(f"  left out: {os.fsdecode(p)} ({why})", file=out)
            return "unchanged", None
        parent = head(repo)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        message = [f"afk snapshot {stamp}", "", f"HEAD {parent or '(unborn)'}; {len(lines)} files"]
        message += [f"left out: {os.fsdecode(p)} ({why})" for p, why in skipped]
        args = ["commit-tree", "--no-gpg-sign", tree, "-F", "-"] + (["-p", parent] if parent else [])
        commit = text(git(repo, args, env=env, data="\n".join(message).encode("utf-8") + b"\n"))
        took = time.time() - started
        if dry_run:
            print(f"{repo}: DRY RUN, would record {len(lines)} files as tree {tree[:12]} "
                  f"({len(skipped)} left out) in {took:.1f} s; no ref written", file=out)
            return "dry-run", None
        for n in range(1, 100):  # create-only: never moves an existing ref
            ref = PREFIX + stamp + ("" if n == 1 else f"-{n}")
            git(repo, ["update-ref", ref, commit, ""], check=False)
            if text(git(repo, ["rev-parse", "--verify", "-q", ref], check=False)) == commit:
                break
        else:
            raise GitError("no free snapshot ref name")
        heartbeat(repo, tree, ref, "saved")
        print(f"{repo}: saved {ref} ({len(lines)} files, tree {tree[:12]}, {len(skipped)} left out) in {took:.1f} s", file=out)
        for p, why in skipped:
            print(f"  left out: {os.fsdecode(p)} ({why})", file=out)
        return "saved", ref


def prune_plan(rows, now):
    """(keep, drop) over snapshots(): all within 48 hours; then the newest of
    each local day up to 14 days; none older."""
    keep, drop, days = [], [], set()
    for ref, when, commit, tree in rows:  # newest first
        age = now - when
        if age <= KEEP_ALL_HOURS * 3600:
            keep.append(ref)
        elif age <= KEEP_DAILY_DAYS * 86400:
            day = datetime.datetime.fromtimestamp(when).date()
            (drop if day in days else keep).append(ref)
            days.add(day)
        else:
            drop.append(ref)
    return keep, drop


def prune(repo, dry_run=False, out=sys.stdout, now=None):
    rows = snapshots(repo)
    keep, drop = prune_plan(rows, now if now is not None else time.time())
    commits = {ref: commit for ref, _, commit, _ in rows}
    for ref in drop:
        if not dry_run:
            git(repo, ["update-ref", "-d", ref, commits[ref]])  # only if it still names that commit
    verb = "would remove" if dry_run else "removed"
    print(f"{repo}: prune kept {len(keep)}, {verb} {len(drop)} (refs only; objects stay until a gc)", file=out)
    return keep, drop


def restore(repo, ref, path, dest, out=sys.stdout):
    repo = pathlib.Path(repo)
    if not ref.startswith("refs/"):
        ref = PREFIX + ref
    commit = text(git(repo, ["rev-parse", "--verify", "-q", ref + "^{commit}"], check=False))
    if not commit:
        print(f"afk_snapshot: REFUSED: no snapshot {ref} in {repo} (searched {len(snapshots(repo))} snapshots)", file=out)
        return 2
    rel = path.replace("\\", "/").strip("/")
    whole = rel in ("", ".")
    listing = git(repo, ["ls-tree", "-r", "-z", commit] + ([] if whole else ["--", rel])).split(b"\0")
    blobs = []
    for rec in listing:
        if rec:
            meta, p = rec.split(b"\t", 1)
            mode, kind, sha = meta.split()
            if kind == b"blob":
                blobs.append((os.fsdecode(p), text(sha)))
    if not blobs:
        print(f"afk_snapshot: REFUSED: {rel} is not in {ref}", file=out)
        return 2
    dest = pathlib.Path(dest) if dest else pathlib.Path(tempfile.mkdtemp(prefix="afk-restore-"))
    targets = [(dest / p, sha) for p, sha in blobs]
    clashes = [str(t) for t, _ in targets if t.exists()]
    if clashes:
        print(f"afk_snapshot: REFUSED: {len(clashes)} file(s) already exist under {dest}, e.g. {clashes[0]}; "
              f"nothing written (restore never overwrites)", file=out)
        return 2
    for target, sha in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(git(repo, ["cat-file", "blob", sha]))  # the stored raw bytes, unconverted
    print(f"restored {len(targets)} file(s) from {ref} into {dest}", file=out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="afk_snapshot.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("save", help="snapshot the working trees, then prune")
    s.add_argument("--repo", action="append")
    s.add_argument("--max-mb", type=float, default=100)
    s.add_argument("--no-prune", action="store_true")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--now", type=float, help=argparse.SUPPRESS)
    li = sub.add_parser("list", help="the snapshots, newest first")
    li.add_argument("--repo", action="append")
    r = sub.add_parser("restore", help="write a path from a snapshot into a scratch folder")
    r.add_argument("ref")
    r.add_argument("path")
    r.add_argument("--repo")
    r.add_argument("--to")
    p = sub.add_parser("prune", help="remove old snapshot refs (refs only)")
    p.add_argument("--repo", action="append")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--now", type=float, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    out = sys.stdout
    try:
        if a.cmd == "restore":
            return restore(a.repo or project_repos()[0], a.ref, a.path, a.to, out)
        repos = a.repo or project_repos()
        for repo in repos:
            if text(git(repo, ["rev-parse", "--is-inside-work-tree"], check=False)) != "true":
                print(f"afk_snapshot: REFUSED: {repo} is not a git work tree", file=out)
                return 2
        for repo in repos:
            if a.cmd == "save":
                save(repo, a.max_mb, a.dry_run, out)
                if not a.no_prune and not a.dry_run:
                    prune(repo, False, out, a.now)
            elif a.cmd == "prune":
                prune(repo, a.dry_run, out, a.now)
            else:
                rows = snapshots(repo)
                print(f"{repo}: {len(rows)} snapshot(s)", file=out)
                for ref, when, commit, _ in rows:
                    body = text(git(repo, ["log", "-1", "--format=%b", commit])).splitlines()
                    print(f"  {ref[len(PREFIX):]}  {datetime.datetime.fromtimestamp(when):%Y-%m-%d %H:%M}  "
                          f"{body[0] if body else ''}", file=out)
        return 0
    except (GitError, repokit_config.ConfigError) as e:
        print(f"afk_snapshot: FAILED: {e}", file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main())
