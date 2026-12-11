"""Кнігі: books/<id>/book.json, шляхі, часткі, назвы файлаў лацінкай.

Папка кнігі — `{прозвішча аўтара}-{кніга}` ASCII (books/tshemerinsky-motele/),
каб кнігі аднаго аўтара стаялі побач. У рэпазіторыі — толькі наш тэкст:

    books/<id>/book.json              метаданыя і часткі
    books/<id>/translation/<частка>.md пераклад з пазнакамі блокаў (documents)
    books/<id>/glossary.json, STYLE.md, lint_allow.txt
    local/books/<id>/original/        файл арыгінала (PDF, EPUB…)
    local/books/<id>/source/<частка>.md арыгінал па блоках з якарамі (extract)
    local/books/<id>/build/           MD, EPUB, PDF

book.json:

    {"title": "Маё мястэчка Моталь",           # па-беларуску, як мы пераклалі
     "subtitle": "…",                            # неабавязкова
     "original_title": "עיירתי מוטילי",           # мовай і пісьмом арыгінала
     "english_title": "My Town Motele",          # калі арыгінал не англійскі
     "original_language": "he",
     "author": {"name": "<імя пісьмом арыгінала>",  # так кнігі аднаго аўтара групуюцца
                "be": "Хаім Чамярынскі",
                "file_as": "Tshemerinsky, Hayim"},  # лацінкай для сартавання
     "contributors": [{"name": "Альтэр Друянаў", "role": "editor"},
                      {"name": "Claude Opus 5.5", "role": "translator"}],
     "source": {"edition": "Reshumot, т. 2, Тэль-Авіў, 1927, с. 3–124",
                "url": "https://…"},
     "original": "motele.pdf",                    # у local/books/<id>/original/ або https://… (старонка HTML)
     "original_url": "https://…/270",             # неабавязкова: адкуль extract спампуе original, калі яго няма
     "original_sha256": "ba09…",                  # неабавязкова: хэш файла, з якога рабіўся пераклад
     "ocr": "heb",                                # неабавязкова: Tesseract для старонак без тэксту
     "units": [{"id": "ch01", "title": "Прадмова", "pages": [4, 5]},   # PDF: старонкі
               {"id": "ch02", "start": "p57"}],   # іначай: першы блок у вынятым тэксце
     "notes": {"marks": {"editor": "Зноска Альтэра Друянава"},
               "kinds": {"ch01/n5-1": "editor"}},  # від зноскі арыгінала (па змаўчанні аўтарская)
     "cover": {"status": "final", "preset": "classic",   # вокладка (writers.cover); без status — чарнавік
               "image": "images/…", "credit": "…"},
     "fonts": {"title": "…", "text": "…", "extra": ["…"]},  # Google Fonts (fonts.google)
     "file_name": "…"}                            # неабавязкова: замест назвы лацінкай

Пераклад пазначаецца як нейрапераклад (contributors з role translator).
Назва файлаў — «{Назва} — {Аўтар}» беларускай лацінкай з дыякрытыкай:
«Majo miastečka Motal — Chajim Čamiarynski.epub».
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field, replace

from belloc import config
from belloc.documents import NOTE_MARKS, Block
from belloc.install.paths import inside

ROLES = ("author", "editor", "translator", "illustrator")
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)+$")
UNIT_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


# ---------------------------------------------------------------- лацінка

_BASE = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "ж": "ž", "з": "z",
    "і": "i", "й": "j", "к": "k", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ў": "ŭ", "ф": "f", "х": "ch", "ц": "c", "ч": "č",
    "ш": "š", "ы": "y", "э": "e",
}
_IOTATED = {"е": "e", "ё": "o", "ю": "u", "я": "a"}
_SOFTEN = {"n": "ń", "s": "ś", "z": "ź", "c": "ć"}
_VOWELS = set("аеёіоуыэюя")
_APOSTROPHES = set("’'ʼ")
_CYRILLIC = set(_BASE) | set(_IOTATED) | {"л", "ь"}


def lacinka(text: str) -> str:
    """Беларуская кірыліца → беларуская лацінка (класічная, з дыякрытыкай).

    «Маё мястэчка Моталь» → «Majo miastečka Motal». Л цвёрдае — ł, мяккае — l;
    ь мякчыць папярэднюю (ń ś ź ć); е ё ю я — je… у пачатку слова, пасля
    галоснай, ў і апострафа, ie… пасля зычнай, e… пасля л; і пасля галоснай
    і апострафа — ji (краіна → krajina). Апостраф паміж літарамі знікае,
    іншыя знакі — як ёсць.
    """
    out: list[str] = []
    prev = ""                      # папярэдняя літара кірыліцы (малая) або «»
    chars = list(text)
    for i, ch in enumerate(chars):
        low = ch.lower()
        nxt = chars[i + 1].lower() if i + 1 < len(chars) else ""
        if low in _APOSTROPHES and prev and nxt in _CYRILLIC:
            prev = "’"
            continue
        if low == "ь":
            last = out[-1][-1:] if out else ""
            if last.lower() in _SOFTEN:
                soft = _SOFTEN[last.lower()]
                out[-1] = out[-1][:-1] + (soft.upper() if last.isupper() else soft)
            prev = "ь"
            continue
        if low in _IOTATED:
            v = _IOTATED[low]
            if prev == "л":
                piece = v
            elif not prev or prev in _VOWELS or prev in ("ў", "’", "ь", "й"):
                piece = "j" + v
            else:
                piece = "i" + v
        elif low == "і" and (prev in _VOWELS or prev == "’"):
            piece = "ji"
        elif low == "л":
            piece = "l" if nxt in ("е", "ё", "ю", "я", "і", "ь") else "ł"
        elif low in _BASE:
            piece = _BASE[low]
        else:
            out.append(ch)
            prev = ""
            continue
        if ch != low:                  # вялікая літара; слова КАПСАМ — і ўвесь кавалак (Х → CH)
            raw_next = chars[i + 1] if i + 1 < len(chars) else ""
            caps = raw_next.isupper() or (i > 0 and chars[i - 1].isupper() and not raw_next.isalpha())
            piece = piece.upper() if caps else piece[:1].upper() + piece[1:]
        out.append(piece)
        prev = low
    return "".join(out)


def ascii_slug(text: str) -> str:
    """«Čamiarynski» → «camiarynski»: для папак і ідэнтыфікатараў."""
    s = unicodedata.normalize("NFKD", text.replace("ł", "l").replace("Ł", "L"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def safe_file_name(name: str) -> str:
    """Без знакаў, забароненых у імёнах файлаў Windows, і без кропак на канцы."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name)
    return re.sub(r"\s+", " ", name).strip(" .")


