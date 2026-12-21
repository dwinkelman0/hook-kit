#!/usr/bin/env python3
"""Helpers for install-hk.sh: merge-manifest and verify-tools subcommands."""

import re
import shutil
import subprocess
import sys

if sys.version_info < (3, 11):  # noqa: UP036 -- guard a PATH python older than the project floor
    sys.stderr.write(
        "install-hk.sh: python3 >= 3.11 is required to parse the manifest and "
        f"the asset catalogue (needs tomllib); found {sys.version_info[0]}.{sys.version_info[1]}\n"
    )
    sys.exit(2)

import tomllib

VERSION_RE = re.compile(r"[0-9]+(?:\.[0-9]+)*")
CLEAN_RE = re.compile(r"[\t\r\n]+")


def load_toml(path, cannot, invalid, code):
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except OSError as exc:
        sys.stderr.write(cannot % (path, exc))
        sys.exit(code)
    except tomllib.TOMLDecodeError as exc:
        sys.stderr.write(invalid % (path, exc))
        sys.exit(code)


def require(mapping, key, label):
    try:
        return mapping[key]
    except (KeyError, TypeError):
        sys.stderr.write(f"install-hk.sh: {label} is missing required key: {key}\n")
        sys.exit(2)


def clean(value):
    return CLEAN_RE.sub(" ", value)


def fail(message):
    sys.stderr.write(f"install-hk.sh: {message}\n")
    sys.exit(1)


def merge_manifest(manifest_path, defaults_path, platform_key):
    manifest = load_toml(
        manifest_path,
        "install-hk.sh: cannot read project manifest: %s: %s\n",
        "install-hk.sh: invalid TOML in project manifest: %s: %s\n",
        2,
    )
    defaults = load_toml(
        defaults_path,
        "install-hk.sh: cannot read asset catalogue (defaults): %s: %s\n",
        "install-hk.sh: invalid TOML in asset catalogue (defaults): %s: %s\n",
        2,
    )
    version = str(require(manifest, "version", f"project manifest {manifest_path}"))
    repo = str(require(defaults, "repo", f"asset catalogue {defaults_path}"))
    release = defaults.get("versions", {}).get(version)
    if release is None:
        sys.stderr.write(
            f'install-hk.sh: asset catalogue {defaults_path} has no [versions."{version}"] entry; '
            "add one there (see its header comment) or pin a version it defines\n"
        )
        sys.exit(2)
    default_asset = release.get("assets", {}).get(platform_key)
    if default_asset is None:
        sys.stderr.write(
            f'install-hk.sh: asset catalogue {defaults_path} has no [versions."{version}".assets.{platform_key}] entry '
            "(supported platforms: darwin-aarch64, linux-x86_64-musl, linux-aarch64-musl)\n"
        )
        sys.exit(2)
    override = manifest.get("assets", {}).get(platform_key, {})
    if not isinstance(override, dict):
        sys.stderr.write(
            f"install-hk.sh: project manifest {manifest_path}: [assets.{platform_key}] must be a table\n"
        )
        sys.exit(2)
    # Per-platform overrides replace file/sha256 field-by-field; rest fall back.
    asset = dict(default_asset)
    for field in ("file", "sha256"):
        if field in override:
            asset[field] = override[field]
    label = f"asset for {platform_key} (catalogue {defaults_path} + overrides in manifest {manifest_path})"
    fields = [
        version,
        repo,
        str(manifest.get("install", {}).get("dir", "vendor/hk/bin")),
        str(manifest.get("hooks", {}).get("scope", "local")),
        str(require(asset, "file", label)),
        str(require(asset, "sha256", label)),
    ]
    sys.stdout.write("\t".join(fields))


