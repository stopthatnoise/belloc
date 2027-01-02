"""Старонка кнігі (XHTML): дзе ў ёй тэкст і як пакласці на яго месца пераклад.

Дрэва будуецца са зрухамі ў байтах: мяняюцца толькі знойдзеныя кавалкі, усё астатняе
ў файле застаецца байт у байт.

Кавалак (Segment) — абзац, загаловак, пункт спіса, ячэйка: элемент без блокаў унутры або
тэкст побач з блокам (`<li>тэкст<ol>…`). Перакладчык бачыць тэкст з кароткімі тэгамі:

  <i>, <b>, <br/>     тэг без атрыбутаў — як ёсць
  <a1>…</a1>, <x2/>   тэг з атрыбутамі або без тэксту (малюнак): сам тэг застаецца ў кнізе
  &lt;                знак «<» у тэксце кнігі (а напісанае ў ёй «&lt;» — &amp;lt;)
  [^…^]               зноска перакладчыка — толькі ў перакладзе

Абгортка вакол усяго абзаца і пустыя якары старонак не паказваюцца.
"""
from __future__ import annotations

import html
import re
from collections import Counter
from dataclasses import dataclass, field
from html.entities import name2codepoint
from xml.parsers import expat

BLOCK = frozenset("""address article aside blockquote body caption center dd details div dl dt fieldset
    figcaption figure footer form h1 h2 h3 h4 h5 h6 header hr html li main nav ol p pre section summary
    table tbody td tfoot th thead tr ul""".split())
SKIP = frozenset({"head", "script", "style", "svg", "math", "template"})
VOID = frozenset({"br", "img", "hr", "wbr", "image", "audio", "video", "object", "iframe"})
OPAQUE = VOID | SKIP                # унутр не заходзім: у радку гэта <x1/>
MEDIA = frozenset({"img", "image", "audio", "video", "object", "iframe", "svg", "math"})
# тэгі без атрыбутаў, якія перакладчык можа паставіць сам
PLAIN = frozenset("b i em strong u s sub sup small cite q code br".split())

LETTER = re.compile(r"[^\W\d_]")
PAGE_NAME = re.compile(r"\[?(?:(?:pg|p|page)\b\.?\s*)?(?:\d+|[ivxlc]+)\]?", re.I)
NOTE = re.compile(r"\[\^(.+?)\^\]", re.S)
TAG = re.compile(r"<(/?)([A-Za-z]+\d*)\s*(/?)>")
_CHUNK = re.compile(r"<!--.*?-->|<\?.*?\?>|<!\[CDATA\[(.*?)\]\]>", re.S)
_DECL = re.compile(r"""^(<\?xml[^>]*?)\s+encoding\s*=\s*["']([^"']+)["']""")


_ENTITIES = "".join(f'<!ENTITY {n} "&#{c};">' for n, c in name2codepoint.items()
                    if n not in ("lt", "gt", "amp", "quot")).encode()


class Broken(ValueError):
    """Разметка, якую нельга прачытаць або запісаць."""


class Node:
    __slots__ = ("tag", "attrs", "start", "inner", "close", "end", "kids", "has_block")

    def __init__(self, tag: str, attrs: dict, start: int, inner: int):
        self.tag, self.attrs, self.start, self.inner = tag, attrs, start, inner
        self.close = self.end = inner
        self.kids: list[Node] = []
        self.has_block = False

    @property
    def is_block(self) -> bool:
        return self.tag in BLOCK or self.has_block

    def walk(self):
        for k in self.kids:
            yield k
            yield from k.walk()


