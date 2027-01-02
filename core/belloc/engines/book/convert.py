"""Арыгінал не ў EPUB → EPUB побач з ім (`kniha.docx` → `kniha.docx.epub`) праз Pandoc.

Вынік застаецца на дыску: patch бярэ той жа файл, з якога быў extract, і новая версія
Pandoc не ссуне абзацы пад гатовым перакладам. Нанова ён робіцца толькі тады, калі змяніўся
сам арыгінал (яго SHA-256 — у каментары архіва).
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import zipfile

from ...install.target import sha256

MARKDOWN = "markdown-raw_tex-raw_attribute"          # незнаёмыя каманды TeX Pandoc выкінуў бы разам з тэкстам
FORMATS = {".docx": "docx", ".odt": "odt", ".fb2": "fb2", ".html": "html", ".htm": "html", ".xhtml": "html",
           ".md": MARKDOWN, ".markdown": MARKDOWN, ".txt": "txt"}
CALIBRE = (".mobi", ".azw", ".azw3", ".prc", ".lit", ".pdb", ".doc", ".rtf")
TITLE_PAGE = "titlepage"            # клас тытульнай старонкі Pandoc: у перакладу свая
KNOWN = "EPUB, DOCX, ODT, FB2, HTML, Markdown, TXT"


def epub(path: str, fresh: bool = False) -> str:
    """EPUB, з якім працуе рухавік. fresh — можна ператвараць (extract)."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in FORMATS and ext != ".epub":
        if ext == ".pdf":
            raise SystemExit("PDF і сканы спачатку робяцца тэкстам у Markdown — крок 1 у docs/new-book.md")
        if ext in CALIBRE:
            raise SystemExit(f"{ext}: спачатку ператварыце ў EPUB праз Calibre "
                             f"(ebook-convert {os.path.basename(path)} kniha.epub)")
        raise SystemExit(f"{ext or path}: такі фармат не чытаецца; можна {KNOWN}")
    if ext == ".epub":
        if not os.path.isfile(path):
            raise SystemExit(f"няма арыгінала кнігі: {path}")
        return path
    ready = path + ".epub"
    if not fresh:
        if not os.path.isfile(ready):
            raise SystemExit(f"няма {ready} — спачатку extract")
        if os.path.isfile(path) and _comment(ready) != sha256(path).encode():
            raise SystemExit(f"{os.path.basename(path)} змяніўся пасля extract — запусціце extract і sync")
        return ready
    if not os.path.isfile(path):
        raise SystemExit(f"няма арыгінала кнігі: {path}")
    mark = sha256(path).encode()
    if not (os.path.isfile(ready) and _comment(ready) == mark):
        _pandoc(path, FORMATS[ext], ready, mark)
    return ready


def _comment(path: str) -> bytes:
    try:
        with zipfile.ZipFile(path) as z:
            return z.comment
    except zipfile.BadZipFile:
        return b""


def txt_to_html(text: str) -> str:
    """Просты тэкст: абзацы — праз пусты радок, `# Назва` — загаловак. Астатнія знакі
    (*, _, 1.) застаюцца тэкстам, таму не Markdown."""
    out = []
    for block in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        head, *rest = lines = [line.strip() for line in block.strip().split("\n")]
        title = re.fullmatch(r"(#{1,6})\s+(.+)", head)
        if title:
            out.append(f"<h{len(title[1])}>{html.escape(title[2])}</h{len(title[1])}>")
            lines = rest
        if any(lines):
            out.append(f"<p>{html.escape(' '.join(lines))}</p>")
    return "<html><body>" + "\n".join(out) + "</body></html>"


def _pandoc(path: str, fmt: str, ready: str, mark: bytes, title: str = ""):
    """title — назва замест адсутнай: без яе Pandoc піша ў змест «UNTITLED»."""
    exe = shutil.which("pandoc")
    if not exe:
        raise SystemExit(f"каб прачытаць {os.path.basename(path)}, патрэбны Pandoc (https://pandoc.org/installing.html); "
                         "EPUB чытаецца і без яго")
    name, tmp, stdin = os.path.basename(path), ready + ".bel-tmp", None
    args = [exe, "-t", "epub3", "-o", os.path.abspath(tmp), *(["--metadata", f"title={title}"] if title else [])]
    if fmt == "txt":
        try:
            with open(path, encoding="utf-8-sig") as f:
                stdin = txt_to_html(f.read()).encode("utf-8")
        except UnicodeDecodeError:
            raise SystemExit(f"{name}: тэкст мусіць быць у UTF-8")
        args += ["-f", "html"]
    else:
        args += ["-f", fmt, os.path.abspath(path)]
    try:
        # з папкі арыгінала: адносныя шляхі малюнкаў лічацца ад яе
        r = subprocess.run(args, input=stdin, capture_output=True, cwd=os.path.dirname(os.path.abspath(path)))
        if r.returncode:
            raise SystemExit(f"Pandoc не прачытаў {name}: {r.stderr.decode('utf-8', 'replace').strip()}")
        with zipfile.ZipFile(tmp, "a") as z:
            z.comment = mark
            untitled = not re.search(rb"<dc:title[^>]*>\s*[^<\s]", b"".join(z.read(n) for n in z.namelist()
                                                                         if n.endswith(".opf")))
        if untitled and not title:
            return _pandoc(path, fmt, ready, mark, os.path.splitext(name)[0])
        os.replace(tmp, ready)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    print(f"{name} → {os.path.basename(ready)}")
    if r.stderr.strip():                    # напрыклад, малюнак, якога няма на месцы
        print(f"Pandoc: {r.stderr.decode('utf-8', 'replace').strip()}\n"
              f"  выправіўшы, выдаліце {os.path.basename(ready)} і паўтарыце extract")
