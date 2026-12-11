"""PDF праз Typst (PyPI-пакет typst): зноскі ўнізе старонкі, вокладка — старонка 1.

Крыніца Typst складаецца тут жа; тэкст экрануецца (кожны знак разметкі —
праз «\\»), так што ні адзін знак перакладу не стане камандай. Шрыфты — толькі
з font_paths (сістэмныя ігнаруюцца, каб вынік не залежаў ад камп’ютара);
без іх — убудаваныя ў Typst (Libertinus Serif, New Computer Modern, DejaVu Sans
Mono: кірыліца ёсць, іўрыта няма).

Метаданыя: Typst `set document` (назва, аўтар пісьмом арыгінала, апісанне),
потым XMP праз pypdf: dc:title на be / мове арыгінала / en, dc:creator,
dc:contributor, dc:language, dc:source.
"""
from __future__ import annotations

import datetime as dt
import io
import os
import re
import shutil
import tempfile

from belloc.documents.writers import Manuscript, colophon, grouped, is_rtl

TYPST_SPECIAL = set("\\#*_`$<>@[]()~/=-+.'\":")
PAGE = {"width": "140mm", "height": "210mm", "margin": "(x: 18mm, top: 20mm, bottom: 22mm)"}


def esc(text: str) -> str:
    """Тэкст → разметка Typst, якая дае роўна гэты тэкст."""
    return "".join("\\" + c if c in TYPST_SPECIAL else c for c in text)


