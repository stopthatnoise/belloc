"""payload, apply, restore, installed: наш пераклад → беларускі EPUB."""
from __future__ import annotations

import html
import os
import posixpath
import re
from urllib.parse import quote

from ... import tables
from ...config import Loc, neural
from ...payload import asset
from . import xhtml
from .common import SECTION, original, known, output, read
from .container import GENERATOR, Changes, Container, Gone, uid

NOTES, ABOUT = "belloc-notes.xhtml", "belloc-about.xhtml"
NEURAL = "Нейрапераклад: тэкст перакладзены моўнай мадэллю, чалавекам цалкам не вычытаны."


def payload(loc: Loc) -> dict:
    s = loc.section(SECTION)
    p = {SECTION: s, "source_lang": loc.source_lang, "credits": loc.raw.get("credits", ""),
         "blocks": known(loc)}               # ключы і хэшы ўсіх абзацаў — па іх apply пазнае свае
    if s.get("cover"):
        p["assets"] = [s["cover"]]
    return p


def check_path(payload: dict) -> str:
    return payload[SECTION]["file"]


def _page(box: Container, title: str, body: str) -> str:
    """Свая старонка кнігі: XHTML, які чытаецца і ў EPUB 2, і ў EPUB 3."""
    lang = ' lang="be"' if box.epub3 else ""
    kind = "<!DOCTYPE html>" if box.epub3 else ('<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
                                                '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">')
    return (f'<?xml version="1.0" encoding="utf-8"?>\n{kind}\n<html xmlns="http://www.w3.org/1999/xhtml" '
            f'xml:lang="be"{lang}><head><title>{html.escape(title)}</title></head><body>{body}</body></html>\n')


def _about(box: Container, s: dict, credits: str) -> str:
    named = box.meta("creator") or box.meta("title") != os.path.basename(s["file"]).split(".")[0]    # не імя файла
    source = ", ".join(x for x in (box.meta("creator"), box.meta("title")) if x and named)
    lines = [f"<h1>{html.escape(s.get('title') or box.meta('title'))}</h1>"]
    lines += [f"<p>{html.escape(x)}</p>" for x in (
        s.get("author"), f"Арыгінал: {source}" if source else "", NEURAL if neural(credits) else "", credits) if x]
    return _page(box, "Пра пераклад", "".join(lines))


class _Notes:
    """Зноскі перакладчыка: нумар у тэксце ↔ запіс у раздзеле ў канцы кнігі."""

    def __init__(self, box: Container):
        self.box, self.items = box, []
        self.path = posixpath.join(posixpath.dirname(box.opf), NOTES)

    def add(self, file: str, text: str) -> str:
        n = len(self.items) + 1
        self.items.append((file, text))
        kind = ' xmlns:epub="http://www.idpf.org/2007/ops" epub:type="noteref"' if self.box.epub3 else ""
        href = quote(posixpath.relpath(self.path, posixpath.dirname(file) or "."))
        return f'<sup><a{kind} id="belloc-ref{n}" href="{href}#belloc-note{n}">{n}</a></sup>'

    def page(self) -> tuple[str, str] | None:
        if not self.items:
            return None
        rows = []
        for n, (file, text) in enumerate(self.items, 1):
            back = quote(posixpath.relpath(file, posixpath.dirname(self.path) or "."))
            rows.append(f'<p id="belloc-note{n}">{n}. {text} <a href="{back}#belloc-ref{n}">↩</a></p>')
        return NOTES, _page(self.box, "Зноскі перакладчыка", "<h2>Зноскі перакладчыка</h2>" + "".join(rows))


def _tags(box: Container, f: str, gone: Gone, title: str, source_lang: str, alts: dict[int, str]) -> list:
    """Праўкі тэгаў старонкі: мова, напрамак, назва, апісанні малюнкаў (alts: пачатак тэга → пераклад),
    спасылкі ў выкінутае."""
    raw, out, heads = box.raw(f), [], set()
    for n in xhtml.parse(raw).walk():
        if n.tag == "head":
            heads = {id(k) for k in n.kids}
        if n.tag == "title" and id(n) in heads and n.close > n.inner:
            out.append((n.inner, n.close, html.escape(title).encode()))
            continue
        if n.tag == "meta" and n.attrs.get("name") in (*GENERATOR, "dtb:uid"):
            out.append((n.start, n.end, b""))
            continue
        old = tag = raw[n.start:n.inner].decode("utf-8")
        for a in ("xml:lang", "lang"):
            if n.attrs.get(a, "").split("-")[0].lower() == source_lang or n.tag == "html" and a in n.attrs:
                tag = xhtml.set_attr(tag, a, "be")
        if n.tag in ("html", "body") and n.attrs.get("dir") == "rtl":
            tag = xhtml.set_attr(tag, "dir", "ltr")
        if n.tag == "html":
            for a in ("xml:lang", *(["lang"] if box.epub3 else [])):
                if a not in n.attrs:
                    tag = re.sub(r"^<[^\s/>]+", rf'\g<0> {a}="be"', tag)
        if n.start in alts:
            tag = xhtml.set_attr(tag, "alt", alts[n.start])
        if n.tag == "a" and f != box.nav and box.is_dead(f, n.attrs.get("href", "#"), gone):
            tag = re.sub(r"""\shref\s*=\s*("[^"]*"|'[^']*')""", "", tag, count=1)
        if tag != old:
            out.append((n.start, n.inner, tag.encode()))
    return out