# ---------------------------------------------------------------- book.json

def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate(raw: dict) -> list[str]:
    """Памылкі book.json (пусты спіс — усё ў парадку)."""
    errors = []
    for key in ("title", "original_title", "original_language"):
        if not _text(raw.get(key)):
            errors.append(f"няма «{key}»")
    if raw.get("original_language") not in (None, "en") and not _text(raw.get("english_title")):
        errors.append("няма «english_title» (арыгінал не англійскі)")
    author = raw.get("author")
    if not isinstance(author, dict) or not _text(author.get("name")) or not _text(author.get("be")):
        errors.append("«author»: патрэбны name (пісьмом арыгінала) і be")
    contributors = raw.get("contributors", [])
    if not isinstance(contributors, list):
        errors.append("«contributors» — спіс")
        contributors = []
    for c in contributors:
        if not isinstance(c, dict) or not _text(c.get("name")) or c.get("role") not in ROLES:
            errors.append(f"«contributors»: патрэбны name і role з {', '.join(ROLES)}: {c}")
    if not any(isinstance(c, dict) and c.get("role") == "translator" for c in contributors):
        errors.append("«contributors»: няма перакладчыка (role translator) — пераклад пазначаецца як нейрапераклад")
    source = raw.get("source", {})
    if not isinstance(source, dict) or not _text(source.get("edition")):
        errors.append("«source»: патрэбна edition (выданне арыгінала)")
    elif source.get("url") and not str(source["url"]).startswith("https://"):
        errors.append("«source.url» — толькі https://")
    if not _text(raw.get("original")):
        errors.append("няма «original» (файл арыгінала ў local/books/<id>/original/ або https://…)")
    elif re.match(r"[a-z][a-z0-9+.-]*://", raw["original"], re.I) and not raw["original"].startswith("https://"):
        errors.append("«original»: адрас — толькі https://")
    ocr = raw.get("ocr")
    if ocr is not None and not (isinstance(ocr, str) and re.fullmatch(r"[a-z_]{3,}(\+[a-z_]{3,})*", ocr)):
        errors.append("«ocr» — код мовы Tesseract: «heb», «heb+eng»")
    url = raw.get("original_url")
    if url is not None and not (isinstance(url, str) and url.startswith("https://")):
        errors.append("«original_url» — толькі https://")
    elif url and str(raw.get("original", "")).startswith("https://"):
        errors.append("«original_url» — для файла арыгінала, а «original» тут ужо адрас")
    sha = raw.get("original_sha256")
    if sha is not None and not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)):
        errors.append("«original_sha256» — 64 шаснаццатковыя знакі (малымі)")
    units = raw.get("units", [])
    if not isinstance(units, list) or not units:
        errors.append("«units»: спіс частак, хоць адна")
        units = []
    seen = set()
    for u in units:
        uid = u.get("id") if isinstance(u, dict) else None
        if not isinstance(uid, str) or not UNIT_RE.match(uid):
            errors.append(f"«units»: id з малых лацінскіх літар, лічбаў і «-»: {u}")
            continue
        if uid in seen:
            errors.append(f"«units»: паўторны id {uid}")
        seen.add(uid)
        pages, start = u.get("pages"), u.get("start")
        if pages is not None and not (isinstance(pages, list) and len(pages) == 2
                                      and all(isinstance(p, int) for p in pages) and 0 < pages[0] <= pages[1]):
            errors.append(f"«units» {uid}: pages — [першая, апошняя]")
        if start is not None and not (isinstance(start, str) and re.fullmatch(r"p\d+", start)):
            errors.append(f"«units» {uid}: start — блок вынятага тэксту, напр. «p57»")
        if pages is not None and start is not None:
            errors.append(f"«units» {uid}: або pages, або start")
    dicts = [u for u in units if isinstance(u, dict)]
    if len(units) > 1 and any(u.get("pages") is None and u.get("start") is None for u in dicts):
        errors.append("«units»: калі частак некалькі, кожная мае pages або start")
    if any(u.get("pages") is not None for u in dicts) and any(u.get("start") is not None for u in dicts):
        errors.append("«units»: у адной кнізе часткі або ўсе па pages, або ўсе па start")
    starts = [int(u["start"][1:]) for u in dicts
              if isinstance(u.get("start"), str) and re.fullmatch(r"p\d+", u["start"])]
    if any(a >= b for a, b in zip(starts, starts[1:])):
        errors.append("«units»: start ідуць па парадку блокаў")
    from belloc.documents.writers.cover import problems as cover_problems
    errors += cover_problems(raw.get("cover"))
    from belloc.fonts.google import problems as font_problems
    errors += font_problems(raw.get("fonts"))
    notes = raw.get("notes", {})
    if not isinstance(notes, dict):
        errors.append("«notes» — аб'ект з marks і kinds")
    else:
        marks, kinds = notes.get("marks", {}), notes.get("kinds", {})
        if not isinstance(marks, dict):
            errors.append("«notes.marks» — аб'ект {від: подпіс}")
            marks = {}
        if not isinstance(kinds, dict):
            errors.append("«notes.kinds» — аб'ект {метка: від}")
            kinds = {}
        for kind in marks:
            if kind not in NOTE_MARKS:
                errors.append(f"«notes.marks»: невядомы від «{kind}»")
        for label, kind in kinds.items():
            if kind not in NOTE_MARKS:
                errors.append(f"«notes.kinds» {label}: невядомы від «{kind}»")
    return errors


