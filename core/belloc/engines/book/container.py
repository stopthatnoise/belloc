"""EPUB як архіў: метаданыя, парадак раздзелаў, змест, вокладка (content.opf, toc.ncx, nav)."""
from __future__ import annotations

import html
import os
import posixpath
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from urllib.parse import unquote

from . import xhtml

XHTML = "application/xhtml+xml"
IMAGE = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
JPEG = {"image/jpg": "image/jpeg"}          # няправільная, але частая назва тыпу
DC = 'xmlns:dc="http://purl.org/dc/elements/1.1/"'
# звесткі пра арыгінальнае выданне: у перакладу яны свае або іх няма
GENERATOR = ("generator", "dtb:generator")          # чым зроблены файл арыгінала
OLD_META = frozenset("title language identifier date publisher source description subject relation".split())


@dataclass
class Item:
    id: str
    path: str
    type: str
    props: frozenset
    node: xhtml.Node


@dataclass
class Gone:
    """Выкінутае паводле drop."""
    files: set[str] = field(default_factory=set)
    ids: set[tuple[str, str]] = field(default_factory=set)     # (файл, id)


@dataclass
class Changes:
    """Што запісаць у новы EPUB."""
    title: str
    author: str
    credits: str
    uid: str
    gone: Gone
    files: dict[str, list] = field(default_factory=dict)       # файл → замены
    first: tuple[str, str] | None = None                       # старонка пра пераклад (імя, XHTML)
    after: bool = False                                        # яна ідзе пасля першай старонкі (вокладкі)
    last: tuple[str, str] | None = None                        # зноскі
    cover: str | None = None                                   # файл вокладкі на дыску


