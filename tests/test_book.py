"""The Pulse Notes book (tools/build_book.py): its Markdown, its numbering and its contents."""
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_book as bb  # noqa: E402


def convert(src, number="3"):
    ctx = bb.Ctx(number, f"ch-{number}")
    return bb.markdown_to_html(src, ctx), ctx


class Markdown(unittest.TestCase):
    def test_title_and_numbered_sections(self):
        html, ctx = convert("# 3. Numbers and units\n\nIntro.\n\n## Arithmetic\n\nText.\n\n## Converting\n\n### Detail\n")
        assert ctx.title == "Numbers and units"
        assert ctx.sections == [("ch-3-s1", "Arithmetic"), ("ch-3-s2", "Converting")]
        assert '<h2 id="ch-3-s1"><span class="secnum">Section 3.1:</span> Arithmetic</h2>' in html
        assert "<h3>Detail</h3>" in html

    def test_inline_markup_is_escaped_and_formatted(self):
        html, _ = convert("Use `a < b` and **bold** and *soft* with <tags> & [a link](https://x.org).")
        assert "<code>a &lt; b</code>" in html
        assert "<strong>bold</strong>" in html and "<em>soft</em>" in html
        assert "&lt;tags&gt; &amp;" in html
        assert '<a href="https://x.org">a link</a>' in html

    def test_code_output_tables_lists_quotes_and_comments(self):
        src = ("<!-- run: no -->\n```pulse\nvar dose = 16 kg * 15 mg/kg; // per dose\n```\n\n```output\n240 mg\n```\n\n"
               "| A | B |\n| :--- | :--- |\n| `x|y` | two |\n\n- one\n  more\n- two\n\n1. first\n2. second\n\n> careful\n")
        html, _ = convert(src)
        assert "run: no" not in html
        assert '<span class="kw">var</span>' in html and '<span class="un">mg</span>' in html
        assert '<span class="com">// per dose</span>' in html
        assert '<div class="outlabel">Output</div><pre>240 mg</pre>' in html
        assert "<td><code>x|y</code></td><td>two</td>" in html
        assert "<ul><li>one more</li><li>two</li></ul>" in html
        assert "<ol><li>first</li><li>second</li></ol>" in html
        assert "<blockquote>careful</blockquote>" in html

    def test_pictures_use_the_screenshots(self):
        ctx = bb.Ctx("32", "ch-32", shots={"editor": "file:///tmp/editor.jpg"})
        html = bb.markdown_to_html("![The editor](shot:editor)\n\n![Not taken](shot:nothing)\n", ctx)
        assert '<img src="file:///tmp/editor.jpg"' in html and "<figcaption>The editor</figcaption>" in html
        assert "Picture: nothing" in html

    def test_links_to_other_chapters_stay_inside_the_book(self):
        target = os.path.join(ROOT, "docs", "guide", "11-privacy.md")
        ctx = bb.Ctx("3", "ch-3", links={os.path.normpath(target): "ch-11"}, src_dir=os.path.join(ROOT, "docs", "guide"))
        html = bb.markdown_to_html("See [privacy](11-privacy.md#top) and [elsewhere](../SPEC.md).", ctx)
        assert '<a href="#ch-11">privacy</a>' in html
        assert "elsewhere" in html and "SPEC.md" not in html

    def test_every_file_in_the_plan_exists_and_guide_numbers_are_kept(self):
        plan = bb.book_plan()
        for part in plan:
            for kind, path in part["chapters"]:
                assert os.path.exists(path), path
        guide = [os.path.basename(p) for _, p in plan[0]["chapters"]]
        assert guide == sorted(os.path.basename(p) for p in bb.guide_files())
        assert len(bb.usecase_folders()) >= 3

    def test_the_argon_tour_asks_only_for_pictures_the_shots_script_takes(self):
        with open(os.path.join(ROOT, "docs", "book", "argon-tour.md"), encoding="utf-8") as fh:
            wanted = set(re.findall(r"\(shot:(\w+)\)", fh.read()))
        with open(os.path.join(ROOT, "tools", "book", "shots.cjs"), encoding="utf-8") as fh:
            taken = set(re.findall(r'shot\("(\w+)"', fh.read()))
        assert wanted and wanted <= taken, wanted - taken


class WholeBook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp(prefix="book-test-")
        out = os.path.join(tmp, "pulse-notes.pdf")
        assert bb.main(["--html-only", "--out", out]) == 0
        with open(os.path.join(tmp, "pulse-notes.html"), encoding="utf-8") as fh:
            cls.book = fh.read()

    def test_the_whole_book_has_contents_parts_and_chapters(self):
        assert "<h1>Contents</h1>" in self.book
        for part in ("Part I: The Pulse language", "Part II: Argon, the Pulse IDE", "Part III:", "Appendices:"):
            assert part in self.book
        assert "Chapter 0: " in self.book and "Chapter 31: " in self.book
        assert "Chapter 32: Argon: a guided tour" in self.book
        assert "Appendix A: Command-line reference" in self.book
        # the guide's own chapter numbers are kept, so "see chapter 11" in the text is right
        assert re.search(r"Chapter 11: [^<]*privacy", self.book, re.I)
        # every contents line points at something in the book
        for anchor in re.findall(r'<a href="#([\w-]+)">', self.book):
            assert f"id='{anchor}'" in self.book or f'id="{anchor}"' in self.book, anchor

    def test_use_case_chapters_show_real_output(self):
        assert "Use case 1: A paediatric emergency department" in self.book
        assert "passed, 0 failed" in self.book
        assert "OK to prescribe" in self.book          # medication safety runs with its recorded AI answers


if __name__ == "__main__":
    unittest.main()
