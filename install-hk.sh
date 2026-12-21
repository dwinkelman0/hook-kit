#!/usr/bin/env bash
# Shared installer for the hk git-hooks agent, vendored into projects via the
# hook-kit submodule. Downloads the release binary pinned by the project
# manifest into the project's vendor dir and sets up hk's per-repo git hooks
# (replacing the legacy scripts/hooks/pre-commit symlink).
#
# The project manifest (default <project-root>/vendor/hk/manifest.toml)
# provides the pinned version and local settings; the release asset catalogue
# (tarball file name + sha256 digest per platform) comes from the shared
# defaults (default <script-dir>/hk-versions.toml). A per-platform
# [assets.<platform>] entry in the project manifest overrides the shared
# catalogue field-by-field (file and/or sha256).
#
# Usage: install-hk.sh [--manifest PATH] [--defaults PATH] [--force] [--force-local] [--check] [--uninstall]
#
#   (no flags)      download the pinned release if needed, then install hooks
#   --manifest PATH project manifest (default: <project-root>/vendor/hk/manifest.toml)
#   --defaults PATH shared asset catalogue (default: <script-dir>/hk-versions.toml)
#   --force         redownload the release even if the installed version matches
#   --force-local   install per-repo hooks even when global hk hooks exist
#   --check         verify only: no downloads, no changes; prints OK on success
#                   (also verifies the external tools declared in [tools])
#   --uninstall     remove hk hooks and the vendored bin dir (manifest.toml and hk.pkl stay)
#
# Relative --manifest/--defaults paths resolve against the project root.

set -euo pipefail

