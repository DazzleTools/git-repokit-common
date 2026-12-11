# Changelog

All notable changes to git-repokit-common are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> **Note on versioning:** Early releases had a non-linear version sequence. v0.1.3-alpha and v0.1.4-alpha were cut *after* v0.2.1 as experimental side-branches before returning to the 0.2.x line at v0.2.2. Entries below are listed in commit order (newest first), not version order.

## [Unreleased]

## [0.4.8] - 2026-12-10

> **For consuming projects:** pull the subtree. If you installed the AFK tools, run `afk.py install` from the new copy. The shape guard below acts in every session, armed or not; turn it off with `"shape_guard": false` in `afk_policy.json`.

### Added

- **AFK: the shape guard.** Armed or not, the hook refuses a Bash chain that changes folder and then runs a git command your ask list catches (`cd repo && git add x`), which would otherwise wait for approval every time, and names the single call that does the same without a prompt (`git -C repo add x`). Nothing in the refused chain runs. Turn it off with `"shape_guard": false` in `afk_policy.json`.

### Fixed

- **AFK: commands hidden in a line are found.** While armed, the hook now finds a command your ask list catches after a single `&`, inside `$(...)` or backticks (in double quotes too), behind `sudo`, `env`, `nohup`, `time`, `exec`, `command` or `VAR=1`, and after an escaped quote (`\"` in Bash, `` `" `` in PowerShell). Before, such a command was not refused and waited at the usual prompt.

## [0.4.7] - 2026-12-10

> **For consuming projects:** pull the subtree. If you installed the AFK tools, run `afk.py install` from the new copy. If an earlier version created the scheduled task `repokit-afk-snapshot`, delete it yourself: `schtasks /Delete /TN repokit-afk-snapshot /F`.

### Changed

- **AFK: no more snapshot timer.** `afk.py arm` takes a snapshot of every enrolled repository before it arms, and `morning` takes another; nothing runs in between. `arm` no longer needs an earlier snapshot. `install` no longer creates a scheduled task, `install --no-schedule` is gone, and `uninstall` no longer looks for a task.
- **AFK: morning tells you what happened.** Besides what was blocked and the diff since arm, the morning report lists, for each repository, the commits made since arm (and says so if history was rewritten), the files added and the files deleted since arm, and the files that more than one of those commits changed: where sessions working side by side may have written over each other, so the first places to read. It ends by suggesting `/recap-catchmeup` for the story behind them.
- **AFK: `status`** shows each repository's newest snapshot and when it was taken, or that arm will take the first one.

### Removed

- AFK's run record (`afk-snapshot.last` in each repository's git directory), which only told a quiet repository from a stopped timer. An old one left behind is harmless and can be deleted.

## [0.4.6] - 2026-12-08

> **For consuming projects:** pull the subtree. If you installed the AFK tools, run `afk.py install --no-schedule` from the new copy to update the installed files; your scheduled task and policy are kept.

### Fixed
- **No console windows from the AFK snapshot timer** - on Windows, the snapshot timer opened a console window for each git command it ran, a burst of about 20 every 15 minutes; the AFK tools now start git and Python without a console window of their own

## [0.4.5] - 2026-12-07

> **For consuming projects:** pull the subtree. Nothing changes unless you run `afk.py install`. That edits your user Claude Code settings (it registers one hook) after copying them aside, and on Windows it creates one scheduled task. `afk.py uninstall` takes both away.

### Added
- **afk.py: leave sessions working while you are away** - `install`, `enroll`, `arm`, `morning`, `status`, `uninstall`
  - one flag for the whole machine; a project enrols itself and any extra repositories named by `repos` under `[tool.repokit-common.afk]`
  - `arm` refuses unless the hook is registered and behaves on canned commands, and every enrolled repository was snapshotted in the last 20 minutes
  - `morning` reports what the hook blocked, the hook's faults, and what changed in each repository since arming, then disarms (the flag is kept in `armed-history/`)
- **afk_hook.py: no stalled sessions** - while armed, a command an ask rule would hold for approval is refused at once, with a hint naming a route that needs none
  - reads the user's ask rules and those of the project the session works in
  - only ever blocks; fails open (a fault is logged and the call proceeds)
  - reads settings saved with a byte-order mark, and logs a settings file it cannot read to `faults.log` (zero rules would otherwise block nothing)
  - reads `Bash(x *)` rules as prefix rules, like Claude Code, and `PowerShell(...)` rules for the PowerShell tool
  - splitting a command into its parts is best effort (escaped quotes, a lone `&`, `$(...)` and prefixes such as `sudo` are not followed); a part it misses waits at the usual prompt
- **Levels: what runs unprompted while away** - `afk_policy.json` lists ordered levels and the exact ask rules each class lifts
  - a hook cannot override an ask rule (Claude Code's permissions documentation), so `arm --level full` removes those rules from the user settings until `morning`
  - the default `full` lifts `mkdir`/`md` and `cp`/`copy`/`Copy-Item`, never `xcopy` or `robocopy` (`robocopy /MIR` deletes)
  - settings are edited after a byte copy, written atomically, read back, checked by running the real hook against them, and restored byte for byte (merged back instead when something else changed them meanwhile)
  - an interrupted `arm` cannot lose the rules: the plan (the copy, the rules to lift) is written into the flag, atomically, before the settings are touched, and any failure after the edit, Ctrl-C and timeouts included, puts them back at once; a hard crash leaves the plan for `morning`
  - `morning` restores the settings before anything else and disarms only once that succeeded; one repository's error no longer stops it; an unreadable flag makes it refuse, name the newest arm-time copy, and recover from it with `morning --use-backup <copy>`
  - the merge-back (when the settings changed while armed) copies the file first and adds no rule twice
- **afk_snapshot.py: a recoverable copy of the working trees** - `save`, `list`, `restore`, `prune`
  - through a temporary index, so it works while another process holds the index lock; never touches the index, the working tree, HEAD or a branch
  - stores raw bytes, so a restore is byte-identical even under `core.autocrlf`
  - writes nothing when unchanged, but records each run, so a quiet repository is not mistaken for a stopped timer
  - prunes refs only: all of 48 hours, then one a day to 14 days

### Fixed
- **The suite runs from PowerShell too** - tests that called `sh` or `bash` from PATH failed or skipped outside Git Bash, where `sh` is missing and `bash` is the WSL launcher; every test now finds git's own shell beside `git.exe`, through one shared lookup instead of three copies
- **The suite never collects `private/`** - the vault can hold frozen copies of test files whose names match the real ones, which stopped collection with an "import file mismatch"

## [0.4.4] - 2026-11-07

> **For consuming projects:** pull the subtree; no re-install. Private files are now checked at push as well as at commit. Files a project already pushed never block it. For a remote that is itself private, set `git config repokit.allowPrivatePush true` in that clone. Agents and CI are never asked a question: they get a refusal with a fixed-format line to read.

### Added
- **Private files are checked at push too** - until now only pre-commit checked them, at commit time; pre-push now refuses a push whose new commits add one
  - catches a private branch pushed by mistake, a fast-forward merge (which makes no commit), and a `--no-verify` commit
  - the same list pre-commit uses: built-in patterns, `private-patterns`, minus `.repokit-allowlist`
  - only commits the remote does not have are read; a branch's name alone never blocks
- **One consent, asked once: an entry in `.repokit-allowlist`** - the push reads it from the commits it sends, so it travels with the files it approves
  - at a terminal, a refused commit asks to add the paths; yes stages the allowlist into the same commit
  - a refused push on a public branch asks the same; a private branch is never offered it: the question there is the remote
- **Agents and CI fail fast** - no prompt when `CI` or `CLAUDECODE` is set, with `REPOKIT_INTERACTIVE=0`, or without a terminal; the refusal comes at once
  - one line per refused file for tools to read: `repokit-common: refused push=private-content reason=... ref=... fix=... path=...`
  - the hook exits 1 when it refuses, 2 when it cannot run
- **Overrides** - `REPOKIT_ALLOW_PRIVATE_PUSH=1` for one push, `git config repokit.allowPrivatePush true` for a clone whose remote is private, `--no-verify`

### Changed
- **A refused commit says how to commit anyway** - `.repokit-allowlist` for a file that should be public, `--no-verify` for one commit
  - no longer suggests `git checkout private`, which fails in a worktree layout
- **One private-content list** - pre-commit and pre-push share `rk_private_paths` in `lib.sh`

## [0.4.3] - 2026-10-30

> **For consuming projects:** pull the subtree; no re-install. A project that sets nothing behaves as before. A project detected or declared as JavaScript, TypeScript, C/C++ or C# no longer gets the Python syntax check; to keep it for Python tooling, declare `languages = ["javascript", "python"]`.

### Added
- **`check-command`** - replace or add any language's pre-push check step
  - `[tool.repokit-common.check-command]` with `python = "ruff check ."`; `""` turns a step off
  - a failing command blocks a gated branch and warns on any other
- **Paradox game mods** - `languages = ["paradox"]` with `paradox-game = "ck3"` (or `vic3`, `imperator`)
  - pre-push runs the game's Tiger linter on `mod/` when it is installed: one summary line, the full report in `.git/`, never blocking
  - pre-commit blocks a localization `.yml` saved without a UTF-8 BOM, on every branch
- **Pattern version targets** - keep a version line in any text file in step
  - `pattern = '^version="([^"]*)"\r?$'` for a `descriptor.mod`; the same for `Cargo.toml` or `setup.py`
  - only the version text changes; BOM and line endings are kept; a file without the line is skipped

### Changed
- **Language profiles are files** - `hooks/profiles/<language>.sh`, one per language
  - adding a language is one new file; the hooks keep what every project shares
  - a missing `profiles/` folder stops the hook instead of dropping every check
- **The Python syntax check follows the project's languages** - it runs only when `python` is among them
  - a project that sets nothing is still Python and keeps it

## [0.4.2] - 2026-10-26

> **For consuming projects:** pull the subtree. Commits made in a git worktree are checked against the project's own `private-patterns` again, and the version step finds the project's version source there.

### Fixed
- **The settings lookup in a git worktree.** In a worktree git hands its hooks `GIT_DIR`. The settings lookup inherited it, took the vendored copy for the project, and read the copy's own `.repokit-common.toml`, so the pre-commit check there ignored the project's `private-patterns` and the version step reported "Cannot find VERSION". The lookup's git calls now drop git's repository-location variables, as dazzlecmd's do since its v0.9.30. Normal checkouts were not affected.

## [0.4.1] - 2026-10-18

> **For consuming projects:** nothing to change. A push shows the test suite's progress as it runs; the verdict and the gate are the same.

### Changed
- **The pre-push hook shows the tests as they run.** pytest's output -- the dots, `s` and `F` with the percentage, then its closing count -- streams to the terminal during the run instead of a blank screen and one summary line at the end (a twelve-minute suite looked hung). The hook's verdict line follows and no longer repeats the counts, and on a failure the output is not printed a second time. pytest's colour follows the hook's `output` mode: on in a terminal, off when captured. `test-command` streams the same way.

### Fixed
- The syntax check (`compileall`) wrote its bytecode beside the project's sources. Left there it is junk; in a template tree it was copied into every project made from it (git-repokit 0.7.2 found seven stale `.pyc` files in its output after one push attempt). The bytecode now goes to a throwaway folder that is removed when the check ends.

## [0.4.0] - 2026-10-09

> **For consuming projects:** nothing to change. A project that sets none of the new keys behaves exactly as before: its language is detected as Python when nothing else shows, the Python checks are unchanged, and a Python `_version.py` is handled as it always was. The one visible change is in `update-common.sh`, which now pulls through a tree dirty by only the version stamp instead of refusing it.

### Added
- **`languages` setting, with detection and per-language product checks in the pre-push hook.** `languages = ["typescript"]` (or `c-cpp`, `csharp`, `javascript`, `python`, several at once) names the product's languages; unset, they are detected from the root markers, and a project that shows nothing is Python. The hook runs each language's profile: Python's is the package detection, `pdb` scan and `print()` count exactly as before; TypeScript and JavaScript get `debugger;` (error) and `console.log()` (warning, off with `print-warning = false`); C# gets `Debugger.Break()` and `Console.WriteLine()`; C/C++ has no product checks. The Python package warning no longer appears in a project whose languages do not include Python. `repokit_config.py --get languages` and `--shell languages` always answer with a value.
- **Version sources beyond `_version.py`.** `version-source` may name a plain `VERSION` file holding `x.y.z[-phase]`, or a C/C++ header of `#define ..._VERSION_MAJOR/MINOR/PATCH/PHASE/STRING` lines. Both are edited on their bytes (BOM, line endings and non-UTF-8 bytes kept) and carry no `__version__` stamp, so `post-commit` leaves them alone. The header may also carry `..._VERSION_PRE_RELEASE_NUM` (written by `--pre-num`) and `..._PROJECT_PHASE` (read-only), the same optional fields a `_version.py` has. repokit-common now versions itself this way, from its own `VERSION`, through a `.repokit-common.toml` at its root.
- **`--pre-num` is never swallowed.** On a source with no `PRE_RELEASE_NUM` line or define (a `_version.py` without the line, a header without the define, a one-line `VERSION` file) it used to exit 0 and change nothing, for every kind; it now warns, naming the kind's own fix, and leaves the file untouched.
- **`versioning = "off"`** for a project with no version source: `sync-versions.py` does nothing and exits 0, and the commit hooks say nothing about versions (before, every commit in such a project warned "Cannot find $PACKAGE_NAME/_version.py").
- **A new version's compare link.** When a `## [x.y.z]` heading exists and has no link, `sync-versions.py` adds `[x.y.z]: .../compare/vPREV...vX.Y.Z` after `[Unreleased]`, comparing from the tag the old `[Unreleased]` link started at.
- **`update-common.sh` pulls around the version stamp.** A tree whose only change is the version source's `__version__` line (what the pre-commit hook writes) no longer stops the pull: a snapshot is saved (`dz git-snapshot` when available, else a copy in the git directory), the file is restored from HEAD, the subtree is pulled, and the file is re-stamped. Any other uncommitted change is refused by name and nothing is touched.

### Fixed
- **A vendored copy's own `.repokit-common.toml` is never read as the consumer's settings.** With repokit-common now carrying that file, every subtree copy carries it too; `repokit_config.py` steps over it unless repokit-common is the project itself (its directory is the repository root). The consumer's `pyproject.toml` or root `.repokit-common.toml` is found as before, and a consumer with no settings gets none.
- **`update-common.sh` on Windows computed the subtree prefix as an absolute path** (git prints the repository root as `C:/...`, the shell as `/c/...`), so `git subtree pull` reported the prefix as never added. The prefix now comes from `git rev-parse --show-prefix`.
- **`post-commit` claimed "Version updated" when nothing was stamped.** It now says so only when the tool reports an update.

## [0.3.6] - 2026-10-08

> **For consuming projects:** nothing to change. Without the new setting, the private branches are the same as before.

### Added
- `private-branches` setting for the pre-commit hook: the branches where private content may be committed, as shell glob patterns. Unset keeps the built-in list (`local`, `private`, `feature/*`, `feat/*`, `prototype/*`, `experiment/*`, `spike/*`). Setting it replaces that list, as `strict-branches` does. `REPOKIT_PRIVATE_BRANCHES` overrides it for one run. This lets a project with its own private branch name, such as one git-repokit created with `--private-branch scratch`, use these hooks instead of its own.

## [0.3.5] - 2026-10-04

> **For consuming projects:** nothing to change if your settings are in `pyproject.toml`, or under a `[tool.repokit-common]` header in `.repokit-common.toml`. A `.repokit-common.toml` written without that header used to be read as empty; it now stops the hooks and `sync-versions.py` with the reason.

### Fixed

- **A `.repokit-common.toml` written without the `[tool.repokit-common]` header was read as empty, with no warning.** The file was found, its keys ignored, and the hooks and `sync-versions.py` ran with no version source, no private patterns and no extra targets. A key outside any table now stops both with exit 2, naming the key and the header it belongs under. Other tables may share the file. Found by claude-bookmarks, the first project to use the file instead of `pyproject.toml`.
- **The pre-push hook warned "No Python package directory found" on every push in projects that are not Python packages** (a TypeScript, C or Rust project whose Python is only the repo tooling), which teaches people to skip the hook's real warnings. It now warns only a project that declares a Python package (a `pyproject.toml` with `[project]`, or `setup.py` or `setup.cfg`); Python packages see it exactly as before, and the checks still cover every `.py` file.
- **A bare `pytest` in a consuming project also ran the vendored copy's own suite** (claude-bookmarks: 191 tests collected for its 9). A `conftest.py` at the copy's root skips that suite when the copy sits inside another project (subtree, copy or submodule); `pytest scripts/repokit-common/tests` still runs it, and in this repository nothing changes.

## [0.3.4] - 2026-10-04

> **For consuming projects:** the pre-push hook's test summary stays plain text when your environment forces colour. Nothing to change on your side.

### Fixed

- **The pre-push hook's "All tests passed" line carried pytest's colour codes when `FORCE_COLOR` or `PY_COLORS` was set** (CI runners and some terminals set them). pytest coloured its own summary even though the hook captured it, so the line the hook reprints, and any log of it, held raw escape sequences instead of `All tests passed: 12 passed`. The hook now runs pytest with `--color=no` and applies its own colours as before.

### Removed

- **`.github/dependabot.yml`.** It asked for `pip` and `github-actions` updates, and this repository has neither a Python manifest nor workflows, so every scheduled run failed. GitHub's security alerts do not depend on the file.

## [0.3.3] - 2026-10-04

> **For consuming projects:** a bump no longer edits the comment on your `PHASE` line. Nothing else changes.

### Fixed

- **`--bump` (and every write) rewrote the `PHASE` line's comment.** `write_version_components` replaced everything after `PHASE =` with a fixed comment, `# Per-MINOR feature set: None, "alpha", ...`. That overwrote the project's own comment on every bump and called the stable value `None`, although `PHASE` is `""` when stable. Only the value is rewritten now (`""`, `'…'` or `None` forms); whatever follows it is kept byte for byte. A value in an unrecognised form still gets its line replaced, now with an accurate comment (`"" (stable), "alpha", ...`). Found while bumping claude-bookmarks to v0.1.1.

## [0.3.2] - 2026-10-04

> **For consuming projects:**
> - **Nothing changes unless you opt in.** A project that declares no extra targets gets identical behaviour and output (checked against 37 consuming projects, six modes each).
> - **A version source with any name now counts fully.** A project whose `version-source` is not named `*_version.py` (a root `version.py`, say) now gets the "Version updated for commit" line and the version-only date rule; before, both looked for `_version.py` alone.
> - **Projects that kept a local fork of `sync-versions.py` to sync a JSON manifest can drop it** and declare the file instead (see below). claude-session-logger's existing `extra-targets` entries work unchanged.

### Added

- **Extra targets: keep JSON manifests at the project's version.** `[[tool.repokit-common.extra-targets]]` names a file (a Claude Code `plugin.json` or `marketplace.json`, a `package.json`, a browser extension `manifest.json`) whose `version` field the script keeps in step with the version source, in every mode: sync, `--bump`, `--set`, `--phase`, `--check` (exits 1 while stale), `--dry-run`, and `--auto`, which stages the updated files. Keys: `path`, `type` (`json`), `field` (`version`), `match` (`one` by default, `first`, `all`) and `format` (`human` by default, or `base` for `X.Y.Z` only, which browser manifests require).

  The file is edited in place, so formatting, key order, line endings and any BOM survive and a bump is a one-line diff per field. Each edit is cross-checked against a real JSON parse; a missing or non-string field, a repeated key, invalid JSON, or a field the edit cannot locate is reported and the file left untouched, with exit 1 even under `--auto`. Unknown keys are errors. This brings upstream the extra-targets support claude-session-logger carried as a local fork, fixing four things in it: a missing field passed silently, `--check` ignored `match`, problems exited 0 so the hook never showed them, and Windows writes turned LF into CRLF.

### Changed

- `sync-versions.py` reads the `[tool.repokit-common]` table once (`_read_table()`), shared by the existing settings and the new targets. `_load_config()` keeps its return value and messages.

### Fixed

- **`version-source` under any name.** Two places matched the file name `_version.py` instead of the configured `version-source`: the pre-commit hook's "Version updated for commit" line, and the date rule in `__version__` (when only version files changed, keep the last commit's date rather than today's). Both now also accept the configured source, and the date rule the extra targets too. The old `_version.py` match is kept, so existing projects see no change. Parsing the `git status` path now splits instead of slicing at a fixed offset, which the output's outer `strip()` had broken for the first line.

## [0.3.1] - 2026-09-27

> **For consuming projects:**
> - **Hooks update themselves.** Re-run `install-hooks.sh` once after pulling this version. It replaces the installed hook copies with small stubs (the old ones are kept as `.backup-` files) that run the hooks from the vendored copy, so every later subtree pull updates them.
> - **Pushes to experimental branches are no longer blocked.** A test runner that cannot start now blocks only the gated branches, as failing tests always did. In 0.3.0 it blocked every branch.
> - **The gated branches gain two names.** The default is now `main`, `master`, `staging` and `live`, so a push to `staging` or `live` with failing tests is now blocked. Set `strict-branches` to choose your own.
> - **Captured output changes.** Hook messages in an IDE's git panel or CI now read `[OK]`, `[!]`, `[X]` instead of emoji and colour codes.
> - **`sync-versions.py` stops on a broken settings table** (exit 2, one line), instead of a traceback.

### Added

- **The hooks share one library, `hooks/lib.sh`, and install as stubs (#14).** The three hooks carried copies of the same setup code: finding the vendored copy, reading the settings, finding the version tool, and the branch lists. A fix to one had to be copied by hand to the others. That code now lives in `lib.sh`.

  `install-hooks.sh` writes a small stub per hook into `.git/hooks`. The stub finds the checkout's own vendored copy and runs the hook from there, so hooks update with every subtree pull and never go stale between installs. It looks first where the installer ran from, recorded relative to the root so each worktree uses its own copy. Then it tries the usual layouts and git's index, so an untracked copy at a custom path is found too. A branch whose tree has no vendored copy cannot run the checks, and it is never passed silently: a gated branch is blocked, and any other branch gets a warning. `REPOKIT_STRICT_BRANCHES= git ...` loosens that for one run.

  `core.hooksPath` was measured and rejected as the way to share the code: on a branch without the subtree, git runs no hook at all and the commit goes through silently. The installer now warns when `core.hooksPath` is set, since git would then ignore the stubs.
- **`strict-branches`:** the gated branches, as shell glob patterns. By default `main`, `master`, `staging` and `live`, from git-repokit's branch model. Failing tests, or a test runner that cannot start, block a push to them and warn elsewhere.
- **`output`:** `auto`, `plain` or `rich`. Plain `[OK]`/`[!]`/`[X]` markers when the hook's output is not a terminal, and symbols with colour when it is. `REPOKIT_OUTPUT` overrides it for one run. The astral emoji that some consoles cannot draw are gone.
- **`.gitattributes`** keeps the hooks and shell scripts at LF line endings in every checkout, vendored copies included.

### Fixed

- **A test runner that cannot start blocked pushes to every branch** (0.3.0). It now follows the gated-branch rule, with its own message and pytest's error in both cases.
- **The first commit on a new branch was read as branch `HEAD`,** so a new branch named `private` was treated as public. Branch names now come from `git symbolic-ref` first.
- **`sync-versions.py` crashed with a traceback on an unparseable `[tool.repokit-common]` table.** It now prints one line naming the file and the reason, and exits 2 rather than falling back to placeholder paths. A missing TOML parser still warns and falls back, as before.
- **post-commit reported "Version updated" even when the update failed.** It now shows the tool's own error.
- **The `print()` count scanned the vendored repokit-common copy and `tests/`** when no package directory was found. A fresh consumer saw "257 in ./", nearly all of them repokit-common's own.
- **A push that git had already rejected was reported as "Tag-only push".** git passes the hook an empty ref list in that case. It now says there is nothing to push.

### Tests

- `tests/test_install_hooks.py`: a fresh consumer with repokit-common at `scripts/repokit-common/`, installed with the vendored installer, then committing and pushing through the stubs. It also covers a worktree, a missing copy on gated and ungated branches, the one-run override, the stamped branch list, arguments passed through, patterns that must not glob-expand, and the version tool beside the copy.
- More pre-push tests for the gated branches and the output modes, a pre-commit test for each private branch name, and a sync-versions test for the broken table. The suite has 145 tests. Unit 1's red-green and mutation results are in `tests/mutation/v0.3.1__sweep__stubs-and-lib.md`. The later units were tested in proportion to their risk rather than with the full battery, following a review of how much the full battery was catching.

## [0.3.0] - 2026-09-27

> **For consuming projects: a push may now run more tests, and may now be blocked where it was not before.** After pulling this version and re-running `install-hooks.sh`:
>
> - If your project declares pytest `testpaths`, the pre-push hook now runs them instead of only `tests/`. Tests kept beside the code now gate a push to `main`/`master`.
> - If pytest cannot start at all (a broken `conftest.py`, a missing dependency, a package that shadows one of pytest's imports), the push is now **blocked on every branch**, with pytest's own error shown. Before, this was reported as "Some tests failed", and only a push to `main`/`master` was blocked.
> - A syntax error in a `.py` file at the repository root now blocks a push. Before, only the detected package directory was checked.
> - A `[tool.repokit-common]` table that cannot be parsed now stops the commit and the push, with the reason. Before, the hooks did not read the table at all. (`sync-versions.py` is unchanged here: it still stops with a Python traceback on an unparseable table, as in earlier versions; the pre-commit hook shows that traceback under "Version update failed but continuing" and then blocks for the reason above.) A Python older than 3.11 without the `tomli` package, which cannot read TOML at all, does not block: the hooks print a warning and carry on without the project's settings.
> - `private-patterns`, documented since 0.1.3-alpha but never read by any code until now, is now enforced by the pre-commit hook.
>
> To run something other than pytest, for a script-style or slow suite, set `test-command`. If you do nothing, a project with pytest tests in `tests/`, or with no tests, behaves as before, except that the test count is now printed.

### Added

- **Project settings for the hooks, and one way to find them.** The hooks now read `[tool.repokit-common]`. It lives in the project's `pyproject.toml`, or in a new `.repokit-common.toml` at the repository root for projects without one, such as C/C++ or Rust consumers. When both exist in one directory, `pyproject.toml` wins. A new `repokit_config.py` does the finding for every tool and hook. It walks up from repokit-common's own directory to the nearest file that holds the table, and walks past a `pyproject.toml` that does not. It never leaves the project: it stops at the repository root, or at the superproject's root when repokit-common is itself a git submodule. A project that vendors repokit-common and is itself a submodule of a larger project, such as a node inside DazzleNodes, stops at its own root and never reads the larger project's settings. `sync-versions.py` and `gh_issue_full.py` now use it. Their old search looked five directories up and took the first `pyproject.toml` it met. A proof of concept over eight layouts found that search wrong in five of them, including a deep mount, a real submodule, and a project with no settings of its own that picked up an unrelated project's file from a parent directory. The new rule was right in all eight (`tests/one-offs/thinking/config-discovery/`). Each hook makes one call to the helper, and it asks git only when the walk reaches a repository boundary. Its output to the hooks is always UTF-8 with LF line endings, whatever the console code page, because git gives the hooks staged paths in UTF-8; a setting with non-ASCII text therefore works on Windows too.
- **`private-patterns` now works (#13).** Each entry is a literal path prefix from the repository root. `private/` blocks `private/notes.md` but not `docs/private/notes.md`, and `.env` blocks `.env.local`. Entries are added to the hook's built-in list and never replace it. `.repokit-allowlist` still exempts listed paths, and an entry that is empty, or only `./` or `/`, is ignored. Prefixes were chosen over regular expressions after a measurement on dazzlecmd, which already set nine entries. Read as unanchored regular expressions, those entries would have blocked 20 of its 657 tracked files, for example `logs/` matching inside `claude-recover-sesslogs/`. Read as prefixes, they block none (`tests/one-offs/measure_private_patterns_consumer.py`).
- **`test-command`** replaces pytest in the pre-push hook. It runs with `sh -c` from the repository root, and any non-zero exit counts as failing tests. This is for projects whose tests are scripts with their own runners.
- **`print-warning = false`** turns off the pre-push warning about many `print()` calls, which fired on every push for command-line tools. The warning now also names the directory it counted.
- **`install-hooks.sh` keeps the hook it replaces.** An existing hook that differs from the new one is copied to `<hook>.backup-YYYYMMDD-HHMMSS` first. An identical hook is left alone. This came from a consuming project's own installer, which is being retired in favour of this one.

### Changed

- **The pre-push test step reports what actually happened (#10).** It used to run `python -m pytest tests/ -q 2>/dev/null` and call every non-zero exit "Some tests failed". That hid pytest's own errors, and it reported a test runner that never started as failing tests. In one consuming project, ComfyUI-Smart-Resolution-Calc, pytest could not even import, because the project's package is named `py/` and shadowed a module pytest imports. Every push to `main` was blocked with a message that pointed at the tests. Now:
  - pytest runs as `python -P -m pytest`, so the repository root is not put first on the import path. Python older than 3.11 has no `-P`, so there the root is removed from the path by hand.
  - The scope is the project's declared `testpaths` when it has them. Otherwise it is `tests/` without `one-offs/` and `thinking/`, which hold moment-in-time scripts, and without the vendored repokit-common copy. Before, a whole-repository run in a consumer collected only repokit-common's own tests.
  - pytest's exit code is reported as it is. 0 prints the count. 1 is failing tests, blocks `main`/`master`, and shows the output. 5 means nothing was collected and is a notice, like having no test files. 2, 3 and 4 mean the runner could not run: the push is blocked on any branch, with pytest's error.
- The pre-push syntax check also compiles `.py` files at the repository root, such as a root `__init__.py` or `version.py`, and shows the compiler's error instead of hiding it.

### Tests

- The suite grew from 54 tests to 113. `tests/test_repokit_config.py` has 17 tests: the eight layouts from the proof of concept, a project that is itself a submodule of a configured project (it must not read the parent's settings), a malformed file, a Python with no TOML parser, non-ASCII values, and output a shell can safely `eval`. `tests/test_pre_push_hook.py` has 20, each pushing for real into a bare repository in the test's temporary directory. `tests/test_pre_commit_hook.py` gained 18 cases for `private-patterns`. `tests/test_install_hooks.py` has 4, each running the installer only after checking that git resolves the hooks folder inside the temporary directory. Every new test was checked by removing the behaviour it covers. The few that still passed are deliberate fences around behaviour that must stay, and each is named as one. Each unit was also checked against deliberate bugs written without sight of the tests (`tests/mutation/`): 49 bugs, 48 caught, and a test was written for each of the 10 that got through at first. The one bug still not caught, dropping the hook's carriage-return strip, cannot show: the helper now writes LF line endings everywhere, and Git for Windows' `awk` strips carriage returns anyway. It is recorded in `tests/mutation/equivalents.md`. The three fixes made after that review (the nested-submodule case, UTF-8 output, and the missing parser) were each checked by putting the old code back and watching their new tests fail; the deliberate-bug review was not re-run over them.
- A manual checklist (`tests/checklists/v0.3.0__Feature__hook-settings-test-scope-private-patterns.md`) installs the vendored copy into a fresh consumer project and runs every hook from there, from a worktree and from inside a parent project, with a helper (`tests/checklists/v0.3.0__scratch.py`) that builds all of it in one scratch folder and gives the same commands in cmd.exe, PowerShell and bash. A run by a test agent passed every automatable item; the console-rendering and interactive-installer items are left for a person.

## [0.2.13] - 2026-09-27

### Fixed

- **The pre-commit hook's private-content and large-file checks now work in git worktrees.** The hook wrote its list of staged files to `$REPO_ROOT/.git/`, but in a git worktree `.git` is a file that points at the real repository, not a directory. The write failed, the list came out empty, and both checks passed every commit from a worktree: a `private/` file or an oversized file went through with no message. Found while moving a consuming project (ComfyUI-Smart-Resolution-Calc) onto repokit-common from a worktree checkout. The hook now asks git for this checkout's own directory (`git rev-parse --absolute-git-dir`), which is a real directory in both clones and worktrees, and keeps its temporary files there. If the list still cannot be written, the hook now blocks the commit and says why, instead of checking nothing.
- **A failed version stamp now says why.** The hook printed only "Version update failed but continuing" and hid the tool's output. In the same consuming project an older version script failed on a `/` in the branch name, and a commit shipped with a stale version string that nobody noticed. The warning is now followed by the tool's own output, indented. The commit still proceeds, as before.

### Added

- `tests/test_pre_commit_hook.py`, 6 tests. Each builds a throwaway repository (and a worktree of it) under the test's temporary directory, installs the hook, and commits there with signing off and `core.hooksPath` pinned to that repository, so no test can reach a real one. Four tests catch the fix when it is reverted: a private file and an oversized file committed from a worktree, a commit that goes ahead although the staged list could not be written (forced with a stand-in `git` that points the hook at a directory that does not exist), and the version tool's error being hidden. Two are fences that passed before and after: a private file is still blocked in a normal clone, and ordinary work in a worktree is not blocked. Reverting both the path change and the fail-closed step together, which is the original bug, lets the private and oversized files through again. A manual checklist covers the real installer and a consuming project (`tests/checklists/v0.2.13__Tool__pre-commit-worktree-safe.md`).

## [0.2.12] - 2026-09-27

### Changed

- **`gh_issue_full.py` now shows an issue in full by default.** It used to truncate the body and comments unless `--full` was given, and the flag was easy to forget: in one session an issue was read without it, the later comments that proved it already complete were cut, and the same issue was re-verified three times. The body and every comment now print in full unless asked otherwise. `--no-full` gives the truncated view, and `--full` still works and is now the default. When neither flag is given, the default comes from the `GH_ISSUE_FULL_DEFAULT` environment variable (`full` or `truncated`, per user), then from `gh-issue-full-default` under `[tool.repokit-common]` in the consuming project's `pyproject.toml` (per repo), then `full`. A flag on the command line always wins. An unrecognised value is named in a one-line warning and skipped, never silently obeyed. Eleven tests pin the order (`tests/test_gh_issue_full.py`), including one that drives `main()` so a flag is proven to reach the display. None of them touch the network. Two rounds of deliberate bugs, 22 in all and written without sight of the tests, are all caught (`tests/mutation/`). Four of those bugs first went unnoticed, and each now has a test that fails against it.
- **`tests/test_sync_versions.py` consolidated from ten tests to seven, with no loss of detection.** Four of the ten checked facets of the one warning line -- that it exists, names the path, names both remedies, is one line -- with the same setup and the same call. They are now one test with four assertions. A mutation sweep of 17 deliberate bugs confirms the seven tests catch every one the ten did. Each test now opens its docstring with a consequence score from 1 (superficial) to 10 (never remove), and the file is ordered by score, so the one test that pins wording in another function sits last under a "superficial" divider. 133 lines, down from 213. The consolidation was proposed by a new cleanup instrument run cold on the original file; an earlier hand trim to four tests had dropped three of the facets and kept the one that the others fully covered, losing the wording detection this version keeps.

## [0.2.11] - 2026-09-25

### Fixed

- **`sync-versions.py` now says why it fell back to placeholder defaults when it cannot read `pyproject.toml`.** When a `pyproject.toml` was found but no TOML parser could be imported (Python older than 3.11 without the `tomli` package), the config loader returned the placeholder defaults without a word, and the user met the problem much later as `Cannot find $PACKAGE_NAME/_version.py. Run from project root.` -- an error that names an unexpanded placeholder and points at the wrong cause. The loader now prints one warning to stderr at the moment it happens, naming the file it found and the two remedies (Python 3.11+ or `pip install tomli`), and then continues with the defaults exactly as before. A project with no `pyproject.toml` stays silent, and a readable one is unaffected.

  Ten regression tests pin it (`tests/test_sync_versions.py`): four fail without the warning and six fence the behaviour around it, including that a config-less project does not start warning. The tests were written from a one-sentence description of the bug by an agent that never saw the fix.

## [0.2.10] - 2026-09-14

### Fixed

- **`generate-backlinks.py` no longer loses every link in a note that is not UTF-8.** The indexer read each note with `read_text(encoding='utf-8', errors='ignore')`. That call never raises, so it looked safe — but a UTF-16 document decodes that way into `#\x00 \x00T\x00i…`, and every `[[wikilink]]` in it silently fails to match. The note reported zero links and dropped out of the graph with no error, no warning, and nothing in the output to suggest anything had gone wrong. Encoding is now detected from the byte-order mark, with a fallback for notes that have none, and **any note that is not plain UTF-8 is reported by name** so it can be converted.

  Two documents in one consuming project's vault had been invisible this way. Because the script is used across the ecosystem, any vault holding a note saved as UTF-16 — the default for PowerShell redirection and for Notepad's "Save as Unicode" — had the same hole and no way to notice it.

  The fallback chooses between wide and single-byte encodings by looking for a NUL byte rather than trying each in turn. Python's UTF-16 decoder accepts *any* even-length input when there is no byte-order mark, so attempting it first would turn an ordinary Windows-1252 note into wide-character garbage and destroy its links — the same silent wrong decode, one level further down.

- **`--validate` explains why it skipped instead of failing with an unrelated error.** `obsidiantools` decodes every note as UTF-8 unconditionally and, on a note it cannot read, fails inside itself with an error naming one of its own local variables, which tells the reader nothing about the cause. Validation now checks for unreadable notes first and says which ones they are, and any other failure inside the library is reported without taking down the run. The backlinks index itself is unaffected either way.

- `generate-backlinks.py` skips any `_links/` directory inside the vault. `_links/` is the convention for navigation junctions to sibling vaults; `Path.rglob` follows junctions on Windows, so without the skip a sibling's notes were indexed as phantom local notes, and a cycle of junctions never terminated.

### Added

- **`tests/test_generate_backlinks.py`** — the first automated tests for this script, twelve of them: UTF-16 in both byte orders, UTF-32, Windows-1252 with no byte-order mark, UTF-8 *with* a byte-order mark (which must not be reported as a problem), a file no codec can read, the skip-with-a-reason path in `--validate`, and the whole thing end to end through the command line. Each encoding test asserts that the link edge exists rather than that the read succeeded — reading was never what failed. Nine of the twelve fail if the fix is removed.

- `docs/community-docs-playbook.md` -- how to install the support/conduct doc stack in a Dazzle repo (issue forms, conduct and support docs, moderation as the enforcement that works; licenses stay clean). Piloted in `DazzleML/comfyui-triton-and-sageattention-installer`; written 2026-08-11 and committed now.

## [0.2.9] - 2026-08-13

### Added

- **`docs/vault-spec.md`** — the Vault Specification (spec-version 1.0.0): the canonical definition of project knowledge vaults (`private/claude/`). Ten citable sections: layout and the minimum-viable floor, the L0–L4 maturity ladder, naming conventions (the zero-ceremony producer interface), wikilink rules, the write-authority table (including the checkpoint rule and the no-background-autofix rule), the observed-gaps sensor-log schema, the three-ring ecosystem map around the oracle, survey guardrails for vault crawlers, the distribution/specialization model (one spec here; vaults carry versioned pointers, never copies; per-project bylaws; subtree pulls as the update channel), and the amendment discipline. Consumers — skills, agents, tools, and per-vault docs — cite clause codes (e.g. the wikilink rules section) instead of restating the rules. Written as transcription of field-adopted practice from the 2026-08 vault-bootstrapping arc.
- **`vault-lint.py`** — the spec's first enforcement tool. Checks wikilink health (classified by rule: relative-traversal, `.md`-suffix, table-pipe artifact, heading anchor, timestamp pseudo-link, plain missing), orphan distribution (split expected-archive vs possible-map-gap by directory), MOC freshness (`last_refreshed` vs newest doc), and manifest coverage. `--check` gives a one-line summary + exit code for CI and hooks; `--fix` applies ONLY the provably-safe class — a target that, after mechanical normalization, resolves to exactly one existing file — and refuses everything else with the reason (ambiguity is never auto-picked; timestamps and prose refs are never rewritten; code fences are never touched; a second run fixes zero). Reuses `generate-backlinks.py`'s parser via import so there is one parsing truth, and configures UTF-8 output up front so it cannot die on cp1252 consoles the way its sibling historically did. Locates the vault inside whatever path it is handed (a project directory descends to its `private/claude/`; a non-vault tree is refused, exit 2) — field-found during review: linting a repo as if it were a vault reports valid vault-root links as broken, and a fix run from the wrong root would rewrite them into dead project-rooted forms. Preserves line endings exactly on `--fix` (`newline=''` on both read and write) — an independent mutation-test run's real-file sweep caught the tool silently converting entire files LF→CRLF on Windows, invisible to unit fixtures that shared the same translating-write blind spot. Ships with an 18-test suite named by spec clause (`test_WL1_…`, `test_AUTH3_…`) whose fixture mirrors a real measured population (12 broken links: 7 mechanically fixable, 5 judgment), plus a human checklist at `tests/checklists/v0.2.9__Tool__vault-lint.md`. Validated against two real vaults: the measured population fixed 7/refused 5 exactly, and a 430-file vault surveyed read-only.

## [0.2.8] - 2026-07-29

### Fixed

- **`hooks/pre-commit` no longer word-splits staged paths.** Both checks iterated `for file in $(git diff --cached --name-only)`, which splits on whitespace, so `my report.log` arrived as `my` and `report.log`. Two consequences: the private-content regex matched fragments rather than whole paths, and the large-file guard's `[ -f "$file" ]` test failed on every fragment -- meaning **any file whose name contained a space was never size-checked at all**. Both checks now read a NUL-delimited list, the only safe form for paths.

  Note for anyone applying this pattern elsewhere: the list must be carried in a *file*, not a shell variable. Command substitution strips NUL bytes, so `X=$(git ... -z)` silently concatenates every path into a single string, and the checks then inspect one nonexistent filename instead of the staged set.

- **Version-script resolution reaches subtrees mounted outside `scripts/`.** v0.2.7 generalized the lookup across `scripts/repokit-common/`, `scripts/`, and a recursive `find` beneath `scripts/` -- which covers consumers that nest the subtree under `scripts/` at any depth, but still silently no-ops the version stamp for one mounted elsewhere (e.g. `Software/<area>/<tools>/Repokit-Scripts/`). A final fallback now asks git's index (`git ls-files -- '*sync-versions.py'`), which is layout-agnostic by construction and costs no directory walk -- relevant on large work trees, where a recursive `find` can take minutes. Applied to `update-version.sh` resolution as well. Purely additive: it runs only when all existing candidates miss, so consumers on the established layouts resolve exactly as before.

### Changed

- **`hooks/pre-push` protected-branch policy moved to per-repo config.** The block previously carried a hardcoded branch pattern, which is repo policy rather than shared-library behaviour. It now reads `repokit.protectedBranchRe` from the consuming repo's own config and is skipped entirely when unset, so repos that do not use it are unaffected. Keeping the value in `.git/config` also means it is never committed, which matters when the branch name itself is sensitive. Matching still covers both source and destination refs. **Migration:** a repo relying on the previous hardcoded pattern must set the config value, or its protection lapses.

- **`hooks/pre-commit` performs each check in a single pass.** The per-file loops spawned one or two processes per staged path -- roughly 1,300 for a 650-file commit, which is slow everywhere and markedly worse under Git Bash on Windows, where it contributed to multi-minute commit times. The private-content check is now one `grep` over the whole list, consulting the allowlist only for paths that actually match; the large-file check batches through `xargs -0 du`. Patterns, thresholds, allowlist semantics, messages and exit codes are unchanged.

## [0.2.7] - 2026-06-11

Formal release of the nested-subtree-placement fixes: consumers can now mount
the subtree at `scripts/repokit-common/` (keeping their own project scripts in
`scripts/` without collisions) and have every path-dependent tool work. Folds in
the earlier hook fix (155be9b, shipped unversioned) and completes the path
helpers it left untouched.

### Fixed

- **Hooks resolve the version script layout-agnostically** (155be9b): `hooks/pre-commit` and `hooks/post-commit` try `scripts/repokit-common/sync-versions.py`, then `scripts/sync-versions.py`, then a recursive `find` under `scripts/` (same for the `update-version.sh` fallback). The hardcoded flat path silently no-op'd the version stamp for every nested-layout consumer. `install-hooks.sh` help text prints the resolved path. Also adds `.repokit-allowlist` support to the private-content check.
- **`paths.sh`**: `REPO_ROOT` now walks up to the nearest `.git` (dir or worktree file) instead of assuming the scripts-repo's parent directory -- which was wrong for any nesting depth other than flat `scripts/`.
- **`update-common.sh`**: `REPO_ROOT` via `git rev-parse --show-toplevel`; subtree `PREFIX` derived from the script's own location relative to the repo root, so `update-common.sh --check/--push` and `git subtree pull` work at any prefix depth (e.g. `scripts/repokit-common`).

First consumer: `DazzleTools/dazzlelink` (file-association scripts live in `scripts/`; subtree moves to `scripts/repokit-common/`).

## [0.2.6] - 2026-05-18

### Added

- **`generate-backlinks.py`**: Obsidian-style reverse-link index generator for `private/claude/` knowledge vaults. Walks all `.md` files, parses `[[wikilinks]]` and `[[wikilinks|aliases]]`, builds a reverse-link (backlinks) index, writes to `_oracle/backlinks.md`. Zero deps beyond Python stdlib; optional `networkx` for `--graph FILE` export. Flags: `--stats` (summary), `--orphans` (notes with no links in either direction), `--broken` (dangling wikilinks), `--validate` (regenerate + report), `--dry-run`, `--json`. Auto-detects vault from cwd via the `private/claude/` or `_maps/` markers, or accepts an explicit path arg. Powers the "Phase 1a" RAG-lite metadata that the Claude Code `oracle` agent expects (`_oracle/manifest.md`, `_oracle/concepts.md`, `_oracle/backlinks.md`); without it, oracle's "what references X?" queries fall back to recursive grep.

  **Provenance note:** originally written in `github-traffic-tracker`; ships here so every repokit-common consumer (amdead, wtf-windows, Prime-Square-Sum, dazzlecmd, etc.) picks it up via subtree pull. Long-term home is a `dazzlecmd` tool (see `DazzleTools/dazzlecmd#70` — graduate fully-generic utility scripts to dazzlecmd tools); this distribution channel is a stepping stone, not the destination.

## [0.2.5] - 2026-05-15

### Fixed

- **`update-version.sh` package auto-detection on src/ layout**: the auto-detect added in v0.2.2 walked only top-level directories looking for `__init__.py` + `_version.py` together. On PEP 517 / setuptools src-layout projects (where the package lives at `src/<package>/`, not at the repo root), no top-level dir contains those files, so the script exited with `Error: Could not find _version.py in any package directory`. Added the same `src/*/` fallback that `pre-push` already has — first the flat loop, then `src/*/` if `src/` exists and the flat loop didn't find a candidate. Discovered while integrating repokit-common into a src-layout project (`DazzleTools/dazzlecmd` -- src/dazzlecmd/_version.py); pre-commit hooks weren't affected (they use `sync-versions.py --auto` which reads `version-source` from `[tool.repokit-common]`), but anyone running `bash scripts/update-version.sh` manually on a src-layout project hit the bug. Note: `update-version.sh` is upstream-deprecated in favor of `sync-versions.py`, but the fix keeps the legacy fallback functional for consumers that haven't migrated yet.

## [0.2.4] - 2026-04-19

### Fixed

- **`gh_issue_full.py` null `commit_id` crash**: `process_timeline()` crashed with `TypeError: 'NoneType' object is not subscriptable` when a GitHub timeline event returned `commit_id=None` (explicit JSON null rather than missing key). Root cause: `dict.get(key, default)` only returns `default` when the key is missing, not when the value is `None`. Fixed the `"referenced"` event branch with idiomatic `(item.get("commit_id") or "")[:7]` null-and-empty coercion. The `"closed"` branch was already guarded correctly. Reproduced and verified against `DazzleTools/dazzlecmd#13`.

## [0.2.3] - 2026-04-07

### Added

- **Tag-only push detection in `pre-push` hook**: Tag pushes don't change code, so running the full pytest suite and syntax checks is wasted time. The hook now reads stdin ref info from git and exits early when every ref being pushed is a tag (`refs/tags/*`), printing `Tag-only push -- skipping validation`.

## [0.2.2] - 2026-04-04

### Added

- **`update-common.sh`**: subtree management script for consuming projects. Supports `pull` (default), `--check` (version status vs upstream), and `--push` (propagate local changes upstream).
- **`VERSION` file** (`0.2.2`): simple top-level version tracking. `update-common.sh --check` uses it to compare local vs upstream at a glance.
- **`docs/sync-versions.md`**: reference documentation for the version management system -- configuration, PEP 440 mapping, git hooks integration, and full flag reference.

### Fixed

- **`demo/build_demo.py` and `demo/demo_render.py` path resolution**: after moving into `demo/` subdirectory (v0.1.4-alpha), the scripts' `Path(__file__).resolve().parent.parent` pattern resolved to `scripts/` instead of the project root. Updated to `parent.parent.parent` and fixed the default VHS tape path from `scripts/vhs/` to `scripts/demo/vhs/`.

### Removed

- **`.github/workflows/ci.yml` and `release.yml`**: template leftovers that always failed because this repo isn't a pip-installable package.
- **`tests/test_version.py`**: template placeholder with literal `$PACKAGE_NAME` that never worked here. Test infrastructure (`conftest.py`, `tests/one-offs/`, `tests/output/`) retained for future use.

### Refs

- Refs #1 (consumer tracking)

## [0.1.4-alpha] - 2026-04-04

### Added

- **`git_tag_exists()` helper in `sync-versions.py`**: checks whether a given git tag exists in the repository.

### Fixed

- **`--check` CHANGELOG validation on new repos**: new projects without their first release would fail `--check` because the CHANGELOG compare link references a tag that doesn't exist yet. Now accepts the `releases/tag/...` link format (used for first releases with no prior tag to compare against), and when the tag doesn't exist yet reports informational `[--]` instead of error `[X]` -- avoiding the need for `--force` on every new project.

### Changed

- **Demo tooling reorganized into `demo/` subdirectory**: `build_demo.py`, `demo_render.py`, and `vhs/` moved into `demo/` to reduce clutter. Most projects don't use demo recording; keeping it in a single subdirectory makes the top level cleaner.

### Removed

- **`pyproject.toml.comfyui` and `pyproject.toml.pypi`**: redundant archetype templates that belong in `git-repokit-template`, not in common scripts.

## [0.1.3-alpha] - 2026-04-03

### Added

- **`[tool.repokit-common]` section in `pyproject.toml`**: explicit config with `version-source`, `changelog`, `repo-url`, `tag-prefix`, `tag-format`, and `private-patterns`.
- **Git hooks (via repokit-common)**: `pre-commit` version sync + private file protection, `post-commit` hash refresh, `pre-push` syntax and test checks.
- **`tag-format` config option in `sync-versions.py`**: `"pep440"` (default) produces `v0.1.3a1` style tags for PyPI compatibility; `"human"` produces `v0.1.3-alpha` style tags for projects using human-readable tags that match CHANGELOG headers. Unknown values warn and fall back to `pep440`.
- **`scripts/README.md` tag-format documentation**: format table with guidance on when to use each option.

### Fixed

- **`sync-versions.py to_tag()` PEP 440 hardcoding**: `to_tag()` ignored the project's chosen `tag-format` and always emitted PEP 440 style tags. This caused `--check` to reject valid human-readable CHANGELOG links as mismatches, and `update_changelog_links()` to silently rewrite those links into broken PEP 440 URLs. The corruption cascaded to subsequent releases. Fixed by honoring `tag-format` in all tag-producing code paths.
- **`pre-push` hook package detection**: the auto-detection logic only checked root-level directories for `__init__.py`, missing `src/` layout projects. Now also walks `src/*/` when a root-level package isn't found.
- **`pre-push` hook syntax check**: used a `py_compile` glob that failed when no `.py` files existed at the target path. Replaced with `compileall -q`, which handles empty directories gracefully.
- **`pre-push` hook test runner**: treated "no tests collected" as a pytest failure, blocking pushes to `main` on projects without tests. Now skips the test step when no `test_*.py` files exist.
- **Dynamic version import in downstream consumers**: `locked.py --version` replaced a hardcoded version string with a dynamic import from `_version.py` (`get_base_version`).
- **Stale embedded version metadata**: `locked/.wtf.json` was stuck at `0.1.1`; updated to `0.1.3`.

### Changed

- **Version**: `0.1.2-alpha` -> `0.1.3-alpha`.
- **`_version.py __version__` now includes git metadata**: branch, build count, date, and commit hash are appended via `sync-versions.py`.

### Refs

- Refs #3 (epic -- shared tooling integration)

### Design

- `2026-04-02__23-00-06__dev-workflow_sync-versions-tag-format-and-check-robustness.md`

## [0.2.1] - 2026-03-31

### Changed

- **README and TODO updated to use the git subtree workflow** instead of git submodule. Replaced submodule instructions with `git subtree add --prefix=scripts`, added a named remote recipe (`git remote add repokit-common`), and documented the pull/push cycle for bidirectional sync. Also noted that pre-existing files in `scripts/` must be moved out first, since `git subtree add` requires an empty prefix directory.

## [0.2.0] - 2026-03-31

### Changed

- **Scripts moved to repo root for submodule compatibility** (later superseded by subtree approach in v0.2.1). When added as a submodule at `scripts/repokit-common/`, having scripts inside a nested `scripts/` subdirectory caused `scripts/repokit-common/scripts/sync-versions.py` -- double nesting. Moving everything to the repo root produces the cleaner `scripts/repokit-common/sync-versions.py`. `install-hooks.sh` uses `$(dirname "$0")` so paths resolve correctly regardless of where the submodule is checked out.
- **`FUNDING.yml` expanded to the full format**; paths in README and TODO adjusted accordingly.

## [0.1.0] - 2026-03-31

### Added

- **Initial DazzleTools shared toolbox**, parameterized for reuse across projects.
- **Git hooks** (`hooks/`):
  - `pre-commit`: version sync, private content protection, large file blocking
  - `post-commit`: version hash refresh
  - `pre-push`: syntax check, pytest, debug statement detection (auto-detects package directory via `__init__.py`)
- **Version management**:
  - `sync-versions.py`: reads config from `pyproject.toml [tool.repokit-common]`
  - `update-version.sh`: legacy bash updater (deprecated in favor of `sync-versions.py`)
- **GitHub tools**:
  - `gh_issue_full.py`: full issue context viewer (timeline, cross-refs, sub-issues, comments)
  - `gh_sub_issues.py`: sub-issue relationship management
- **Claude Code session tools**:
  - `search_sesslog.py`: search JSONL session transcripts
  - `extract_tool_result.py`: extract tool results from sessions
- **CLI demo recording**: `build_demo.py`, `demo_render.py` (template/example), `vhs/` tape templates.
- **Utilities**: `install-hooks.sh` (auto-detects project name), `paths.sh`, `safe_move.sh`.
- **`TODO.md`**: post-setup checklist for consuming projects.
- **`README.md`**: usage instructions and configuration docs.

All project-specific hardcoding (`wtf-restarted`, `comfydbg`) was replaced with auto-detection or `$placeholder` variables. Project-level files (`.github/`, `CONTRIBUTING.md`, `.repokit.json`, `.vscode/`) were substituted with real values for `git-repokit-common`.

[Unreleased]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.8...HEAD
[0.4.8]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.7...v0.4.8
[0.4.7]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.6...v0.4.7
[0.4.6]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.5...v0.4.6
[0.4.5]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.4...v0.4.5
[0.4.4]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.3...v0.4.4
[0.4.3]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/DazzleTools/git-repokit-common/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/DazzleTools/git-repokit-common/compare/v0.3.6...v0.4.0
[0.3.6]: https://github.com/DazzleTools/git-repokit-common/compare/v0.3.5...v0.3.6
[0.3.5]: https://github.com/DazzleTools/git-repokit-common/compare/v0.3.4...v0.3.5
[0.3.4]: https://github.com/DazzleTools/git-repokit-common/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/DazzleTools/git-repokit-common/compare/764ea2b...v0.3.3
[0.3.2]: https://github.com/DazzleTools/git-repokit-common/compare/v0.3.1...764ea2b
[0.3.1]: https://github.com/DazzleTools/git-repokit-common/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.13...v0.3.0
[0.2.13]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.12...v0.2.13
[0.2.12]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.11...v0.2.12
[0.2.11]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.10...v0.2.11
[0.2.10]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.9...v0.2.10
[0.2.5]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.4...v0.2.5
[0.2.4]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/DazzleTools/git-repokit-common/compare/v0.1.4-alpha...v0.2.2
[0.1.4-alpha]: https://github.com/DazzleTools/git-repokit-common/compare/v0.1.3-alpha...v0.1.4-alpha
[0.1.3-alpha]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.1...v0.1.3-alpha
[0.2.1]: https://github.com/DazzleTools/git-repokit-common/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/DazzleTools/git-repokit-common/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/DazzleTools/git-repokit-common/releases/tag/v0.1.0
