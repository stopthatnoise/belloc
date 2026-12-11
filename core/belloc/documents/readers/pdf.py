"""PDF: тэкставы пласт → радкі → абзацы, загалоўкі, зноскі.

Радкі збіраюцца з асобных гліфаў (pdfminer.six): у сканах з OCR (ABBYY і
падобныя) гатовыя радкі бібліятэк для іўрыту і арабскай ідуць у адваротным
парадку, а па каардынатах гліфаў парадак аднаўляецца надзейна.

- Абзац: новы, калі папярэдні радок скончыўся раней за край набору або
  гэты радок мае водступ (для іўрыту — справа), ці пасля вялікага прамежку.
- Загаловак: кегль заўважна большы за асноўны.
- Калантытулы: радкі ля верхняга ці ніжняга краю, што паўтараюцца на
  некалькіх старонках (без уліку лічбаў), і самотныя нумары старонак.
- Зноскі: дробны кегль унізе старонкі. Чытальнік не ведае, куды яны
  прывязаны, таму кожная зноска выходзіць асобным блокам з меткай [^n<стар>a]
  без спасылкі — `book check` нагадае перанесці яе ў патрэбны абзац.
- Старонка без тэкставага пласта: з ocr="heb" (код мовы Tesseract) яе
  выява распазнаецца праз tesseract, калі ён усталяваны; іначай — пустая.

Абзац, які пераходзіць на наступную старонку, мае якар «6-7».
"""
from __future__ import annotations

import bisect
import difflib
import io
import re
import shutil
import statistics
import subprocess
from collections import Counter
from dataclasses import dataclass

from belloc.documents import Block, Note
from belloc.documents.readers import Source, clean, is_rtl, join_lines, visual_to_logical


SUP = "⁣"            # мяжа знака зноскі ў радку (нябачны раздзяляльнік)
SUP_RE = re.compile(SUP + r"([^" + SUP + r"]+)" + SUP)
NOTE_MARK_RE = re.compile(r"^" + SUP + r"?(\d{1,3}(?!\d)|\*{1,3}|[†‡])" + SUP + r"?\)?\s*")


@dataclass
class Line:
    text: str
    x0: float
    x1: float
    y: float          # базавая лінія
    size: float
    rtl: bool


def _chars(layout):
    from pdfminer.layout import LTChar
    for obj in layout:
        if isinstance(obj, LTChar):
            yield obj
        elif hasattr(obj, "__iter__"):
            yield from _chars(obj)


def page_lines(layout) -> list[Line]:
    """Гліфы старонкі → радкі зверху ўніз."""
    chars = [c for c in _chars(layout) if c.get_text().strip() and c.height > 0]
    if not chars:
        return []
    chars.sort(key=lambda c: -(c.y0 + c.y1) / 2)
    groups: list[list] = []
    for c in chars:
        yc = (c.y0 + c.y1) / 2
        if groups:
            g = groups[-1]
            gyc = statistics.median((x.y0 + x.y1) / 2 for x in g[-8:])
            if abs(yc - gyc) < 0.45 * statistics.median(x.height for x in g[-8:]):
                g.append(c)
                continue
        groups.append([c])
    lines = []
    for g in groups:
        g.sort(key=lambda c: c.x0)
        size = statistics.median(c.size for c in g)
        base = statistics.median(c.y0 for c in g if c.size >= size * 0.9)
        visual, prev = "", None
        for c in g:
            if prev is not None and c.x0 - prev.x1 > 0.18 * size:
                visual += " "
            ch = c.get_text()
            # знак зноскі ўверсе радка: дробны і падняты
            if c.size < size * 0.8 and c.y0 - base > size * 0.2 and re.fullmatch(r"[\d*†‡]", ch):
                ch = SUP + ch + SUP
            visual += ch
            prev = c
        visual = visual.replace(SUP + SUP, "")
        visual = clean(visual)
        rtl = is_rtl(visual)
        text = visual_to_logical(visual) if rtl else visual
        lines.append(Line(text, g[0].x0, max(c.x1 for c in g), min(c.y0 for c in g), size, rtl))
    return lines


def _norm(text: str) -> str:
    return re.sub(r"[\d\W_]+", "", text)


