"""Арыгінал па https://: спампоўка, фармат па змесціве, original_url і SHA-256 у book.json.

Сетка ў тэстах не патрэбна: readers._download замяняецца.

    python -X utf8 -m unittest discover -s tests
"""
import hashlib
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
from belloc import bookcmd  # noqa: E402
from belloc.documents import readers  # noqa: E402

TEXT = b"# Chapter\n\nFirst paragraph.\n\nSecond paragraph.\n"


def epub_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", "<container/>")
    return buf.getvalue()


def docx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


class Fake:
    """Замена readers._download: (байты, Content-Type, імя з Content-Disposition)."""
    def __init__(self, data, ctype="", name=""):
        self.data, self.ctype, self.name, self.calls = data, ctype, name, []

    def __call__(self, url, limit):
        self.calls.append(url)
        return self.data, self.ctype, self.name


class SniffTest(unittest.TestCase):
    def test_by_content(self):
        self.assertEqual(readers.sniff(b"%PDF-1.7 ...", "text/html"), ".pdf")
        self.assertEqual(readers.sniff(epub_bytes(), "application/octet-stream"), ".epub")
        self.assertEqual(readers.sniff(docx_bytes(), "application/zip"), ".docx")
        self.assertEqual(readers.sniff(b"\n<!DOCTYPE html><html></html>", "application/octet-stream"), ".html")

    def test_by_content_type_then_url(self):
        self.assertEqual(readers.sniff(b"plain", "text/plain"), ".txt")
        self.assertEqual(readers.sniff(b"# x", "", "https://example.com/a/book.markdown"), ".md")
        with self.assertRaises(ValueError):
            readers.sniff(b"\x00\x01", "application/octet-stream", "https://example.com/pdf/270")

    def test_fetch_name(self):
        dl = readers.fetch("https://example.com/pdf/270", get=Fake(b"%PDF-1.4"))
        self.assertEqual((dl.ext, dl.name), (".pdf", "270.pdf"))
        dl = readers.fetch("https://example.com/get?id=1", get=Fake(b"%PDF-1.4", name="../../Motele book.PDF"))
        self.assertEqual(dl.name, "Motele book.pdf")
        dl = readers.fetch("https://example.com/", get=Fake(b"%PDF-1.4"))
        self.assertEqual(dl.name, "original.pdf")

    def test_https_only(self):
        with self.assertRaises(ValueError):
            readers.fetch("http://example.com/a.pdf", get=Fake(b"%PDF-1.4"))


class ReadUrlTest(unittest.TestCase):
    def setUp(self):
        self.real = readers._download

    def tearDown(self):
        readers._download = self.real

    def test_file_by_url_uses_its_reader(self):
        # раней любы https:// ішоў у trafilatura, нават PDF і EPUB
        readers._download = Fake(TEXT, "text/markdown")
        src = readers.read("https://example.com/files/270")
        self.assertEqual([b.id for b in src.blocks], ["p1", "p2", "p3"])
        self.assertIn("First paragraph.", src.blocks[1].text)
        self.assertEqual(src.meta["source"], "https://example.com/files/270")

    def test_page_goes_to_url_reader_without_second_download(self):
        from belloc.documents.readers import url
        seen = {}
        real = url.read

        def fake(path, page=None, **_):
            seen["page"] = page
            return readers.Source([])
        readers._download = Fake(b"<!doctype html><html><body><p>x</p></body></html>", "text/html")
        url.read = fake
        try:
            readers.read("https://example.com/story")
        finally:
            url.read = real
        self.assertTrue(seen["page"].startswith(b"<!doctype html>"))


META = {
    "title": "Маё апавяданне", "original_title": "My Story", "original_language": "en",
    "author": {"name": "John Doe", "be": "Джон Доў"},
    "contributors": [{"name": "Claude Opus 5.5", "role": "translator"}],
    "source": {"edition": "Тэст, 2026"},
    "units": [{"id": "text"}],
}


def quiet(fn, *args, **kw):
    out = io.StringIO()
    with redirect_stdout(out):
        code = fn(*args, **kw)
    return code, out.getvalue()


class BookOriginalUrlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_local = os.environ.get("BELLOC_LOCAL")
        os.environ["BELLOC_LOCAL"] = os.path.join(self.tmp, "local")
        self.real = readers._download
        self.fake = readers._download = Fake(TEXT, "text/markdown", "story.md")
        self.root = os.path.join(self.tmp, "books")

    def tearDown(self):
        readers._download = self.real
        if self.old_local is None:
            os.environ.pop("BELLOC_LOCAL", None)
        else:
            os.environ["BELLOC_LOCAL"] = self.old_local
        shutil.rmtree(self.tmp)

    def make(self) -> books.Book:
        quiet(bookcmd.new, "doe-story", "https://example.com/files/1", root=self.root)
        book = books.load(os.path.join(self.root, "doe-story"))
        book.raw.update(META)
        return book

    def test_new_downloads_file_and_records_url(self):
        book = self.make()
        self.assertEqual(book.raw["original"], "story.md")
        self.assertEqual(book.raw["original_url"], "https://example.com/files/1")
        self.assertEqual(book.raw["original_sha256"], hashlib.sha256(TEXT).hexdigest())
        with open(book.local_path("original", "story.md"), "rb") as f:
            self.assertEqual(f.read(), TEXT)
        self.assertEqual(books.validate(book.raw), [])

    def test_new_page_stays_url(self):
        self.fake.data, self.fake.ctype = b"<!doctype html><html></html>", "text/html"
        quiet(bookcmd.new, "doe-story", "https://example.com/story", root=self.root)
        raw = books.load(os.path.join(self.root, "doe-story")).raw
        self.assertEqual(raw["original"], "https://example.com/story")
        self.assertNotIn("original_url", raw)

    def test_extract_downloads_missing_original(self):
        # устаноўка з README кнігі: book.json ужо ў рэпазіторыі, local/ пусты
        book = self.make()
        shutil.rmtree(book.local_path("original"))
        code, out = quiet(bookcmd.extract, book)
        self.assertEqual(code, 0)
        self.assertIn("арыгінал: https://example.com/files/1", out)
        self.assertTrue(os.path.isfile(book.local_path("original", "story.md")))
        self.assertTrue(os.path.isfile(book.source("_all")))

    def test_extract_rejects_other_file(self):
        book = self.make()
        shutil.rmtree(book.local_path("original"))
        self.fake.data = TEXT + b"changed\n"
        with self.assertRaises(SystemExit) as cm:
            quiet(bookcmd.extract, book)
        self.assertIn("SHA-256", str(cm.exception))
        self.assertFalse(os.path.exists(book.local_path("original", "story.md")))

    def test_extract_warns_on_changed_local_file(self):
        book = self.make()
        with open(book.local_path("original", "story.md"), "ab") as f:
            f.write(b"\nMore.\n")
        code, out = quiet(bookcmd.extract, book)
        self.assertIn("увага: SHA-256", out)
        self.assertEqual(self.fake.calls, ["https://example.com/files/1"])     # толькі new

    def test_missing_original_without_url(self):
        book = self.make()
        shutil.rmtree(book.local_path("original"))
        book.raw.pop("original_url")
        with self.assertRaises(SystemExit) as cm:
            quiet(bookcmd.extract, book)
        self.assertIn("original_url", str(cm.exception))

    def test_validate(self):
        raw = dict(META, original="a.pdf", original_url="http://example.com/a.pdf", original_sha256="x")
        errors = books.validate(raw)
        self.assertTrue(any("«original_url»" in e for e in errors))
        self.assertTrue(any("«original_sha256»" in e for e in errors))
        raw = dict(META, original="https://example.com/a", original_url="https://example.com/a.pdf")
        self.assertTrue(any("«original_url»" in e for e in books.validate(raw)))

    def test_validate_ocr(self):
        # «ocr» ідзе ў каманду tesseract -l: толькі коды моў
        for good in ("heb", "heb+eng", "chi_sim"):
            with self.subTest(ocr=good):
                self.assertFalse(any("«ocr»" in e for e in books.validate(dict(META, original="a.pdf", ocr=good))))
        for bad in ("", "he", "heb --psm 6", "-l", ["heb"], "HEB"):
            with self.subTest(ocr=bad):
                self.assertTrue(any("«ocr»" in e for e in books.validate(dict(META, original="a.pdf", ocr=bad))))
        from belloc.documents.readers import pdf
        with self.assertRaises(ValueError):
            pdf._ocr_page(None, "heb --psm 6")


if __name__ == "__main__":
    unittest.main()