@dataclass
class Book:
    id: str
    dir: str
    local: str
    raw: dict = field(default_factory=dict)

    def path(self, *parts: str) -> str:
        return inside(self.dir, *parts)

    def local_path(self, *parts: str) -> str:
        return inside(self.local, *parts) if parts else self.local

    @property
    def title(self) -> str:
        return self.raw.get("title", "")

    @property
    def author_be(self) -> str:
        return self.raw.get("author", {}).get("be", "")

    @property
    def units(self) -> list[dict]:
        return self.raw.get("units", []) or [{"id": "text"}]

    def translation(self, unit: str) -> str:
        return self.path("translation", f"{unit}.md")

    def source(self, unit: str) -> str:
        return self.local_path("source", f"{unit}.md")

    @property
    def original(self) -> str:
        """Файл арыгінала (у local/books/<id>/original/) або URL."""
        name = self.raw.get("original", "")
        if name.startswith("https://"):
            return name
        if re.match(r"[a-z][a-z0-9+.-]*://", name, re.I):
            raise ValueError(f"«original»: адрас — толькі https://: {name}")
        return inside(self.local_path("original"), name)

    @property
    def build(self) -> str:
        return self.local_path("build")

    @property
    def glossaries(self) -> list[str]:
        files = [self.path(self.raw.get("glossary", "glossary.json")), self.local_path("glossary.local.json")]
        return [f for f in files if os.path.exists(f)]

    @property
    def lint_allow(self) -> list[str]:
        files = [os.path.join(config.PKG, "lint", "allow_common.txt"), self.path("lint_allow.txt")]
        return [f for f in files if os.path.exists(f)]

    @property
    def note_marks(self) -> dict[str, str]:
        return {**NOTE_MARKS, **self.raw.get("notes", {}).get("marks", {})}

    def note_kinds(self, unit: str) -> dict[str, str]:
        """Від зноскі арыгінала па метцы для часткі: «ch01/n5-1» або проста «n5-1»."""
        out = {}
        for key, kind in self.raw.get("notes", {}).get("kinds", {}).items():
            u, _, label = key.rpartition("/")
            if not u or u == unit:
                out[label] = kind
        return out

    def manuscript(self):
        """Пераклад усіх частак па парадку → рукапіс для пісьменнікаў (documents.writers)."""
        from belloc import documents
        from belloc.documents.writers import Manuscript
        parts = [(u["id"], documents.load(self.translation(u["id"]))) for u in self.units]
        return Manuscript(self.raw, parts, self.dir, self.note_marks)

    @property
    def file_stem(self) -> str:
        """«Majo miastečka Motal — Chajim Čamiarynski»."""
        name = self.raw.get("file_name") or f"{lacinka(self.title)} — {lacinka(self.author_be)}"
        return safe_file_name(name)