def strip_running(pages: dict[int, list[Line]], heights: dict[int, float]):
    """Прыбірае калантытулы і нумары старонак (на месцы).

    Кандыдаты — толькі крайнія радкі: першы ля верху і апошні ля нізу
    старонкі (зноскі над ніжнім калантытулам не чапаюцца). Прыбіраецца
    голы нумар, радок, што паўтараецца на трох старонках, і кароткі радок
    з нумарам, тэкст якога паўтараецца хоць раз (цотныя/няцотныя старонкі).
    """
    edge = {}
    for n, lines in pages.items():
        h = heights[n]
        edge[n] = [ln for ln in (lines[:1] + lines[-1:]) if ln.y > h * 0.9 or ln.y < h * 0.08]
    seen = Counter(k for n in pages for k in {_norm(ln.text) for ln in edge[n]} if k)

    heads = [k for k, c in seen.items() if c >= 2]

    def like_head(key: str) -> bool:
        # OCR псуе калантытул па-рознаму на кожнай старонцы: «עייריתי מוטילי» ≈ «עיירתי מוטילי»
        return any(difflib.SequenceMatcher(None, key, h).ratio() >= 0.6 for h in heads)

    def running(ln: Line) -> bool:
        key = _norm(ln.text)
        numbered = re.search(r"(?<![\w.])\d{1,4}(?![\w.])", ln.text)
        return (not key or seen[key] >= 3
                or (len(ln.text) < 40 and numbered is not None and like_head(key)))

    for n, lines in pages.items():
        pages[n] = [ln for ln in lines if not (ln in edge[n] and running(ln))]


@dataclass
class Para:
    lines: list[Line]
    first: int
    last: int
    kind: str = "paragraph"     # paragraph | heading | note
    first_indent: float = 0.0   # водступ першага радка ад краю, з якога пачынаецца радок
    ends_short: bool = True     # апошні радок скончыўся раней за край набору
    centered: bool = False

    @property
    def text(self) -> str:
        return join_lines([ln.text for ln in self.lines])


def page_paras(n: int, lines: list[Line], body: float) -> list[Para]:
    """Радкі адной старонкі → абзацы, загалоўкі і зноскі."""
    if not lines:
        return []
    # зноскі: дробны кегль, суцэльна знізу старонкі
    split = len(lines)
    while split > 0 and lines[split - 1].size < body * 0.9:
        split -= 1
    main, foot = lines[:split], lines[split:]
    if not main:                     # уся старонка дробным кеглем — гэта не зноскі
        main, foot = lines, []
    full = [ln for ln in main if abs(ln.size - body) < body * 0.15] or main
    # край набору — па большасці поўных радкоў, а не па адным, што выступае
    xs0, xs1 = sorted(ln.x0 for ln in full), sorted(ln.x1 for ln in full)
    left, right = xs0[int(len(xs0) * 0.3)], xs1[int(len(xs1) * 0.7)]
    gaps = [a.y - b.y for a, b in zip(main, main[1:]) if a.y > b.y]
    step = statistics.median(gaps) if gaps else body * 1.5

    # радкі тэксту на ўсю шырыню (і кеглем каля асноўнага) — мера мясцовага кегля
    wide = [i for i, ln in enumerate(main)
            if abs(ln.x1 - ln.x0) > (right - left) - body * 2 and abs(ln.size - body) < body * 0.3]
    wide_sizes = [main[i].size for i in wide]
    # кегль плыве (скан): радкі на ўсю шырыню розныя па кеглі
    drift = bool(wide_sizes) and max(wide_sizes) - min(wide_sizes) > body * 0.05

    paras: list[Para] = []
    prev, prev_short = None, True
    for i, ln in enumerate(main):
        if ln.rtl:
            indent, short = right - ln.x1, ln.x0 - left
        else:
            indent, short = ln.x0 - left, right - ln.x1
        # кегль параўноўваецца з суседнімі радкамі на ўсю шырыню (загалоўкі побач яго не
        # падымаюць): на скане ён плыве прыступкамі, і кароткі радок унізе можа выйсці
        # большым за кегль старонкі — бярэцца большы з кегляў вышэй і ніжэй
        k = bisect.bisect_left(wide, i)
        above = wide_sizes[max(0, k - 3):k]
        below = wide_sizes[k + (k < len(wide) and wide[k] == i):][:3]
        local = max([body] + [statistics.median(s) for s in (above, below) if s])
        # радок на ўсю шырыню — не загаловак, нават калі OCR даў яму большы кегль;
        # і перад загалоўкам ёсць прастора: радок верша ці канец абзаца стаяць шчыльна
        if prev is None or prev.y <= ln.y:
            # першы радок старонкі ці новай калонкі: на скане з дрэйфам — толькі выразна большы
            spaced = not drift or ln.size > local * 1.3
        elif paras[-1].kind == "heading" and abs(ln.size - prev.size) <= 1:
            spaced = True   # другі радок загалоўка ідзе шчыльна за першым (доўгі шэраг — гл. ніжэй)
        else:
            # чым выразней большы кегль, тым меншай прасторы перад ім досыць — але не на
            # скане з дрэйфам, дзе кегль OCR ненадзейны
            spaced = prev.y - ln.y > step * 1.45 - (0 if drift else ln.size - local)
        heading = ln.size > local * 1.15 and indent + short > body * 4 and spaced
        kind = "heading" if heading else "paragraph"
        centered = indent > body * 3 and abs((right - ln.x1) - (ln.x0 - left)) < body * 2
        new = (prev is None or kind != paras[-1].kind or kind == "heading" and abs(ln.size - prev.size) > 1
               or prev.y - ln.y > step * 1.6 or centered or paras[-1].centered
               or indent > body * 0.9 or prev_short)
        if new:
            paras.append(Para([ln], n, n, kind, first_indent=indent))
        else:
            paras[-1].lines.append(ln)
        paras[-1].centered = centered and kind == "paragraph"
        prev_short = short > body * 2
        prev = ln
    if paras:
        paras[-1].ends_short = prev_short
    demote_runs(paras, step)
    for i, ln in enumerate(foot):
        starts = NOTE_MARK_RE.match(ln.text) or (i > 0 and foot[i - 1].y - ln.y > step * 1.4)
        if i == 0 or starts:
            paras.append(Para([ln], n, n, "note"))
        else:
            paras[-1].lines.append(ln)
    return paras



