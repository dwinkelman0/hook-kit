---
name: adding-hooks
description: Use when working with hk or hook-kit in any project that vendors hook-kit at vendor/hook-kit — installing hk, running or bypassing hooks, updating hk or the hook-kit submodule, or adding/modifying hook steps, lint/format gates, and thresholds. Covers basic usage (first-time setup, day-to-day, updating), troubleshooting, and best practices including the default-to-shared rule.
---

# hk hooks via hook-kit

hook-kit is vendored at `vendor/hook-kit` (git submodule) and provides: `install-hk.sh` (installs the pinned hk binary and repo hooks), `hk-versions.toml` (shared release asset catalogue), `pkl/shared.pkl` (shared hk steps: rustfmt, canonical JSON, pkl formatting, TOML via taplo, Python via ruff, shell linting via shellcheck), and this skill.
Each project pins its hk version in `vendor/hk/manifest.toml` (tracked) and defines project gates in `hk.pkl`; the installed binary is a gitignored artifact at `vendor/hk/bin/`.

## 1. BASIC USAGE — first-time setup in a new project

1. `git submodule add <hook-kit-url> vendor/hook-kit` (a relative URL like `../hook-kit` resolves against the superproject's `origin`; a local absolute path works today but update `.gitmodules` once a real remote exists).
2. Put the submodule on `main` tracking its upstream — submodule add often leaves a detached HEAD: `git -C vendor/hook-kit checkout main && git -C vendor/hook-kit branch --set-upstream-to=origin/main main`.
   Verify: `git -C vendor/hook-kit status -sb` shows `## main...origin/main`.
   The superproject pins the exact commit via the submodule gitlink; commit pin bumps deliberately.
3. `cp vendor/hook-kit/vendor/hk/manifest.toml vendor/hk/manifest.toml` and set `version` (required) — hook-kit's own manifest doubles as the canonical example to copy.
   Keep the manifest tracked; gitignore `/vendor/hk/bin/`.
4. Start the project's `hk.pkl` from the shared steps library: `amends "./vendor/hook-kit/pkl/shared.pkl"` — this inherits the shared rustfmt, JSON, pkl, taplo (TOML), ruff (Python), and shellcheck (shell) gates; add project-specific gates in a `steps { ... }` mapping.
5. Run `vendor/hook-kit/install-hk.sh` from the repo root (any subdirectory of the project works too).
6. Verify: `vendor/hook-kit/install-hk.sh --check` prints `OK`; `vendor/hk/bin/hk validate` passes; `git config --local --get hook.hk-pre-commit.command` is set.
   If global hk hooks exist they shadow the repo install — remedy: `hk uninstall --global` or re-run the installer with `--force-local`.

## 2. BASIC USAGE — day-to-day

- Stage files, then run the gate manually: `./vendor/hk/bin/hk run pre-commit` (fixes staged files, re-stages the result, and stashes unstaged work while running).
  Config-based hooks (git ≥ 2.54 `hook.*.command`) have no `.git/hooks/pre-commit` file to execute — always go through `hk run pre-commit` or a real `git commit`.
- `./vendor/hk/bin/hk check` — run all checks against changed/staged files.
- `./vendor/hk/bin/hk fix` — apply fixes.
- `./vendor/hk/bin/hk check --all` — include all files, not just changed ones.
- `./vendor/hk/bin/hk validate` — validate hk.pkl itself.
- `./vendor/hk/bin/hk check --plan` — show which steps would run, no changes.
- Bypass for a single commit: `HK=0 git commit` (hk's own env escape, same effect as `--no-verify` but explicit about who owns the gate).

## 3. BASIC USAGE — updating

- Adopt shared updates: `git -C vendor/hook-kit pull --ff-only` (on `main`), then commit the updated submodule pin in the superproject as a deliberate, separate commit.
- Publish shared changes made from inside a consumer: work on `main` inside `vendor/hook-kit`, then `git -C vendor/hook-kit push`.
  Pushing to a non-bare checkout is refused by default — either make the change directly in the canonical hook-kit clone and pull it into consumers, or configure the canonical clone with `git config receive.denyCurrentBranch updateInstead`.
- Installer modes: `--force` redownloads the pinned release even if the installed version matches; `--check` verifies without changes (and warns, without failing, if the hook-kit submodule is detached, off `main`, or behind `origin/main`).
- Bump hk: add a `[versions."<new>"]` entry (all three platforms) to `hk-versions.toml` with digests from the GitHub release API (`assets[].digest`), bump `version` in the project's `vendor/hk/manifest.toml`, re-run `vendor/hook-kit/install-hk.sh --force`, then `--check`.

## 4. Troubleshooting (short)

- Step fails with "command not found" (rustfmt, python3, taplo, ruff, shellcheck, shasum): hk installs no tools itself — install the prerequisites (rustfmt via rustup, python3 ≥ 3.11 for the installer's tomllib parsing, taplo via `brew install taplo`, ruff via `brew install ruff`, shellcheck via `brew install shellcheck`).
  Step tools are declared in the manifest's `[tools]` table.
  `./install-hk.sh --check` (`vendor/hook-kit/install-hk.sh` in consumers) lists missing or outdated ones with install hints.
- A different `hk` earlier on PATH wins over the vendored binary: hk hooks invoke `hk` from PATH with the vendored directory only as fallback — remove the other copy or adjust PATH.
- `--check` warns "detached-HEAD": the submodule was left detached; run the checkout + upstream-tracking commands from section 1, step 2.
- Invalid JSON blocks commit by design (the shared json step) — fix with `./vendor/hk/bin/hk fix`, or `python3 -m json.tool f.json > tmp && cat tmp > f.json`.
- `--uninstall` removes hk hooks and `vendor/hk/bin`; it keeps `vendor/hk/manifest.toml`, `hk.pkl`, and the `vendor/hook-kit` submodule.

## 5. BEST PRACTICES

**DEFAULT TO SHARED.**
New hooks, steps, and thresholds belong in hook-kit (the shared steps library `pkl/shared.pkl`, the defaults catalogue `hk-versions.toml`, or the installer) unless they are genuinely project-specific.
Project-specific only when: the tool/filetypes/globs exist only in that project; secrets or machine-local env are involved; performance constraints are unique to that repo; or upstreaming would force wrong defaults on others.
When in doubt, share.

Where things live:

- a generic step (works for any repo with those filetypes) → `pkl/shared.pkl`
- hk release assets / installer behaviour → `hk-versions.toml` + `install-hk.sh`
- per-project version pin, install dir, hook scope → `vendor/hk/manifest.toml`
- per-project asset overrides → `[assets.<platform>]` in the project manifest
- project-only gates → the project's `hk.pkl`

Decision checklist for a new gate: Is it generic across projects?
→ shared library.
Only this repo's files?
→ project hk.pkl.
Is it an hk release / install concern?
→ hook-kit installer or catalogue.
Is it a threshold?
→ env/tool-config, not code.

Hook placement: pre-commit = cheap, staged-only checks (formatting, large-file guards, comment scans). pre-push = whole-repo or expensive checks (clippy complexity, duplication detection). commit-msg = message rules.
Use `profiles = ["slow"]` for opt-in heavy checks.
Metric gates: check-only steps plus `--update-baseline` ratchets, with a `diagnostic_format` hk can parse (rustc/gcc/SARIF; custom scripts print gcc-style `file:line:col: message` lines).

Thresholds: put them in env or tool config (e.g. `clippy.toml`, `rustfmt.toml`, `RUSTFLAGS`), never hardcoded inside a copied step.
If a shared default is wrong for one project, override via the project manifest `[assets]` or an hk.pkl amend — and upstream the fix to hook-kit when it is generally right.

Adoption workflow: implement in hook-kit first; test in hook-kit's context and at least one consumer; commit and tag a new version; bump submodule pins in consumers with a deliberate commit per project; re-run `vendor/hook-kit/install-hk.sh --check` in each.

Anti-patterns: copying steps between projects (they drift); project-only hooks for generic tools; fix-steps that do semantic rewriting (format, don't transform meaning); blanket `--all` on pre-commit (slow, touches unstaged work).
