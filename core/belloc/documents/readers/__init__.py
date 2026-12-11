"""Чытальнікі: файл або старонка ў сеціве → блокі арыгінала.

Кожны фармат — асобны модуль з функцыяй `read(path, **opts) -> Source`, як
рухавікі ў engines/. Вынік — плынь блокаў з якарамі (старонкі PDF, шлях да
элемента), выявы для `images/` і метаданыя, калі файл іх мае.

    pdf   — тэкставы пласт (pdfminer.six), OCR праз Tesseract для старонак без яго
    epub  — XHTML па парадку spine, зноскі EPUB 3 (noteref / footnote)
    docx  — абзацы, загалоўкі, зноскі, выявы з апісаннем
    html  — файл .html / .htm
    url   — галоўны тэкст старонкі (trafilatura), без меню і рэкламы; файл па
            https:// (PDF, EPUB…) спампоўваецца і чытаецца чытальнікам свайго фармату
    md, txt

Залежнасці — у extra `documents` (pypdf, pdfminer.six, trafilatura); EPUB,
DOCX, HTML, Markdown чытаюцца без іх. Вынік чытальніка — чарнавік: тэкставы
пласт сканаў (асабліва з OCR) трэба зверыць з выявамі старонак.

Ідэнтыфікатары блокаў тут скразныя (p1, p2…); на часткі кніга дзеліцца пазней.
"""
from __future__ import annotations

import importlib
import io
import os
import re
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field

from belloc.documents import Block

READERS = {
    ".pdf": "pdf", ".epub": "epub", ".docx": "docx", ".html": "html", ".htm": "html",
    ".xhtml": "html", ".md": "text", ".markdown": "text", ".txt": "text",
}


@dataclass
class Source:
    blocks: list[Block]
    images: dict[str, bytes] = field(default_factory=dict)   # імя ў images/ → байты
    meta: dict[str, str] = field(default_factory=dict)       # title, author, language
    pages: dict[int, str] = field(default_factory=dict)      # PDF: нумар → як вынята («text», «ocr», «empty»)


def reader_for(path: str) -> str:
    if re.match(r"https?://", path):
        return "url"
    ext = os.path.splitext(path)[1].lower()
    if ext not in READERS:
        raise ValueError(f"невядомы фармат «{ext or path}»: {', '.join(sorted(READERS))}")
    return READERS[ext]


def read(path: str, **opts) -> Source:
    """Чытае файл (ці URL) любым падыходным чытальнікам.

    Па https:// спачатку спампоўваецца сам адрас: старонка HTML ідзе ў
    чытальнік url (галоўны тэкст), а PDF, EPUB, DOCX і іншыя файлы —
    у чытальнік свайго фармату, як лакальны файл.
    """
    if re.match(r"https?://", path):
        dl = fetch(path)
        if dl.ext == ".html":
            from belloc.documents.readers import url
            src = url.read(path, page=dl.data)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                local = os.path.join(tmp, "original" + dl.ext)
                with open(local, "wb") as f:
                    f.write(dl.data)
                src = read(local, **opts)
            src.meta["source"] = path
        renumber(src.blocks)
        return src
    name = reader_for(path)
    module = importlib.import_module(f"belloc.documents.readers.{name}")
    src = module.read(path, **opts)
    renumber(src.blocks)
    return src


# ---------------------------------------------------------------- спампоўка

FETCH_LIMIT = 512 * 1024 * 1024          # байтаў: большы файл — памылка, а не поўны дыск
CONTENT_TYPES = {
    "application/pdf": ".pdf", "application/epub+zip": ".epub",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/html": ".html", "application/xhtml+xml": ".html",
    "text/markdown": ".md", "text/plain": ".txt",
}