def load(name_or_path: str) -> Book:
    d = config.BOOK.resolve(name_or_path)
    bid = os.path.basename(d)
    with open(os.path.join(d, config.BOOK.config), encoding="utf-8") as f:
        raw = json.load(f)
    return Book(bid, d, config.BOOK.local(bid), raw)


def check_id(bid: str) -> str | None:
    """Папка кнігі — «прозвішча-кніга» ASCII; None — у парадку."""
    if not ID_RE.match(bid):
        return f"папка кнігі «{bid}»: {{прозвішча}}-{{кніга}}, малыя лацінскія літары і лічбы праз «-»"
    return None


# ---------------------------------------------------------------- часткі

def split(blocks: list[Block], units: list[dict]) -> dict[str, list[Block]]:
    """Вынятая плынь блокаў (p1…pN) → часткі; у кожнай нумары нанова з p1.

    pages — блокі, чыя першая старонка ў межах; start — з гэтага блока да
    пачатку наступнай часткі (па парадку). Блокі вяртаюцца копіямі, зыходныя
    не мяняюцца. Блокі па-за ўсімі часткамі (тытул, выхадныя
    даныя) не трапляюць нікуды.
    """
    from belloc.documents import pages as page_range
    out: dict[str, list[Block]] = {u["id"]: [] for u in units}
    by_pages = [u.get("pages") is not None for u in units]
    by_start = [u.get("start") is not None for u in units]
    if any(by_pages) and any(by_start):
        raise ValueError("часткі або ўсе па pages, або ўсе па start")
    if len(units) == 1 and not by_pages[0] and not by_start[0]:
        out[units[0]["id"]] = list(blocks)
    elif any(by_pages):
        for b in blocks:
            p = page_range(b.anchor)
            for u in units:
                if p and u.get("pages") is not None and u["pages"][0] <= p[0] <= u["pages"][1]:
                    out[u["id"]].append(b)
                    break
    else:
        index = {b.id: i for i, b in enumerate(blocks)}
        starts = []
        for u in units:
            if u["start"] not in index:
                raise ValueError(f"частка {u['id']}: блока {u['start']} няма ў вынятым тэксце")
            if starts and index[u["start"]] <= starts[-1]:
                raise ValueError(f"частка {u['id']}: блок {u['start']} не пасля пачатку папярэдняй часткі")
            starts.append(index[u["start"]])
        bounds = starts + [len(blocks)]
        for u, a, b in zip(units, bounds, bounds[1:]):
            out[u["id"]] = blocks[a:b]
    return {uid: [replace(b, id=f"p{i}") for i, b in enumerate(unit_blocks, 1)]
            for uid, unit_blocks in out.items()}
