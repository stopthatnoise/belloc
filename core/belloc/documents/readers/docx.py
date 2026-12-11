"""DOCX → блокі: абзацы, загалоўкі (па стылях), спісы, табліцы, зноскі, выявы.

Свой код на zipfile і xml.etree. Загаловак пазнаецца па назве стылю
(«heading 1», «Title»), а не па ідэнтыфікатары: у лакалізаваным Word ён
бывае «Заголовок1». Апісанне выявы — поле «Апісанне» (descr) у Word.
"""
from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile

from belloc.documents import Block, Note
from belloc.documents.readers import Source, clean
from belloc.documents.readers.html import SAFE_NAME

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"w": W, "r": R,
      "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
      "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
      "dc": "http://purl.org/dc/elements/1.1/"}


def _w(tag: str) -> str:
    return f"{{{W}}}{tag}"


def _styles(z) -> dict[str, str]:
    """styleId → назва стылю (малымі літарамі)."""
    if "word/styles.xml" not in z.namelist():
        return {}
    root = ET.fromstring(z.read("word/styles.xml"))
    out = {}
    for st in root.iterfind("w:style", NS):
        name = st.find("w:name", NS)
        out[st.get(_w("styleId"))] = (name.get(_w("val")) if name is not None else "").lower()
    return out


def _rels(z) -> dict[str, str]:
    path = "word/_rels/document.xml.rels"
    if path not in z.namelist():
        return {}
    root = ET.fromstring(z.read(path))
    return {r.get("Id"): r.get("Target") for r in root.iterfind("rel:Relationship", NS)}


def _run_text(run, prefix: str) -> tuple[str, bool, bool]:
    """(тэкст, тлусты, курсіў) аднаго run."""
    out = []
    for el in run:
        tag = el.tag.split("}")[-1]
        if tag == "t":
            out.append(el.text or "")
        elif tag == "tab":
            out.append(" ")
        elif tag in ("br", "cr"):
            out.append(" ")
        elif tag == "noBreakHyphen":
            out.append("‑")
        elif tag == "footnoteReference":
            out.append(f"[^{prefix}f{el.get(_w('id'))}]")
        elif tag == "endnoteReference":
            out.append(f"[^{prefix}e{el.get(_w('id'))}]")
    text = "".join(out)
    rpr = run.find("w:rPr", NS)

    def on(tag):
        e = rpr.find(f"w:{tag}", NS) if rpr is not None else None
        return e is not None and e.get(_w("val"), "true") not in ("0", "false")

    note = text.startswith("[^")
    return text, on("b") and not note, on("i") and not note


def _para_text(p, prefix="") -> str:
    runs = [_run_text(el, prefix) for el in p.iter() if el.tag == _w("r")]
    # суседнія run з аднолькавым афармленнем — адзін кавалак: **ab**, а не **a****b**
    merged: list[list] = []
    for text, b, i in runs:
        if merged and merged[-1][1:] == [b, i]:
            merged[-1][0] += text
        else:
            merged.append([text, b, i])
    out = []
    for text, b, i in merged:
        core = text.strip()
        if core and (b or i):
            mark = ("**" if b else "") + ("*" if i else "")
            lead, trail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
            text = f"{lead}{mark}{core}{mark[::-1]}{trail}"
        out.append(text)
    return clean("".join(out))


def _notes(z, part: str, prefix: str) -> dict[str, str]:
    if part not in z.namelist():
        return {}
    root = ET.fromstring(z.read(part))
    out = {}
    for note in root:
        if note.get(_w("type")) in ("separator", "continuationSeparator", "continuationNotice"):
            continue
        text = "\n\n".join(t for t in (_para_text(p) for p in note.iterfind(".//w:p", NS)) if t)
        out[f"{prefix}{note.get(_w('id'))}"] = text
    return out


def _body_items(el):
    """Абзацы і табліцы па парадку, у тым ліку ўнутры элементаў кіравання (w:sdt)."""
    for child in el:
        if child.tag in (_w("p"), _w("tbl")):
            yield child
        elif child.tag in (_w("sdt"), _w("sdtContent"), _w("customXml"), _w("smartTag")):
            yield from _body_items(child)


def read(path: str, **_) -> Source:
    blocks, images, meta = [], {}, {}
    with zipfile.ZipFile(path) as z:
        styles, rels = _styles(z), _rels(z)
        notes = _notes(z, "word/footnotes.xml", "f") | _notes(z, "word/endnotes.xml", "e")
        if "docProps/core.xml" in z.namelist():
            core = ET.fromstring(z.read("docProps/core.xml"))
            for key, tag in (("title", "dc:title"), ("author", "dc:creator"), ("language", "dc:language")):
                el = core.find(tag, NS)
                if el is not None and (el.text or "").strip():
                    meta[key] = el.text.strip()
        body = ET.fromstring(z.read("word/document.xml")).find("w:body", NS)
        count = 0
        for el in _body_items(body):
            count += 1
            anchor = f"document.xml:{count}"
            if el.tag == _w("tbl"):
                rows = [[_para_text(c).replace("|", "\\|") for c in tr.iterfind("w:tc", NS)]
                        for tr in el.iterfind("w:tr", NS)]
                rows = [r for r in rows if r]
                if rows:
                    width = max(len(r) for r in rows)
                    rows = [r + [""] * (width - len(r)) for r in rows]
                    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
                    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
                    blocks.append(Block("", "\n".join(lines), anchor))
                continue
            if el.tag != _w("p"):
                continue
            for doc_pr, blip in zip(el.iterfind(".//wp:docPr", NS), el.iterfind(".//a:blip", NS)):
                target = rels.get(blip.get(f"{{{R}}}embed"), "")
                full = posixpath.normpath(posixpath.join("word", target))
                if full in z.namelist():
                    name = SAFE_NAME.sub("_", posixpath.basename(full))
                    images[name] = z.read(full)
                    alt = clean(doc_pr.get("descr") or "")
                    blocks.append(Block("", f"![{alt}](images/{name})", anchor))
            text = _para_text(el)
            if not text:
                continue
            ppr = el.find("w:pPr", NS)
            style = ""
            if ppr is not None and (ps := ppr.find("w:pStyle", NS)) is not None:
                style = styles.get(ps.get(_w("val")), ps.get(_w("val"), "")).lower()
            if m := re.match(r"heading\s*(\d)", style):
                text = "#" * min(int(m.group(1)), 6) + " " + text.strip("*")
            elif style == "title":
                text = "# " + text.strip("*")
            elif "quote" in style:
                text = "> " + text
            elif ppr is not None and ppr.find("w:numPr", NS) is not None:
                text = "- " + text
            labels = re.findall(r"\[\^([fe]\d+)\]", text)
            blocks.append(Block("", text, anchor, [Note(lb, notes.get(lb, "")) for lb in labels]))
    return Source(blocks, images, meta)
