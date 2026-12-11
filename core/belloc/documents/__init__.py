"""Дакументы: тэкст кнігі як паслядоўнасць блокаў.

Кнігі (і пазней дакументы) — не табліца радкоў, а плынь блокаў: загалоўкі,
абзацы, цытаты, выявы, табліцы, зноскі. Кожная частка кнігі (звычайна глава) —
адзін Markdown-файл, дзе кожны блок пачынаецца з пазнакі на асобным радку:

    арыгінал (local/books/<кніга>/source/ch01.md)  пераклад (books/<кніга>/translation/ch01.md)

    <!-- p01: 6 -->                                 <!-- p01 -->
    # Chapter one                                   # Глава першая

    <!-- p02: 6-7 -->                               <!-- p02 -->
    Night fell over the town.[^1]                   Над мястэчкам апусцілася ноч.[^1]

    [^1]: The old town.                             [^1]: Старое мястэчка.

Пасля двукроп’я ў арыгінале — якар у крыніцы: старонкі PDF («6», «6-7») або
шлях да элемента (EPUB, HTML, DOCX). Ідэнтыфікатар — «p» і нумар (p01, p12a
для ўстаўленага пазней), унікальны ў межах файла. Іншыя HTML-каментары і
пазнакі ўнутры блокаў кода (```) пазнакамі не лічацца.

У перакладзе пазнака можа несці хэш арыгінала, з якога блок перакладзены:
`<!-- p02 #3f2a9c1d -->` (першыя 8 знакаў Block.hash). Калі арыгінал потым
выправілі, хэш не супадзе — пераклад блока трэба пераглядзець.

Від блока вызначаецца па яго тэксце: `#` — загаловак, `>` — цытата, `|` —
табліца, `![alt](файл)` — выява, астатняе — абзац. Зноскі — Markdown-зноскі
ўнутры блока: спасылка `[^1]` у тэксце, азначэнне `[^1]: …` пасля яго
(працяг — з водступам у 4 прабелы). Метка зноскі ўнікальная ў межах файла;
нумары ў выніковых файлах ставяць пісьменнікі (EPUB — скразныя).

Від зноскі — па пачатку яе тэксту: «Зноска перакладчыка» — перакладчыка,
«Зноска рэдактара» — рэдактара, іначай — аўтарская (кніга можа задаць свае
меткі, напр. «Зноска Альтэра Друянава»: note_kind(text, marks)). Зноска, якой
няма ў арыгінале, мусіць быць перакладчыка.

Выява ў перакладзе мусіць мець сапраўдны апісальны тэкст (alt): што паказана,
хто ці што гэта, бачны надпіс. Пусты, агульны («выява», «фота») ці імя файла
не падыходзяць: Markdown часта чытаюць без выяў.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from belloc.tables import src_hash

NOTE_KINDS = ("author", "editor", "translator")
NOTE_MARKS = {"author": "Зноска аўтара", "editor": "Зноска рэдактара",
              "translator": "Зноска перакладчыка"}

ID = r"p\d+[a-z]?"
MARK_RE = re.compile(r"^<!--\s*(" + ID + r")(?:\s+#([^\s:>]*))?(?:\s*:\s*(.*?))?\s*-->[ \t]*$", re.M)
NOTE_DEF_RE = re.compile(r"^\[\^([^\]\s]+)\]:[ \t]?(.*)$")
# спасылка: [^метка] у тэксце; азначэнне «[^метка]:» стаіць толькі ў пачатку радка, таму
# двукроп’е пасля спасылкі ўнутры радка («поле»[^1]: …) — гэта спасылка
NOTE_REF_RE = re.compile(r"(?:(?<=[^\n])|(?=\[\^[^\]\s]+\](?!:)))\[\^([^\]\s]+)\]")
IMAGE_RE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?:<(?P<src2>[^>\n]+)>|(?P<src>(?:[^()\s]|\([^()\s]*\))+))"
                      r"(?:\s+\"[^\"]*\")?\)(?P<rest>.*)$", re.S)
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+\S")
FENCE_RE = re.compile(r"^(```|~~~)", re.M)
PAGES_RE = re.compile(r"^(\d+)(?:\s*[-–]\s*(\d+))?$")

# alt, які нічога не кажа пра выяву (параўноўваецца без рэгістру і канцавой кропкі)
GENERIC_ALT = {
    "выява", "малюнак", "фота", "фатаграфія", "фотаздымак", "здымак", "ілюстрацыя",
    "карцінка", "партрэт", "вокладка", "схема", "image", "img", "picture", "photo",
    "illustration", "figure", "cover",
}
IMAGE_EXT_RE = re.compile(r"\.(?:png|jpe?g|gif|webp|svg|tiff?|bmp|avif)$", re.I)


class DocumentError(ValueError):
    """Файл не разбіраецца на блокі."""


@dataclass
class Note:
    label: str
    text: str
    kind: str = "author"


@dataclass
class Block:
    id: str
    body: str                              # тэкст без азначэнняў зносак
    anchor: str = ""                       # месца ў крыніцы (толькі ў арыгінале)
    notes: list[Note] = field(default_factory=list)
    line: int = 0                          # радок пазнакі ў файле
    orig_hash: str = ""                    # у перакладзе: хэш арыгінала, з якога перакладзена

    @property
    def kind(self) -> str:
        if HEADING_RE.match(self.body):
            return "heading"
        if IMAGE_RE.match(self.body):
            return "image"
        if self.body.startswith(">"):
            return "quote"
        if self.body.startswith("|"):
            return "table"
        return "paragraph"

    @property
    def level(self) -> int:
        """Узровень загалоўка (1–6); 0 — не загаловак."""
        m = HEADING_RE.match(self.body)
        return len(m.group(1)) if m else 0

    @property
    def image(self) -> tuple[str, str, str] | None:
        """(alt, файл, подпіс) для выявы."""
        m = IMAGE_RE.match(self.body)
        return (m["alt"].strip(), m["src"] or m["src2"], m["rest"].strip()) if m else None

    @property
    def refs(self) -> list[str]:
        """Меткі зносак у тэксце блока, па парадку."""
        return NOTE_REF_RE.findall(self.body)

    @property
    def text(self) -> str:
        """Тэкст для моўных праверак: без разметкі Markdown і спасылак на зноскі."""
        return plain(self.body)

    @property
    def hash(self) -> str:
        """Хэш блока разам са зноскамі: змена арыгінала → пераклад састарэў."""
        notes = "\n".join(f"[^{n.label}]: {n.text}" for n in self.notes)
        return src_hash(self.body + ("\n\n" + notes if notes else ""))


def note_kind(text: str, marks: dict[str, str] = NOTE_MARKS) -> str:
    """Від зноскі па пачатку тэксту; без меткі — аўтарская."""
    for kind in ("translator", "editor", "author"):
        mark = marks.get(kind)
        if mark and text.startswith(mark):
            return kind
    return "author"


def plain(md: str) -> str:
    """Markdown → звычайны тэкст (для лінтэра)."""
    s = NOTE_REF_RE.sub("", md)
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"^#{1,6}\s+", "", s, flags=re.M)
    s = re.sub(r"^>\s?", "", s, flags=re.M)
    s = re.sub(r"(\*\*|\*)(\S(?:.*?\S)?)\1", r"\2", s)
    s = re.sub(r"(?<!\w)(__|_)(\S(?:.*?\S)?)\1(?!\w)", r"\2", s)
    s = re.sub(r"</?[A-Za-z][^<>\n]*>", "", s)
    return s.strip()


def _split_notes(chunk: str, first_line: int, errors: list[str]) -> tuple[str, list[Note]]:
    body, notes = [], []
    for i, line in enumerate(chunk.split("\n")):
        m = NOTE_DEF_RE.match(line)
        if m:
            notes.append(Note(m.group(1), m.group(2).strip()))
        elif notes and (line.startswith("    ") or line.startswith("\t")):
            line = line[4:] if line.startswith("    ") else line[1:]
            notes[-1].text = (notes[-1].text + "\n" + line.rstrip()).strip("\n")
        elif notes and not line.strip():
            notes[-1].text += "\n"
        elif notes:
            errors.append(f"радок {first_line + i}: тэкст пасля зносак — зноскі ідуць у канцы блока")
            body.append(line)
        else:
            body.append(line)
    for n in notes:
        n.text = re.sub(r"\n{3,}", "\n\n", n.text).strip()
        n.kind = note_kind(n.text)
    return "\n".join(body).strip(), notes


def _marks(text: str) -> list[re.Match]:
    """Пазнакі блокаў у тэксце (не ўнутры блокаў кода)."""
    fences = [m.start() for m in FENCE_RE.finditer(text)]
    if len(fences) % 2:
        fences.append(len(text))
    inside = list(zip(fences[::2], fences[1::2]))
    return [m for m in MARK_RE.finditer(text) if not any(a < m.start() < b for a, b in inside)]


def spans(text: str) -> tuple[str, list[tuple[str, int, int]]]:
    """(тэкст, [(id, пачатак, канец)]): кавалак блока — ад яго пазнакі да наступнай.

    Каб замяніць адзін блок у файле і не чапаць астатнія байт у байт (dump
    нармалізуе прабелы паміж зноскамі). Тэкст нармалізуецца, як у parse.
    """
    text = text.replace("\r\n", "\n").lstrip("﻿")
    marks = _marks(text)
    return text, [(m.group(1), m.start(), marks[i + 1].start() if i + 1 < len(marks) else len(text))
                  for i, m in enumerate(marks)]


def parse(text: str) -> list[Block]:
    """Разбірае файл на блокі; памылкі разметкі → DocumentError (усе разам)."""
    text = text.replace("\r\n", "\n").lstrip("﻿")
    marks = _marks(text)
    errors = []
    if not marks:
        if text.strip():
            raise DocumentError("няма ніводнай пазнакі блока (<!-- p01 -->)")
        return []
    if text[:marks[0].start()].strip():
        errors.append("тэкст перад першай пазнакай блока")
    blocks, seen = [], set()
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        line = text.count("\n", 0, m.start()) + 1
        raw = text[m.end():end]
        lead = raw[:len(raw) - len(raw.lstrip("\n"))].count("\n")
        body, notes = _split_notes(raw.strip("\n"), line + lead, errors)
        if m.group(1) in seen:
            errors.append(f"радок {line}: паўторны блок {m.group(1)}")
        seen.add(m.group(1))
        mark_hash = m.group(2) or ""
        if mark_hash and not re.fullmatch(r"[0-9a-f]{8}", mark_hash):
            errors.append(f"радок {line}: хэш у пазнацы {m.group(1)} — 8 знакаў 0-9a-f, а не «{mark_hash}»")
        blocks.append(Block(m.group(1), body, (m.group(3) or "").strip(), notes, line, mark_hash))
    labels = [n.label for b in blocks for n in b.notes]
    for label in sorted({x for x in labels if labels.count(x) > 1}):
        errors.append(f"зноска [^{label}] азначана некалькі разоў")
    if errors:
        raise DocumentError("; ".join(errors))
    return blocks


def load(path: str) -> list[Block]:
    with open(path, encoding="utf-8") as f:
        try:
            return parse(f.read())
        except DocumentError as e:
            raise DocumentError(f"{path}: {e}") from None


def dump(blocks: list[Block], anchors: bool = True) -> str:
    """Блокі → тэкст файла. anchors=False — для перакладу (пазнакі без якароў)."""
    parts = []
    for b in blocks:
        head = f"{b.id} #{b.orig_hash}" if b.orig_hash else b.id
        mark = f"<!-- {head}: {b.anchor} -->" if anchors and b.anchor else f"<!-- {head} -->"
        chunk = [mark, b.body] if b.body else [mark]
        if b.notes:
            chunk.append("\n".join(f"[^{n.label}]: {n.text}".replace("\n", "\n    ").replace("\n    \n", "\n\n")
                                   for n in b.notes))
        parts.append("\n\n".join(chunk))
    return "\n\n".join(parts) + "\n" if parts else ""


def save(path: str, blocks: list[Block], anchors: bool = True):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(dump(blocks, anchors))


def pages(anchor: str) -> tuple[int, int] | None:
    """Якар «6» / «6-7» → (6, 6) / (6, 7); іншы якар → None."""
    m = PAGES_RE.match(anchor.strip())
    if not m:
        return None
    first, last = int(m.group(1)), int(m.group(2) or m.group(1))
    return (first, last) if first <= last else None


def alt_problem(alt: str, src: str = "") -> str | None:
    """Чаму alt не апісвае выяву; None — у парадку."""
    a = alt.strip()
    if not a:
        return "няма апісання выявы (alt)"
    low = a.lower().rstrip(".…").strip()
    if low in GENERIC_ALT:
        return f"агульнае апісанне «{a}» — трэба сказаць, што на выяве"
    if IMAGE_EXT_RE.search(low) or (src and low == os.path.splitext(os.path.basename(src))[0].lower()):
        return f"імя файла замест апісання: «{a}»"
    if len(a) < 8 or len(a.split()) < 2:
        return f"занадта кароткае апісанне «{a}»"
    return None


def problems(blocks: list[Block]) -> list[str]:
    """Праверкі аднаго файла: зноскі на месцы, апісанні выяў.

    Параўнанне з арыгіналам (усе блокі, той жа парадак, зноскі) — у translation.
    """
    out = []
    for b in blocks:
        defined = [n.label for n in b.notes]
        refs = b.refs
        for label in dict.fromkeys(refs):
            if label not in defined:
                out.append(f"{b.id}: спасылка [^{label}] без азначэння ў гэтым блоку")
            if refs.count(label) > 1:
                out.append(f"{b.id}: спасылка [^{label}] некалькі разоў")
        for label in defined:
            if label not in refs:
                out.append(f"{b.id}: зноска [^{label}] без спасылкі ў тэксце блока")
        for n in b.notes:
            if not n.text:
                out.append(f"{b.id}: пустая зноска [^{n.label}]")
        img = b.image
        if img:
            why = alt_problem(img[0], img[1])
            if why:
                out.append(f"{b.id}: {why}")
        elif b.body.startswith("!["):
            out.append(f"{b.id}: выява не разабралася — шлях з прабеламі пішацца ў <…>")
        if not b.body and not b.notes:
            out.append(f"{b.id}: пусты блок")
    return out