log()  { printf '\033[1;34mLOG\033[0m %s\n' "$*" >&2; }
warn() { printf '\033[1;33mWARN\033[0m %s\n' "$*" >&2; }
err()  { printf '\033[1;31mERR\033[0m %s\n' "$*" >&2; }

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  err "not inside a git repository; run from the repo or any of its subdirectories"
  exit 1
}
# Resolve this script's own directory from the caller's cwd before changing it,
# so relative invocations from a subdirectory keep working.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"
if [[ "$SCRIPT_DIR" == "$REPO_ROOT"/* ]]; then
  SCRIPT_DISPLAY="${SCRIPT_DIR#"$REPO_ROOT/"}/install-hk.sh"
else
  SCRIPT_DISPLAY="$SCRIPT_DIR/install-hk.sh"
fi

usage() {
  printf 'usage: %s [--manifest PATH] [--defaults PATH] [--force] [--force-local] [--check] [--uninstall]\n' "$SCRIPT_DISPLAY" >&2
}

MANIFEST_ARG=""
DEFAULTS_ARG=""
MODE="install"
FORCE_DOWNLOAD=0
FORCE_LOCAL=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --manifest|--defaults)
      [[ $# -ge 2 ]] || { err "$1 requires a path argument"; usage; exit 2; }
      if [[ "$1" == "--manifest" ]]; then MANIFEST_ARG="$2"; else DEFAULTS_ARG="$2"; fi
      shift
      ;;
    --force) FORCE_DOWNLOAD=1 ;;
    --force-local) FORCE_LOCAL=1 ;;
    --check) MODE="check" ;;
    --uninstall) MODE="uninstall" ;;
    -h|--help) usage; exit 0 ;;
    *) err "unknown flag: $1"; usage; exit 2 ;;
  esac
  shift
done
if [[ "$MODE" != "install" && ( $FORCE_DOWNLOAD -eq 1 || $FORCE_LOCAL -eq 1 ) ]]; then
  err "--force and --force-local only apply to the default install mode"
  exit 2
fi

MANIFEST="${MANIFEST_ARG:-vendor/hk/manifest.toml}"
DEFAULTS="${DEFAULTS_ARG:-$SCRIPT_DIR/hk-versions.toml}"
[[ "$MANIFEST" == /* ]] || MANIFEST="$REPO_ROOT/$MANIFEST"
[[ "$DEFAULTS" == /* ]] || DEFAULTS="$REPO_ROOT/$DEFAULTS"

# --- platform selection and manifest/defaults merge ------------------------------

OS="$(uname -s)"
ARCH="$(uname -m)"
case "${OS}-${ARCH}" in
  Darwin-arm64) PLATFORM_KEY="darwin-aarch64" ;;
  Linux-x86_64) PLATFORM_KEY="linux-x86_64-musl" ;;
  Linux-aarch64) PLATFORM_KEY="linux-aarch64-musl" ;;
  *)
    err "unsupported platform: ${OS}-${ARCH}"
    err "the asset catalogue defines assets only for: darwin-aarch64, linux-x86_64-musl, linux-aarch64-musl (there is no asset for e.g. darwin-x86_64)"
    exit 1
    ;;
esac

MANIFEST_DATA="$(python3 - "$MANIFEST" "$DEFAULTS" "$PLATFORM_KEY" <<'PY'
import sys

if sys.version_info < (3, 11):
    sys.stderr.write(
        "install-hk.sh: python3 >= 3.11 is required to parse the manifest and "
        "the asset catalogue (needs tomllib); found %d.%d\n"
        % (sys.version_info[0], sys.version_info[1])
    )
    sys.exit(2)

import tomllib

manifest_path, defaults_path, platform_key = sys.argv[1], sys.argv[2], sys.argv[3]


def load_toml(path, label):
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except OSError as exc:
        sys.stderr.write("install-hk.sh: cannot read %s: %s: %s\n" % (label, path, exc))
        sys.exit(2)
    except tomllib.TOMLDecodeError as exc:
        sys.stderr.write("install-hk.sh: invalid TOML in %s: %s: %s\n" % (label, path, exc))
        sys.exit(2)


def require(mapping, key, label):
    try:
        return mapping[key]
    except (KeyError, TypeError):
        sys.stderr.write("install-hk.sh: %s is missing required key: %s\n" % (label, key))
        sys.exit(2)


manifest = load_toml(manifest_path, "project manifest")
defaults = load_toml(defaults_path, "asset catalogue (defaults)")

version = str(require(manifest, "version", "project manifest %s" % manifest_path))
repo = str(require(defaults, "repo", "asset catalogue %s" % defaults_path))

release = defaults.get("versions", {}).get(version)
if release is None:
    sys.stderr.write(
        'install-hk.sh: asset catalogue %s has no [versions."%s"] entry; '
        "add one there (see its header comment) or pin a version it defines\n"
        % (defaults_path, version)
    )
    sys.exit(2)

default_asset = release.get("assets", {}).get(platform_key)
if default_asset is None:
    sys.stderr.write(
        'install-hk.sh: asset catalogue %s has no [versions."%s".assets.%s] entry '
        "(supported platforms: darwin-aarch64, linux-x86_64-musl, linux-aarch64-musl)\n"
        % (defaults_path, version, platform_key)
    )
    sys.exit(2)

override = manifest.get("assets", {}).get(platform_key, {})
if not isinstance(override, dict):
    sys.stderr.write(
        "install-hk.sh: project manifest %s: [assets.%s] must be a table\n"
        % (manifest_path, platform_key)
    )
    sys.exit(2)

# A per-platform [assets.<platform>] entry in the project manifest overrides
# the shared catalogue field-by-field: file and/or sha256; omitted fields fall
# back to the shared default.
asset = dict(default_asset)
for field in ("file", "sha256"):
    if field in override:
        asset[field] = override[field]

asset_label = "asset for %s (catalogue %s + overrides in manifest %s)" % (
    platform_key,
    defaults_path,
    manifest_path,
)
fields = [
    version,
    repo,
    str(manifest.get("install", {}).get("dir", "vendor/hk/bin")),
    str(manifest.get("hooks", {}).get("scope", "local")),
    str(require(asset, "file", asset_label)),
    str(require(asset, "sha256", asset_label)),
]

sys.stdout.write("\t".join(fields))
PY
)" || exit 1
IFS=$'\t' read -r HK_VERSION HK_REPO HK_DIR HK_SCOPE HK_FILE HK_SHA256 <<<"$MANIFEST_DATA"

if [[ ! "$HK_SHA256" =~ ^[0-9a-f]{64}$ ]]; then
  err "resolved sha256 for $PLATFORM_KEY is not a 64-character hex digest: $HK_SHA256"
  err "(resolved from asset catalogue $DEFAULTS and manifest $MANIFEST)"
  exit 1
fi
case "$HK_DIR" in
  ""|/*|*..*) err "manifest install dir must be a safe relative path, got: '$HK_DIR'"; exit 1 ;;
esac
if [[ "$HK_SCOPE" != "local" ]]; then
  err "this installer only supports [hooks] scope \"local\", got: \"$HK_SCOPE\""
  exit 1
fi

BIN_DIR="$REPO_ROOT/$HK_DIR"
HK_BIN="$BIN_DIR/hk"

# --- helpers -------------------------------------------------------------------

get_installed_version() {
  "$HK_BIN" --version 2>/dev/null || true
}

is_current() {
  [[ -x "$HK_BIN" ]] && get_installed_version | grep -qF "$HK_VERSION"
}

git_supports_hook_config() {
  local major minor
  read -r major minor < <(git --version | sed -E 's/^git version ([0-9]+)\.([0-9]+).*/\1 \2/')
  [[ "$major" =~ ^[0-9]+$ && "$minor" =~ ^[0-9]+$ ]] || return 1
  (( major > 2 || (major == 2 && minor >= 54) ))
}

hooks_installed() {
  if git_supports_hook_config; then
    [[ -n "$(git config --local --get hook.hk-pre-commit.command 2>/dev/null || true)" ]]
  else
    [[ -e "$(git rev-parse --git-path hooks)/pre-commit" ]]
  fi
}

# Dotted-numeric version compare: succeeds iff $1 >= $2, segment by segment
# with missing segments treated as 0 (no sort -V, no GNU-isms).
version_ge() {
  local IFS=.
  local -a av bv
  local i n a b
  read -ra av <<<"$1"
  read -ra bv <<<"$2"
  n=${#av[@]}
  if (( ${#bv[@]} > n )); then
    n=${#bv[@]}
  fi
  for ((i = 0; i < n; i++)); do
    a=$((10#${av[i]:-0}))
    b=$((10#${bv[i]:-0}))
    if (( a > b )); then
      return 0
    fi
    if (( a < b )); then
      return 1
    fi
  done
  return 0
}

# Emit the manifest's [tools] entries as TAB-separated
# name<TAB>min_version<TAB>hint lines; prints nothing when [tools] is absent.
# Malformed entries are a hard error (message on stderr, exit 2).
declared_tools() {
  python3 - "$MANIFEST" <<'PY'
import re
import sys

if sys.version_info < (3, 11):
    sys.stderr.write(
        "install-hk.sh: python3 >= 3.11 is required to parse the manifest "
        "(needs tomllib); found %d.%d\n"
        % (sys.version_info[0], sys.version_info[1])
    )
    sys.exit(2)

import tomllib

manifest_path = sys.argv[1]


def fail(message):
    sys.stderr.write("install-hk.sh: %s\n" % message)
    sys.exit(2)


def clean(value):
    return re.sub(r"[\t\r\n]+", " ", value)


try:
    with open(manifest_path, "rb") as fh:
        manifest = tomllib.load(fh)
except OSError as exc:
    fail("cannot read project manifest %s: %s" % (manifest_path, exc))
except tomllib.TOMLDecodeError as exc:
    fail("invalid TOML in project manifest %s: %s" % (manifest_path, exc))

tools = manifest.get("tools")
if tools is None:
    sys.exit(0)
if not isinstance(tools, dict):
    fail("project manifest %s: [tools] must be a table of tool entries" % manifest_path)

for name in sorted(tools):
    if not re.fullmatch(r"\S+", name):
        fail(
            "project manifest %s: [tools] entry name %r is not a binary name"
            % (manifest_path, name)
        )
    entry = tools[name]
    if not isinstance(entry, dict):
        fail(
            "project manifest %s: [tools] entry '%s' must be a table "
            "(e.g. %s = { hint = \"...\" }), got %s"
            % (manifest_path, name, name, type(entry).__name__)
        )
    unknown = sorted(set(entry) - {"min_version", "hint"})
    if unknown:
        fail(
            "project manifest %s: [tools] entry '%s' has unknown key(s) %s "
            "(allowed: hint, min_version)"
            % (manifest_path, name, ", ".join(unknown))
        )
    min_version = entry.get("min_version", "")
    hint = entry.get("hint", "")
    for key, value in (("min_version", min_version), ("hint", hint)):
        if not isinstance(value, str):
            fail(
                "project manifest %s: [tools] entry '%s': '%s' must be a string, got %s"
                % (manifest_path, name, key, type(value).__name__)
            )
    if min_version and not re.fullmatch(r"[0-9]+(\.[0-9]+)*", min_version):
        fail(
            "project manifest %s: [tools] entry '%s': 'min_version' must be a "
            "dotted-numeric string (e.g. \"3.11\"), got %r" % (manifest_path, name, min_version)
        )
    sys.stdout.write("%s\t%s\t%s\n" % (clean(name), clean(min_version), clean(hint)))
PY
}

# Non-failing notice when the hook-kit checkout providing this script is a
# submodule working tree that is detached, off main, or behind its upstream.
warn_if_kit_checkout_lagging() {
  git -C "$SCRIPT_DIR" rev-parse --git-dir >/dev/null 2>&1 || return 0
  local branch behind
  branch="$(git -C "$SCRIPT_DIR" symbolic-ref -q --short HEAD 2>/dev/null || true)"
  if [[ -z "$branch" ]]; then
    warn "hook-kit checkout at $SCRIPT_DIR is in detached-HEAD state"
    warn "remedy: git -C $SCRIPT_DIR checkout main && git -C $SCRIPT_DIR branch --set-upstream-to=origin/main main"
    return 0
  fi
  if [[ "$branch" != "main" ]]; then
    warn "hook-kit checkout at $SCRIPT_DIR is on branch '$branch', not 'main'"
    warn "remedy: git -C $SCRIPT_DIR checkout main"
    return 0
  fi
  behind="$(git -C "$SCRIPT_DIR" rev-list --count HEAD..origin/main 2>/dev/null || true)"
  if [[ -n "$behind" && "$behind" != "0" ]]; then
    warn "hook-kit checkout at $SCRIPT_DIR is $behind commit(s) behind origin/main"
    warn "remedy: git -C $SCRIPT_DIR pull --ff-only, then commit the new submodule pin in the superproject"
  fi
}

# --- download and install the pinned binary ------------------------------------

download_bin() {
  local tmpdir tgz url actual staging
  if ! command -v curl >/dev/null 2>&1; then
    err "curl is required to download the hk release"
    exit 1
  fi
  # The tarball lives outside the repo and is removed on any exit path.
  tmpdir="$(mktemp -d "${TMPDIR:-/tmp}/hk-install.XXXXXX")"
  trap 'rm -rf "$tmpdir"' EXIT
  tgz="$tmpdir/hk.tar.gz"
  url="https://github.com/${HK_REPO}/releases/download/v${HK_VERSION}/${HK_FILE}"
  log "downloading $url"
  if ! curl --fail --location --retry 3 --output "$tgz" "$url"; then
    err "download failed: $url"
    exit 1
  fi

  if command -v shasum >/dev/null 2>&1; then
    actual="$(shasum -a 256 "$tgz" | cut -d' ' -f1)"
  elif command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "$tgz" | cut -d' ' -f1)"
  else
    err "no sha256 tool found (need shasum or sha256sum)"
    exit 1
  fi
  if [[ "$actual" != "$HK_SHA256" ]]; then
    err "checksum mismatch for $HK_FILE (platform $PLATFORM_KEY)"
    err "expected $HK_SHA256"
    err "got      $actual"
    exit 1
  fi
  log "sha256 verified: $HK_SHA256"

  # Extract only the hk binary member; the rest of the tarball is discarded.
  tar -xzf "$tgz" -C "$tmpdir" hk

  mkdir -p "$BIN_DIR"
  staging="$BIN_DIR/.hk.download.$$"
  install -m 0755 "$tmpdir/hk" "$staging"
  mv -f "$staging" "$HK_BIN"

  rm -rf "$tmpdir"
  trap - EXIT
}

# --- git hook setup --------------------------------------------------------------

setup_hooks() {
  if [[ ! -f "$REPO_ROOT/hk.pkl" ]]; then
    err "hk.pkl is required at $REPO_ROOT/hk.pkl but was not found;"
    err "hk hooks have nothing to run without it, so nothing was installed"
    exit 1
  fi

  if ! "$HK_BIN" validate; then
    err "hk validate failed; fix hk.pkl before installing hooks"
    exit 1
  fi

  if [[ "$FORCE_LOCAL" -eq 0 ]] && [[ -n "$(git config --global --get-regexp '^hook\.hk-' 2>/dev/null || true)" ]]; then
    warn "global hk hooks are configured (git config --global --get-regexp '^hook.hk-'):"
    git config --global --get-regexp '^hook\.hk-' >&2 || true
    warn "hk would skip installing hooks for this repository because a global"
    warn "installation is already the single source of truth (hooks would run twice)"
    warn "remedy: run 'hk uninstall --global', or re-run this script with --force-local"
    exit 1
  fi

  local hooks_dir pre_commit target
  hooks_dir="$(git rev-parse --git-path hooks)"
  pre_commit="$hooks_dir/pre-commit"
  if [[ -L "$pre_commit" || -e "$pre_commit" ]]; then
    if [[ -L "$pre_commit" ]]; then
      target="$(readlink "$pre_commit")"
      if [[ "$target" == *"scripts/hooks/pre-commit" ]]; then
        rm "$pre_commit"
        log "removed legacy pre-commit symlink -> $target (the target file is untouched)"
      elif grep -q hk "$pre_commit" 2>/dev/null; then
        log "existing pre-commit symlink looks like an hk hook; leaving it for hk install"
      else
        err "$pre_commit is a symlink to $target, which is not the legacy project hook"
        err "remove it manually, then re-run $SCRIPT_DISPLAY"
        exit 1
      fi
    elif grep -q hk "$pre_commit" 2>/dev/null; then
      log "existing pre-commit hook looks like an hk shim; leaving it for hk install"
    else
      err "$pre_commit exists and is not an hk hook; refusing to replace it"
      err "remove it manually (or port its behavior into hk.pkl), then re-run $SCRIPT_DISPLAY"
      exit 1
    fi
  fi

  local path_hk
  path_hk="$(command -v hk || true)"
  if [[ -n "$path_hk" && ! "$path_hk" -ef "$HK_BIN" ]]; then
    warn "a different hk is first on PATH: $path_hk (vendored binary: $HK_BIN)"
    warn "hk hooks invoke 'hk' from PATH with the vendored directory only as a"
    warn "fallback, so the PATH copy wins; remove it or adjust PATH if unintended"
  fi

  if [[ "$FORCE_LOCAL" -eq 1 ]]; then
    "$HK_BIN" install --force-local
  else
    "$HK_BIN" install
  fi

  if ! hooks_installed; then
    err "hk did not leave a pre-commit hook behind; installation failed"
    exit 1
  fi
}

print_summary() {
  printf 'hk %s\n' "$HK_VERSION"
  printf 'binary: %s\n' "$HK_BIN"
  if git_supports_hook_config; then
    printf 'hooks: %s via git config hook.hk-pre-commit.command\n' "$HK_SCOPE"
  else
    printf 'hooks: %s via a .git/hooks/ shim\n' "$HK_SCOPE"
  fi
  printf 'verify: %s --check\n' "$SCRIPT_DISPLAY"
  printf 'uninstall: %s --uninstall\n' "$SCRIPT_DISPLAY"
}

# --- modes ------------------------------------------------------------------------

run_check() {
  local failed=0
  if ! is_current; then
    err "vendored hk binary missing or not at manifest version $HK_VERSION: $HK_BIN"
    failed=1
  fi
  if ! "$HK_BIN" validate >/dev/null 2>&1; then
    err "hk validate failed (is hk.pkl broken?)"
    failed=1
  fi
  if ! hooks_installed; then
    err "hk pre-commit hook is not installed for this repository"
    failed=1
  fi

  # Verify external tools declared in the manifest's [tools] table (absent
  # table is a no-op). This installer installs nothing but hk itself, so a
  # failure here only names the missing/outdated tool and its hint.
  local tools_data="" tools_line rest tool min_version hint version_output found
  if ! tools_data="$(declared_tools)"; then
    err "invalid [tools] declaration in manifest $MANIFEST (see message above)"
    failed=1
  elif [[ -n "$tools_data" ]]; then
    # Split on TAB by parameter expansion, not IFS read: TAB is IFS
    # whitespace, so an IFS read would collapse empty fields (e.g. an
    # absent min_version) and shift the hint into the wrong variable.
    while IFS= read -r tools_line; do
      [[ -n "$tools_line" ]] || continue
      tool="${tools_line%%$'\t'*}"
      rest="${tools_line#*$'\t'}"
      min_version="${rest%%$'\t'*}"
      hint="${rest#*$'\t'}"
      if ! command -v "$tool" >/dev/null 2>&1; then
        if [[ -n "$hint" ]]; then
          err "required tool '$tool' not found on PATH: $hint"
        else
          err "required tool '$tool' not found on PATH: install $tool"
        fi
        failed=1
        continue
      fi
      if [[ -n "$min_version" ]]; then
        version_output="$("$tool" --version 2>/dev/null | head -n 1 || true)"
        found=""
        if [[ "$version_output" =~ ([0-9]+(\.[0-9]+)+) ]]; then
          found="${BASH_REMATCH[1]}"
        fi
        if [[ -z "$found" ]]; then
          warn "could not determine version of '$tool' (required >= $min_version) from its --version output; skipping the version check"
        elif ! version_ge "$found" "$min_version"; then
          if [[ -n "$hint" ]]; then
            err "required tool '$tool' version $found is below required >= $min_version: $hint"
          else
            err "required tool '$tool' version $found is below required >= $min_version"
          fi
          failed=1
        fi
      fi
    done <<<"$tools_data"
  fi

  warn_if_kit_checkout_lagging
  if [[ "$failed" -ne 0 ]]; then
    exit 1
  fi
  printf 'OK: hk %s at %s, %s hooks installed\n' "$HK_VERSION" "$HK_BIN" "$HK_SCOPE"
}

run_uninstall() {
  if [[ -x "$HK_BIN" ]]; then
    if "$HK_BIN" uninstall; then
      log "hk hooks removed from this repository"
    else
      warn "hk uninstall reported a failure; continuing"
    fi
  else
    log "no vendored hk binary at $HK_BIN; skipping hk uninstall"
  fi
  rm -rf "$BIN_DIR"
  log "removed $HK_DIR (kept: $MANIFEST, hk.pkl)"
}

case "$MODE" in
  check)
    run_check
    ;;
  uninstall)
    run_uninstall
    ;;
  install)
    if is_current && [[ "$FORCE_DOWNLOAD" -eq 0 ]]; then
      log "hk $HK_VERSION already installed at $HK_BIN; skipping download (use --force to redownload)"
    else
      download_bin
    fi
    if ! is_current; then
      err "installed hk does not report the manifest version $HK_VERSION: $(get_installed_version)"
      exit 1
    fi
    setup_hooks
    print_summary
    ;;
esac
