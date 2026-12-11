"""EPUB 3, сабраны ўручную (zipfile).

    mimetype, META-INF/container.xml
    OEBPS/content.opf     метаданыя: назва з alternate-script (арыгінал, англійская),
                          аўтар пісьмом арыгінала з беларускай формай і file-as, удзельнікі
    OEBPS/nav.xhtml       змест (загалоўкі 1–2 узроўню) і арыенціры
    OEBPS/cover.xhtml     вокладка, калі ёсць (PNG/JPEG)
    OEBPS/title.xhtml     тытул
    OEBPS/<частка>.xhtml  тэкст; спасылкі на зноскі [1] … [N] (epub:type="noteref")
    OEBPS/notes.xhtml     зноскі ў канцы кнігі са зваротнымі спасылкамі
    OEBPS/colophon.xhtml  «Пра выданне», пазнака «нейрапераклад», шрыфты і іх ліцэнзіі
    OEBPS/fonts/*.ttf     шрыфты для пісьменстваў, якіх можа не быць у чытанцы (іўрыт…):
                          fonts — функцыя «знакі кнігі → [fonts.embed.Embedded]»

Зваротная спасылка зноскі — «↑» (ёсць у WGL4, значыць, амаль ва ўсіх шрыфтах
чытанак), а не «↩», які ў многіх чытанках — квадрат.

Файл аднолькавы пры аднолькавым уваходзе (дата — параметр).
"""
from __future__ import annotations

import datetime as dt
import io
import os
import uuid
import zipfile
from html import escape

from belloc.documents.writers import Manuscript, colophon, grouped, is_rtl, plain
from belloc.fonts.embed import css as embed_css

XHTML_NS = 'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
         ".svg": "image/svg+xml", ".webp": "image/webp"}
RELATORS = {"author": "aut", "editor": "edt", "translator": "trl", "illustrator": "ill"}
CSS = """\
body { font-family: serif; line-height: 1.45; margin: 0 4%; }
h1, h2, h3, h4, h5, h6 { font-weight: normal; text-align: center; line-height: 1.2; }
h1 { font-size: 1.6em; margin: 2em 0 1.5em; }
h2 { font-size: 1.3em; margin: 1.5em 0 1em; }
p { margin: 0; text-indent: 1.2em; text-align: justify; }
blockquote p, figure p, li p, .notes p, .colophon p { text-indent: 0; }
.title p { text-indent: 0; text-align: center; }
blockquote { margin: 1em 2em; }
figure { margin: 1em 0; text-align: center; }
figure img { max-width: 100%; }
figcaption { font-size: 0.9em; }
table { border-collapse: collapse; margin: 1em auto; }
td, th { border: 1px solid #888; padding: 0.2em 0.5em; }
a.noteref { text-decoration: none; }
.title { text-align: center; margin-top: 25%; }
.title .author { font-size: 1.2em; margin-bottom: 2em; }
.title .book { font-size: 1.8em; margin-bottom: 0.5em; }
.title .original { margin-top: 4em; }
.notes li { margin-bottom: 0.6em; }
.colophon p { margin-bottom: 0.4em; }
.cover { margin: 0; padding: 0; text-align: center; }
.cover img { max-width: 100%; max-height: 100%; }
"""


COVER_EXT = {"image/png": ".png", "image/jpeg": ".jpg"}


def part_file(part: str) -> str:
    """Файл часткі; прыстаўка — каб id «notes», «title»… не перапісалі старонкі кнігі."""
    return f"part-{part}.xhtml"


def _x(text: str) -> str:
    return escape(text, quote=True)


def _inline(nodes, part: str, numbers: dict) -> str:
    out = []
    for n in nodes:
        kind = n[0]
        if kind == "text":
            out.append(_x(n[1]))
        elif kind == "em":
            out.append(f"<em>{_inline(n[1], part, numbers)}</em>")
        elif kind == "strong":
            out.append(f"<strong>{_inline(n[1], part, numbers)}</strong>")
        elif kind == "link":
            out.append(f'<a href="{_x(n[1])}">{_inline(n[2], part, numbers)}</a>')
        elif kind == "br":
            out.append("<br/>")
        elif kind == "note":
            num = numbers[(part, n[1])]
            out.append(f'<sup><a class="noteref" epub:type="noteref" role="doc-noteref" id="r{num}" '
                       f'href="notes.xhtml#n{num}">[{num}]</a></sup>')
    return "".join(out)


def _page(title: str, body: str, kind: str = "") -> str:
    section = f' epub:type="{kind}"' if kind else ""
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html {XHTML_NS} xml:lang="be" lang="be">\n'
            f'<head><meta charset="utf-8"/><title>{_x(title)}</title>'
            f'<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
            f'<body{section}>\n{body}\n</body>\n</html>\n')