def to_utf8(raw: bytes) -> bytes:
    """Файл у UTF-8: зрухі expat — у байтах UTF-8. UTF-8 вяртаецца як ёсць."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        m = _DECL.match(raw[:200].decode("latin-1").lstrip("\ufeffï»¿"))
        if not m or m.group(2).lower().replace("-", "") in ("utf8", "usascii", "ascii"):
            return raw
        try:
            text = raw.decode(m.group(2))
        except (LookupError, UnicodeDecodeError) as e:
            raise Broken(f"кадаванне: {e}")
    return _DECL.sub(r'\1 encoding="utf-8"', text.lstrip("\ufeff")).encode("utf-8")


def _tag_end(raw: bytes, i: int) -> int:
    quote = 0
    while True:
        c = raw[i]
        if quote:
            quote = 0 if c == quote else quote
        elif c in b"\"'":
            quote = c
        elif c == 0x3E:
            return i + 1
        i += 1


def parse(raw: bytes) -> Node:
    p = expat.ParserCreate("utf-8")
    # &nbsp; і іншыя назвы HTML вядомыя і тады, калі старонка не спасылаецца на DTD
    p.UseForeignDTD(True)
    p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_ALWAYS)

    def dtd(context, *_):
        p.ExternalEntityParserCreate(context).Parse(_ENTITIES, True)
        return 1
    p.ExternalEntityRefHandler = dtd
    root = Node("#root", {}, 0, 0)
    stack = [root]

    def start(name, attrs):
        i = p.CurrentByteIndex
        node = Node(name.split(":")[-1], attrs, i, _tag_end(raw, i))
        stack[-1].kids.append(node)
        stack.append(node)

    def end(_name):
        node, i = stack.pop(), p.CurrentByteIndex
        if raw[node.inner - 2:node.inner] == b"/>":
            node.close = node.end = node.inner
        else:
            node.close, node.end = i, _tag_end(raw, i)
        node.has_block = any(k.is_block for k in node.kids)

    p.StartElementHandler, p.EndElementHandler = start, end
    try:
        p.Parse(raw, True)
    except expat.ExpatError as e:
        raise Broken(str(e))
    root.close = root.end = len(raw)
    return root


def _show(text: str) -> str:
    """Знак «<» у радку — &lt;, каб не блытаўся з тэгамі; escape() вяртае назад."""
    return re.sub(r"&((?:amp;)*lt;)", r"&amp;\1", text).replace("<", "&lt;")


def _text(raw: bytes, a: int, b: int) -> str:
    """Тэкст паміж тэгамі: без каментароў, з CDATA."""
    out, pos, s = [], 0, raw[a:b].decode("utf-8")
    for m in _CHUNK.finditer(s):
        out += [html.unescape(s[pos:m.start()]), m.group(1) or ""]
        pos = m.end()
    return _show("".join([*out, html.unescape(s[pos:])]))


def plain(text: str) -> str:
    """Тэкст без тэгаў і зносак, адным радком — для назваў і параўнання."""
    s = re.sub(r"</?[A-Za-z]+\d*\s*/?>", lambda m: " " if m.group().startswith("<br") else "", NOTE.sub("", text))
    return re.sub(r"\s+", " ", s).strip()


def escape(text: str) -> str:
    text = re.sub(r"&(amp;)?((?:amp;)*lt;)", lambda m: "&" + m[2] if m[1] else "<", text)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


@dataclass
class Alt:
    """Апісанне малюнка (атрыбут alt)."""
    start: int                  # дзе тэг малюнка
    text: str


@dataclass
class Segment:
    tag: str                    # від блока: p, h1, li…
    start: int                  # межы тэксту ў файле
    end: int
    text: str = ""
    codes: dict = field(default_factory=dict)      # a1 → межы ў файле: (адкрыццё, закрыццё)
    anchors: str = ""           # пустыя якары, што стаялі ўнутры
    alts: list[Alt] = field(default_factory=list)
    linked: bool = False        # увесь кавалак ляжыць у спасылцы


@dataclass
class Page:
    segments: list[Segment] = field(default_factory=list)
    removed: list[tuple[int, int, bytes]] = field(default_factory=list)   # элементы з drop
    dead: set[str] = field(default_factory=set)    # id, якіх у кнізе больш няма
    left: list[str] = field(default_factory=list)  # тэкст, які ў пераклад не трапіў
    has_media: bool = False


def _classes(node: Node) -> set[str]:
    return set(node.attrs.get("class", "").split())


def _ids(node: Node) -> list[str]:
    own = [node.attrs[a] for a in ("id", "name") if node.attrs.get(a)]
    return list(dict.fromkeys(own + [i for k in node.kids for i in _ids(k)]))


def _anchors(node: Node) -> str:
    return "".join(f'<span id="{html.escape(i)}"></span>' for i in _ids(node))


def _is_anchor(node: Node) -> bool:
    """Пусты элемент, патрэбны толькі як месца для спасылак."""
    return bool(_ids(node)) and all(n.tag in ("a", "span") and "href" not in n.attrs for n in (node, *node.walk()))


def _is_empty(raw: bytes, node: Node) -> bool:
    """Ні тэксту, ні малюнкаў — на любой глыбіні."""
    pos = node.inner
    for k in node.kids:
        if _text(raw, pos, k.start).strip() or k.tag in OPAQUE or not _is_empty(raw, k):
            return False
        pos = k.end
    return not _text(raw, pos, node.close).strip()


def _segment(raw: bytes, node: Node, tag: str, drop: frozenset[str]) -> Segment:
    # абгортка на ўвесь абзац: пераклад кладзецца ўнутр яе (не ў спасылку: у ёй нельга зноску)
    while (len(node.kids) == 1 and node.kids[0].tag not in OPAQUE and node.kids[0].tag != "a"
           and node.kids[0].attrs and node.kids[0].inner < node.kids[0].close and not drop & _classes(node.kids[0])
           and not (raw[node.inner:node.kids[0].start] + raw[node.kids[0].end:node.close]).strip()):
        node = node.kids[0]
    seg = Segment(tag, node.inner, node.close)
    out: list[str] = []

    def add(n: Node):
        pos = n.inner
        for k in n.kids:
            out.append(_text(raw, pos, k.start))
            pos = k.end
            if drop & _classes(k):
                seg.anchors += _anchors(k)
                continue
            if k.tag in OPAQUE or _is_empty(raw, k):
                if k.tag == "br" and not k.attrs:
                    out.append("<br/>")
                elif _is_anchor(k):
                    seg.anchors += raw[k.start:k.end].decode("utf-8")
                else:
                    code = f"x{len(seg.codes) + 1}"
                    seg.codes[code] = ((k.start, k.end), (k.end, k.end))
                    out.append(f"<{code}/>")
                    if LETTER.search(k.attrs.get("alt", "")):
                        seg.alts.append(Alt(k.start, k.attrs["alt"].strip()))
                continue
            name = k.tag
            if k.attrs or name not in PLAIN:
                name = f"{k.tag if k.tag.isalpha() else 't'}{len(seg.codes) + 1}"
                seg.codes[name] = ((k.start, k.inner), (k.close, k.end))
            out.append(f"<{name}>")
            add(k)
            out.append(f"</{name}>")
        out.append(_text(raw, pos, n.close))

    add(node)
    text = "".join(out)
    text = text.rstrip().lstrip("\r\n") if tag == "pre" else re.sub(r"[ \t\r\n]+", " ", text).strip()
    seg.text = re.sub(r"(\s*<br/>)+$", "", text)
    return seg


def read(raw: bytes, drop: frozenset[str] = frozenset(), nav: bool = False) -> Page:
    """Кавалкі старонкі ў парадку чытання. drop — класы элементаў, якіх у перакладзе не
    будзе; nav — старонка зместу: яе спісы чытае labels()."""
    page = Page()

    def remove(n: Node):
        text = plain(_text(raw, n.inner, n.close)) if not n.kids else plain(_segment(raw, n, n.tag, frozenset()).text)
        if n.is_block and _ids(n) and (PAGE_NAME.fullmatch(text) or not LETTER.search(text)):
            # нумар старонкі: на яго вядуць змест і паказальнік, таму месца застаецца
            page.removed.append((n.inner, n.close, "".join(_anchors(k) for k in n.kids).encode()))
        elif n.is_block:
            page.removed.append((n.start, n.end, b""))
            page.dead.update(_ids(n))
        else:
            page.removed.append((n.start, n.end, _anchors(n).encode()))

    def take(n: Node, tag: str, linked: bool):
        seg = _segment(raw, n, tag, drop)
        seg.linked = linked
        if LETTER.search(plain(seg.text)):
            page.segments.append(seg)
            return
        if seg.alts:
            seg.text = ""
            page.segments.append(seg)
        elif plain(seg.text):
            page.left.append(plain(seg.text)[:60])

    def inline_drops(n: Node):
        for k in n.kids:
            if drop & _classes(k):
                remove(k)
            else:
                inline_drops(k)

    def walk(n: Node, linked: bool = False):
        linked = linked or n.tag == "a"
        if drop & _classes(n):
            remove(n)
        elif n.tag in SKIP or nav and n.tag == "nav":
            pass
        elif not n.has_block and n.tag in BLOCK:
            inline_drops(n)
            take(n, n.tag, linked)
        else:
            beside(n, linked)

    def beside(n: Node, linked: bool):
        run: list[Node] = []
        pos = n.inner

        def flush(end: int):
            if n.tag not in ("#root", "html") and raw[pos:end].strip():
                part = Node(n.tag, {}, pos, pos)
                part.close = part.end = end
                part.kids = list(run)
                inline_drops(part)
                take(part, n.tag, linked)
            run.clear()

        for k in n.kids:
            if k.is_block or k.tag in SKIP - MEDIA:
                flush(k.start)
                walk(k, linked)
                pos = k.end
            else:
                run.append(k)
        flush(n.close)

    def media(n: Node):
        for k in n.kids:
            if drop & _classes(k):
                continue
            page.has_media |= k.tag in MEDIA
            if k.tag in ("svg", "math"):               # подпісы ўнутры малюнка не перакладаюцца
                page.left += [plain(_text(raw, x.inner, x.close))[:60] for x in k.walk()
                              if not x.kids and _text(raw, x.inner, x.close).strip()]
            else:
                media(k)

    root = parse(raw)
    walk(root)
    media(root)
    return page


# ---------------------------------------------------------------- змест (nav і ncx)

@dataclass
class Label:
    start: int
    end: int
    text: str
    href: str                   # куды вядзе
    row: object = None          # радок, чый пераклад — гэты подпіс (common.read)


def labels(raw: bytes) -> list[Label]:
    """Подпісы зместу: спасылкі і загалоўкі <nav> або <text> у toc.ncx."""
    out: list[Label] = []

    def walk(n: Node, inside: bool, href: str):
        href = next((k.attrs.get("src", "") for k in n.kids if k.tag == "content"), href)
        for k in n.kids:
            if inside and (k.tag in ("a", "text") or k.tag in ("span", "h1", "h2", "h3", "h4", "h5", "h6")
                           and not any(x.tag == "a" for x in k.walk())):
                text = re.sub(r"<br[^>]*>", " ", raw[k.inner:k.close].decode("utf-8"))
                text = _show(html.unescape(re.sub(r"<[^>]*>", "", text)))
                out.append(Label(k.inner, k.close, plain(text), k.attrs.get("href", href)))
            else:
                walk(k, inside or k.tag in ("nav", "navMap", "pageList", "navList"), href)
    walk(parse(raw), False, "")
    return [x for x in out if LETTER.search(x.text)]


def page_lists(raw: bytes) -> list[tuple[int, int]]:
    """Спісы старонак папяровага выдання («[Pg 5]»): у перакладзе гэтых старонак няма.
    Project Gutenberg пазначае такі спіс не page-list, а landmarks, таму глядзім і на подпісы."""
    out = []
    for n in parse(raw).walk():
        kind = n.attrs.get("epub:type", "").split()
        if n.tag == "pageList" or n.tag == "nav" and "page-list" in kind:
            out.append((n.start, n.end))
        elif n.tag == "nav" and "toc" not in kind:
            names = [_text(raw, k.inner, k.close).strip() for k in n.walk() if k.tag == "a"]
            if names and all(PAGE_NAME.fullmatch(x) for x in names):
                out.append((n.start, n.end))
    return out


# ---------------------------------------------------------------- пераклад → разметка

def render(bel: str, codes: dict, note=None) -> str:
    """Радок перакладу → разметка кнігі. note(тэкст) дае спасылку на зноску.
    Broken — калі тэгі не тыя, што ў арыгінале, або не зачыненыя."""
    used: Counter = Counter()

    def tags(text: str, allowed: dict) -> str:
        out, pos = [], 0
        for m in re.finditer(r"<[^<>]+>", text):
            out.append(escape(text[pos:m.start()]))
            pos = m.end()
            t = TAG.fullmatch(m.group())
            if t and t.group(2) in allowed:
                closing = bool(t.group(1))
                used[t.group(2), closing] += 1
                out.append(allowed[t.group(2)][closing])
            elif t and t.group(2) in PLAIN:
                out.append("<br/>" if t.group(2) == "br" else m.group())
            else:
                raise Broken(f"невядомы тэг {m.group()}")
        return "".join([*out, escape(text[pos:])])

    out, pos = [], 0
    # зноска выразаецца да тэгаў: у яе свой тэкст, а тэгі абзаца могуць стаяць вакол яе
    marks: list[str] = []
    for m in NOTE.finditer(bel):
        out.append(bel[pos:m.start()])
        out.append(f"\x01{len(marks)}\x02")
        marks.append(tags(m.group(1), {}))
        pos = m.end()
    res = tags("".join([*out, bel[pos:]]), codes)
    for name, (_, close) in codes.items():
        if used[name, False] != 1 or used[name, True] != bool(close):
            raise Broken(f"тэг <{name}> мусіць быць роўна адзін раз")
    if marks and not note:
        raise Broken("зноска тут не падтрымліваецца")
    check(res)
    for i, m in enumerate(marks):
        check(m)
        before = res[:res.index(f"\x01{i}\x02")]
        if len(re.findall(r"<a(?:\s[^>]*)?(?<!/)>", before)) > before.count("</a>"):
            raise Broken("зноска ўнутры спасылкі: пастаўце яе пасля </a…>")
        res = res.replace(f"\x01{i}\x02", note(m))
    return res


def check(markup: str):
    """Ці сыходзяцца тэгі (прэфіксы накшталт epub: expat без прастор імёнаў прапускае)."""
    try:
        parse(f"<x>{re.sub(chr(1) + '|' + chr(2), '', markup)}</x>".encode("utf-8"))
    except Broken as e:
        raise Broken(f"тэгі не сыходзяцца: {e}")


def set_attr(tag: str, name: str, value: str) -> str:
    """Тэг з новым значэннем атрыбута."""
    value = html.escape(value).replace("\\", "\\\\")
    return re.sub(rf"""(\s{name}\s*=\s*)("[^"]*"|'[^']*')""", rf'\1"{value}"', tag, count=1)


def edit(raw: bytes, changes: list[tuple[int, int, bytes]]) -> bytes:
    """Замены кавалкаў файла. Замена ўнутры ўжо замененага кавалка не чапаецца, а ўстаўка
    (a == b) на яго пачатку застаецца: яна ідзе першай."""
    out, pos = [], 0
    for a, b, new in sorted(changes, key=lambda c: (c[0], c[0] != c[1], -c[1])):
        if a < pos:
            continue
        out += [raw[pos:a], new]
        pos = b
    return b"".join([*out, raw[pos:]])