def string(text: str) -> str:
    """Радковы літарал Typst."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "") + '"'


class _Renderer:
    def __init__(self, ms: Manuscript):
        self.ms = ms
        self.notes = {}
        for part, blocks in ms.parts:
            for b in blocks:
                for n in b.notes:
                    self.notes[(part, n.label)] = n.text
        self.images = ms.images()

    def inline(self, nodes, part: str) -> str:
        out = []
        for n in nodes:
            kind = n[0]
            if kind == "text":
                out.append(esc(n[1]))
            elif kind == "em":
                out.append(f"#emph[{self.inline(n[1], part)}]")
            elif kind == "strong":
                out.append(f"#strong[{self.inline(n[1], part)}]")
            elif kind == "link":
                out.append(f"#link({string(n[1])})[{self.inline(n[2], part)}]")
            elif kind == "br":
                out.append("#linebreak()")
            elif kind == "note":
                from belloc.documents.writers import paragraphs
                paras = paragraphs(self.notes[(part, n[1])])
                body = "#parbreak()".join(self.inline(p, part) for p in paras)
                out.append(f"#footnote[{body}]")
        return "".join(out)

    def blocks(self, part: str, blocks) -> list[str]:
        out = []
        prev = None
        for b, st in grouped(blocks):
            kind = st[0]
            if kind == "heading":
                # загаловак адразу пасля загалоўка (частка → яе назва → раздзел) — на той жа старонцы
                follow = "#follow-heading.update(true)\n" if prev == "heading" else ""
                out.append(f"{follow}#heading(level: {st[1]})[{self.inline(st[2], part)}]")
            elif kind == "paragraph":
                out.append(self.inline(st[1], part))
            elif kind == "quote":
                inner = "\n\n".join(self.inline(p, part) for p in st[1])
                out.append(f"#quote(block: true)[{inner}]")
            elif kind == "list":
                items = ", ".join(f"[{self.inline(i[2], part)}]" for i in st[2])
                if st[1]:
                    start = st[2][0][1] or 1
                    out.append(f"#enum(start: {start}, {items})")
                else:
                    out.append(f"#list({items})")
            elif kind == "image":
                _, alt, src, caption = st
                img = f"image({string(self.images[src])}, alt: {string(alt)}, width: 100%, fit: \"contain\")"
                cap = f", caption: [{self.inline(caption, part)}]" if caption else ""
                out.append(f"#figure({img}{cap})")
            elif kind == "table":
                rows, header = st[1], st[2]
                cols = max((len(r) for r in rows), default=1)
                cells = []
                for i, row in enumerate(rows):
                    row = row + [[]] * (cols - len(row))
                    line = ", ".join(f"[{self.inline(c, part)}]" for c in row)
                    cells.append(f"table.header({line})" if header and i == 0 else line)
                out.append(f"#table(columns: {cols}, {', '.join(cells)})")
            elif kind == "code":
                out.append(f"#raw({string(st[1])}, block: true)")
            prev = kind
        return out


def source(ms: Manuscript, cover: str = "", fonts: list[str] | None = None,
           date: dt.datetime | None = None, cover_page: str = "", title_fonts: list[str] | None = None) -> str:
    """Крыніца Typst для кнігі. cover — імя файла выявы вокладкі ў каранёвай папцы;
    cover_page — гатовая старонка вокладкі (writers.cover), яна замест выявы; title_fonts —
    шрыфты загалоўкаў і тытула (па змаўчанні — як тэкст)."""
    meta, author = ms.meta, ms.author
    lang = ms.original_language.split("-")[0].lower()    # Typst: толькі код ISO 639
    r = _Renderer(ms)
    date = date or dt.datetime.now(dt.timezone.utc)
    font = f", font: ({', '.join(string(f) for f in fonts)},)" if fonts else ""
    title_font = f"({', '.join(string(f) for f in title_fonts + (fonts or []))},)" if title_fonts else ""
    head = [
        f"#set document(title: {string(ms.title)}, author: ({string(author.get('name', ''))},), "
        f"description: {string('Нейрапераклад на беларускую мову')}, "
        f"date: datetime(year: {date.year}, month: {date.month}, day: {date.day}))",
        f'#set text(lang: "be", size: 10.5pt{font})',
        f"#set page(width: {PAGE['width']}, height: {PAGE['height']}, margin: {PAGE['margin']})",
        "#set par(justify: true, first-line-indent: (amount: 1.2em, all: true), spacing: 0.65em)",   # водступ і пасля загалоўка
        "#show heading: set align(center)",
        "#show heading: set text(weight: \"regular\")",
        *([f"#show heading: set text(font: {title_font})"] if title_font else []),
        # загаловак 1-га ўзроўню пачынае старонку, калі толькі ён не ідзе адразу за іншым загалоўкам
        "#let follow-heading = state(\"follow-heading\", false)",
        "#show heading.where(level: 1): it => context { if follow-heading.get() { v(1em) } else "
        "{ pagebreak(weak: true); v(12%) }; text(size: 1.4em, it); v(1.5em); follow-heading.update(false) }",
        "#show heading.where(level: 2): set text(size: 1.15em)",
        "#show quote.where(block: true): set pad(x: 1.5em)",
        # водступ — толькі ў абзацах тэксту: зноскі, цытаты, подпісы, спісы, табліцы — без яго (як у EPUB)
        *(f"#show {el}: set par(first-line-indent: 0pt)" for el in
          ("footnote.entry", "quote.where(block: true)", "figure", "list", "enum", "table")),
        "#show table: it => align(center, it)",
        "#set footnote.entry(separator: line(length: 30%, stroke: 0.4pt))",
    ]
    body = []
    if cover_page:
        body.append(cover_page)
    elif cover:
        body.append(f"#page(margin: 0pt, numbering: none)[#image({string(cover)}, width: 100%, height: 100%, "
                    f"fit: \"cover\", alt: {string('Вокладка: ' + ms.title)})]")
    title = [f"#set text(font: {title_font})"] if title_font else []
    title.append("#v(20%)")
    if author.get("be"):
        title.append(f"#text(size: 1.3em)[{esc(author['be'])}]\n#v(2em)")
    title.append(f"#text(size: 2em)[{esc(ms.title)}]")
    if ms.subtitle:
        title.append(f"#v(0.5em)\n#text(size: 1.2em)[{esc(ms.subtitle)}]")
    if meta.get("original_title"):
        d = ", dir: rtl" if is_rtl(lang) else ""
        title.append(f"#v(1fr)\n#text(lang: {string(lang)}{d})[{esc(meta['original_title'])}]"
                     f"#linebreak()#text(lang: {string(lang)}{d})[{esc(author.get('name', ''))}]\n#v(2em)")
    body.append("#page(numbering: none)[#set align(center)\n#set par(first-line-indent: 0pt)\n" + "\n".join(title) + "]")
    body.append('#set page(numbering: "1", number-align: center)')
    for i, (part, blocks) in enumerate(ms.parts):
        if i:
            body.append("#pagebreak(weak: true)")
        body += r.blocks(part, blocks)
    rows = "\n".join(f"#strong[{esc(label)}:] {esc(value)}#linebreak()" for label, value in colophon(ms))
    body.append(f"#pagebreak(weak: true)\n#heading(level: 1, outlined: true)[Пра выданне]\n"
                f"#set par(first-line-indent: 0pt, justify: false)\n{rows}")
    return "\n".join(head) + "\n\n" + "\n\n".join(body) + "\n"


def xmp(pdf: bytes, ms: Manuscript) -> bytes:
    """Дапісвае XMP: назвы на трох мовах, аўтар пісьмом арыгінала, удзельнікі, крыніца."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.xmp import XmpInformation

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    info = writer.xmp_metadata or XmpInformation.create()
    meta, lang = ms.meta, ms.original_language
    titles = {"x-default": ms.title, "be": ms.title}
    if meta.get("original_title") and lang:
        titles[lang] = meta["original_title"]
    if meta.get("english_title") and lang != "en":
        titles["en"] = meta["english_title"]
    info.dc_title = titles
    info.dc_creator = [ms.author.get("name", "")]
    info.dc_contributor = [c["name"] for c in meta.get("contributors", [])]
    info.dc_language = ["be"]
    source = meta.get("source", {})
    src = " ".join(x for x in (source.get("edition", ""), source.get("url", "")) if x)
    if src:
        info.dc_source = src
    info.dc_description = {"x-default": "Нейрапераклад на беларускую мову.",
                           "be": "Нейрапераклад на беларускую мову."}
    writer.xmp_metadata = info
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def render(ms: Manuscript, cover: bytes | None = None, cover_ext: str = ".png", fonts: list[str] | None = None,
           font_paths: list[str] | None = None, date: dt.datetime | None = None,
           cover_page=None, title_fonts: list[str] | None = None) -> tuple[bytes, list[str]]:
    """(PDF, папярэджанні Typst). fonts — назвы сямействаў па парадку, font_paths — папкі са шрыфтамі;
    cover — выява вокладкі, cover_page — вектарная вокладка (writers.cover.Cover), яна замест выявы."""
    import typst

    ms.check()
    date = (date or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    root = tempfile.mkdtemp(prefix="belloc-pdf-")
    try:
        for src, name in ms.images().items():
            dst = os.path.join(root, *name.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(ms.image_path(src), dst)
        cover_name = ""
        if cover_page is not None:
            for name, path in cover_page.files.items():
                shutil.copyfile(path, os.path.join(root, name))
        elif cover:
            cover_name = "cover" + cover_ext
            with open(os.path.join(root, cover_name), "wb") as f:
                f.write(cover)
        main = os.path.join(root, "main.typ")
        with open(main, "w", encoding="utf-8", newline="\n") as f:
            f.write(source(ms, cover_name, fonts, date, cover_page.markup if cover_page is not None else "",
                           title_fonts))
        try:
            pdf, warnings = typst.compile_with_warnings(main, root=root, font_paths=font_paths or [],
                                                        ignore_system_fonts=True, timestamp=int(date.timestamp()))
        except typst.TypstError as e:
            raise RuntimeError(f"Typst: {e.message}\n{getattr(e, 'diagnostic', '')}") from None
    finally:
        shutil.rmtree(root, ignore_errors=True)
    notes = [re.sub(r"\s+", " ", str(getattr(w, "message", w))) for w in warnings or []]
    return xmp(pdf, ms), notes


def write(ms: Manuscript, path: str, **opts) -> list[str]:
    """Піша PDF; вяртае папярэджанні Typst (напр. знакаў няма ў шрыфтах)."""
    pdf, warnings = render(ms, **opts)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(pdf)
    return warnings
