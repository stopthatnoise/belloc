"""Пісьменнікі: перакладзеныя блокі кнігі → Markdown, EPUB 3, PDF (Typst).

Уваход — рукапіс (Manuscript): метаданыя з book.json і часткі кнігі па
парадку, кожная — блокі перакладу (documents). Агульнае для ўсіх фарматаў:

  - разметка ўнутры блока (inline): *курсіў*, **тлусты**, [спасылка](url),
    спасылка на зноску [^x], разрыў радка (два прабелы або «\\» у канцы радка,
    <br>); іншыя HTML-тэгі адкідаюцца;
  - структура блока (structure): загаловак, абзац, цытата, пункт спіса, выява,
    табліца, код;
  - зноскі нумаруюцца скразна праз усю кнігу ў парадку спасылак (1 … N), аднолькава
    ва ўсіх фарматах;
  - выходныя даныя (colophon): арыгінал, выданне, удзельнікі, пазнака
    «нейрапераклад».

    markdown — адзін файл; загалоўкі на ўзровень ніжэй за назву кнігі
    epub     — EPUB 3: зноскі ў канцы кнігі са спасылкамі туды і назад
    pdf      — Typst: зноскі ўнізе старонкі, вокладка — старонка 1, XMP
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from belloc.documents import NOTE_MARKS, NOTE_REF_RE, Block, problems

RTL_LANGS = {"he", "yi", "ar", "fa", "ur", "lad"}
COVER_NAMES = ("cover.png", "cover.jpg")
ROLE_LABELS = {"author": "Сааўтар", "editor": "Рэдактар", "illustrator": "Ілюстратар"}


class WriterError(ValueError):
    """Рукапіс нельга сабраць: памылкі разам."""


# ---------------------------------------------------------------- рукапіс

@dataclass
class Manuscript:
    meta: dict                                   # book.json (праверана book.validate)
    parts: list[tuple[str, list[Block]]]         # (id часткі, блокі перакладу) па парадку
    base: str = ""                               # адкуль адносныя шляхі выяў (images/…)
    marks: dict[str, str] = field(default_factory=lambda: dict(NOTE_MARKS))

    @property
    def title(self) -> str:
        return self.meta.get("title", "")

    @property
    def subtitle(self) -> str:
        return self.meta.get("subtitle", "")

    @property
    def author(self) -> dict:
        return self.meta.get("author", {})

    @property
    def original_language(self) -> str:
        return self.meta.get("original_language", "")

    def note_numbers(self) -> dict[tuple[str, str], int]:
        """(частка, метка) → скразны нумар зноскі, у парадку спасылак."""
        out: dict[tuple[str, str], int] = {}
        for part, blocks in self.parts:
            for b in blocks:
                for label in refs(b):
                    out.setdefault((part, label), len(out) + 1)
        return out

    def notes(self) -> list[tuple[int, str, str, list]]:
        """[(нумар, частка, id блока, абзацы зноскі як inline)] па нумарах."""
        numbers = self.note_numbers()
        out = []
        for part, blocks in self.parts:
            for b in blocks:
                for n in b.notes:
                    out.append((numbers[(part, n.label)], part, b.id, paragraphs(n.text)))
        return sorted(out, key=lambda x: x[0])

    def check(self):
        """Зноскі на месцы (без іх нумары не сыдуцца), выявы ў межах кнігі і ёсць."""
        errors = []
        for part, blocks in self.parts:
            for msg in problems(blocks):
                if "[^" in msg:
                    errors.append(f"{part}/{msg}")
            for b in blocks:
                if refs(b) != b.refs:
                    errors.append(f"{part}/{b.id}: спасылка на зноску ў кодзе або экранаваная (\\[^…]) — "
                                  f"зноска не будзе бачная")
                for n in b.notes:
                    if NOTE_REF_RE.search(n.text):
                        errors.append(f"{part}/{b.id}: спасылка на зноску ў тэксце зноскі [^{n.label}]")
                img = b.image
                if img:
                    try:
                        path = self.image_path(img[1])
                    except ValueError as e:
                        errors.append(f"{part}/{b.id}: {e}")
                        continue
                    if not os.path.isfile(path):
                        errors.append(f"{part}/{b.id}: няма файла выявы {img[1]}")
        if errors:
            raise WriterError("; ".join(errors))

    def image_path(self, src: str) -> str:
        """Шлях да файла выявы ў межах base; іначай ValueError."""
        if re.match(r"[a-z][a-z0-9+.-]*:", src, re.I) or os.path.isabs(src):
            raise ValueError(f"выява па-за кнігай: {src}")
        base = os.path.abspath(self.base or ".")
        full = os.path.abspath(os.path.join(base, src))
        if os.path.normcase(full) != os.path.normcase(base) and not os.path.normcase(full).startswith(
                os.path.normcase(base.rstrip(os.sep) + os.sep)):
            raise ValueError(f"выява па-за кнігай: {src}")
        return full

    def images(self) -> dict[str, str]:
        """src з тэксту → імя файла ў выніку (images/<імя>), без паўтораў імёнаў."""
        out: dict[str, str] = {}
        used = set(COVER_NAMES)                  # вокладка EPUB ляжыць у тым жа images/
        for _, blocks in self.parts:
            for b in blocks:
                img = b.image
                if not img or img[1] in out:
                    continue
                stem, ext = os.path.splitext(os.path.basename(img[1]))
                stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_") or "image"
                name, i = f"{stem}{ext.lower()}", 1
                while name.lower() in used:      # Windows: Map.png і map.png — адзін файл
                    i += 1
                    name = f"{stem}-{i}{ext.lower()}"
                used.add(name.lower())
                out[img[1]] = "images/" + name
        return out


# ---------------------------------------------------------------- разметка ўнутры блока

PUNCT = set("\\`*_{}[]()#+-.!|<>~\"'")
LINK_RE = re.compile(r"\[((?:[^\[\]\\]|\\.)*)\]\(<?([^()\s<>]+)>?(?:\s+\"[^\"]*\")?\)")
BR_RE = re.compile(r"<br\s*/?>", re.I)
AUTOLINK_RE = re.compile(r"<((?:https?://|mailto:)[^<>\s]+)>", re.I)
TAG_RE = re.compile(r"</?[A-Za-z][^<>\n]*>")


def _closer(s: str, start: int, run: str) -> int | None:
    """Пазіцыя закрывальнага run для emphasis, якое пачынаецца на start."""
    if start >= len(s) or s[start].isspace():
        return None
    j = start
    while j < len(s):
        if s[j] == "\\":
            j += 2
            continue
        if s.startswith(run, j) and not s[j - 1].isspace() and j > start:
            if len(run) == 1 and s.startswith(run * 2, j):
                j += 2
                continue
            if run[0] == "_" and j + len(run) < len(s) and (s[j + len(run)].isalnum()):
                j += 1
                continue
            return j
        j += 1
    return None


def inline(s: str) -> list[tuple]:
    """Markdown аднаго абзаца → вузлы: ("text", s) ("em", […]) ("strong", […])
    ("link", url, […]) ("note", метка) ("br",)."""
    out: list[tuple] = []
    buf: list[str] = []

    def flush():
        if buf:
            out.append(("text", "".join(buf)))
            buf.clear()

    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            if s[i + 1] == "\n":
                flush()
                out.append(("br",))
                i += 2
                continue
            if s[i + 1] in PUNCT:
                buf.append(s[i + 1])
                i += 2
                continue
        if c == "\n":
            text = "".join(buf)
            buf.clear()
            if text.endswith("  "):
                buf.append(text.rstrip(" "))
                flush()
                out.append(("br",))
            else:
                buf.append(text.rstrip(" ") + " ")
            i += 1
            while i < len(s) and s[i] in " \t":
                i += 1
            continue
        if c == "[":
            m = NOTE_REF_RE.match(s, i)
            if m:
                flush()
                out.append(("note", m.group(1)))
                i = m.end()
                continue
            m = LINK_RE.match(s, i)
            if m:
                flush()
                out.append(("link", m.group(2), inline(m.group(1))))
                i = m.end()
                continue
        if c == "<":
            m = AUTOLINK_RE.match(s, i)
            if m:
                flush()
                out.append(("link", m.group(1), [("text", m.group(1))]))
                i = m.end()
                continue
            m = BR_RE.match(s, i)
            if m:
                flush()
                out.append(("br",))
                i = m.end()
                continue
            m = TAG_RE.match(s, i)
            if m:
                i = m.end()
                continue
        if c in "*_":
            run = c * 2 if s.startswith(c * 2, i) else c
            word_ok = c == "*" or i == 0 or not s[i - 1].isalnum()
            end = _closer(s, i + len(run), run) if word_ok else None
            if end is not None:
                flush()
                out.append(("strong" if len(run) == 2 else "em", inline(s[i + len(run):end])))
                i = end + len(run)
                continue
        buf.append(c)
        i += 1
    flush()
    if out and out[-1][0] == "text":
        out[-1] = ("text", out[-1][1].rstrip())
        if not out[-1][1]:
            out.pop()
    return out


def paragraphs(text: str) -> list[list[tuple]]:
    """Тэкст з пустымі радкамі (зноска, цытата) → абзацы inline."""
    return [inline(p.strip()) for p in re.split(r"\n[ \t]*\n", text) if p.strip()]


def plain(nodes: list[tuple]) -> str:
    """Вузлы → тэкст без разметкі і зносак (для nav, метаданых)."""
    out = []
    for n in nodes:
        if n[0] == "text":
            out.append(n[1])
        elif n[0] in ("em", "strong"):
            out.append(plain(n[1]))
        elif n[0] == "link":
            out.append(plain(n[2]))
        elif n[0] == "br":
            out.append(" ")
    return re.sub(r"\s+", " ", "".join(out)).strip()


# ---------------------------------------------------------------- структура блока

LIST_RE = re.compile(r"^(?:([-*+])|(\d+)[.)])[ \t]+")
SEP_ROW_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _cells(row: str) -> list[str]:
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", row)]


def structure(b: Block) -> tuple:
    """Блок → ("heading", узровень, inline) | ("paragraph", inline) |
    ("quote", [абзацы]) | ("item", нумар|None, inline) | ("image", alt, src, inline подпісу) |
    ("table", [[inline]], ёсць_шапка) | ("code", тэкст)."""
    body = b.body
    if body.startswith("```") or body.startswith("~~~"):
        lines = body.split("\n")
        end = len(lines) - 1 if len(lines) > 1 and lines[-1].strip() in ("```", "~~~") else len(lines)
        return ("code", "\n".join(lines[1:end]))
    kind = b.kind
    if kind == "heading":
        text = re.sub(r"^#{1,6}[ \t]+", "", body)
        text = re.sub(r"[ \t]+#+[ \t]*$", "", text)
        return ("heading", b.level, inline(text))
    if kind == "image":
        alt, src, rest = b.image
        return ("image", alt, src, inline(rest))
    if kind == "quote":
        text = "\n".join(re.sub(r"^>[ \t]?", "", line) for line in body.split("\n"))
        return ("quote", paragraphs(text))
    if kind == "table":
        rows = body.split("\n")
        header = len(rows) > 1 and bool(SEP_ROW_RE.match(rows[1]))
        if header:
            rows = rows[:1] + rows[2:]
        return ("table", [[inline(c) for c in _cells(r)] for r in rows if r.strip()], header)
    m = LIST_RE.match(body)
    if m:
        return ("item", int(m.group(2)) if m.group(2) else None, inline(body[m.end():]))
    return ("paragraph", inline(body))


def _note_labels(nodes) -> list[str]:
    out = []
    for n in nodes:
        if n[0] == "note":
            out.append(n[1])
        elif n[0] in ("em", "strong"):
            out += _note_labels(n[1])
        elif n[0] == "link":
            out += _note_labels(n[2])
    return out


def refs(b: Block) -> list[str]:
    """Меткі зносак, якія сапраўды будуць у выніку (без кода і экранаваных), па парадку."""
    st = structure(b)
    kind = st[0]
    if kind in ("heading", "item"):
        return _note_labels(st[2])
    if kind == "paragraph":
        return _note_labels(st[1])
    if kind == "quote":
        return [x for p in st[1] for x in _note_labels(p)]
    if kind == "image":
        return _note_labels(st[3])
    if kind == "table":
        return [x for row in st[1] for cell in row for x in _note_labels(cell)]
    return []


def grouped(blocks: list[Block]) -> list[tuple[Block | list[Block], tuple]]:
    """Блокі са структурай; запар пункты спіса аднаго віду — адна група (спіс)."""
    out: list = []
    for b in blocks:
        st = structure(b)
        if st[0] == "item" and out and out[-1][1][0] == "list" and out[-1][1][1] == (st[1] is not None):
            out[-1][0].append(b)
            out[-1][1][2].append(st)
            continue
        if st[0] == "item":
            out.append(([b], ("list", st[1] is not None, [st])))
            continue
        out.append((b, st))
    return out


# ---------------------------------------------------------------- выходныя даныя

def colophon(ms: Manuscript) -> list[tuple[str, str]]:
    """[(подпіс, значэнне)] для старонкі «Пра выданне»."""
    meta, author = ms.meta, ms.author
    rows = [("Арыгінал", f"{meta.get('original_title', '')} — {author.get('name', '')}")]
    if meta.get("english_title"):
        rows.append(("Па-англійску", meta["english_title"]))
    source = meta.get("source", {})
    if source.get("edition"):
        rows.append(("Выданне", source["edition"]))
    if source.get("url"):
        rows.append(("Крыніца", source["url"]))
    translators = [c["name"] for c in meta.get("contributors", []) if c.get("role") == "translator"]
    for c in meta.get("contributors", []):
        if c.get("role") in ROLE_LABELS:
            rows.append((ROLE_LABELS[c["role"]], c["name"]))
    rows.append(("Пераклад", "нейрапераклад на беларускую мову"
                 + (f" ({', '.join(translators)})" if translators else "")))
    return rows


def is_rtl(lang: str) -> bool:
    return lang.split("-")[0].lower() in RTL_LANGS