def _lang_attrs(lang: str) -> str:
    if not lang:
        return ""
    return f' xml:lang="{_x(lang)}" lang="{_x(lang)}"' + (' dir="rtl"' if is_rtl(lang) else "")


def _part(ms: Manuscript, part: str, blocks, numbers: dict, images: dict) -> tuple[str, list]:
    """XHTML часткі і загалоўкі для nav [(узровень, id, тэкст)]."""
    html, heads = [], []
    for b, st in grouped(blocks):
        kind = st[0]
        if kind == "heading":
            hid = f"{part}-{b.id}"
            level = st[1]
            html.append(f'<h{level} id="{hid}">{_inline(st[2], part, numbers)}</h{level}>')
            heads.append((level, hid, plain(st[2])))
        elif kind == "paragraph":
            html.append(f"<p>{_inline(st[1], part, numbers)}</p>")
        elif kind == "quote":
            inner = "".join(f"<p>{_inline(p, part, numbers)}</p>" for p in st[1])
            html.append(f"<blockquote>{inner}</blockquote>")
        elif kind == "list":
            tag = "ol" if st[1] else "ul"
            start = f' start="{st[2][0][1]}"' if st[1] and st[2][0][1] not in (None, 1) else ""
            items = "".join(f"<li>{_inline(item[2], part, numbers)}</li>" for item in st[2])
            html.append(f"<{tag}{start}>{items}</{tag}>")
        elif kind == "image":
            _, alt, src, caption = st
            cap = f"<figcaption>{_inline(caption, part, numbers)}</figcaption>" if caption else ""
            html.append(f'<figure><img src="{_x(images[src])}" alt="{_x(alt)}"/>{cap}</figure>')
        elif kind == "table":
            rows, header = st[1], st[2]
            out = []
            for i, row in enumerate(rows):
                cell = "th" if header and i == 0 else "td"
                out.append("<tr>" + "".join(f"<{cell}>{_inline(c, part, numbers)}</{cell}>" for c in row) + "</tr>")
            head = f"<thead>{out[0]}</thead>" if header and out else ""
            body = "".join(out[1:] if header else out)
            html.append(f"<table>{head}<tbody>{body}</tbody></table>")
        elif kind == "code":
            html.append(f"<pre>{_x(st[1])}</pre>")
    return "\n".join(html), heads


def _nav(ms: Manuscript, heads: list, has_notes: bool) -> str:
    """Змест: два ўзроўні, пачынаючы з самага высокага загалоўка ў кнізе."""
    top = min((h[1] for h in heads), default=1)
    toc, open_sub, under_top = [], False, False
    for file, level, hid, text in heads:
        if level > top + 1:
            continue
        link = f'<a href="{file}#{hid}">{_x(text) or "—"}</a>'
        if level == top or not under_top:
            under_top = level == top
            if open_sub:
                toc[-1] += "</ol>"
                open_sub = False
            if toc:
                toc[-1] += "</li>"
            toc.append(f"<li>{link}")
        else:
            if not open_sub:
                toc[-1] += "<ol>"
                open_sub = True
            toc[-1] += f"<li>{link}</li>"
    if open_sub:
        toc[-1] += "</ol>"
    if toc:
        toc[-1] += "</li>"
    if has_notes:
        toc.append('<li><a href="notes.xhtml">Зноскі</a></li>')
    toc.append('<li><a href="colophon.xhtml">Пра выданне</a></li>')
    if not heads:
        toc.insert(0, f'<li><a href="title.xhtml">{_x(ms.title)}</a></li>')
    first = heads[0][0] if heads else "title.xhtml"
    body = (f'<nav epub:type="toc" role="doc-toc" id="toc"><h1>Змест</h1><ol>{"".join(toc)}</ol></nav>\n'
            f'<nav epub:type="landmarks" hidden="hidden"><ol>'
            f'<li><a epub:type="titlepage" href="title.xhtml">Тытул</a></li>'
            f'<li><a epub:type="bodymatter" href="{first}">Тэкст</a></li></ol></nav>')
    return _page("Змест", body)


