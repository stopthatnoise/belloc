"""HTML / XHTML → блокі. Агульны для файлаў .html, EPUB і старонак з сеціва.

Блокі: h1–h6, p, blockquote, li, pre, table, img/figure (alt і подпіс);
унутры — *курсіў*, **тлусты**, спасылкі застаюцца тэкстам. script, style,
nav, head не чытаюцца.

Зноскі: элемент з epub:type / role footnote, endnote, rearnote (або aside)
не ідзе ў тэкст — яго змест становіцца азначэннем [^id] у тым блоку, дзе на
яго спасылаюцца (`epub:type="noteref"`, role doc-noteref або спасылка на
#id такой зноскі). Зноска без спасылкі выходзіць асобным блокам.
"""
from __future__ import annotations

import os
import posixpath
import re
from html.parser import HTMLParser
from urllib.parse import unquote

from belloc.documents import Block, Note
from belloc.documents.readers import Source, clean

BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "pre", "blockquote", "figcaption",
              "dt", "dd", "td", "th", "tr", "div", "section", "article", "body", "figure", "table",
              "aside", "header", "footer", "main"}
# унутры ячэйкі табліцы ці пункта спіса яны не разрываюць блок
INNER_TAGS = {"p", "div", "section", "article", "figure", "figcaption", "dt", "dd", "aside",
              "header", "footer", "main"}
SKIP_TAGS = {"script", "style", "nav", "head", "svg", "math", "template", "noscript"}
NOTE_TYPES = {"footnote", "endnote", "rearnote", "doc-footnote", "doc-endnote"}
VOID = {"br", "img", "hr", "meta", "link", "input", "col", "wbr", "source"}
SAFE_NAME = re.compile(r"[^\w.-]+")


def _types(attrs: dict) -> set[str]:
    return set((attrs.get("epub:type", "") + " " + attrs.get("role", "")).split())