class Container:
    def __init__(self, path: str):
        self.path = path
        try:
            self.zip = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise SystemExit(f"{os.path.basename(path)}: гэта не EPUB (архіў не чытаецца)")
        self.names = set(self.zip.namelist())
        self._cache: dict[str, bytes] = {}
        m = re.search(rb'full-path\s*=\s*["\']([^"\']+)', self.raw("META-INF/container.xml"))
        if not m:
            raise SystemExit(f"{os.path.basename(path)}: у EPUB няма апісання (container.xml)")
        self.opf = m.group(1).decode()
        self.tree = self.parse(self.opf, xhtml.parse)
        package = self.tree.kids[0]
        self.epub3 = not package.attrs.get("version", "2.0").startswith("2")
        self.uid_id = package.attrs.get("unique-identifier", "")
        nodes = list(package.walk())
        self.metadata = self._one(nodes, "metadata")
        self.manifest = self._one(nodes, "manifest")
        self.spine = self._one(nodes, "spine")
        self.items = {n.attrs["id"]: Item(n.attrs["id"], self.join(self.opf, n.attrs["href"]),
                                          n.attrs.get("media-type", ""),
                                          frozenset(n.attrs.get("properties", "").split()), n)
                      for n in nodes if n.tag == "item" and "href" in n.attrs and "id" in n.attrs}
        self.refs = [n for n in nodes if n.tag == "itemref" and n.attrs.get("idref") in self.items]
        self.nav = next((i.path for i in self.items.values() if "nav" in i.props), None)
        self.ncx = next((i.path for i in self.items.values() if i.type == "application/x-dtbncx+xml"
                         and i.path in self.names), None)
        self.texts = [p for n in self.refs if (p := self.items[n.attrs["idref"]].path) != self.nav
                      and self.items[n.attrs["idref"]].type in (XHTML, "text/html")]
        self.texts += [i.path for i in self.items.values() if i.type == XHTML and i.path in self.names
                       and i.path not in self.texts and i.path != self.nav]      # па-за парадкам чытання
        self.texts += [self.nav] if self.nav else []
        self._refuse_drm()

    def _one(self, nodes, tag):
        found = next((n for n in nodes if n.tag == tag), None)
        if not found:
            raise SystemExit(f"{os.path.basename(self.path)}: у апісанні EPUB няма <{tag}>")
        return found

    def _refuse_drm(self):
        self.encryption = "META-INF/encryption.xml" in self.names
        if self.encryption:
            tree = self.parse("META-INF/encryption.xml", xhtml.parse)
            locked = {unquote(n.attrs.get("URI", "")) for n in tree.walk() if n.tag == "CipherReference"}
            if locked & set(self.texts):
                raise SystemExit(f"{os.path.basename(self.path)}: кніга зашыфраваная (DRM), яе тэкст не чытаецца")

    @staticmethod
    def join(base: str, href: str) -> str:
        return posixpath.normpath(posixpath.join(posixpath.dirname(base), unquote(href.split("#")[0])))

    def raw(self, name: str) -> bytes:
        if name not in self._cache:
            if name not in self.names:
                raise SystemExit(f"{os.path.basename(self.path)}: у EPUB няма файла {name}")
            try:
                self._cache[name] = xhtml.to_utf8(self.zip.read(name))
            except xhtml.Broken as e:
                raise SystemExit(f"{os.path.basename(self.path)}: {name}: {e}")
        return self._cache[name]

    def parse(self, name: str, fn):
        """fn(байты файла); бітая разметка — памылка з імем файла."""
        try:
            return fn(self.raw(name))
        except xhtml.Broken as e:
            raise SystemExit(f"{os.path.basename(self.path)}: {name}: бітая разметка ({e}); "
                             "яе звычайна выпраўляе Calibre: Convert books, EPUB → EPUB")

    def meta(self, tag: str) -> str:
        """Значэнне dc:<tag> арыгінала."""
        raw = self.raw(self.opf)
        for n in self.metadata.walk():
            if n.tag == tag:
                return html.unescape(raw[n.inner:n.close].decode("utf-8")).strip()
        return ""

    # ---------------------------------------------------------------- запіс

    def is_dead(self, name: str, href: str, gone: Gone) -> bool:
        """Ці вядзе спасылка са старонкі name у выкінутае."""
        path = self.join(name, href) if href.split("#")[0] else name
        return path in gone.files or (path, unquote(href.partition("#")[2])) in gone.ids

    def dead_entries(self, name: str, gone: Gone) -> list:
        """Чаго ў змесце не будзе: пункты, якія вядуць у выкінутае, і спісы старонак."""
        def links(n):
            return [(x, a) for x in (n, *n.walk()) for a in ("href", "src") if a in x.attrs]
        raw = self.raw(name)
        out = [(a, b, b"") for a, b in self.parse(name, xhtml.page_lists)]
        for n in self.parse(name, xhtml.parse).walk():
            entry = n.tag in ("li", "navPoint", "pageTarget", "navTarget", "reference")
            if not entry and n.tag not in ("nav", "ol", "guide", "pageList", "navList"):
                continue                               # спіс, у якім нічога не засталося, таксама лішні
            found = links(n)
            live = [x.attrs[a] for x, a in found if not self.is_dead(name, x.attrs[a], gone)]
            if found and not live:
                out.append((n.start, n.end, b""))
            elif entry and found and self.is_dead(name, found[0][0].attrs[found[0][1]], gone):
                x, a = found[0]                        # частка без свайго файла — у першы жывы раздзел
                out.append((x.start, x.inner, xhtml.set_attr(raw[x.start:x.inner].decode(), a, live[0]).encode()))
        return out

    def _opf_changes(self, ch: Changes, cover: Item | None) -> list:
        raw, esc = self.raw(self.opf), html.escape
        gone, out = set(), []
        ns = (re.match(rb"<([\w.-]+:)?", raw[self.manifest.start:]).group(1) or b"").decode()     # <opf:item>
        for n in self.metadata.kids:
            old = n.tag in OLD_META or n.tag == "creator" and ch.author
            if n.tag == "identifier" and self.encryption:
                old = False                                # ім зашыфраваныя шрыфты кнігі
            if n.tag == "meta" and n.attrs.get("name") in GENERATOR:
                old = True
            if old:
                gone.add("#" + n.attrs.get("id", ""))
                out.append((n.start, n.end, b""))
        out += [(n.start, n.end, b"") for n in self.metadata.kids
                if n.tag in ("meta", "link") and n.attrs.get("refines", "-") in gone]
        new = [f"<dc:title {DC}>{esc(ch.title)}</dc:title>", f"<dc:language {DC}>be</dc:language>"]
        if ch.author:
            new.append(f"<dc:creator {DC}>{esc(ch.author)}</dc:creator>")
        if ch.credits:
            new.append(f"<dc:contributor {DC}>{esc(ch.credits)}</dc:contributor>")
        if not self.encryption:
            new.append(f'<dc:identifier {DC} id="{esc(self.uid_id or "uid")}">{ch.uid}</dc:identifier>')
        items, refs = [], []
        if ch.cover and not cover:
            name = "belloc-cover" + os.path.splitext(ch.cover)[1].lower()
            props = ' properties="cover-image"' if self.epub3 else ""
            items.append(f'<{ns}item id="belloc-cover" href="{name}" media-type="{IMAGE[os.path.splitext(name)[1]]}"{props}/>')
            new.append(f'<{ns}meta name="cover" content="belloc-cover"/>')
        for page in (ch.first, ch.last):
            if page:
                ident = page[0].removesuffix(".xhtml")
                items.append(f'<{ns}item id="{ident}" href="{page[0]}" media-type="{XHTML}"/>')
                refs.append(f'<{ns}itemref idref="{ident}"/>')
        out += self._language(self.opf)
        out.append((self.metadata.inner, self.metadata.inner, "".join(new).encode()))
        out.append((self.manifest.close, self.manifest.close, "".join(items).encode()))
        out += [(i.node.start, i.node.end, b"") for i in self.items.values() if i.path in ch.gone.files]
        kept = [n for n in self.refs if self.items[n.attrs["idref"]].path not in ch.gone.files]
        out += [(n.start, n.end, b"") for n in self.refs if n not in kept]
        if ch.first:
            at = kept[0].end if kept and ch.after else self.spine.inner
            out.append((at, at, refs.pop(0).encode()))
        out.append((self.spine.close, self.spine.close, "".join(refs).encode()))
        tag = raw[self.spine.start:self.spine.inner].decode()
        if "rtl" in self.spine.attrs.get("page-progression-direction", ""):
            out.append((self.spine.start, self.spine.inner, xhtml.set_attr(tag, "page-progression-direction", "ltr").encode()))
        return out + self.dead_entries(self.opf, ch.gone)

    def _language(self, name: str) -> list:
        """Мова ўсяго файла (package, ncx)."""
        n = self.parse(name, xhtml.parse).kids[0]
        tag = self.raw(name)[n.start:n.inner].decode()
        return [(n.start, n.inner, xhtml.set_attr(tag, "xml:lang", "be").encode())] if "xml:lang" in n.attrs else []

    def _cover(self) -> Item | None:
        ident = next((n.attrs.get("content") for n in self.metadata.walk()
                      if n.tag == "meta" and n.attrs.get("name") == "cover"), None)
        found = next((i for i in self.items.values() if "cover-image" in i.props), None) or self.items.get(ident)
        return found if found and found.type.startswith("image/") else None

    def write(self, dest: str, ch: Changes):
        cover, folder, swap = self._cover(), posixpath.dirname(self.opf), {}
        if ch.cover:
            ext = os.path.splitext(ch.cover)[1].lower()
            if ext not in IMAGE or cover and IMAGE[ext] != JPEG.get(cover.type, cover.type):
                raise SystemExit(f"вокладка {os.path.basename(ch.cover)}: патрэбны файл "
                                 f"{cover.type if cover else 'JPEG або PNG'}, як у арыгінале")
            with open(ch.cover, "rb") as f:
                swap[cover.path if cover else posixpath.join(folder, "belloc-cover" + ext)] = f.read()
        files = {f: list(c) for f, c in ch.files.items()}
        files[self.opf] = self._opf_changes(ch, cover)
        for f in (self.nav, self.ncx):
            if f:
                files.setdefault(f, []).extend(self.dead_entries(f, ch.gone))
        if self.ncx:
            files[self.ncx] += self._language(self.ncx)
            raw, cut = self.raw(self.ncx), files[self.ncx][:]
            left = [n for n in self.parse(self.ncx, xhtml.parse).walk() if n.attrs.get("playOrder", "").isdigit()
                    and not any(a <= n.start < b for a, b, _ in cut)]
            order = {x: str(i) for i, x in enumerate(sorted({n.attrs["playOrder"] for n in left}, key=int), 1)}
            for n in left:                       # пасля выкінутых пунктаў — зноў 1, 2, 3
                tag = raw[n.start:n.inner].decode()
                files[self.ncx].append((n.start, n.inner, xhtml.set_attr(tag, "playOrder", order[n.attrs["playOrder"]]).encode()))
            for n in self.parse(self.ncx, xhtml.parse).walk():
                if n.tag == "meta" and n.attrs.get("name") in GENERATOR:
                    files[self.ncx].append((n.start, n.end, b""))
                if n.tag == "meta" and n.attrs.get("name") == "dtb:uid" and not self.encryption:
                    tag = xhtml.set_attr(raw[n.start:n.inner].decode(), "content", ch.uid)
                    files[self.ncx].append((n.start, n.inner, tag.encode()))
                if n.tag in ("docTitle", "docAuthor"):
                    value = ch.title if n.tag == "docTitle" else ch.author
                    files[self.ncx] += [(k.inner, k.close, html.escape(value).encode()) for k in n.kids
                                        if k.tag == "text" and value]
        os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
        tmp = dest + ".bel-tmp"
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", zipfile.ZIP_STORED)
                for info in self.zip.infolist():
                    f = info.filename
                    if f in ("mimetype", "META-INF/signatures.xml") or f in ch.gone.files or info.is_dir():
                        continue
                    data = xhtml.edit(self.raw(f), files[f]) if f in files else swap.pop(f, None) or self.zip.read(f)
                    z.writestr(zipfile.ZipInfo(f, info.date_time), data, zipfile.ZIP_DEFLATED)
                for name, data in [*swap.items(), *((posixpath.join(folder, n), d) for n, d in
                                                    filter(None, (ch.first, ch.last)))]:
                    z.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


def uid(book_id: str) -> str:
    """Свой ідэнтыфікатар перакладу, аднолькавы пры кожнай зборцы."""
    return f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'https://github.com/stopthatnoise/belloc/' + book_id)}"