def apply(game_dir: str, payload: dict, out: str | None = None, log=print) -> dict:
    s, credits = payload[SECTION], payload.get("credits", "")
    book = read(game_dir, s, payload["blocks"])
    box, strings = book.box, payload["strings"]
    hashes = {(t, k): h for t, k, h in payload["blocks"]}
    notes, errors, stale = _Notes(box), [], 0
    ready: dict[int, str] = {}              # id(радок) → пераклад
    texts: dict[int, tuple] = {}            # id(кавалак) → (пераклад, радок)
    alts: dict[int, str] = {}               # id(alt) → пераклад
    for r in book.rows:
        bel = strings.get(r.table, {}).get(r.key, "")
        if not bel.strip():
            continue
        if hashes.get((r.table, r.key)) != tables.src_hash(r.text):
            stale += 1                       # арыгінал змяніўся пасля перакладу
            continue
        ready[id(r)] = bel
        if (r.alt or not r.segment) and (xhtml.NOTE.search(bel) or xhtml.TAG.search(bel)):
            errors.append(f"{r.table}/{r.key}: у апісанні малюнка і ў змесце не бывае тэгаў і зносак")
        elif r.alt:
            alts[id(r.alt)] = xhtml.plain(bel)
        elif r.segment:
            texts[id(r.segment)] = bel, r
    title = s.get("title") or box.meta("title")
    ch = Changes(title, s.get("author", ""), credits, uid(payload.get("game_id", "")), book.gone)
    for f, page in book.pages.items():
        if f in book.gone.files:
            continue
        raw = box.raw(f)
        changes = page.removed + _tags(box, f, book.gone, title, payload.get("source_lang", ""),
                                       {a.start: alts[id(a)] for seg in page.segments for a in seg.alts if id(a) in alts})

        def piece(a: int, b: int) -> str:
            """Кавалак старонкі ўжо з праўкамі."""
            return xhtml.edit(raw[a:b], [(x - a, y - a, new) for x, y, new in changes if a <= x and y <= b]).decode()
        ready_text = []
        for seg in page.segments:
            if id(seg) not in texts:
                continue
            bel, r = texts[id(seg)]
            codes = {name: (piece(*opening), piece(*closing)) for name, (opening, closing) in seg.codes.items()}
            try:
                if seg.linked and xhtml.NOTE.search(bel):
                    raise xhtml.Broken("увесь радок — спасылка, зноску пастаўце ў суседнім")
                text = xhtml.render(bel, codes, lambda t: notes.add(f, t))
                ready_text.append((seg.start, seg.end, (seg.anchors + text).encode()))
            except xhtml.Broken as e:
                errors.append(f"{r.table}/{r.key}: {e}")
        ch.files[f] = changes + ready_text
    if errors:
        raise SystemExit("разметка перакладу не супадае з арыгіналам:\n  " + "\n  ".join(errors))
    for f, labels in book.labels.items():
        for x in labels:
            text = ready.get(id(x.row)) if x.row else title
            if text:
                ch.files.setdefault(f, []).append((x.start, x.end, xhtml.escape(xhtml.plain(text)).encode()))
    ch.first, ch.last = (ABOUT, _about(box, s, credits)), notes.page()
    start = next((p for f, p in book.pages.items() if f not in book.gone.files and f != box.nav), None)
    ch.after = bool(start and start.has_media and not any(x.text for x in start.segments))
    ch.cover = asset(payload, s["cover"]) if s.get("cover") else None
    dest = output(out or os.path.dirname(original(game_dir, s)), s)
    box.write(dest, ch)
    log(f"запісана {len(ready)} з {len(book.rows)} радкоў, зносак {len(notes.items)}: {dest}"
        + (f"; арыгінал змяніўся ў {stale} — `extract` і `sync`" if stale else ""))
    return {"strings": len(ready), "stale": stale}


def restore(game_dir: str, payload: dict, log=print):
    if installed(game_dir, payload):
        os.remove(_result(game_dir, payload))
        log(f"выдалена {_result(game_dir, payload)}")
    else:
        log("  перакладу няма")


def _result(game_dir: str, payload: dict) -> str:
    return output(os.path.dirname(original(game_dir, payload[SECTION])), payload[SECTION])


def installed(game_dir: str, payload: dict) -> bool:
    return os.path.isfile(_result(game_dir, payload))