def _opf(ms: Manuscript, manifest: list, spine: list, identifier: str, modified: dt.datetime) -> str:
    meta, author = ms.meta, ms.author
    lang = ms.original_language
    m = [f'<dc:identifier id="bookid">{_x(identifier)}</dc:identifier>',
         f'<dc:title id="title">{_x(ms.title)}</dc:title>',
         '<meta refines="#title" property="title-type">main</meta>']
    if meta.get("original_title"):
        m.append(f'<meta refines="#title" property="alternate-script" xml:lang="{_x(lang)}">'
                 f'{_x(meta["original_title"])}</meta>')
    if meta.get("english_title") and lang != "en":
        m.append(f'<meta refines="#title" property="alternate-script" xml:lang="en">{_x(meta["english_title"])}</meta>')
    if ms.subtitle:
        m += [f'<dc:title id="subtitle">{_x(ms.subtitle)}</dc:title>',
              '<meta refines="#subtitle" property="title-type">subtitle</meta>']
    creator_lang = f' xml:lang="{_x(lang)}"' if lang else ""
    m += [f'<dc:creator id="author"{creator_lang}>{_x(author.get("name", ""))}</dc:creator>',
          '<meta refines="#author" property="role" scheme="marc:relators">aut</meta>']
    if author.get("be"):
        m.append(f'<meta refines="#author" property="alternate-script" xml:lang="be">{_x(author["be"])}</meta>')
    if author.get("file_as"):
        m.append(f'<meta refines="#author" property="file-as">{_x(author["file_as"])}</meta>')
    for i, c in enumerate(meta.get("contributors", []), 1):
        m += [f'<dc:contributor id="c{i}">{_x(c["name"])}</dc:contributor>',
              f'<meta refines="#c{i}" property="role" scheme="marc:relators">{RELATORS[c["role"]]}</meta>']
    m.append("<dc:language>be</dc:language>")
    source = meta.get("source", {})
    src = " ".join(x for x in (source.get("edition", ""), source.get("url", "")) if x)
    if src:
        m.append(f"<dc:source>{_x(src)}</dc:source>")
    m.append("<dc:description>Нейрапераклад на беларускую мову.</dc:description>")
    m.append(f'<meta property="dcterms:modified">{modified.strftime("%Y-%m-%dT%H:%M:%SZ")}</meta>')
    items = "\n    ".join(
        f'<item id="{i}" href="{_x(h)}" media-type="{t}"{f" properties={chr(34)}{p}{chr(34)}" if p else ""}/>'
        for i, h, t, p in manifest)
    refs = "\n    ".join(f'<itemref idref="{i}"/>' for i in spine)
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" '
            'xml:lang="be">\n'
            '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n    '
            + "\n    ".join(m) +
            f'\n  </metadata>\n  <manifest>\n    {items}\n  </manifest>\n'
            f'  <spine>\n    {refs}\n  </spine>\n</package>\n')