def demote_runs(paras: list[Para], step: float):
    """Шэраг «загалоўкаў» аднаго кегля — верш ці тэкст з дрэйфам кегля, а не загаловак.

    Шэраг — загалоўкі запар, шчыльна адзін за адным і таго ж кегля. Ён застаецца
    загалоўкам, калі ў ім да 3 радкоў і за ім не ідзе шчыльна радок таго ж кегля.
    """
    def tight(a: Line, b: Line) -> bool:
        return abs(a.size - b.size) <= 0.5 and 0 < a.y - b.y <= step * 1.2

    i = 0
    while i < len(paras):
        if paras[i].kind != "heading":
            i += 1
            continue
        j = i + 1
        while j < len(paras) and paras[j].kind == "heading" and tight(paras[j - 1].lines[-1], paras[j].lines[0]):
            j += 1
        lines = sum(len(p.lines) for p in paras[i:j])
        follows = j < len(paras) and paras[j].kind == "paragraph" and tight(paras[j - 1].lines[-1], paras[j].lines[0])
        if lines > 3 or follows:
            for p in paras[i:j]:
                p.kind = "paragraph"
        i = j


def link_notes(n: int, touched: list[Block], notes: list[str], blocks: list[Block]):
    """Зноскі старонкі → у блокі, дзе стаіць іх знак; астатнія — асобнымі блокамі.

    Знак у тэксце (дробны падняты «1», «*») і зноска з тым жа знакам у
    пачатку — пара. Метка — n<старонка>-<нумар па парадку>.
    """
    for k, text in enumerate(notes, 1):
        label = f"n{n}-{k}"
        m = NOTE_MARK_RE.match(text)
        target = None
        if m:
            token = SUP + m.group(1) + SUP
            target = next((b for b in touched if token in b.body), None)
            if target is not None:
                target.body = target.body.replace(token, f"[^{label}]", 1)
            else:
                # знак, набраны не меншым кеглем, а верхнім індэксам шрыфту (Typst,
                # Word): той жа знак, прыляплены да слова ці знака прыпынку
                glued = re.compile(r"(?<=[^\W\d]|[.,;:!?»”\"')])" + re.escape(m.group(1)) + r"(?![\d*])")
                target = next((b for b in touched if glued.search(b.body)), None)
                if target is not None:
                    target.body = glued.sub(f"[^{label}]", target.body, count=1)
            if target is not None:
                text = text[m.end():]
        note = Note(label, clean(text.replace(SUP, "")))
        if target is not None:
            target.notes.append(note)
        else:
            blocks.append(Block("", "", str(n), [note]))