def parse_tools(manifest_path, manifest):
    tools = manifest.get("tools")
    if tools is None:
        return []
    if not isinstance(tools, dict):
        fail(
            f"project manifest {manifest_path}: [tools] must be a table of tool entries"
        )
    entries = []
    for name in sorted(tools):
        if not re.fullmatch(r"\S+", name):
            fail(
                f"project manifest {manifest_path}: [tools] entry name {name!r} is not a binary name"
            )
        entry = tools[name]
        if not isinstance(entry, dict):
            fail(
                f"project manifest {manifest_path}: [tools] entry '{name}' must be a table "
                f'(e.g. {name} = {{ hint = "..." }}), got {type(entry).__name__}'
            )
        unknown = sorted(set(entry) - {"min_version", "hint"})
        if unknown:
            fail(
                f"project manifest {manifest_path}: [tools] entry '{name}' has unknown key(s) "
                f"{', '.join(unknown)} (allowed: hint, min_version)"
            )
        min_version = entry.get("min_version", "")
        hint = entry.get("hint", "")
        for key, value in (("min_version", min_version), ("hint", hint)):
            if not isinstance(value, str):
                fail(
                    f"project manifest {manifest_path}: [tools] entry '{name}': '{key}' "
                    f"must be a string, got {type(value).__name__}"
                )
        if min_version and not re.fullmatch(r"[0-9]+(\.[0-9]+)*", min_version):
            fail(
                f"project manifest {manifest_path}: [tools] entry '{name}': 'min_version' must be a "
                f'dotted-numeric string (e.g. "3.11"), got {min_version!r}'
            )
        entries.append((name, min_version, hint))
    return entries


def emit(kind, message):
    sys.stdout.write(f"{kind}\t{clean(message)}\n")


def version_at_least(found, required):
    a = [int(p) for p in found.split(".")]
    b = [int(p) for p in required.split(".")]
    n = max(len(a), len(b))
    a.extend([0] * (n - len(a)))
    b.extend([0] * (n - len(b)))
    return a >= b


def extract_version(text):
    # First standalone dotted-numeric token (single segment allowed, so a
    # bare "4" counts); digits glued to a word like faketool99 are not a
    # version, but a v1.2-style prefix is.
    for match in VERSION_RE.finditer(text):
        start = match.start()
        if start == 0:
            return match.group(0)
        prev = text[start - 1]
        if prev in "vV" and (
            start == 1 or not (text[start - 2].isalnum() or text[start - 2] == "_")
        ):
            return match.group(0)
        if not (prev.isalnum() or prev == "_"):
            return match.group(0)
    return ""


def first_version_line(tool_path):
    try:
        result = subprocess.run(
            [tool_path, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError:
        return ""
    lines = result.stdout.splitlines()
    return lines[0] if lines else ""


def verify_tools(manifest_path):
    manifest = load_toml(
        manifest_path,
        "install-hk.sh: cannot read project manifest %s: %s\n",
        "install-hk.sh: invalid TOML in project manifest %s: %s\n",
        1,
    )
    failed = False
    for name, min_version, hint in parse_tools(manifest_path, manifest):
        tool_path = shutil.which(name)
        if tool_path is None:
            emit(
                "fail",
                f"required tool '{name}' not found on PATH: {hint or f'install {name}'}",
            )
            failed = True
            continue
        if min_version:
            found = extract_version(first_version_line(tool_path))
            if not found:
                emit(
                    "warn",
                    f"could not determine version of '{name}' (required >= {min_version}) "
                    "from its --version output; skipping the version check",
                )
            elif not version_at_least(found, min_version):
                suffix = f": {hint}" if hint else ""
                emit(
                    "fail",
                    f"required tool '{name}' version {found} is below required >= {min_version}{suffix}",
                )
                failed = True
    return 1 if failed else 0


def usage():
    sys.stderr.write(
        "install-hk.sh: usage: hk-manifest.py merge-manifest MANIFEST DEFAULTS "
        "PLATFORM_KEY | hk-manifest.py verify-tools MANIFEST\n"
    )
    return 2


def main(argv):
    if len(argv) < 2:
        return usage()
    if argv[1] == "merge-manifest":
        if len(argv) != 5:
            return usage()
        merge_manifest(argv[2], argv[3], argv[4])
        return 0
    if argv[1] == "verify-tools":
        if len(argv) != 3:
            return usage()
        return verify_tools(argv[2])
    return usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