def render(ms: Manuscript, cover: bytes | None = None, cover_type: str = "image/png",
           identifier: str = "", modified: dt.datetime | None = None, fonts=None) -> dict[str, bytes]:
    """Файлы EPUB {шлях у архіве → байты} (без mimetype).

    fonts(знакі) → [Embedded] — шрыфты для іншых пісьменстваў у тэксце (fonts.embed.for_text);
    знакі — увесь тэкст старонак, назвы і «Пра выданне».
    """
    ms.check()
    numbers = ms.note_numbers()
    images, convert = _core_images(ms.images())
    modified = (modified or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    if not identifier:
        identifier = "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL,
                                                  f"belloc-book:{ms.meta.get('original_title', '')}:"
                                                  f"{ms.author.get('name', '')}:{ms.title}"))
    files: dict[str, bytes] = {}
    manifest = [("nav", "nav.xhtml", "application/xhtml+xml", "nav"), ("css", "style.css", "text/css", "")]
    spine: list[str] = []

    def add(name: str, text: str, item_id: str, props: str = "", in_spine: bool = True):
        files["OEBPS/" + name] = text.encode("utf-8")
        manifest.append((item_id, name, "application/xhtml+xml", props))
        if in_spine:
            spine.append(item_id)

    if cover:
        if cover_type not in COVER_EXT:
            raise ValueError(f"вокладка — PNG або JPEG, а не {cover_type}")
        ext = COVER_EXT[cover_type]
        files[f"OEBPS/images/cover{ext}"] = cover
        manifest.append(("cover-image", f"images/cover{ext}", cover_type, "cover-image"))
        add("cover.xhtml", _page(ms.title, f'<div class="cover"><img src="images/cover{ext}" '
                                           f'alt="{_x("Вокладка: " + ms.title)}"/></div>', "cover"), "cover")

    orig = ms.meta.get("original_title", "")
    title = ['<section class="title" epub:type="titlepage">']
    if ms.author.get("be"):
        title.append(f'<p class="author">{_x(ms.author["be"])}</p>')
    title.append(f'<h1 class="book">{_x(ms.title)}</h1>')
    if ms.subtitle:
        title.append(f'<p class="subtitle">{_x(ms.subtitle)}</p>')
    if orig:
        title.append(f'<p class="original"{_lang_attrs(ms.original_language)}>{_x(orig)}</p>')
        title.append(f'<p{_lang_attrs(ms.original_language)}>{_x(ms.author.get("name", ""))}</p>')
    title.append("</section>")
    add("title.xhtml", _page(ms.title, "\n".join(title)), "titlepage")     # id «title» — у dc:title

    heads = []
    for i, (part, blocks) in enumerate(ms.parts, 1):
        body, part_heads = _part(ms, part, blocks, numbers, images)
        name = part_file(part)
        heads += [(name, *h) for h in part_heads]
        page_title = part_heads[0][2] if part_heads else ms.title
        add(name, _page(page_title, f'<section epub:type="bodymatter chapter">\n{body}\n</section>'), f"part{i}")

    notes = ms.notes()
    if notes:
        where = {part: part_file(part) for part, _ in ms.parts}
        items = []
        for num, part, _, paras in notes:
            texts = [_inline(p, part, numbers) for p in paras] or [""]
            texts[-1] += f' <a href="{where[part]}#r{num}" role="doc-backlink" aria-label="назад да тэксту">↑</a>'
            items.append(f'<li id="n{num}" epub:type="endnote">' + "".join(f"<p>{t}</p>" for t in texts) + "</li>")
        add("notes.xhtml", _page("Зноскі", '<section class="notes" epub:type="endnotes" role="doc-endnotes">'
                                            f'<h1>Зноскі</h1><ol>{"".join(items)}</ol></section>', "backmatter"),
            "notes")

    rows_data = colophon(ms)
    embedded = []
    if fonts:
        seen = "".join(b.decode("utf-8") for n, b in files.items() if n.endswith(".xhtml"))
        seen += _nav(ms, heads, bool(notes)) + "".join(label + value for label, value in rows_data)
        embedded = fonts(seen)
    if embedded:
        rows_data.append(("Шрыфты", "; ".join(f"{f.family}" + (f" ({f.license})" if f.license else "")
                                             for f in embedded)))
    rows = "\n".join(f"<p><strong>{_x(label)}:</strong> {_x(value)}</p>" for label, value in rows_data)
    add("colophon.xhtml", _page("Пра выданне", f'<section class="colophon" epub:type="colophon">'
                                               f"<h1>Пра выданне</h1>\n{rows}</section>"), "colophon")

    files["OEBPS/nav.xhtml"] = _nav(ms, heads, bool(notes)).encode("utf-8")
    files["OEBPS/style.css"] = (CSS + embed_css(embedded)).encode("utf-8")
    for n, f in enumerate(embedded, 1):
        files["OEBPS/fonts/" + f.file] = f.data
        manifest.append((f"font{n}", "fonts/" + f.file, "font/ttf", ""))
    for n, (src, name) in enumerate(sorted(images.items(), key=lambda x: x[1]), 1):
        with open(ms.image_path(src), "rb") as f:
            data = f.read()
        files["OEBPS/" + name] = _to_png(data) if src in convert else data
        ext = os.path.splitext(name)[1].lower()
        manifest.append((f"img{n}", name, MEDIA.get(ext, "application/octet-stream"), ""))
    files["OEBPS/content.opf"] = _opf(ms, manifest, spine, identifier, modified).encode("utf-8")
    files["META-INF/container.xml"] = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        '  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        '</rootfiles>\n</container>\n').encode("utf-8")
    return files


def _core_images(images: dict[str, str]) -> tuple[dict[str, str], set[str]]:
    """Выявы не з асноўных тыпаў EPUB (TIFF, BMP, AVIF…) → PNG: інакш EPUB несапраўдны.

    Вяртае новыя імёны і src, якія трэба канвертаваць.
    """
    out, convert = dict(images), set()
    used = {n.lower() for n in images.values()}
    for src, name in images.items():
        stem, ext = os.path.splitext(name)
        if ext.lower() in MEDIA:
            continue
        new, i = f"{stem}.png", 1
        while new.lower() in used:
            i += 1
            new = f"{stem}-{i}.png"
        used.add(new.lower())
        out[src] = new
        convert.add(src)
    return out, convert


def _to_png(data: bytes) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im.seek(0)                                   # TIFF з некалькімі старонкамі — першая
        if im.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
    return buf.getvalue()


def write(ms: Manuscript, path: str, **opts) -> str:
    files = render(ms, **opts)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    stamp = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(path, "w") as z:
        info = zipfile.ZipInfo("mimetype", stamp)
        z.writestr(info, "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        for name in sorted(files, key=lambda n: (n != "META-INF/container.xml", n)):
            info = zipfile.ZipInfo(name, stamp)
            z.writestr(info, files[name], compress_type=zipfile.ZIP_DEFLATED)
    return path
