"""EPUB 2/3 → блокі: дакументы па парадку spine, зноскі нават з іншага файла.

Свой код на zipfile і xml.etree (EbookLib — AGPL). Метаданыя з OPF:
dc:title, dc:creator, dc:language.
"""
from __future__ import annotations

import posixpath
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import unquote

from belloc.documents.readers import Source
from belloc.documents.readers.html import _Parser

NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container",
      "opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}
DOC_TYPES = {"application/xhtml+xml", "text/html"}


def read(path: str, **_) -> Source:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        container = ET.fromstring(z.read("META-INF/container.xml"))
        root = container.find(".//c:rootfile", NS)
        if root is None:
            raise ValueError("EPUB без rootfile у META-INF/container.xml")
        opf_path = root.get("full-path")
        opf = ET.fromstring(z.read(opf_path))
        base = posixpath.dirname(opf_path)
        manifest = {item.get("id"): item for item in opf.iterfind(".//opf:manifest/opf:item", NS)}
        meta = {}
        for key, tag in (("title", "dc:title"), ("author", "dc:creator"), ("language", "dc:language")):
            el = opf.find(f".//opf:metadata/{tag}", NS)
            if el is not None and (el.text or "").strip():
                meta[key] = el.text.strip()

        parser = _Parser("")
        parser.qualify = True
        for ref in opf.iterfind(".//opf:spine/opf:itemref", NS):
            item = manifest.get(ref.get("idref"))
            if item is None or item.get("media-type") not in DOC_TYPES:
                continue
            # href у OPF — URL: «Chapter%201.xhtml» → файл «Chapter 1.xhtml»
            href = posixpath.normpath(posixpath.join(base, unquote(item.get("href", "").split("#")[0])))
            if href not in names:
                continue
            folder = posixpath.dirname(href)

            def load_image(src, folder=folder):
                if "://" in src:
                    return None
                full = posixpath.normpath(posixpath.join(folder, src.split("#")[0]))
                return z.read(full) if full in names else None

            parser.name = posixpath.relpath(href, base) if base else href
            parser.load_image = load_image
            parser.feed(z.read(href).decode("utf-8", errors="replace"))
            parser.flush()
            parser.stack, parser.skip, parser.note_depth, parser.quote = [], 0, 0, 0
            parser.in_cell, parser.li, parser.row, parser.rows = False, 0, None, []
            parser.new_para()
        parser.close()
        parser.finish()
    return Source(parser.blocks, parser.images, meta)