def _ocr_page(page, lang: str) -> str:
    """Распазнае найбольшую выяву старонкі праз tesseract."""
    if not re.fullmatch(r"[a-z_]{3,}(\+[a-z_]{3,})*", lang):
        raise ValueError(f"ocr — код мовы Tesseract («heb», «heb+eng»): {lang!r}")
    exe = shutil.which("tesseract")
    if not exe or not page.images:
        return ""
    img = max(page.images, key=lambda im: len(im.data))
    buf = io.BytesIO()
    img.image.save(buf, format="PNG")
    out = subprocess.run([exe, "stdin", "stdout", "-l", lang], input=buf.getvalue(),
                         capture_output=True, check=True)
    return out.stdout.decode("utf-8")


def read(path: str, first: int = 1, last: int | None = None, ocr: str | None = None, **_) -> Source:
    from pdfminer.high_level import extract_pages
    from pypdf import PdfReader

    reader = PdfReader(path)
    last = min(last or len(reader.pages), len(reader.pages))
    numbers = list(range(first, last + 1))
    pages: dict[int, list[Line]] = {}
    heights: dict[int, float] = {}
    how: dict[int, str] = {}
    ocr_text: dict[int, str] = {}
    for n, layout in zip(numbers, extract_pages(path, page_numbers=[n - 1 for n in numbers])):
        pages[n] = page_lines(layout)
        heights[n] = layout.height
        how[n] = "text"
        if not pages[n]:
            how[n] = "empty"
            if ocr:
                ocr_text[n] = _ocr_page(reader.pages[n - 1], ocr)
                how[n] = "ocr" if ocr_text[n].strip() else "empty"
    strip_running(pages, heights)
    sizes = [ln.size for ls in pages.values() for ln in ls for _ in ln.text]
    body = statistics.median(sizes) if sizes else 10.0

    blocks: list[Block] = []
    open_para: Block | None = None       # абзац, што можа працягнуцца на наступнай старонцы
    for n in numbers:
        if n in ocr_text:
            for chunk in re.split(r"\n\s*\n", ocr_text[n]):
                text = join_lines(clean(x) for x in chunk.splitlines())
                if text:
                    blocks.append(Block("", text, str(n)))
            open_para = None
            continue
        touched = [open_para] if open_para is not None else []   # блокі з тэкстам гэтай старонкі
        page_notes: list[str] = []
        # асноўны кегль — па старонцы, калі на ёй досыць тэксту: сканы бываюць у розным маштабе
        own = [ln.size for ln in pages[n] for _ in ln.text]
        page_body = statistics.median(own) if len(own) >= 300 else body
        for i, p in enumerate(page_paras(n, pages[n], page_body)):
            if p.kind == "note":
                page_notes.append(p.text)
                continue
            indented = p.first_indent > page_body * 0.9
            if i == 0 and open_para is not None and p.kind == "paragraph" and not indented:
                current = open_para
                current.body = join_lines([current.body, p.text])
                current.anchor = f"{current.anchor.split('-')[0]}-{n}"
            else:
                body_text = p.text
                if p.kind == "heading":
                    level = 1 if p.lines[0].size > page_body * 1.5 else 2
                    body_text = "#" * level + " " + body_text
                current = Block("", body_text, str(n))
                blocks.append(current)
                touched.append(current)
            # не blocks[-1]: пасля яго могла стаць незвязаная зноска
            open_para = current if p.kind == "paragraph" and not p.ends_short else None
        link_notes(n, touched, page_notes, blocks)
        if not pages[n]:
            open_para = None
    for b in blocks:
        b.body = SUP_RE.sub(r"\1", b.body)
        for note in b.notes:
            note.text = note.text.replace(SUP, "")
    meta = {}
    info = reader.metadata or {}
    if info.get("/Title"):
        meta["title"] = str(info["/Title"])
    if info.get("/Author"):
        meta["author"] = str(info["/Author"])
    return Source(blocks, {}, meta, how)
