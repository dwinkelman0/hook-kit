# hook-kit

Shared install machinery for [hk](https://github.com/jdx/hk) git hooks, vendored into projects as a git submodule.
A consuming project pins which hk release it wants in a slim per-project manifest; this repo owns everything that should not be duplicated across projects:

- `install-hk.sh` (+ sibling `hk-manifest.py`) — the installer: downloads the pinned release binary, sha256-verifies it, installs it under the project's `vendor/hk/bin`, and wires hk's per-repo git hooks.
- `hk-versions.toml` — the shared release asset catalogue: which tarball and sha256 digest each hk version has per platform, plus the release repo.
- `pkl/shared.pkl` — the shared hk steps library: generic cross-project gates (rustfmt, canonical JSON, JSONC/YAML validation, pkl formatting, TOML lint/format via taplo, Python formatting/linting via ruff, shell linting via shellcheck and formatting via shfmt, Markdown trailing-whitespace trim, JS/TS formatting via prettier) that a project's `hk.pkl` amends.
- `vendor/hk/manifest.toml` — this repo's own manifest, doubling as the canonical consumer example to copy.
- `skills/adding-hooks/SKILL.md` — agent skill: basic usage + best practices.
- `hk.pkl` + `src/md/md-format.py` — this repo's own hk config and Markdown sentence-per-line gate (per ~/.config/opencode/AGENTS.md).

## Consuming this repo

Add it as a submodule at `vendor/hook-kit` and pin it by tag or commit — the superproject records the pin as the submodule gitlink, so pin bumps are deliberate commits in each consuming project:

```bash
git submodule add <hook-kit-url> vendor/hook-kit
```

A relative URL (`../hook-kit`) resolves against the superproject's `origin` remote and stays portable across machines.
If you add the submodule with a local absolute path (`git submodule add /Users/you/Code/hook-kit vendor/hook-kit`), update the URL in `.gitmodules` to the real remote once one exists — otherwise fresh clones cannot fetch the submodule.

## Bootstrap for a new project

1. `git submodule add <url> vendor/hook-kit`
2. Put the submodule on `main` tracking its upstream (submodule add often leaves a detached HEAD): `git -C vendor/hook-kit checkout main && git -C vendor/hook-kit branch --set-upstream-to=origin/main main` (`git -C vendor/hook-kit status -sb` should show `## main...origin/main`.)
3. Copy hook-kit's own manifest (the canonical example): `cp vendor/hook-kit/vendor/hk/manifest.toml vendor/hk/manifest.toml` and set `version` (required).
   Keep `vendor/hk/manifest.toml` tracked; gitignore the install dir (`/vendor/hk/bin/`).
4. Write the project's `hk.pkl` as an amendment of the shared steps library: `amends "./vendor/hook-kit/pkl/shared.pkl"` — this inherits the shared rustfmt and JSON gates; add project-specific gates in a `steps { ... }` mapping.
   (If the import does not work in your setup, copy the steps from `pkl/shared.pkl` — it stays the canonical source — and note the copy.)
5. Run `vendor/hook-kit/install-hk.sh` from the repo root (any subdirectory of the project works too).
6. Verify: `vendor/hook-kit/install-hk.sh --check` prints `OK`, `vendor/hk/bin/hk validate` passes, and `git config --local --get hook.hk-pre-commit.command` is set.
   If global hk hooks exist they shadow the repo install — remedy: `hk uninstall --global` or re-run the installer with `--force-local`.
7. (OpenCode only) Make the agent skill available: add `"skills": ["./vendor/hook-kit/skills"]` to the project's `opencode.json(c)`, or symlink it into `.opencode/skills/` — see [Skills](#skills).

## Manifest merge semantics

The installer merges the slim project manifest over the shared catalogue:

| Field | Source | Default |
|---|---|---|
| `version` | project manifest | (required, no default) |
| `[install] dir` | project manifest | `vendor/hk/bin` (repo-root-relative) |
| `[hooks] scope` | project manifest | `local` (only supported value) |
| `[tools]` | project manifest | none |
| `repo` | `hk-versions.toml` | — |
| asset `file`, `sha256` | `hk-versions.toml` `[versions."<v>".assets.<platform>]` | — |

A `[assets.<platform>]` table in the PROJECT manifest overrides the shared asset **field by field**: set `file`, `sha256`, or both; omitted fields fall back to `hk-versions.toml`.
Missing manifest, missing defaults file, a manifest without `version`, a version absent from `hk-versions.toml`, or a version without an asset for the current platform are all hard errors that name the file and the missing key.
`[tools]` declares the external binaries hk steps shell out to, with the table key as the binary name expected on PATH.
Each entry may set `min_version` (a dotted-numeric floor) and `hint` (install guidance printed on failure).
`install-hk.sh --check` verifies presence and `min_version` and prints the hint for missing or outdated tools.
The installer installs nothing but hk itself, so `[tools]` is verification only.

## Modes

`install-hk.sh` supports: (no flags) install; `--force` redownload; `--force-local` install repo hooks even when global hk hooks exist; `--check` verify-only — prints `OK`, and warns without failing when the hook-kit checkout providing the script is detached, off `main`, or behind `origin/main`; `--uninstall` remove hk hooks and `vendor/hk/bin` (keeps `vendor/hk/manifest.toml`, `hk.pkl`, and the submodule).
`--manifest PATH` and `--defaults PATH` override the file locations (relative paths resolve against the project root).

## Keeping consumers in sync

The submodule's `origin` is the canonical hook-kit checkout — today a local clone (e.g. `~/Code/hook-kit`); when hook-kit gets a GitHub remote, point the submodule's origin at it and clones follow the new URL.

- Adopt shared updates: `git -C vendor/hook-kit pull --ff-only` (on `main`), then commit the updated submodule pin in the superproject as a deliberate, separate commit.
- Publish shared changes made from inside a consumer: work on `main` inside `vendor/hook-kit`, then `git -C vendor/hook-kit push`.
  Pushing to a non-bare checkout is refused by default — either make the change directly in the canonical clone and pull it into consumers, or configure the canonical clone with `git config receive.denyCurrentBranch updateInstead`.
- Release flow: implement and test in hook-kit first, commit, tag a new version, then bump each consumer's submodule pin to the tag and re-run `vendor/hook-kit/install-hk.sh --check`.

## Skills

`skills/adding-hooks/SKILL.md` is an Agent Skills–format skill (YAML frontmatter + markdown body) covering both **basic usage** — first-time setup, day-to-day hook runs (`hk run pre-commit`, `hk check`, `hk fix`, `hk validate`, `hk check --plan` / `--all`), updating hk and hook-kit, and troubleshooting — and **best practices** (the default-to-shared rule, hook placement, thresholds, adoption workflow, anti-patterns).

OpenCode picks it up three ways:

- In a hook-kit checkout, OpenCode auto-discovers it: `.opencode/skills/adding-hooks` is a symlink to the canonical `skills/adding-hooks` (OpenCode auto-searches `.opencode/skills/`, walking up from the working directory).
- In a consuming project vendored at `vendor/hook-kit`, either register the shared skills directory in the project's `opencode.json(c)`: `"skills": ["./vendor/hook-kit/skills"]` (relative to OpenCode's working directory), or symlink it into the project's `.opencode/skills/`: `mkdir -p .opencode/skills`, then `ln -s ../../vendor/hook-kit/skills/adding-hooks .opencode/skills/adding-hooks`.
- Or symlink it globally: `ln -s ~/Code/hook-kit/skills/adding-hooks ~/.config/opencode/skills/adding-hooks`.

## Platform and disk notes

- Supported platforms: `darwin-aarch64`, `linux-x86_64-musl`, `linux-aarch64-musl`. hk publishes no `darwin-x86_64` asset — Intel Macs are not supported by the catalogue.
- Only the ~17 MiB `hk` binary is fetched (a single tarball member); no source clone, no cargo build.
  The install dir (`vendor/hk/bin`) is a gitignored artifact; everything tracked stays small.
