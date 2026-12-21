#!/usr/bin/env python3
"""Markdown sentence-per-line gate for the hook-kit repository.

Enforces this rule from ~/.config/opencode/AGENTS.md:

    Do not insert line-breaks in the middle of sentences or bullets.
    Sentences within a paragraph may be placed on consecutive lines.

The interface mirrors `pkl format`:

    python3 src/md/md-format.py <files...>           Check mode: exit 0 when
                                                    every file already has the
                                                    canonical form, else exit 1
                                                    after printing one
                                                    `path:line: <detail>` line
                                                    per offending block.
    python3 src/md/md-format.py --write <files...>  Rewrite each file in place
                                                    to the canonical form and
                                                    exit 0.

Canonical form: YAML frontmatter, fenced code blocks, table runs, ATX
and setext headings, thematic breaks and blank lines pass through
byte-identical (blank-line counts between blocks are preserved); paragraphs
and flat list items are reflowed to one sentence per physical line and never
re-wrapped, however long. Wrapped lines are joined before splitting, and the
splitter never cuts inside an inline code span, so code spans that wrap
mid-span survive intact. List markers are kept verbatim; the first sentence
sits on the marker line and later sentences align under the item's content
column.

Constructs this line-based parser does not model pass through byte-identical
instead of being reflowed: blockquotes, HTML blocks, indented code blocks,
link-reference and footnote definitions, tables whose rows have no leading
pipe, and list blocks that contain nested items, sub-blocks (fences, quotes,
headings, tables), loose continuation paragraphs, or lazy continuation
lines. A leading `---` with no closing line is a thematic break, not
frontmatter. CRLF/CR line endings are normalized to LF. The splitter also
skips inline HTML tags and autolinks, so periods inside them never split.

With no file arguments the script exits 0, so it stays green when a gate
expands an empty file list.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Trailing periods on these never end a sentence.
ABBREVIATIONS = (
    "e.g",
    "i.e",
    "etc",
    "vs",
    "Dr",
    "Mr",
    "Mrs",
    "Ms",
    "Prof",
    "Fig",
    "No",
)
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
SETEXT_DASH_RE = re.compile(r"^ {0,3}-+[ \t]*$")
LIST_ITEM_RE = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])(\s|$)")
QUOTE_RE = re.compile(r"^ {0,3}>")
LINK_REF_RE = re.compile(r"^ {0,3}\[[^\]]+\]:")
TABLE_DELIM_CELL_RE = re.compile(r"^:?-+:?$")
HTML_BLOCK_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "base",
        "basefont",
        "blockquote",
        "body",
        "caption",
        "center",
        "col",
        "colgroup",
        "dd",
        "details",
        "dialog",
        "dir",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "frame",
        "frameset",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "head",
        "header",
        "hr",
        "html",
        "iframe",
        "legend",
        "li",
        "link",
        "main",
        "menu",
        "menuitem",
        "nav",
        "noframes",
        "ol",
        "optgroup",
        "option",
        "p",
        "param",
        "pre",
        "script",
        "search",
        "section",
        "style",
        "summary",
        "table",
        "tbody",
        "td",
        "textarea",
        "tfoot",
        "th",
        "thead",
        "title",
        "tr",
        "track",
        "ul",
    }
)
RAW_HTML_TAGS = frozenset({"pre", "script", "style", "textarea"})


def is_blank(line: str) -> bool:
    return line.strip() == ""


def get_indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def html_block_kind(line: str) -> str | None:
    """Return the HTML-block kind starting at `line`, or None if not a block.

    Inline-only tags (``<span>``, ``<a>``) return None so ordinary paragraphs
    containing them are still reflowed; block tags and raw constructs are
    exempt passthrough.
    """
    stripped = line.lstrip()
    if len(line) - len(stripped) > 3:
        return None
    if stripped.startswith("<!--"):
        return "comment"
    if stripped.startswith("<![CDATA["):
        return "cdata"
    if stripped.startswith("<?"):
        return "pi"
    if re.match(r"<![A-Z]", stripped):
        return "decl"
    match = re.match(r"</?([A-Za-z][A-Za-z0-9-]*)", stripped)
    if match and match.group(1).lower() in HTML_BLOCK_TAGS:
        after = stripped[match.end() :]
        if after == "" or after[0] in " \t/>":
            tag = match.group(1).lower()
            return tag if tag in RAW_HTML_TAGS else "block"
    return None


def _table_cells(line: str) -> list[str]:
    text = line.strip().removeprefix("|")
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    if not text:
        return []
    return [cell.strip() for cell in text.split("|")]


def is_table_delimiter(line: str) -> bool:
    if "|" not in line:
        return False
    cells = _table_cells(line)
    return bool(cells) and all(TABLE_DELIM_CELL_RE.match(cell) for cell in cells)


def is_table_start(lines: list[str], i: int) -> bool:
    """Report whether lines[i:] starts a GFM table (with or without lead pipes)."""
    if i + 1 >= len(lines) or "|" not in lines[i]:
        return False
    if not is_table_delimiter(lines[i + 1]):
        return False
    header_cells = _table_cells(lines[i])
    delim_cells = _table_cells(lines[i + 1])
    return len(header_cells) == len(delim_cells) and len(header_cells) >= 2


def ends_paragraph(line: str) -> bool:
    return (
        is_blank(line)
        or FENCE_RE.match(line) is not None
        or HEADING_RE.match(line) is not None
        or THEMATIC_BREAK_RE.match(line) is not None
        or SETEXT_UNDERLINE_RE.match(line) is not None
        or SETEXT_DASH_RE.match(line) is not None
        or QUOTE_RE.match(line) is not None
        or LINK_REF_RE.match(line) is not None
        or html_block_kind(line) is not None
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
                if abbr == "etc":
                    # `etc.` ending a sentence (`... etc. Next ...`) splits;
                    # mid-sentence `etc. and ...` (lowercase) does not.
                    k = i + 1
                    while k < len(text) and text[k].isspace():
                        k += 1
                    if k < len(text) and text[k].isupper():
                        continue
                return True
    # name initials such as `J. Random`
    return i > 0 and text[i - 1].isupper() and (i - 1 == 0 or not text[i - 2].isalpha())


def inline_tag_end(text: str, start: int) -> int:
    """Return the index of the `>` closing a tag/autolink at `start`, or -1.

    Recognizes inline HTML tags (quoted attribute values may contain periods
    and `>`), comments, declarations, and `<scheme:...>` / `<a@b>` autolinks.
    A `<` that starts none of these (e.g. `a < b`) returns -1.
    """
    if text.startswith("<!--", start):
        close = text.find("-->", start + 4)
        return close + 2 if close != -1 else -1
    if start + 1 >= len(text):
        return -1
    nxt = text[start + 1]
    is_tag = nxt.isalpha() or nxt in "!?"
    if nxt == "/":
        is_tag = start + 2 < len(text) and text[start + 2].isalpha()
    if not is_tag:
        close = text.find(">", start + 1)
        if close == -1:
            return -1
        inner = text[start + 1 : close]
        if (
            inner
            and not any(ch.isspace() or ch == "<" for ch in inner)
            and (":" in inner or "@" in inner)
        ):
            return close
        return -1
    if nxt not in "!?/":
        j = start + 1
        while j < len(text) and (text[j].isalnum() or text[j] == "-"):
            j += 1
        if j < len(text) and not (text[j].isspace() or text[j] in ">/"):
            # Autolink such as `<https://example.com>`: no spaces until `>`.
            close = text.find(">", j)
            if close == -1:
                return -1
            inner = text[start + 1 : close]
            return close if not any(ch.isspace() or ch == "<" for ch in inner) else -1
    quote = ""
    k = start + 1
    while k < len(text):
        ch = text[k]
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "<":
            return -1
        elif ch == ">":
            return k
        k += 1
    return -1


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
        if ch == "<":
            tag_end = inline_tag_end(text, i)
            if tag_end != -1:
                i = tag_end + 1
                continue
        if ch in ".!?":
            if (
                ch == "."
                and text[i - 1 : i].isdigit()
                and text[i + 1 : i + 2].isdigit()
            ):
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


def _starts_complex_block(content: str) -> bool:
    text = content.strip()
    if not text:
        return False
    return (
        FENCE_RE.match(text) is not None
        or HEADING_RE.match(text) is not None
        or THEMATIC_BREAK_RE.match(text) is not None
        or SETEXT_UNDERLINE_RE.match(text) is not None
        or QUOTE_RE.match(text) is not None
        or LINK_REF_RE.match(text) is not None
        or html_block_kind(text) is not None
        or text.startswith("|")
    )


def _is_block_start_line(line: str) -> bool:
    return (
        FENCE_RE.match(line) is not None
        or HEADING_RE.match(line) is not None
        or THEMATIC_BREAK_RE.match(line) is not None
        or SETEXT_UNDERLINE_RE.match(line) is not None
        or SETEXT_DASH_RE.match(line) is not None
        or QUOTE_RE.match(line) is not None
        or LINK_REF_RE.match(line) is not None
        or html_block_kind(line) is not None
        or line.lstrip().startswith("|")
    )


def _list_region(lines: list[str], start: int) -> tuple[int, bool]:
    """Return (end, is_complex) for the list block starting at `start`.

    A block is complex — and therefore exempt passthrough — when it contains
    nested items, sub-blocks, loose continuation paragraphs, or lazy
    continuation lines. Blank lines followed by a sibling item at the same
    indent keep a loose list simple. The region stops before a dedented item
    or a flush block start, which the main loop then handles normally.
    """
    n = len(lines)
    first = LIST_ITEM_RE.match(lines[start])
    if first is None:
        return start + 1, False
    first_indent = first.group(1)
    column = len(first_indent) + len(first.group(2)) + 1
    complex_block = _starts_complex_block(lines[start][first.end() :])
    end = start + 1
    j = start + 1
    while j < n:
        line = lines[j]
        if is_blank(line):
            k = j
            while k < n and is_blank(lines[k]):
                k += 1
            if k >= n:
                break
            nxt = lines[k]
            marker = LIST_ITEM_RE.match(nxt)
            if marker and marker.group(1) == first_indent:
                column = len(marker.group(1)) + len(marker.group(2)) + 1
                j = k
                continue
            if marker or get_indent(nxt) >= column:
                complex_block = True
                if marker:
                    column = len(marker.group(1)) + len(marker.group(2)) + 1
                j = k
                continue
            break
        marker = LIST_ITEM_RE.match(line)
        if marker:
            if len(marker.group(1)) < len(first_indent):
                break
            if marker.group(1) != first_indent:
                complex_block = True
            else:
                column = len(marker.group(1)) + len(marker.group(2)) + 1
                if _starts_complex_block(line[marker.end() :]):
                    complex_block = True
            j += 1
            end = j
            continue
        if _is_block_start_line(line):
            if get_indent(line) > len(first_indent):
                complex_block = True
                j += 1
                end = j
                continue
            break
        if get_indent(line) < column:
            complex_block = True  # lazy continuation line
        j += 1
        end = j
    return end, complex_block


def format_lines(lines: list[str]) -> tuple[list[str], list[tuple[int, str, str]]]:
    """Reflow parsed lines; also report offending blocks as (line, kind, detail)."""
    # Normalize CRLF/CR to LF so passthrough and reflowed lines cannot mix.
    lines = [line.removesuffix("\r") for line in lines]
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
                rf"^\s*{re.escape(fence_char)}{{{len(fence.group(2))},}}\s*$"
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
        if QUOTE_RE.match(line):
            j = i + 1
            while j < n:
                if QUOTE_RE.match(lines[j]):
                    j += 1
                    continue
                if is_blank(lines[j]):
                    break
                prev_content = re.sub(r"^ {0,3}>[ \t]?", "", lines[j - 1])
                if (
                    prev_content.strip()
                    and not ends_paragraph(lines[j])
                    and not is_table_start(lines, j)
                ):
                    j += 1  # lazy continuation of the quoted paragraph
                    continue
                break
            out.extend(lines[i:j])
            i = j
            continue
        html_kind = html_block_kind(line)
        if html_kind is not None:
            if html_kind == "comment":
                terminator = "-->"
            elif html_kind == "cdata":
                terminator = "]]>"
            elif html_kind == "pi":
                terminator = "?>"
            elif html_kind == "decl":
                terminator = ">"
            elif html_kind in RAW_HTML_TAGS:
                terminator = f"</{html_kind}"
            else:
                terminator = None
            j = i
            while j < n:
                current = lines[j]
                j += 1
                if terminator is not None:
                    haystack = (
                        current.lower() if html_kind in RAW_HTML_TAGS else current
                    )
                    if terminator in haystack:
                        break
                elif j >= n or is_blank(lines[j]):
                    break
            out.extend(lines[i:j])
            i = j
            continue
        if LINK_REF_RE.match(line):
            j = i
            while j < n and not is_blank(lines[j]):
                j += 1
            out.extend(lines[i:j])
            i = j
            continue
        if get_indent(line) >= 4:
            j = i
            while j < n and (get_indent(lines[j]) >= 4 or is_blank(lines[j])):
                j += 1
            out.extend(lines[i:j])
            i = j
            continue
        if is_table_start(lines, i):
            j = i + 2
            while j < n and not is_blank(lines[j]) and "|" in lines[j]:
                j += 1
            out.extend(lines[i:j])
            i = j
            continue
        if line.lstrip().startswith("|"):
            j = i
            while j < n and lines[j].lstrip().startswith("|"):
                j += 1
            out.extend(lines[i:j])
            i = j
            continue
        if LIST_ITEM_RE.match(line):
            region_end, complex_block = _list_region(lines, i)
            if complex_block:
                out.extend(lines[i:region_end])
                i = region_end
                continue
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
                while (
                    i < n and not is_blank(lines[i]) and get_indent(lines[i]) >= column
                ):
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
                diags.append(
                    (
                        start + 1,
                        "list block",
                        f"{i - start} lines -> {len(block)} lines",
                    )
                )
            continue
        # Setext heading: paragraph lines followed by an `=`/`-` underline
        # pass through like ATX headings instead of being split as a paragraph.
        k = i + 1
        while k < n and not ends_paragraph(lines[k]) and not is_table_start(lines, k):
            k += 1
        if (
            k < n
            and k > i
            and (SETEXT_UNDERLINE_RE.match(lines[k]) or SETEXT_DASH_RE.match(lines[k]))
        ):
            out.extend(lines[i : k + 1])
            i = k + 1
            continue
        if SETEXT_UNDERLINE_RE.match(line) or SETEXT_DASH_RE.match(line):
            out.append(line)
            i += 1
            continue
        start = i
        while i < n and not ends_paragraph(lines[i]) and not is_table_start(lines, i):
            i += 1
        logical = " ".join(part.strip() for part in lines[start:i])
        sentences = split_sentences(logical)
        out.extend(sentences)
        if sentences != lines[start:i]:
            diags.append(
                (start + 1, "paragraph", f"{i - start} lines -> {len(sentences)} lines")
            )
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
        "--write",
        action="store_true",
        help="rewrite files in place instead of checking",
    )
    parser.add_argument("files", nargs="*", help="Markdown files to check or rewrite")
    args = parser.parse_args(argv)
    if not args.files:
        return 0  # nothing matched; stay green when a gate expands an empty file list
    return run(args.files, write=args.write)


if __name__ == "__main__":
    sys.exit(main())