class _Parser(HTMLParser):
    def __init__(self, name: str, load_image=None):
        super().__init__(convert_charrefs=True)
        self.name = name                  # файл для якароў (ch01.xhtml)
        self.load_image = load_image      # src → bytes | None
        self.blocks: list[Block] = []
        self.images: dict[str, bytes] = {}
        self.notes: dict[str, list[str]] = {}   # id → тэкст зноскі
        self.title = ""
        self.stack: list[str] = []
        self.skip = 0                     # глыбіня ўнутры script/style/…
        self.note_depth = 0               # глыбіня ўнутры зноскі
        self.note_id = None
        self.buf: list[str] = []          # тэкст бягучага блока
        self.kind = "p"
        self.anchor = ""
        self.quote = 0
        self.count = 0
        self.in_title = False
        self.row: list[str] | None = None
        self.rows: list[list[str]] = []
        self.ref_inner: dict[str, str] = {}   # метка → тэкст спасылкі
        self.labels: dict[str, str] = {}      # метка → ключ зноскі
        self.pending_ref = None
        self.ref_noteref = False
        self.qualify = False              # EPUB: ключ зноскі — файл#id (id паўтараюцца па главах)
        self.in_cell = False
        self.li = 0

    def note_key(self, href: str) -> str:
        """Ключ зноскі па href спасылкі ці id элемента (у бягучым файле)."""
        path, _, frag = href.rpartition("#") if "#" in href else ("", "", href)
        if not self.qualify:
            return frag
        here = posixpath.dirname(self.name)
        target = posixpath.normpath(posixpath.join(here, unquote(path))) if path else self.name
        return f"{target}#{frag}"

    def label(self, key: str) -> str:
        file, _, frag = key.rpartition("#")
        stem = posixpath.splitext(posixpath.basename(file))[0]
        lab = SAFE_NAME.sub("-", f"{stem}-{frag}" if stem else frag)
        self.labels[lab] = key
        return lab

    def new_para(self):
        """Тэкст пасля блока — новы абзац са сваім якарам."""
        self.kind = "p"
        self.count += 1
        self.anchor = f"{self.name}:{self.count}"

    # -- блокі
    def flush(self):
        text = "".join(self.buf)
        self.buf = []
        if self.note_depth:
            self.notes.setdefault(self.note_id, []).append(clean(text))
            return
        text = clean(text.replace("\n", " ")) if self.kind != "pre" else text.strip("\n")
        if not text:
            return
        if self.kind in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = "#" * int(self.kind[1]) + " " + text
        elif self.kind == "li":
            text = "- " + text
        elif self.kind == "pre":
            text = "```\n" + text + "\n```"
        if self.quote and self.kind != "pre":
            text = "> " + text
        self.blocks.append(Block("", text, self.anchor))

    def start_block(self, tag, attrs):
        self.flush()
        self.kind = tag
        self.count += 1
        ident = attrs.get("id")
        self.anchor = f"{self.name}#{ident}" if ident else f"{self.name}:{self.count}"

    def handle_starttag(self, tag, attrs_list):
        attrs = {k: (v or "") for k, v in attrs_list}
        if tag not in VOID:
            self.stack.append(tag)
        if self.skip or tag in SKIP_TAGS:
            if tag == "title":
                self.in_title = True
            if tag in SKIP_TAGS and tag not in VOID:
                self.skip += 1
            return
        types = _types(attrs)
        if self.note_depth:
            if tag not in VOID:
                self.note_depth += 1
        elif ((types & NOTE_TYPES or tag == "aside") and attrs.get("id")) and tag not in VOID:
            # зноска (у HTML без epub:type — aside з id); aside без id — звычайны тэкст
            self.flush()
            self.note_depth = 1
            self.note_id = self.note_key(attrs["id"])
            return
        if tag == "a" and not self.note_depth and ("noteref" in types or "doc-noteref" in types
                                                   or "#" in attrs.get("href", "")):
            self.pending_ref = (self.note_key(attrs.get("href", "")), len(self.buf))
            self.ref_noteref = bool({"noteref", "doc-noteref"} & types)
        if self.note_depth:
            if tag in ("p", "br", "li"):
                self.buf.append("\n")
            return
        if tag in INNER_TAGS and (self.in_cell or self.li):
            self.buf.append(" ")
        elif tag == "blockquote":
            self.flush()
            self.new_para()
            self.quote += 1
        elif tag in ("tr",):
            self.flush()
            self.row = []
        elif tag in ("td", "th"):
            self.buf = []
            self.in_cell = True
        elif tag in BLOCK_TAGS:
            if tag == "li":
                self.li += 1
            self.start_block(tag, attrs)
        elif tag == "br":
            self.buf.append(" ")
        elif tag in ("em", "i"):
            self.buf.append("*")
        elif tag in ("strong", "b"):
            self.buf.append("**")
        elif tag == "img":
            self.image(attrs)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        # закрыць да адпаведнага тэга (HTML дазваляе прапушчаныя </p>)
        if tag not in self.stack:
            return
        while self.stack:
            top = self.stack.pop()
            self._end(top)
            if top == tag:
                break

    def _end(self, tag):
        if tag == "title":
            self.in_title = False
        if self.skip:
            if tag in SKIP_TAGS:
                self.skip -= 1
            return
        if self.note_depth:
            if self.note_depth == 1:
                self.flush_note_end()       # пакуль глыбіня 1: тэкст ідзе ў зноску
            self.note_depth -= 1
            return
        if tag == "a" and self.pending_ref:
            key, at = self.pending_ref
            self.pending_ref = None
            inner = "".join(self.buf[at:]).strip()
            # спасылка на зноску: сам нумар ([1], 1, *) замяняецца меткай
            if key.rpartition("#")[2] and (self.ref_noteref or re.fullmatch(r"\[?[\d*†‡]{1,4}\]?", inner)):
                lab = self.label(key)
                del self.buf[at:]
                self.buf.append(f"[^{lab}]")
                self.ref_inner[lab] = inner
        elif tag in ("em", "i"):
            self._close_inline("*")
        elif tag in ("strong", "b"):
            self._close_inline("**")
        elif tag in INNER_TAGS and (self.in_cell or self.li):
            self.buf.append(" ")
        elif tag == "blockquote":
            self.flush()
            self.quote = max(0, self.quote - 1)
            self.new_para()
        elif tag in ("td", "th"):
            if self.row is not None:
                self.row.append(clean("".join(self.buf)).replace("|", "\\|"))
            self.buf = []
            self.in_cell = False
        elif tag == "tr":
            if self.row:
                self.rows.append(self.row)
            self.row = None
        elif tag == "table":
            self.table()
            self.new_para()
        elif tag in BLOCK_TAGS:
            self.flush()
            if tag == "li":
                self.li = max(0, self.li - 1)
            self.new_para()

    def flush_note_end(self):
        self.flush()
        self.note_id = None

    def _close_inline(self, mark):
        # пусты курсіў (<i></i>) не пакідае «**»
        if self.buf and self.buf[-1] == mark:
            self.buf.pop()
        else:
            self.buf.append(mark)

    def table(self):
        self.flush()
        if not self.rows:
            return
        width = max(len(r) for r in self.rows)
        rows = [r + [""] * (width - len(r)) for r in self.rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        self.blocks.append(Block("", "\n".join(lines), self.anchor))
        self.rows = []

    def image(self, attrs):
        src = attrs.get("src", "")
        if not src or src.startswith("data:"):
            return
        if not re.match(r"[a-z][a-z0-9+.-]*:", src):
            src = unquote(src)              # «old%20mill.png» → файл «old mill.png»
        data = self.load_image(src) if self.load_image else None
        name = SAFE_NAME.sub("_", posixpath.basename(src.split("?")[0])) or "image"
        if data is not None:
            base, ext = os.path.splitext(name)
            n = 1
            while name in self.images and self.images[name] != data:
                n += 1
                name = f"{base}-{n}{ext}"
            self.images[name] = data
            path = f"images/{name}"
        else:
            path = src
        alt = clean(attrs.get("alt", ""))
        self.flush()
        self.count += 1
        self.blocks.append(Block("", f"![{alt}](<{path}>)" if " " in path else f"![{alt}]({path})",
                                 f"{self.name}:{self.count}"))

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.skip:
            return
        self.buf.append(data)

    def finish(self):
        self.flush()
        # азначэнні зносак — у блок, дзе на іх спасылаюцца
        placed = set()
        for b in self.blocks:
            for label in re.findall(r"\[\^([^\]\s]+)\]", b.body):
                key = self.labels.get(label)
                if key not in self.notes:
                    # спасылка з нумарам, але не на зноску — вяртаецца тэкстам
                    b.body = b.body.replace(f"[^{label}]", self.ref_inner.get(label, ""), 1)
                elif key not in placed:
                    b.notes.append(Note(label, note_text(self.notes[key])))
                    placed.add(key)
        for key, text in self.notes.items():
            if key not in placed and any(text):
                anchor = key if self.qualify else f"{self.name}#{key}"
                self.blocks.append(Block("", "", anchor, [Note(self.label(key), note_text(text))]))


def note_text(parts: list[str]) -> str:
    """Тэкст зноскі без зваротнай спасылкі (↩, ↑) і нумара ў пачатку."""
    text = "\n\n".join(t for t in parts if t)
    text = re.sub(r"\s*[↩↑⤴]︎?\s*$", "", text)
    return re.sub(r"^\[?\d{1,4}\]?[.)]?\s+", "", text).strip()


def parse_html(text: str, name: str = "", load_image=None) -> Source:
    p = _Parser(name, load_image)
    p.feed(text)
    p.close()
    p.finish()
    meta = {"title": clean(p.title)} if p.title.strip() else {}
    return Source(p.blocks, p.images, meta)


def read(path: str, **_) -> Source:
    folder = os.path.dirname(os.path.abspath(path))

    def load_image(src):
        if re.match(r"[a-z]+:", src):
            return None
        full = os.path.normpath(os.path.join(folder, src.split("?")[0]))
        if not full.startswith(folder + os.sep) or not os.path.isfile(full):
            return None
        with open(full, "rb") as f:
            return f.read()

    with open(path, encoding="utf-8", errors="replace") as f:
        return parse_html(f.read(), os.path.basename(path), load_image)
