"""Hermetic tests for src/md/md-format.py (stdlib unittest only).

Run via `python3 -m unittest discover -s src/md` or `python3 src/md/test_md_format.py`.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().with_name("md-format.py")

_spec = importlib.util.spec_from_file_location("md_format", SCRIPT_PATH)
if _spec is None or _spec.loader is None:
    raise RuntimeError(f"cannot load formatter from {SCRIPT_PATH}")
md_format = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(md_format)
format_markdown = md_format.format_markdown


class FormatTestCase(unittest.TestCase):
    def assert_formats(self, src: str, expected: str) -> str:
        out = format_markdown(src)
        self.assertEqual(out, expected)
        self.assertEqual(format_markdown(out), out, "formatting is not idempotent")
        self.assertEqual(src.split(), out.split(), "word content changed")
        return out

    def assert_passthrough(self, src: str) -> str:
        out = format_markdown(src)
        self.assertEqual(out, src, "exempt construct was not byte-identical")
        self.assertEqual(format_markdown(out), out, "formatting is not idempotent")
        return out

    def assert_no_mangle(self, src: str) -> str:
        out = format_markdown(src)
        self.assertEqual(format_markdown(out), out, "formatting is not idempotent")
        self.assertEqual(src.split(), out.split(), "word content changed")
        return out


class TestCoreContract(FormatTestCase):
    def test_wrapped_paragraph_one_sentence_per_line(self) -> None:
        self.assert_formats(
            "First sentence\nwraps here. Second sentence\nfollows it. Third ends.\n",
            "First sentence wraps here.\nSecond sentence follows it.\nThird ends.\n",
        )

    def test_mid_line_sentence_boundaries_split(self) -> None:
        self.assert_formats(
            "One sentence. Two sentence. Three sentence.\n",
            "One sentence.\nTwo sentence.\nThree sentence.\n",
        )

    def test_bullet_multi_sentence(self) -> None:
        self.assert_formats(
            "- First sentence here. Second follows.\n- Next item. More text.\n",
            "- First sentence here.\n  Second follows.\n- Next item.\n  More text.\n",
        )

    def test_numbered_dot_multi_sentence(self) -> None:
        self.assert_formats(
            "1. First sentence. Second follows.\n2. Next item. More text.\n",
            "1. First sentence.\n   Second follows.\n2. Next item.\n   More text.\n",
        )

    def test_numbered_paren_multi_sentence(self) -> None:
        self.assert_formats(
            "1) First sentence. Second follows.\n2) Next item. More text.\n",
            "1) First sentence.\n   Second follows.\n2) Next item.\n   More text.\n",
        )

    def test_list_wrapped_continuation_joins(self) -> None:
        self.assert_formats(
            "- First sentence wraps\n  onto second line. Second sentence.\n",
            "- First sentence wraps onto second line.\n  Second sentence.\n",
        )

    def test_abbreviations_do_not_split(self) -> None:
        cases = [
            (
                "Dr. Smith met Mr. Jones. Prof. Lee arrived.\n",
                "Dr. Smith met Mr. Jones.\nProf. Lee arrived.\n",
            ),
            (
                "Cooking uses fruit, e.g. Apples. They are tasty.\n",
                "Cooking uses fruit, e.g. Apples.\nThey are tasty.\n",
            ),
            (
                "He rested, i.e. He slept early. Then he woke.\n",
                "He rested, i.e. He slept early.\nThen he woke.\n",
            ),
            (
                "The game was Cats vs. Dogs tonight. It ended late.\n",
                "The game was Cats vs. Dogs tonight.\nIt ended late.\n",
            ),
            (
                "We bought apples, etc. and pears. Done shopping.\n",
                "We bought apples, etc. and pears.\nDone shopping.\n",
            ),
            (
                "J. R. Smith wrote books. He did well.\n",
                "J. R. Smith wrote books.\nHe did well.\n",
            ),
        ]
        for src, expected in cases:
            with self.subTest(src=src):
                self.assert_formats(src, expected)

    def test_decimals_are_inert(self) -> None:
        self.assert_formats(
            "Version 3.11 shipped today. It works well.\n",
            "Version 3.11 shipped today.\nIt works well.\n",
        )
        self.assert_formats(
            "Pi is roughly 3.14159 here. Done now.\n",
            "Pi is roughly 3.14159 here.\nDone now.\n",
        )

    def test_ellipsis_is_one_terminator(self) -> None:
        self.assert_formats(
            "Wait... Next sentence follows. Done now.\n",
            "Wait...\nNext sentence follows.\nDone now.\n",
        )

    def test_question_then_arrow_splits(self) -> None:
        self.assert_formats(
            "Is this right? → It is right. Done now.\n",
            "Is this right?\n→ It is right.\nDone now.\n",
        )

    def test_bold_terminator_splits_after_closers(self) -> None:
        self.assert_formats(
            "This is **bold.** Next sentence. Done now.\n",
            "This is **bold.**\nNext sentence.\nDone now.\n",
        )

    def test_inline_code_spans_never_split(self) -> None:
        self.assert_formats(
            "Run `tool --flag. Still code` now. Next sentence.\n",
            "Run `tool --flag. Still code` now.\nNext sentence.\n",
        )
        self.assert_formats(
            "Use ``code ` tick. inside`` now. Next sentence.\n",
            "Use ``code ` tick. inside`` now.\nNext sentence.\n",
        )

    def test_code_span_wrapping_source_lines_survives(self) -> None:
        self.assert_formats(
            "Text with `code spanning\nlines with. periods` inside. Next sentence.\n",
            "Text with `code spanning lines with. periods` inside.\nNext sentence.\n",
        )

    def test_colon_semicolon_comma_do_not_split(self) -> None:
        self.assert_formats(
            "Intro: first part; second part, third part. Next sentence.\n",
            "Intro: first part; second part, third part.\nNext sentence.\n",
        )

    def test_frontmatter_passes_through(self) -> None:
        self.assert_formats(
            "---\ntitle: A. B\ndraft: true\n---\n\nBody text. More text.\n",
            "---\ntitle: A. B\ndraft: true\n---\n\nBody text.\nMore text.\n",
        )

    def test_backtick_fence_with_info_string_passes_through(self) -> None:
        self.assert_formats(
            '```python title="a. B"\ncode. x = 1\n```\n\nPara text. Next sentence.\n',
            '```python title="a. B"\ncode. x = 1\n```\n\nPara text.\nNext sentence.\n',
        )

    def test_tilde_fence_longer_than_inner_passes_through(self) -> None:
        self.assert_formats(
            "~~~~\ncode. x\n~~~\nstill code. y\n~~~~\n\nPara text. Next sentence.\n",
            "~~~~\ncode. x\n~~~\nstill code. y\n~~~~\n\nPara text.\nNext sentence.\n",
        )

    def test_leading_pipe_table_passes_through(self) -> None:
        self.assert_formats(
            "| Field | Value |\n|---|---|\n| `a.b` | one. two |\n\nPara text. Next.\n",
            "| Field | Value |\n|---|---|\n| `a.b` | one. two |\n\nPara text.\nNext.\n",
        )

    def test_atx_heading_passes_through(self) -> None:
        self.assert_formats(
            "# Heading. With period\n\nBody text. More text.\n",
            "# Heading. With period\n\nBody text.\nMore text.\n",
        )

    def test_thematic_break_and_blank_counts_preserved(self) -> None:
        self.assert_formats(
            "Para one. Para two.\n\n\n---\n\nPara three. Para four.\n",
            "Para one.\nPara two.\n\n\n---\n\nPara three.\nPara four.\n",
        )


class TestAdversarialExempt(FormatTestCase):
    """Unsupported constructs must be byte-identical passthrough."""

    def test_nested_bullet_list(self) -> None:
        self.assert_passthrough(
            "- Outer item one. Outer sentence two.\n"
            "  - Inner item one. Inner sentence two.\n"
            "  - Inner two. More here.\n"
            "- Outer two. Done now.\n"
        )

    def test_nested_ordered_list(self) -> None:
        self.assert_passthrough(
            "1. First. Second sentence.\n"
            "   1. Nested one. Nested two.\n"
            "2. Next item. Done now.\n"
        )

    def test_nested_list_wrapped_continuation(self) -> None:
        self.assert_passthrough(
            "- Outer task.\n  - Inner wrapped\n    continuation here. Second inner.\n"
        )

    def test_blockquote_wrapped_multi_sentence(self) -> None:
        self.assert_passthrough(
            "> First quoted sentence. Second quoted sentence.\n"
            "> Continued here. More quoted.\n"
        )

    def test_blockquote_blank_marker_and_lazy_lines(self) -> None:
        self.assert_passthrough("> Para one. Two sentences.\n>\n> Para two. More.\n")
        self.assert_passthrough(
            "> First sentence.\n> Second sentence wraps\nlazy continuation. Third.\n"
        )

    def test_nested_blockquote(self) -> None:
        self.assert_passthrough("> Outer quote. More.\n> > Inner quote. More inner.\n")

    def test_html_block_div(self) -> None:
        self.assert_formats(
            '<div class="note">\nSome html text. More text.\n</div>\n\n'
            "After para. Next sentence.\n",
            '<div class="note">\nSome html text. More text.\n</div>\n\n'
            "After para.\nNext sentence.\n",
        )

    def test_html_block_script_and_comment(self) -> None:
        self.assert_formats(
            "<script>\nvar x = 1.5; // hi. there\n</script>\n\nPara text. Next.\n",
            "<script>\nvar x = 1.5; // hi. there\n</script>\n\nPara text.\nNext.\n",
        )
        self.assert_formats(
            "<!-- comment. with periods -->\n\nPara text. Next sentence.\n",
            "<!-- comment. with periods -->\n\nPara text.\nNext sentence.\n",
        )

    def test_indented_code_block(self) -> None:
        self.assert_formats(
            "Para intro. More intro.\n\n"
            "    code.line = one. two\n    x = 3.14\n\n"
            "After para. Next sentence.\n",
            "Para intro.\nMore intro.\n\n"
            "    code.line = one. two\n    x = 3.14\n\n"
            "After para.\nNext sentence.\n",
        )

    def test_link_reference_definition_with_title(self) -> None:
        self.assert_formats(
            '[id]: https://example.com/foo.bar(baz) "Title. More title"\n\n'
            "Use [link][id]. Next sentence.\n",
            '[id]: https://example.com/foo.bar(baz) "Title. More title"\n\n'
            "Use [link][id].\nNext sentence.\n",
        )

    def test_link_reference_multiline_title(self) -> None:
        self.assert_formats(
            '[id]: https://example.com\n  "Title. More"\n\nUse [x][id]. Done now.\n',
            '[id]: https://example.com\n  "Title. More"\n\nUse [x][id].\nDone now.\n',
        )

    def test_footnote_definition(self) -> None:
        self.assert_formats(
            "[^1]: Footnote text. More text here.\n\nRef[^1] here. Next sentence.\n",
            "[^1]: Footnote text. More text here.\n\nRef[^1] here.\nNext sentence.\n",
        )

    def test_table_without_leading_pipes(self) -> None:
        self.assert_formats(
            "Name | Value\n--- | ---\nfoo | bar. baz\nnext | row\n\nPara text. Next.\n",
            "Name | Value\n--- | ---\nfoo | bar. baz\nnext | row\n\nPara text.\nNext.\n",
        )

    def test_lazy_list_continuation(self) -> None:
        self.assert_passthrough(
            "- First sentence starts\nlazy continuation here. Second sentence.\n"
            "- Next item. More.\n"
        )

    def test_loose_list_multi_paragraph_item(self) -> None:
        self.assert_passthrough(
            "- First para. Second.\n\n  Second para here. More here.\n\n"
            "- Next item. Done.\n"
        )

    def test_fence_inside_list_item(self) -> None:
        self.assert_passthrough(
            "- Item intro. Second sentence.\n"
            "  ```python\n  code. still\n  ```\n"
            "- Next item. Done.\n"
        )
        self.assert_passthrough(
            "- Item intro.\n\n"
            "  ```python\n  code. still code\n  ```\n\n"
            "- Next item. Done.\n"
        )
        self.assert_passthrough("- ```\n  code. x\n  ```\n- Next item. Done.\n")

    def test_blockquote_and_indented_code_inside_list(self) -> None:
        self.assert_passthrough("- Item text. More.\n  > Quote. More.\n- Next. Done.\n")
        self.assert_passthrough(
            "- Item text. More.\n\n      code. line\n\n- Next item. Done.\n"
        )

    def test_setext_headings_pass_through(self) -> None:
        self.assert_formats(
            "Heading Title. Subtitle\n===\n\nBody text. More.\n",
            "Heading Title. Subtitle\n===\n\nBody text.\nMore.\n",
        )
        self.assert_formats(
            "Heading Title. Subtitle\n---\n\nBody text. More.\n",
            "Heading Title. Subtitle\n---\n\nBody text.\nMore.\n",
        )
        self.assert_formats(
            "Very long heading\nwraps here. Second part\n===\n\nBody text. More.\n",
            "Very long heading\nwraps here. Second part\n===\n\nBody text.\nMore.\n",
        )

    def test_unclosed_fence_passes_through_to_eof(self) -> None:
        self.assert_formats(
            "Before. After.\n\n```python\ncode. more code\nnever closed. still code\n",
            "Before.\nAfter.\n\n```python\ncode. more code\nnever closed. still code\n",
        )


class TestAdversarialFormatted(FormatTestCase):
    """Supported constructs that must canonicalize without losing content."""

    def test_task_list_items(self) -> None:
        self.assert_formats(
            "- [ ] Task one. Second sentence.\n- [x] Done task. Another sentence.\n",
            "- [ ] Task one.\n  Second sentence.\n- [x] Done task.\n  Another sentence.\n",
        )
        self.assert_formats(
            "- [X] Done task. More text.\n",
            "- [X] Done task.\n  More text.\n",
        )

    def test_nested_task_list_is_exempt(self) -> None:
        self.assert_passthrough(
            "- [ ] Outer task. More.\n  - [ ] Inner task. More inner.\n"
        )

    def test_loose_list_simple_items(self) -> None:
        self.assert_formats(
            "- First item. Second sentence.\n\n- Second item. More text.\n",
            "- First item.\n  Second sentence.\n\n- Second item.\n  More text.\n",
        )

    def test_empty_and_blank_only_files(self) -> None:
        self.assert_passthrough("")
        self.assert_passthrough("\n\n\n")
        self.assert_passthrough("  \n\n")

    def test_no_trailing_newline_and_multiple_trailing_newlines(self) -> None:
        self.assert_formats("Para one. Para two.", "Para one.\nPara two.")
        self.assert_formats("Para one. Para two.\n\n\n", "Para one.\nPara two.\n\n\n")

    def test_crlf_is_normalized_to_lf_without_mixing(self) -> None:
        src = (
            "# Head\r\n\r\nPara one is here. Para two is here.\r\n"
            "\r\n- Item one. Item two.\r\n"
        )
        out = self.assert_formats(
            src,
            "# Head\n\nPara one is here.\nPara two is here.\n\n- Item one.\n  Item two.\n",
        )
        self.assertNotIn("\r", out)

    def test_mixed_line_endings_do_not_survive(self) -> None:
        out = self.assert_no_mangle(
            "# Head\r\n\nPara one. Para two.\n\r\nBody. More.\r\n"
        )
        self.assertNotIn("\r", out)

    def test_thematic_break_mid_document(self) -> None:
        self.assert_formats(
            "Para one. Para two.\n\n---\n\nPara three. Para four.\n",
            "Para one.\nPara two.\n\n---\n\nPara three.\nPara four.\n",
        )

    def test_unclosed_frontmatter_is_thematic_break(self) -> None:
        # No closing `---` means no frontmatter: the first line is a thematic
        # break and the following lines are an ordinary paragraph.
        self.assert_formats(
            "---\nOpening paragraph starts here. Second sentence follows.\n\n"
            "Body para. More text.\n",
            "---\nOpening paragraph starts here.\nSecond sentence follows.\n\n"
            "Body para.\nMore text.\n",
        )

    def test_digit_start_sentences_split(self) -> None:
        self.assert_formats(
            "It shipped. 3.11 was released. It works.\n",
            "It shipped.\n3.11 was released.\nIt works.\n",
        )
        self.assert_formats(
            "It ended. 2024 was a good year. Done now.\n",
            "It ended.\n2024 was a good year.\nDone now.\n",
        )

    def test_etc_ending_a_sentence_splits(self) -> None:
        self.assert_formats(
            "We bought apples, etc. Next sentence follows. Done.\n",
            "We bought apples, etc.\nNext sentence follows.\nDone.\n",
        )

    def test_stray_backtick_never_splits_following_text(self) -> None:
        self.assert_passthrough("Text with `stray backtick. Next sentence. More.\n")
        self.assert_formats(
            "Text with `stray\nbacktick here. Next sentence.\n",
            "Text with `stray backtick here. Next sentence.\n",
        )

    def test_text_starting_with_period(self) -> None:
        self.assert_formats(
            ".Degenerate start. Next sentence.\n",
            ".Degenerate start.\nNext sentence.\n",
        )

    def test_long_url_and_autolinks(self) -> None:
        self.assert_formats(
            "See https://example.com/foo.bar. Next sentence here.\n",
            "See https://example.com/foo.bar.\nNext sentence here.\n",
        )
        self.assert_formats(
            "Visit <https://example.com/a.b> now. Done today.\n",
            "Visit <https://example.com/a.b> now.\nDone today.\n",
        )
        self.assert_formats(
            "Contact <user@example.com> today. Next sentence.\n",
            "Contact <user@example.com> today.\nNext sentence.\n",
        )

    def test_inline_html_with_periods(self) -> None:
        self.assert_formats(
            'Text with <a href="https://example.com/a.b">link text.</a> '
            "Next sentence here. More.\n",
            'Text with <a href="https://example.com/a.b">link text.</a> '
            "Next sentence here.\nMore.\n",
        )
        self.assert_formats(
            'Text <span title="a. B">word</span> continues. Next sentence.\n',
            'Text <span title="a. B">word</span> continues.\nNext sentence.\n',
        )

    def test_reference_style_and_inline_links(self) -> None:
        self.assert_formats(
            "Use [link][id] here. Next sentence follows.\n\n[id]: https://example.com/path\n",
            "Use [link][id] here.\nNext sentence follows.\n\n[id]: https://example.com/path\n",
        )
        self.assert_formats(
            "See [the docs](https://example.com/a.b) now. Next sentence.\n",
            "See [the docs](https://example.com/a.b) now.\nNext sentence.\n",
        )

    def test_empty_list_items(self) -> None:
        self.assert_passthrough("-\n")
        self.assert_formats("-\n- Item text. More.\n", "-\n- Item text.\n  More.\n")


class TestUniversalProperties(FormatTestCase):
    def test_idempotence_and_word_preservation_across_fixtures(self) -> None:
        fixtures: list[tuple[str, str, bool]] = [
            ("para", "One wraps\nwrap. Two here. Three.\n", False),
            ("bullets", "- One. Two.\n- Three. Four.\n", False),
            ("nested", "- Outer. More.\n  - Inner. More inner.\n", True),
            ("quote", "> Quoted one. Quoted two.\n> More quoted.\n", True),
            ("html", "<div>\nText. More.\n</div>\n\nBody. Next.\n", False),
            ("indented", "Intro.\n\n    code. x\n\nAfter. Done.\n", False),
            (
                "linkref",
                '[id]: https://example.com "T. M"\n\nUse [x][id]. Done.\n',
                False,
            ),
            ("table", "A | B\n--- | ---\n1 | 2.5\n", True),
            ("task", "- [ ] Job. More.\n", False),
            ("loose", "- One. Two.\n\n- Three. Four.\n", False),
            ("lazy", "- Start here\nlazy line. Next.\n", True),
            ("crlf", "Head one. Head two.\r\n\r\nBody. More.\r\n", False),
            ("empty", "", True),
            ("setext", "Title. Sub\n===\n\nBody. More.\n", False),
            ("fence-list", "- Item.\n  ```\n  code. x\n  ```\n", True),
            ("digit", "Done. 3.11 shipped. Works.\n", False),
            ("etc", "Fruit, etc. Next follows. Done.\n", False),
        ]
        for name, src, passthrough in fixtures:
            with self.subTest(name=name):
                out = format_markdown(src)
                self.assertEqual(format_markdown(out), out)
                if passthrough:
                    self.assertEqual(out, src)
                else:
                    self.assertEqual(src.split(), out.split())


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.dir = Path(self._tmpdir.name)

    def run_main(self, *args: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = md_format.main(list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def write(self, name: str, content: str) -> Path:
        path = self.dir / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_no_args_exits_zero_silently(self) -> None:
        code, out, _err = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(out, "")

    def test_nonexistent_file_exits_two(self) -> None:
        missing = self.dir / "missing.md"
        code, _out, err = self.run_main(str(missing))
        self.assertEqual(code, 2)
        self.assertIn(str(missing), err)

    def test_invalid_utf8_exits_two(self) -> None:
        path = self.dir / "bad.md"
        path.write_bytes(b"Para \xff invalid.\n")
        code, _out, _err = self.run_main(str(path))
        self.assertEqual(code, 2)

    def test_directory_as_arg_exits_two(self) -> None:
        code, _out, _err = self.run_main(str(self.dir))
        self.assertEqual(code, 2)

    def test_check_noncanonical_exits_one_with_diagnostics(self) -> None:
        path = self.write("doc.md", "Para one. Para two.\n\n- Item one. Item two.\n")
        code, out, _err = self.run_main(str(path))
        self.assertEqual(code, 1)
        self.assertIn(f"{path}:1:", out)
        self.assertIn(f"{path}:3:", out)
        self.assertIn("paragraph", out)
        self.assertIn("list block", out)

    def test_check_canonical_exits_zero_silently(self) -> None:
        path = self.write(
            "doc.md", "Para one.\nPara two.\n\n- Item one.\n  Item two.\n"
        )
        code, out, err = self.run_main(str(path))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_write_makes_check_pass(self) -> None:
        path = self.write("doc.md", "Para one. Para two.\n")
        code, _out, _err = self.run_main("--write", str(path))
        self.assertEqual(code, 0)
        self.assertEqual(path.read_text(encoding="utf-8"), "Para one.\nPara two.\n")
        code_after, out_after, _err_after = self.run_main(str(path))
        self.assertEqual(code_after, 0)
        self.assertEqual(out_after, "")

    def test_write_on_canonical_file_is_byte_identical(self) -> None:
        path = self.write("doc.md", "Para one.\nPara two.\n")
        before = path.read_bytes()
        code, _out, _err = self.run_main("--write", str(path))
        self.assertEqual(code, 0)
        self.assertEqual(path.read_bytes(), before)

    def test_script_subprocess_smoke(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT_PATH)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
