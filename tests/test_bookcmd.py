"""Каманды кніг (bookcmd): new → extract → check → build на маленькім арыгінале Markdown.

    python -X utf8 -m unittest discover -s tests
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import book as books  # noqa: E402
from belloc import bookcmd, documents  # noqa: E402

ORIGINAL = """# Chapter one

First paragraph.[^1]

[^1]: A note.

Second paragraph.

# Chapter two

Third paragraph.
"""

TRANSLATION = {
    "ch1": ["# Раздзел першы", "Першы абзац.[^1]\n\n[^1]: Заўвага.", "Другі абзац."],
    "ch2": ["# Раздзел другі", "Трэці абзац."],
}

META = {
    "title": "Маё апавяданне", "original_title": "My Story", "original_language": "en",
    "author": {"name": "John Doe", "be": "Джон Доў"},
    "contributors": [{"name": "Claude Opus 5.5", "role": "translator"}],
    "source": {"edition": "Тэст, 2026"},
    "units": [{"id": "ch1", "start": "p1"}, {"id": "ch2", "start": "p4"}],
}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def quiet(fn, *args, **kw):
    out = io.StringIO()
    with redirect_stdout(out):
        code = fn(*args, **kw)
    return code, out.getvalue()


class BookCmdTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_local = os.environ.get("BELLOC_LOCAL")
        os.environ["BELLOC_LOCAL"] = os.path.join(self.tmp, "local")
        orig = os.path.join(self.tmp, "story.md")
        with open(orig, "w", encoding="utf-8", newline="\n") as f:
            f.write(ORIGINAL)
        _, self.out = quiet(bookcmd.new, "doe-story", orig, root=os.path.join(self.tmp, "books"))
        self.dir = os.path.join(self.tmp, "books", "doe-story")
        with open(os.path.join(self.dir, "book.json"), encoding="utf-8") as f:
            raw = json.load(f)
        raw.update(META)
        raw.pop("english_title")
        with open(os.path.join(self.dir, "book.json"), "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False)
        self.book = books.load(self.dir)

    def tearDown(self):
        if self.old_local is None:
            os.environ.pop("BELLOC_LOCAL", None)
        else:
            os.environ["BELLOC_LOCAL"] = self.old_local
        shutil.rmtree(self.tmp)

    def translate(self):
        for uid, texts in TRANSLATION.items():
            tr = documents.load(self.book.translation(uid))
            self.assertEqual(len(tr), len(texts))
            parts = [f"<!-- {b.id} #{b.orig_hash} -->\n\n{t}" for b, t in zip(tr, texts)]
            with open(self.book.translation(uid), "w", encoding="utf-8", newline="\n") as f:
                f.write("\n\n".join(parts) + "\n")

    def test_new(self):
        self.assertTrue(os.path.isfile(os.path.join(self.book.local, "original", "story.md")))
        self.assertNotIn("cover", self.book.raw)          # вокладку ніхто не выбраў — не пішам яе за чалавека
        self.assertEqual(self.book.raw["original"], "story.md")
        with self.assertRaises(SystemExit):
            quiet(bookcmd.new, "doe-story", root=os.path.join(self.tmp, "books"))     # ужо ёсць
        for bad in ("Story", "story", "doe_story"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                quiet(bookcmd.new, bad, root=os.path.join(self.tmp, "books"))
        with self.assertRaises(SystemExit):
            quiet(bookcmd.new, "doe-other", "http://example.com/a.pdf", root=os.path.join(self.tmp, "books"))

    def test_extract_split_check(self):
        code, out = quiet(bookcmd.extract, self.book)
        self.assertEqual(code, 0)
        self.assertIn("ch1: 3 блокаў, нарыхтоўка перакладу", out)
        self.assertIn("ch2: 2 блокаў", out)
        self.assertTrue(os.path.isfile(self.book.source("_all")))
        code, out = quiet(bookcmd.check, self.book)
        self.assertEqual(code, 1)
        self.assertIn("перакладзена блокаў: 0 з 5", out)
        self.translate()
        code, out = quiet(bookcmd.check, self.book)
        self.assertEqual(code, 0, out)
        self.assertIn("перакладзена блокаў: 5 з 5; памылак: 0", out)
        # split не перазапісвае пераклад
        quiet(bookcmd.split, self.book)
        self.assertIn("Першы абзац", read(self.book.translation("ch1")))

    def test_split_aligns_source_to_merged_translation(self):
        """Пераклад зроблены па выпраўленым арыгінале (два абзацы зліты): split зводзіць свежы арыгінал."""
        from belloc.documents import Block
        from belloc.documents.translation import short_hash
        quiet(bookcmd.extract, self.book)
        src = documents.load(self.book.source("ch1"))
        merged = Block(src[1].id, src[1].body + " " + src[2].body, "", src[1].notes + src[2].notes)
        with open(self.book.translation("ch1"), "w", encoding="utf-8", newline="\n") as f:
            f.write(f"<!-- {src[0].id} #{short_hash(src[0])} -->\n\n# Раздзел першы\n\n"
                    f"<!-- {src[1].id} #{short_hash(merged)} -->\n\nПершы абзац.[^1] Другі абзац.\n\n[^1]: Заўвага.\n")
        self.translate_unit("ch2")
        code, out = quiet(bookcmd.split, self.book)
        self.assertIn("ch1: 3 блокаў → 2 па перакладзе, супалі 2", out)
        code, out = quiet(bookcmd.check, self.book)
        self.assertEqual(code, 0, out)
        self.assertIn("перакладзена блокаў: 4 з 4; памылак: 0", out)

    def translate_unit(self, uid):
        tr = documents.load(self.book.translation(uid))
        parts = [f"<!-- {b.id} #{b.orig_hash} -->\n\n{t}" for b, t in zip(tr, TRANSLATION[uid])]
        with open(self.book.translation(uid), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n\n".join(parts) + "\n")

    def test_check_warns_unverified_places(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        with open(os.path.join(self.dir, "glossary.json"), "w", encoding="utf-8") as f:
            json.dump({"places": {
                "Motele": {"bel": "Моталь"},
                "Pinsk": {"bel": "Пінск", "status": "verified", "sources": ["https://be.wikipedia.org/wiki/Пінск"]},
            }}, f, ensure_ascii=False)
        code, out = quiet(bookcmd.check, self.book)
        self.assertEqual(code, 0, out)                  # папярэджанне, не памылка
        self.assertIn("месца без праверкі — Motele → Моталь", out)
        self.assertNotIn("Pinsk", out)
        self.assertIn("месцаў без праверкі: 1", out)

    def test_check_warns_draft_names_in_text(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        with open(os.path.join(self.dir, "glossary.json"), "w", encoding="utf-8") as f:
            json.dump({"terms": {
                "paragraph": {"bel": "абзац", "status": "draft"},          # ёсць у тэксце (і як «абзаца» было б)
                "chapter": {"bel": "Глава", "status": "draft"},            # няма
                "note": {"bel": "заўвага", "status": "verified", "sources": ["https://example.org"]},
                "second": {"bel": "Другі"},                                # тэрмін без status — не сумненне
            }, "places": {"Para": {"bel": "трэці"}}}, f, ensure_ascii=False)   # месца без праверкі; «Трэці» — вялікая
        code, out = quiet(bookcmd.check, self.book)
        self.assertEqual(code, 0, out)                  # папярэджанне, не памылка
        self.assertIn("назва-чарнавік у тэксце — paragraph → абзац (ch1/p2, ch1/p3, ch2/p2)", out)
        self.assertIn("назва-чарнавік у тэксце — Para → трэці (ch2/p2)", out)
        self.assertNotIn("chapter", out)
        self.assertNotIn("second", out)
        self.assertIn("назваў-чарнавікоў у тэксце: 2", out)

    def test_check_glossary_errors(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        with open(os.path.join(self.dir, "glossary.json"), "w", encoding="utf-8") as f:
            json.dump({"places": {"Pinsk": {"bel": "Пінск", "status": "done",
                                            "sources": ["http://example.org"]}}}, f, ensure_ascii=False)
        code, out = quiet(bookcmd.check, self.book)
        self.assertEqual(code, 1, out)                  # тыя ж памылкі, што `belloc glossary`
        self.assertIn("невядомы status «done» [памылка]", out)
        self.assertIn("крыніца не https", out)
        self.assertIn("памылак: 2", out)

    def test_glossary_action(self):
        import argparse
        with open(os.path.join(self.dir, "glossary.json"), "w", encoding="utf-8") as f:
            json.dump({"places": {"Pinsk": {"bel": "Пінск"}}}, f, ensure_ascii=False)
        args = argparse.Namespace(action="glossary", book=self.dir, check=False)
        code, out = quiet(bookcmd.run, args, [])
        self.assertEqual(code, 0, out)
        self.assertIn("Пінск", read(os.path.join(self.book.build, "glossary.md")))
        self.assertIn("месцаў без праверкі", out)
        args.check = True
        self.assertEqual(quiet(bookcmd.run, args, [])[0], 0)

    def test_facts_units_and_run(self):
        from belloc import facts
        quiet(bookcmd.extract, self.book)
        self.translate()
        units = bookcmd.facts_units(self.book)
        self.assertEqual(units["ch1/p2"], ("First paragraph.[^1]\nA note.", "Першы абзац.[^1]\nЗаўвага."))
        record = {"unit": "ch1/p2", "kind": "place", "claim": "якое месца", "status": "confirmed",
                  "sources": ["https://example.org"], "source_quote": "First paragraph",
                  "translation_quote": "Першы абзац"}
        with open(self.book.local_path("facts.json"), "w", encoding="utf-8") as f:
            json.dump([record], f, ensure_ascii=False)
        code, _ = quiet(facts.run, self.book.local_path("facts.json"), lambda: bookcmd.facts_units(self.book), False)
        self.assertEqual(code, 0)
        record["translation_quote"] = "Іншы абзац"     # пераклад змяніўся — запіс састарэлы
        with open(self.book.local_path("facts.json"), "w", encoding="utf-8") as f:
            json.dump([record], f, ensure_ascii=False)
        code, _ = quiet(facts.run, self.book.local_path("facts.json"), lambda: bookcmd.facts_units(self.book), False)
        self.assertEqual(code, 1)

    def test_check_without_source(self):
        with self.assertRaises(SystemExit) as cm:
            quiet(bookcmd.check, self.book)
        self.assertIn("extract", str(cm.exception))

    def test_stamp(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        path = self.book.translation("ch2")
        text = read(path)
        stripped = text.replace(" #" + documents.load(path)[1].orig_hash, "")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(stripped)
        self.assertIsNone(documents.load(path)[1].orig_hash or None)
        quiet(bookcmd.check, self.book, stamp=True)
        self.assertTrue(documents.load(path)[1].orig_hash)

    def test_build(self):
        quiet(bookcmd.extract, self.book)
        with self.assertRaises(SystemExit):
            quiet(bookcmd.build, self.book, ["md"])                       # пераклад пусты
        self.translate()
        code, out = quiet(bookcmd.build, self.book, ["md", "epub"])
        self.assertEqual(code, 0, out)
        stem = os.path.join(self.book.build, "Majo apaviadannie — Džon Doŭ")
        self.assertIn("Першы абзац", read(stem + ".md"))
        with zipfile.ZipFile(stem + ".epub") as z:
            names = z.namelist()
            opf = z.read("OEBPS/content.opf").decode()
        self.assertIn("OEBPS/images/cover.png", names)                   # без «cover» — чарнавік classic
        self.assertEqual(opf.count('id="title"'), 1)                       # epubcheck RSC-005
        with self.assertRaises(SystemExit):
            quiet(bookcmd.build, self.book, ["docx"])

    @unittest.skipUnless(__import__("importlib").util.find_spec("typst"), "typst не ўсталяваны")
    def test_build_pdf(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        code, out = quiet(bookcmd.build, self.book, ["pdf"])
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.book.build, "Majo apaviadannie — Džon Doŭ.pdf"), "rb") as f:
            self.assertEqual(f.read(5), b"%PDF-")

    def test_fonts_builtin_not_checked(self):
        self.book.raw["fonts"] = {"text": "Libertinus Serif"}
        got = bookcmd.fonts(self.book, [], get=lambda url: self.fail("сетка"))
        self.assertEqual(got["text"], ["Libertinus Serif"])
        self.assertIn("Libertinus Serif", got["unchecked"])
        self.assertEqual(bookcmd.fonts(self.book.__class__("x", "", "", {}), [])["paths"], [])

    def test_extract_images_in_source_images(self):
        from belloc.documents import readers
        real = readers.read

        def fake(path, **opts):
            src = real(path, **opts)
            src.images = {"fig1.png": b"PNG1", "images/fig2.png": b"PNG2"}
            return src
        readers.read = fake
        try:
            quiet(bookcmd.extract, self.book)
        finally:
            readers.read = real
        for name, data in (("fig1.png", b"PNG1"), ("fig2.png", b"PNG2")):
            with open(self.book.local_path("source", "images", name), "rb") as f:
                self.assertEqual(f.read(), data)

    def test_extract_bad_scheme(self):
        self.book.raw["original"] = "http://example.com/book.html"
        with self.assertRaises(SystemExit) as cm:
            quiet(bookcmd.extract, self.book)
        self.assertIn("https://", str(cm.exception))

    def test_check_bad_units_no_traceback(self):
        quiet(bookcmd.extract, self.book)
        for units, notes in (([{"start": "p1"}], {}), ([{"id": "../x"}], {}), (META["units"], [])):
            with self.subTest(units=units, notes=notes):
                self.book.raw.update(units=units, notes=notes)
                code, out = quiet(bookcmd.check, self.book)
                self.assertEqual(code, 1)
                self.assertIn("book.json: «", out)

    def test_draft_without_original(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        shutil.rmtree(self.book.local_path("source"))
        with self.assertRaises(SystemExit):
            quiet(bookcmd.build, self.book, ["md"])
        code, out = quiet(bookcmd.build, self.book, ["md"], draft=True)
        self.assertIn("праверка прапушчаная", out)
        self.assertTrue(os.path.isfile(os.path.join(self.book.build, "Majo apaviadannie — Džon Doŭ.md")))

    def test_draft_bad_cover(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        self.book.raw["cover"] = {"preset": "nope"}
        with self.assertRaises(SystemExit) as cm:
            quiet(bookcmd.build, self.book, ["epub"], draft=True)
        self.assertIn("вокладка", str(cm.exception))

    def test_design_warnings(self):
        def has(*words):
            got = " | ".join(bookcmd.design(self.book))
            return [w in got for w in words]
        self.assertEqual(has("чарнавік", "без выявы", "няма «fonts»"), [True, False, True])
        os.makedirs(self.book.path("images"))
        with open(self.book.path("images", "a.png"), "wb") as f:
            f.write(b"PNG")
        self.book.raw["fonts"] = {"text": "Noto Serif"}
        self.assertEqual(has("без выявы", "images/", "fonts.title"), [True, True, True])
        self.book.raw["cover"] = {"ornament": {"seed": 1}}
        self.assertEqual(has("без выявы"), [False])                       # кампазіцыя — таксама выбар выявы
        self.book.raw["cover"] = {"status": "final", "image": "images/a.png", "credit": "X"}
        self.book.raw["fonts"] = {"title": "Noto Serif", "text": "Noto Serif"}
        self.assertEqual(bookcmd.design(self.book), [])

    def test_design_in_check_and_build(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        code, out = quiet(bookcmd.check, self.book)
        self.assertEqual(code, 0, out)                                    # папярэджанне, не памылка
        self.assertRegex(out, r"вокладка: чарнавік[^\n]*\[папярэджанне\]")
        code, out = quiet(bookcmd.build, self.book, ["md"])
        self.assertNotIn("вокладка: чарнавік", out)                       # MD без вокладкі і шрыфтоў
        code, out = quiet(bookcmd.build, self.book, ["cover"])
        self.assertEqual(code, 0, out)
        self.assertIn("вокладка: чарнавік", out)
        self.assertIn(f"усё будзе набрана {bookcmd.TYPST_DEFAULT}", out)
        with open(os.path.join(self.book.build, "Majo apaviadannie — Džon Doŭ.cover.png"), "rb") as f:
            self.assertEqual(f.read(4), b"\x89PNG")
        code, out = quiet(bookcmd.build, self.book, ["cover"], draft=True)
        self.assertNotIn("вокладка: чарнавік", out)

    def test_fonts_chains(self):
        no_net = lambda url: self.fail("сетка")    # noqa: E731
        self.book.raw["fonts"] = {"extra": "Libertinus Serif"}
        got = bookcmd.fonts(self.book, [], get=no_net)
        self.assertEqual(got["text"], [bookcmd.TYPST_DEFAULT, "Libertinus Serif"])
        self.book.raw["fonts"] = {"title": "Libertinus Serif"}
        got = bookcmd.fonts(self.book, [], get=no_net)
        self.assertEqual((got["title"], got["text"]), (["Libertinus Serif"], []))
        self.assertIn("fonts.text", got["unchecked"])

    def test_ranges(self):
        self.assertEqual(bookcmd._ranges([1, 2, 3, 5, 7, 8]), "1–3, 5, 7–8")


if __name__ == "__main__":
    unittest.main()
