"""Правілы правапісу па кавалку: пункт параграфа замест усяго дакумента, і шаблоны, што на яго вядуць.

docs/pravapis/ — увесь тэкст Правілаў (каля 3800 радкоў). Цалкам яго не чытае ні чалавек,
ні агент: трэба адзін пункт, і трэба ведаць, які. Таму:

  * `excerpt("12.7")` — толькі пункт 7 § 12 (5–20 радкоў), `excerpt("12")` — увесь § 12;
  * `TRIGGERS` — тыповыя месцы, дзе памыляюцца ў замежных імёнах і назвах (д/т і дз/ц,
    падвоеныя зычныя, -э на канцы, раздзяляльны ь, часціцы дэ/фон/аль-…), кожнае з
    пунктамі Правілаў; `check(слова)` — якія спрацавалі. Шаблоны глядзяць толькі на
    беларускую форму: яны не кажуць, што слова напісана няправільна, а толькі — які пункт
    прачытаць. Рашэнне — за тым, хто чытае; яго запісваюць у гласарый:
    "sources": ["pravapis:§12.7"]. Пасля гэтага `belloc glossary` назву больш не называе.

Парадак для новай назвы: гласарый → `belloc wiki` (беларускі артыкул) → `belloc pravapis`.
Пункты кшталту § 12 п. 7 і § 17 п. 2 самі кажуць «вызначаецца па слоўніку»: тут
спачатку Вікіпедыя, а калі нічога няма — аналогія з прыкладамі ў самім пункце.

    python -m belloc pravapis 12.7            # пункт 7 § 12
    python -m belloc pravapis §25             # увесь § 25
    python -m belloc pravapis Аль-Ды Майер    # якія пункты датычаць гэтых назваў, з тэкстам пунктаў
    python -m belloc pravapis Аль-Ды --short  # толькі спасылкі, без тэксту
    python -m belloc pravapis --list          # усе шаблоны
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

DOCS = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "pravapis")
FILES = ("arfahrafija.md", "punktuacyja.md")

REF = re.compile(r"^(?:pravapis:)?§?\s*([1-9]\d*)(?:\.([1-9]\d*))?$")
_ANCHOR = re.compile(r'<a id="p(\d+)"></a>')
_POINT = re.compile(r"(\d+)\. ")

V = "аеёіоуыэюя"

# (id, шаблон па беларускай форме, пункты, падказка). Ключ — найменшы пункт, які трэба прачытаць.
TRIGGERS: list[tuple[str, re.Pattern, tuple[str, ...], str]] = [
    # дэ/тэ, ды/ты ўнутры слова (не -дыя/-тыя на канцы: Індыя); на канцы слова — толькі
    # асобны склад (Аль-Ды) або пасля е, і, у, э, ю (Гаіды), бо -аты/-сты/-яты — прыметнікі
    ("д/т", re.compile(r"[дт]э|[дт]ы(?!я\b|\b)|(?:(?<![а-яёіў])|(?<=[еёіуыэю]))[дт]ы\b", re.I),
     ("12.7",),
     "д, т або дз, ц у імёнах і назвах — па літаратурным вымаўленні, правяраецца па слоўніку: "
     "спачатку belloc wiki (Дэфо, Тэкерэй, але Дзяніс, Гаіці)"),
    ("падвоеныя", re.compile(r"([бвгджзклмнпрстфхцчш])\1", re.I), ("17.2", "17.3"),
     "у запазычаных імёнах падвоеныя звычайна не пішуцца (Ала, Ніца; але Ганна, Жанна — па "
     "слоўніку); у беларускіх — падоўжаныя (Наталля, Залессе)"),
    ("-е на канцы", re.compile(r"[бвгджзмнпрстфхцчш]е\b", re.I), ("3.2",),
     "на канцы нязменных запазычаных імёнаў і назваў пасля зычных, акрамя л, к, — э "
     "(Мерымэ, Душанбэ; але філе, піке)"),
    ("іа/іо", re.compile(rf"(?<=[^\s\-{V}])[іы][аоу]", re.I), ("9.1", "9.5"),
     "спалучэнне іа ў запазычаных словах — ія (ыя), іо — іё/ія па націску (Іосіф, біёлаг)"),
    ("й", re.compile(rf"[{V}]й[{V}]", re.I), ("16.3",),
     "у сярэдзіне запазычаных слоў й — толькі перад зычнай; паміж галоснымі — ётаваная "
     "галосная (Маер, не Майер)"),
    # любы ь перад ётаванай: правільны (Тэнардзье) і з рускай пасля іншых зычных (Бьорн)
    ("ь раздзяляльны", re.compile(r"ь[еёіюяо]", re.I), ("19.1",),
     "раздзяляльны ь — толькі пасля л, с, ц, дз, н, з (Тэнардзье, Нью-Ёрк); пасля іншых — апостраф"),
    ("-дт", re.compile(r"дт\b", re.I), ("13.3",),
     "дт на канцы запазычаных слоў — т (Гумбальт, Шміт)"),
    ("Ў на пачатку", re.compile(r"(?:^|[\s\-])Ў"), ("15.4",),
     "на пачатку ўласнай назвы — У без значка"),
    # толькі перад назвай з вялікай літары: «да Вінчы», «Ла-Манш», але не «імунітэт да X»
    ("часціцы", re.compile(r"(?:^|[\s\-])(?i:ван|да|дзі|дзю|дон|дэ|дэр|ла|ле|ля|фон)[\s\-][А-ЯЁІЎ]"),
     ("25.2", "35.5", "27.1"),
     "ван, да, дэ, ла, ле, фон… у імёнах — з малой літары і асобна (Леанарда да Вінчы); "
     "у геаграфічных назвах — праз злучок (Ла-Манш)"),
    ("аль-, эд-", re.compile(r"(?:^|[\s\-])(?:аль|эль|ад|ал|ас|ар|аш|эд|уль|зуль)-", re.I), ("25.2",),
     "аль-, эд-, уль-… у іншамоўных імёнах — з малой літары праз злучок (Амад эд-Дзін)"),
    ("Мак-, Ібн", re.compile(r"(?:^|\s)(?i:ібн|бен|шах|мак|сан|сант|сен|сент|тэр|нью|санкт)[\s\-]"
                             r"|(?<!\w)[ОД]['’ʼ](?=[А-ЯЁІЎ])"),
     ("25.1", "35.3"),
     "Ібн, Бен, Мак-, Сан-, Сен-, О’, Д’ — з вялікай літары, асобна, праз злучок або апостраф "
     "(Мак-Кінлі, Ібн Сіна, Д’Артаньян)"),
]


@lru_cache(maxsize=1)
def _paragraphs() -> dict[int, list[str]]:
    """{нумар §: радкі ад загалоўка да наступнага §}, без загалоўкаў глаў і зносак."""
    out: dict[int, list[str]] = {}
    for name in FILES:
        cur = None
        with open(os.path.join(DOCS, name), encoding="utf-8") as f:
            for line in f.read().split("\n"):
                m = _ANCHOR.match(line)
                if m:
                    cur = int(m.group(1))
                    out[cur] = []
                    continue
                if cur is None or line.startswith(("# ", "## ", "[^fn-")):
                    continue
                out[cur].append(line)
    for lines in out.values():
        while lines and not lines[-1].strip():
            lines.pop()
    return out


def _points(lines: list[str]) -> dict[int, tuple[int, int]]:
    """{нумар пункта: (першы радок, канец)}. Пункт — абзац «N. » з нумарам па парадку."""
    starts, want = [], 1
    for i, line in enumerate(lines):
        m = _POINT.match(line)
        if m and int(m.group(1)) == want:
            starts.append((want, i))
            want += 1
    return {n: (i, starts[k + 1][1] if k + 1 < len(starts) else len(lines))
            for k, (n, i) in enumerate(starts)}


def parse(ref: str) -> tuple[int, int | None]:
    m = REF.match(ref.strip())
    if not m:
        raise ValueError(f"не спасылка на правілы: {ref!r} (трэба 12, 12.7, §12.7 або pravapis:§12.7)")
    return int(m.group(1)), int(m.group(2)) if m.group(2) else None


def available() -> bool:
    """Ці ёсць тэкст Правілаў (у ўсталёўцы без рэпазіторыя docs/ можа не быць)."""
    return all(os.path.exists(os.path.join(DOCS, name)) for name in FILES)


def exists(ref: str) -> bool:
    try:
        par, point = parse(ref)
    except ValueError:
        return False
    paras = _paragraphs()
    return par in paras and (point is None or point in _points(paras[par]))


def excerpt(ref: str) -> str:
    """Тэкст § (з загалоўкам) або аднаго пункта (загаловак § + пункт)."""
    par, point = parse(ref)
    paras = _paragraphs()
    if par not in paras:
        raise ValueError(f"§ {par} няма: у Правілах § 1–{max(paras)}")
    lines = paras[par]
    if point is None:
        return "\n".join(lines)
    pts = _points(lines)
    if point not in pts:
        have = f"пункты 1–{max(pts)}" if pts else "пунктаў няма — глядзіце ўвесь §"
        raise ValueError(f"§ {par} п. {point} няма: {have}")
    head = next((x for x in lines if x.startswith("### ")), f"### § {par}")
    a, b = pts[point]
    body = lines[a:b]
    while body and not body[-1].strip():
        body.pop()
    return "\n".join([head, ""] + body)


def label(ref: str) -> str:
    par, point = parse(ref)
    return f"§ {par}" + (f" п. {point}" if point is not None else "")


def link(ref: str) -> str:
    par, _ = parse(ref)
    name = FILES[0] if par <= 41 else FILES[1]
    return f"docs/pravapis/{name}#p{par}"


PHRASE = {"Ў на пачатку", "часціцы", "аль-, эд-", "Мак-, Ібн"}   # глядзяць на ўсю назву
_PART = re.compile(r"[^\W\d_]+(?:['’ʼ\-][^\W\d_]+)*")      # Аль-Ды — адно слова


def parts(text: str) -> list[str]:
    """Часткі назвы з вялікай літары: Грандыс-баец → [Грандыс]."""
    return [p for p in _PART.findall(text) if p[:1].isupper()]


def check(text: str, common: set[str] = frozenset()) -> list[tuple[str, tuple[str, ...], str]]:
    """Шаблоны, што спрацавалі на назве: [(id, пункты, падказка)].

    Літарныя шаблоны (д/т, падвоеныя, ь…) глядзяць толькі на часткі з вялікай літары
    (Грандыс-баец → Грандыс; Здзіўлены грандыс → Здзіўлены) і без агульных слоў
    `common` (у ніжнім рэгістры, са слоўніка: Майстэрня, Тэатр) — іх правярае spell.
    Часціцы і пачатак назвы — па ўсёй назве (аль-Кіндзі, ван Бетховен).
    """
    caps = " ".join(p for p in parts(text) if p.lower() not in common)
    return [(tid, refs, hint) for tid, rx, refs, hint in TRIGGERS
            if rx.search(text if tid in PHRASE else caps)]


def run(args: list[str], short: bool = False, list_all: bool = False) -> int:
    if list_all:
        for tid, rx, refs, hint in TRIGGERS:
            print(f"{tid}: {', '.join(label(r) for r in refs)} — {hint}")
        return 0
    rc = 0
    for arg in args:
        if REF.match(arg.strip()):
            try:
                print(excerpt(arg))
                print(f"\n[{link(arg)}]\n")
            except ValueError as e:
                print(e)
                rc = 1
            continue
        hits = check(arg)
        if not hits:
            print(f"{arg}: шаблоны не спрацавалі (гэта не значыць, што слова правільнае)\n")
            continue
        for tid, refs, hint in hits:
            print(f"{arg}: {', '.join(label(r) for r in refs)} — {hint}")
        if not short:
            seen: set[str] = set()
            for _, refs, _ in hits:
                for r in refs:
                    if r not in seen:
                        seen.add(r)
                        print("\n" + excerpt(r) + f"\n\n[{link(r)}]")
        print()
    return rc