@dataclass
class Download:
    data: bytes
    ext: str          # фармат па змесціве: .pdf, .epub, .docx, .html, .md, .txt
    name: str         # імя файла для local/…/original/ (з Content-Disposition ці адраса)


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """Перанакіраванні — толькі на https://."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.URLError(f"перанакіраванне не на https://: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url: str, limit: int) -> tuple[bytes, str, str]:
    """(байты, Content-Type, імя з Content-Disposition або «»)."""
    opener = urllib.request.build_opener(_HttpsOnly)
    req = urllib.request.Request(url, headers={"User-Agent": "belloc"})
    with opener.open(req, timeout=120) as r:
        data = r.read(limit + 1)
        ctype = r.headers.get_content_type() or ""
        name = r.headers.get_filename() or ""
    if len(data) > limit:
        raise ValueError(f"больш за {limit} байтаў: {url}")
    return data, ctype, name


def sniff(data: bytes, content_type: str = "", url: str = "") -> str:
    """Фармат файла: спачатку па змесціве, потым па Content-Type, потым па адрасе."""
    if data.startswith(b"%PDF-"):
        return ".pdf"
    if data.startswith(b"PK"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = set(z.namelist())
                if "mimetype" in names and z.read("mimetype").strip() == b"application/epub+zip":
                    return ".epub"
                if "word/document.xml" in names:
                    return ".docx"
        except zipfile.BadZipFile:
            pass
    head = data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith((b"<!doctype html", b"<html")):
        return ".html"
    if content_type in CONTENT_TYPES:
        return CONTENT_TYPES[content_type]
    ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lower()
    if ext in READERS:
        return {".htm": ".html", ".xhtml": ".html", ".markdown": ".md"}.get(ext, ext)
    raise ValueError(f"невядомы фармат файла па адрасе {url} ({content_type or 'без Content-Type'})")


def fetch(url: str, limit: int = FETCH_LIMIT, get=None) -> Download:
    """Спампоўвае https://-адрас і пазнае фармат; get — замена сеткі ў тэстах."""
    if not url.startswith("https://"):
        raise ValueError(f"адрас — толькі https://: {url}")
    data, ctype, name = (get or _download)(url, limit)
    ext = sniff(data, ctype, url)
    name = os.path.basename(name.replace("\\", "/")) if name else ""
    if not name:
        name = os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(url).path))
    stem = os.path.splitext(name)[0]
    stem = re.sub(r"[^\w.\- ]+", "_", stem).strip(" ._") or "original"
    return Download(data, ext, stem + ext)


def renumber(blocks: list[Block], start: int = 1):
    """Скразныя ідэнтыфікатары p1, p2…; меткі зносак не мяняюцца."""
    for i, b in enumerate(blocks, start):
        b.id = f"p{i}"


# ---------------------------------------------------------------- кірунак пісьма

RTL_RANGES = ((0x0590, 0x08FF), (0xFB1D, 0xFDFF), (0xFE70, 0xFEFF))
MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")


def is_rtl_char(ch: str) -> bool:
    o = ord(ch)
    return any(a <= o <= b for a, b in RTL_RANGES)


def is_rtl(text: str) -> bool:
    """Ці больш у радку літар пісьменстваў справа налева, чым астатніх."""
    rtl = sum(1 for ch in text if is_rtl_char(ch))
    ltr = sum(1 for ch in text if ch.isalpha() and not is_rtl_char(ch))
    return rtl > ltr


def visual_to_logical(visual: str) -> str:
    """Радок справа налева, сабраны па x злева направа → парадак чытання.

    Увесь радок перагортваецца, дужкі люструюцца, а ўкладкі злева направа
    (лічбы, лацінка: 1927, Minsk) вяртаюцца ў свой парадак.
    """
    s = visual[::-1].translate(MIRROR)
    # укладка — некалькі слоў запар (New York, 5 May 1927): вяртаецца цэлай
    return LTR_RUN_RE.sub(lambda m: m.group()[::-1], s)


_LTR = r"0-9A-Za-zÀ-ɏЀ-ӿ"
_LTR_WORD = rf"[{_LTR}](?:[{_LTR}.,:/%\-]*[{_LTR}])?"
LTR_RUN_RE = re.compile(rf"{_LTR_WORD}(?:\s+{_LTR_WORD})*")


def clean(text: str) -> str:
    """NFC, без кіравальных знакаў bidi і мяккіх пераносаў, адзін прабел."""
    text = unicodedata.normalize("NFC", text)
    text = re.sub("[‎‏‪-‮⁦-⁩­]", "", text)
    return re.sub(r"[ \t ]+", " ", text).strip()


def join_lines(lines: list[str]) -> str:
    """Радкі абзаца → адзін радок; перанос «сло-\\nва» складваецца."""
    out = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if out.endswith("-") and line[:1].islower() and out[-2:-1].isalpha():
            out = out[:-1] + line
        else:
            out = f"{out} {line}" if out else line
    return out
