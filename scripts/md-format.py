#!/usr/bin/env python3
"""Markdown sentence-per-line gate for the hook-kit repository.

Enforces this rule from ~/.config/opencode/AGENTS.md:

    Do not insert line-breaks in the middle of sentences or bullets.
    Sentences within a paragraph may be placed on consecutive lines.

The interface mirrors `pkl format`:

    python3 scripts/md-format.py <files...>          Check mode: exit 0 when
                                                    every file already has the
                                                    canonical form, else exit 1
                                                    after printing one
                                                    `path:line: <detail>` line
                                                    per offending block.
    python3 scripts/md-format.py --write <files...>  Rewrite each file in place
                                                    to the canonical form and
                                                    exit 0.

Canonical form: YAML frontmatter, fenced code blocks, table runs, ATX
headings, thematic breaks and blank lines pass through byte-identical
(blank-line counts between blocks are preserved); paragraphs and list items
are reflowed to one sentence per physical line and never re-wrapped, however
long. Wrapped lines are joined before splitting, and the splitter never cuts
inside an inline code span, so code spans that wrap mid-span survive intact.
List markers are kept verbatim; the first sentence sits on the marker line
and later sentences align under the item's content column.

With no file arguments the script exits 0, so it stays green when a gate
expands an empty file list.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Trailing periods on these never end a sentence.
ABBREVIATIONS = ("e.g", "i.e", "etc", "vs", "Dr", "Mr", "Mrs", "Ms", "Prof", "Fig", "No")
# Characters allowed directly after a sentence terminator, e.g. `**bold.**`.
CLOSERS = "\"')]*"
# Characters that may start a sentence, beyond uppercase letters and digits.
# A backtick qualifies so a sentence opening with an inline code span still
# splits; a `*` followed by a space does not (it would read as a bullet).
STARTERS = "\"'([*`→"

FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})")
HEADING_RE = re.compile(r"^ {0,3}#{1,6}(\s|$)")
THEMATIC_BREAK_RE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
SETEXT_UNDERLINE_RE = re.compile(r"^ {0,3}=+[ \t]*$")
LIST_ITEM_RE = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])(\s|$)")


def is_blank(line: str) -> bool:
    return line.strip() == ""


def get_indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def ends_paragraph(line: str) -> bool:
    return (
        is_blank(line)
        or FENCE_RE.match(line) is not None
        or HEADING_RE.match(line) is not None
        or THEMATIC_BREAK_RE.match(line) is not None
        or SETEXT_UNDERLINE_RE.match(line) is not None
        or line.lstrip().startswith("|")
        or LIST_ITEM_RE.match(line) is not None
    )


def starts_sentence(text: str, i: int) -> bool:
    """Report whether a new sentence may begin at text[i]."""
    ch = text[i]
    if ch in STARTERS:
        if ch == "*":
            return i + 1 < len(text) and text[i + 1] != " "
        return True
    if ch.isupper():
        return True
    if ch.isdigit():
        return LIST_ITEM_RE.match(text[i:]) is None  # `1. foo` stays inline
    return False


def is_protected_period(text: str, i: int) -> bool:
    """Report whether the period at text[i] belongs to an abbreviation or initial."""
    for abbr in ABBREVIATIONS:
        if text[:i].endswith(abbr):
            j = i - len(abbr) - 1
            if j < 0 or not text[j].isalnum():
                return True
    if i > 0 and text[i - 1].isupper() and (i - 1 == 0 or not text[i - 2].isalpha()):
        return True  # name initials such as `J. Random`
    return False


def split_sentences(text: str) -> list[str]:
    """Split joined logical text into sentences without breaking code spans."""
    text = text.strip()
    if not text:
        return []
    n = len(text)
    ends: list[int] = []
    i = 0
    in_code = False
    code_run = 0
    while i < n:
        ch = text[i]
        if ch == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            if not in_code:
                in_code, code_run = True, j - i
            elif j - i == code_run:
                in_code = False
            i = j
            continue
        if in_code:
            i += 1
            continue
        if ch in ".!?":
            if ch == "." and text[i - 1 : i].isdigit() and text[i + 1 : i + 2].isdigit():
                i += 1  # decimal point
                continue
            if ch == "." and text[i : i + 3] == "...":
                end = i + 3
            elif ch == "." and is_protected_period(text, i):
                i += 1
                continue
            else:
                end = i + 1
            k = end
            while k < n and text[k] in CLOSERS:
                k += 1
            m = k
            while m < n and text[m].isspace():
                m += 1
            if m >= n:
                ends.append(n)
                break
            if m > k and starts_sentence(text, m):
                ends.append(m)
                i = m
            else:
                i = end
            continue
        i += 1
    sentences: list[str] = []
    start = 0
    for e in ends:
        piece = text[start:e].strip()
        if piece:
            sentences.append(piece)
        start = e
    if start < n:
        piece = text[start:].strip()
        if piece:
            sentences.append(piece)
    return sentences


def format_lines(lines: list[str]) -> tuple[list[str], list[tuple[int, str, str]]]:
    """Reflow parsed lines; also report offending blocks as (line, kind, detail)."""
    out: list[str] = []
    diags: list[tuple[int, str, str]] = []
    n = len(lines)
    i = 0

    # Leading YAML frontmatter passes through untouched.
    if n > 0 and lines[0].strip() == "---":
        for k in range(1, n):
            if lines[k].strip() == "---":
                out.extend(lines[: k + 1])
                i = k + 1
                break

    while i < n:
        line = lines[i]
        if is_blank(line):
            out.append(line)
            i += 1
            continue
        fence = FENCE_RE.match(line)
        if fence:
            fence_char = fence.group(2)[0]
            close_re = re.compile(
                r"^\s*" + re.escape(fence_char) + r"{%d,}\s*$" % len(fence.group(2))
            )
            out.append(line)
            i += 1
            while i < n:
                closed = close_re.match(lines[i]) is not None
                out.append(lines[i])
                i += 1
                if closed:
                    break
            continue
        if (
            HEADING_RE.match(line)
            or THEMATIC_BREAK_RE.match(line)
            or SETEXT_UNDERLINE_RE.match(line)
        ):
            out.append(line)
            i += 1
            continue
        if line.lstrip().startswith("|"):
            j = i
            while j < n and lines[j].lstrip().startswith("|"):
                j += 1
            out.extend(lines[i:j])
            i = j
            continue
        if LIST_ITEM_RE.match(line):
            start = i
            items: list[tuple[str, str, int, str]] = []
            while i < n and not is_blank(lines[i]):
                marker_match = LIST_ITEM_RE.match(lines[i])
                if marker_match is None:
                    break
                indent, marker = marker_match.group(1), marker_match.group(2)
                column = len(indent) + len(marker) + 1
                first = lines[i][marker_match.end() :].strip()
                i += 1
                parts = [first] if first else []
                while i < n and not is_blank(lines[i]) and get_indent(lines[i]) >= column:
                    parts.append(lines[i].strip())
                    i += 1
                items.append((indent, marker, column, " ".join(parts)))
            block: list[str] = []
            for indent, marker, column, logical in items:
                sentences = split_sentences(logical)
                if not sentences:
                    block.append(indent + marker)
                else:
                    block.append(f"{indent}{marker} {sentences[0]}")
                    block.extend(" " * column + s for s in sentences[1:])
            out.extend(block)
            if block != lines[start:i]:
                diags.append((start + 1, "list block", f"{i - start} lines -> {len(block)} lines"))
            continue
        start = i
        while i < n and not ends_paragraph(lines[i]):
            i += 1
        logical = " ".join(part.strip() for part in lines[start:i])
        sentences = split_sentences(logical)
        out.extend(sentences)
        if sentences != lines[start:i]:
            diags.append((start + 1, "paragraph", f"{i - start} lines -> {len(sentences)} lines"))
    return out, diags


def format_markdown(text: str) -> str:
    """Return the canonical form of a Markdown document (pure text to text)."""
    lines, _ = format_lines(text.split("\n"))
    return "\n".join(lines)


def run(paths: list[str], *, write: bool) -> int:
    status = 0
    for path in paths:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"{path}: error: {exc}", file=sys.stderr)
            return 2
        formatted = format_markdown(text)
        if formatted == text:
            continue
        status = 1
        if write:
            Path(path).write_text(formatted, encoding="utf-8")
        else:
            _, diags = format_lines(text.split("\n"))
            for line_no, kind, detail in diags:
                print(f"{path}:{line_no}: {kind} not sentence-per-line ({detail})")
            if not diags:
                print(f"{path}:1: differs from canonical form")
    return 0 if write else status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check or rewrite Markdown to one sentence per physical line."
    )
    parser.add_argument(
        "--write", action="store_true", help="rewrite files in place instead of checking"
    )
    parser.add_argument("files", nargs="*", help="Markdown files to check or rewrite")
    args = parser.parse_args(argv)
    if not args.files:
        return 0  # nothing matched; stay green when a gate expands an empty file list
    return run(args.files, write=args.write)


if __name__ == "__main__":
    sys.exit(main())
