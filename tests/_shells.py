"""Find git's own shell for the tests that run hooks or shell scripts directly.

One lookup for the whole suite (it was three copies, and two more tests asked
PATH for `sh` and skipped when it was not there). Git runs hooks with the
sh/bash it ships, so that is the shell a test should use:

- On Windows, look beside git.exe first. git.exe lives in <Git>/cmd,
  <Git>/bin or <Git>/mingw64/bin. Then PATH, unless the match is
  C:\\Windows\\System32\\bash.exe, WSL's launcher, which is not git's shell.
  From PowerShell or cmd, PATH has no `sh` at all, and `bash` is that
  launcher -- why these tests used to fail or skip outside Git Bash.
- Elsewhere, PATH.

Two kinds of shell sit beside git.exe, and they differ in one thing that
matters (measured 2026-12-07, from PowerShell, a stand-in `git` first on PATH,
`command -v git`):

- <Git>/bin/sh.exe and bash.exe are launchers: they put git's own folders
  (/mingw64/bin, /usr/bin) first on PATH, so `cp`, `sed` and friends are
  found -- and so is the real git, ahead of the stand-in (/mingw64/bin/git).
  The default; a script that needs the usual tools wants this.
- <Git>/usr/bin/sh.exe and bash.exe are the shells themselves: PATH is left
  as given (/tmp/shimprobe/git, the stand-in). `launcher=False`; a test that
  puts a stand-in first on PATH wants this, and must add the shell's own
  folder (its parent) to PATH after the stand-in so the usual tools resolve.

Returns None when no shell is found; callers skip with a reason.
"""

import os
import shutil
from pathlib import Path


def git_shell(name="bash", launcher=True):
    """Path to git's own `name` (sh or bash), or None. See the module doc."""
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            order = (("bin",), ("usr", "bin")) if launcher else (("usr", "bin"),)
            for base in list(Path(git).resolve().parents)[:3]:
                for parts in order:
                    cand = base.joinpath(*parts, f"{name}.exe")
                    if cand.is_file():
                        return str(cand)
    found = shutil.which(name)
    if found and "system32" not in found.lower():
        return found
    return None
