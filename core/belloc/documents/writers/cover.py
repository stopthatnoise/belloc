"""Вокладка кнігі: адна старонка Typst — старонка 1 PDF і PNG для EPUB.

Без выяў, згенераваных ШІ; кампазіцыя з выяў, шрыфтоў і вектарных формаў — можна.
Выява на вокладку — па чарзе: з самой кнігі (франтыспіс, тытул, ілюстрацыі,
экслібрысы, арнаменты) → партрэт аўтара (ліцэнзія праверана) → кампазіцыя з
графічных прымітываў (ornament.py). Толькі тыпаграфія — для чарнавіка.
Подпіс выявы — дробна ўздоўж краю (вертыкальна). Выява ніколі не абразаецца
(fit contain), каб не было «ампутацый».

book.json:

    "cover": {"status": "final",                   # draft | final; без яго — draft
              "preset": "classic",                 # classic | swiss | code
              "image": "images/portrait.jpg",       # галоўная выява ў цэнтры, у папцы кнігі
              "emblem": "images/crest.png",         # або эмблема: малая ўнізе (толькі classic)
              "ornament": {"seed": 3},              # або генератыўны ўзор з прымітываў (ornament.py)
              "credit": "Фота: …, CC BY-SA 4.0",    # подпіс выявы ці эмблемы (вертыкальна)
              "original": true,                     # назва арыгінала яго пісьмом пад нашай (classic)
              "accent": "#7a2e1f"}                  # неабавязкова: колер акцэнту

Вокладка — чарнавік, пакуль яе не выбралі з варыянтаў, калі кніга перакладзена:
тады "status": "final" (docs/new-book.md, «Вокладка і шрыфты»).
Эмблема (герб, экслібрыс, знак) — дадатковая графіка, а не карціна: аўтар і назва
ўверсе, эмблема малая ўнізе.

Прэсэты: classic — успаміны, гісторыя; swiss — нон-фікшн; code — тэхніка, будучыня.
Шрыфты прэсэта — пажаданыя; без шрыфтоў кнігі (title_fonts, text_fonts) бяруцца
толькі ўбудаваныя ў Typst. Вокладку ў PDF і EPUB ставіць зборка кнігі (CLI).
Тыпаграфія: палі большыя за прамежкі ўнутры; без капса; без «вісячых»
прыназоўнікаў і злучнікаў (неразрыўны прабел); подпіс без кропкі ў канцы.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from belloc.documents.writers import Manuscript, ornament
from belloc.documents.writers.pdf import PAGE, esc, string

NBSP = " "
# кароткія словы, якія не застаюцца ў канцы радка
SHORT_WORDS = {
    "а", "і", "й", "у", "ў", "з", "са", "ад", "да", "на", "па", "пра", "праз", "не", "ні", "ці", "за", "як",
    "бо", "аб", "без", "для", "пад", "над", "пры", "ля", "ж", "б", "што", "але", "ды", "ва", "ам", "к",
}
HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")
STATUSES = ("draft", "final")
ORIGINAL_SIZE = "15pt"   # назва арыгінала пад нашай (cover.original)
BUILTIN_FONTS = {"Libertinus Serif", "New Computer Modern", "DejaVu Sans Mono"}   # ёсць у Typst заўсёды

PRESETS = {
    "classic": {"paper": "#f3ede2", "ink": "#2b241d", "accent": "#7a2e1f",
                "title_fonts": ["Cormorant Garamond", "Libertinus Serif"],
                "text_fonts": ["Libertinus Serif"]},
    "swiss": {"paper": "#ffffff", "ink": "#111111", "accent": "#d62718",
              "title_fonts": ["Inter", "IBM Plex Sans", "Libertinus Serif"],
              "text_fonts": ["Inter", "IBM Plex Sans", "Libertinus Serif"]},
    "code": {"paper": "#0e1116", "ink": "#c9d1d9", "accent": "#3fb950",
             "title_fonts": ["JetBrains Mono", "IBM Plex Mono", "DejaVu Sans Mono"],
             "text_fonts": ["JetBrains Mono", "IBM Plex Mono", "DejaVu Sans Mono"]},
}


def nbsp(text: str) -> str:
    """Неразрыўны прабел пасля кароткіх прыназоўнікаў, злучнікаў і часціц."""
    return re.sub(r"(?<![\w’'])(\w{1,4})[ \t]+(?=\S)",
                  lambda m: m.group(1) + (NBSP if m.group(1).lower() in SHORT_WORDS else " "), text)


def caption(text: str) -> str:
    """Подпіс без кропкі ў канцы; шматкроп’е і скарачэнні («т.», «г.») застаюцца."""
    text = text.strip()
    if not text.endswith(".") or text.endswith(".."):
        return text
    last = re.search(r"(\w+)\.$", text)
    if last and len(last.group(1)) <= 2 and last.group(1).islower():
        return text
    return text[:-1].rstrip()


SWISS_CREDIT_MAX = 90     # знакаў: даўжэйшы подпіс не змесціцца ўздоўж колеравага блока — ён унізе старонкі


def _light(color: str) -> float:
    """Адносная яркасць колеру #rrggbb (0 — чорны, 1 — белы)."""
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        r, g, b = (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return 0.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def title_size(title: str, base: float) -> str:
    """Кегль назвы: доўгая назва драбнее, каб вокладка заставалася адной старонкай."""
    n = len(title)
    size = base if n <= 28 else max(base * 0.45, base * (28 / n) ** 0.5)
    return f"{size:.1f}pt"


def _bad_path(path) -> bool:
    return (not isinstance(path, str) or not path.strip() or re.match(r"[a-z][a-z0-9+.-]*:", path, re.I)
            or os.path.isabs(path) or ".." in re.split(r"[\\/]", path))


def problems(spec) -> list[str]:
    """Памылкі «cover» у book.json."""
    if spec is None:
        return []
    if not isinstance(spec, dict):
        return ["«cover» — аб'ект з status, preset, image, emblem або ornament, credit, accent"]
    out = []
    status = spec.get("status", "draft")
    if status not in STATUSES:
        out.append(f"«cover.status»: {' або '.join(STATUSES)}")
    preset = spec.get("preset", "classic")
    if not isinstance(preset, str) or preset not in PRESETS:
        out.append(f"«cover.preset»: адзін з {', '.join(PRESETS)}")
    for key in ("image", "emblem"):
        if spec.get(key) is not None and _bad_path(spec[key]):
            out.append(f"«cover.{key}» — шлях да файла ў папцы кнігі")
    image, emblem, orn = spec.get("image"), spec.get("emblem"), spec.get("ornament")
    if orn is not None:
        out += ornament.problems(orn)
    if sum(1 for x in (image, emblem, orn is not None) if x) > 1:
        out.append("«cover»: адно з «image» (галоўная выява), «emblem» (малая ўнізе), «ornament» (кампазіцыя)")
    if emblem and preset != "classic":
        out.append("«cover.emblem» — толькі з прэсэтам classic")
    if spec.get("original") is not None and not isinstance(spec["original"], bool):
        out.append("«cover.original» — true або false")
    elif spec.get("original") and preset != "classic":
        out.append("«cover.original» — толькі з прэсэтам classic")
    if spec.get("credit") is not None and not isinstance(spec.get("credit"), str):
        out.append("«cover.credit» — радок")
    if (image or emblem) and not (isinstance(spec.get("credit"), str) and caption(spec["credit"])):
        out.append("«cover.credit»: у выявы на вокладцы патрэбны подпіс (аўтар, крыніца, ліцэнзія)")
    if spec.get("accent") is not None and not (isinstance(spec["accent"], str)
                                               and HEX_RE.fullmatch(spec["accent"])):
        out.append("«cover.accent» — колер #rrggbb")
    return out


def is_draft(spec) -> bool:
    """Вокладка яшчэ не выбраная: няма «cover» або «status» не final."""
    return not isinstance(spec, dict) or spec.get("status", "draft") != "final"


@dataclass
class Cover:
    markup: str                                             # #page(...)[...] з памерам кнігі
    files: dict[str, str] = field(default_factory=dict)     # імя ў каранёвай папцы Typst → шлях


def _fonts(names: list[str]) -> str:
    return "(" + ", ".join(string(n) for n in names) + ",)"


def _t(text: str) -> str:
    return esc(nbsp(text))


def build(ms: Manuscript, spec: dict | None = None, title_fonts: list[str] | None = None,
          text_fonts: list[str] | None = None) -> Cover:
    """Старонка вокладкі. title_fonts / text_fonts — замест шрыфтоў прэсэта (fonts)."""
    spec = spec or {}
    errors = problems(spec)
    if errors:
        raise ValueError("; ".join(errors))
    preset = spec.get("preset", "classic")
    p = PRESETS[preset]
    paper, ink, accent = p["paper"], p["ink"], spec.get("accent") or p["accent"]
    # без шрыфтоў кнігі — толькі ўбудаваныя ў Typst з пажаданых прэсэтам (без «unknown font family»)
    tf = _fonts(title_fonts or [f for f in p["title_fonts"] if f in BUILTIN_FONTS])
    xf = _fonts(text_fonts or [f for f in p["text_fonts"] if f in BUILTIN_FONTS])
    files = {}
    art = emblem = ""
    for key in ("image", "emblem"):
        if not spec.get(key):
            continue
        path = ms.image_path(spec[key])
        if not os.path.isfile(path):
            raise ValueError(f"няма файла выявы вокладкі {spec[key]}")
        name = ("cover-art" if key == "image" else "cover-emblem") + os.path.splitext(path)[1].lower()
        files[name] = path
        picture = f"image({string(name)}, width: 100%, height: 100%, fit: \"contain\", alt: {string(ms.title)})"
        if key == "image":
            art = picture
        else:
            emblem = picture
    if spec.get("ornament") is not None:
        # на колеравым блоку swiss акцэнт не відаць: кампазіцыя колерам паперы
        key = f"{ms.title}\n{ms.author.get('be', '')}"          # узор свой у кожнай кнігі
        art = ornament.markup(key, spec["ornament"], paper if preset == "swiss" else accent, ink)
    title, author = _t(ms.title), _t(ms.author.get("be", ""))
    subtitle = _t(ms.subtitle) if ms.subtitle else ""
    credit = esc(caption(spec.get("credit", ""))) if (spec.get("image") or emblem) and spec.get("credit") else ""
    size = title_size(ms.title, {"classic": 30, "swiss": 40, "code": 26}[preset])
    orig = ""
    if spec.get("original") and ms.meta.get("original_title"):
        # назва арыгінала яго пісьмом пад нашай: драбней, тым жа колерам; кірунак (RTL) — з мовы
        lang = ms.original_language or "en"
        orig = (f"\n#v(4mm)\n#text(font: {tf}, size: {ORIGINAL_SIZE}, lang: {string(lang)}, "
                f"fill: rgb({string(accent)}).transparentize(15%))[{_t(ms.meta['original_title'])}]")
    if emblem:
        body = _classic_emblem(title, subtitle, author, emblem, ink, accent, tf, xf, size, orig)
    elif preset == "classic":
        body = _classic(title, subtitle, author, art, ink, accent, tf, xf, size, orig)
    else:
        body = {"swiss": _swiss, "code": _code}[preset](
            title, subtitle, author, art, ink, accent, tf, xf, size)
    if credit and preset == "swiss" and len(spec.get("credit", "")) <= SWISS_CREDIT_MAX:
        # подпіс — у колеравым блоку побач з выявай: светлы на цёмным акцэнце, цёмны на светлым
        on = paper if _light(accent) < 0.6 else ink
        body += (f"\n#place(top + left, block(width: 100%, height: 52%)[#place(right + bottom, dx: -3.2mm, dy: -4mm, "
                 f"rotate(-90deg, reflow: true, text(font: {xf}, size: 5.5pt, "
                 f"fill: rgb({string(on)}).transparentize(25%))[{credit}]))])")
    elif credit:
        body += (f"\n#place(right + bottom, dx: -3.2mm, dy: -14mm, rotate(-90deg, reflow: true, "
                 f"text(font: {xf}, size: 5.5pt, fill: rgb({string(ink)}).transparentize(35%))[{credit}]))")
    markup = (f"#page(width: {PAGE['width']}, height: {PAGE['height']}, margin: 0pt, numbering: none, "
              f"header: none, footer: none, fill: rgb({string(paper)}))[\n"
              f"#set text(fill: rgb({string(ink)}), lang: \"be\", hyphenate: false)\n"
              f"#set par(justify: false, first-line-indent: 0pt, leading: 0.45em)\n"
              f"#block(width: 100%, height: 100%, clip: true)[\n{body}\n]\n]")
    return Cover(markup, files)


def _classic(title, subtitle, author, art, ink, accent, tf, xf, size, orig="") -> str:
    # палі 16 мм; аўтар уверсе, назва ўнізе, выява ў цэнтры
    sub = f"\n#v(3mm)\n#text(font: {tf}, size: 12pt, style: \"italic\")[{subtitle}]" if subtitle else ""
    sub += orig
    picture = f"#block(width: 100%, height: 1fr)[#{art}]" if art else "#v(1fr)"
    return (f"#pad(x: 16mm, top: 18mm, bottom: 20mm)[#block(width: 100%, height: 100%)[\n"
            f"#set align(center)\n"
            f"#text(font: {xf}, size: 12pt, tracking: 0.04em)[{author}]\n"
            f"#v(5mm)\n#line(length: 18mm, stroke: 0.6pt + rgb({string(accent)}))\n#v(7mm)\n"
            f"{picture}\n#v(9mm)\n"
            f"#text(font: {tf}, size: {size}, fill: rgb({string(accent)}))[{title}]{sub}\n"
            f"#v(7mm)\n#line(length: 18mm, stroke: 0.6pt + rgb({string(accent)}))\n]]")


EMBLEM_HEIGHT = "34mm"     # эмблема — малая: каля 1/6 вышыні старонкі


def _classic_emblem(title, subtitle, author, emblem, ink, accent, tf, xf, size, orig="") -> str:
    # аўтар і назва ўверсе адной групай, пустое поле, эмблема малая ўнізе па цэнтры
    sub = f"\n#v(3mm)\n#text(font: {tf}, size: 12pt, style: \"italic\")[{subtitle}]" if subtitle else ""
    sub += orig
    return (f"#pad(x: 16mm, top: 22mm, bottom: 22mm)[#block(width: 100%, height: 100%)[\n"
            f"#set align(center)\n"
            f"#text(font: {xf}, size: 12pt, tracking: 0.04em)[{author}]\n"
            f"#v(5mm)\n#line(length: 18mm, stroke: 0.6pt + rgb({string(accent)}))\n#v(9mm)\n"
            f"#text(font: {tf}, size: {size}, fill: rgb({string(accent)}))[{title}]{sub}\n"
            f"#v(1fr)\n"
            f"#block(width: 100%, height: {EMBLEM_HEIGHT})[#{emblem}]\n]]")


def _swiss(title, subtitle, author, art, ink, accent, tf, xf, size) -> str:
    # вялікі колеравы блок зверху, выява — у блоку; аўтар і назва буйна ўнізе белага поля
    # (ураўнаважваюць цяжкі верх), па левым краі адной групай
    # кеглі ад кегля назвы: доўгая назва драбнее — аўтар і падзагаловак таксама, падзагаловак найменшы
    pt = float(size.removesuffix("pt"))
    author_pt, sub_pt = max(9.0, pt * 0.375), max(8.0, pt * 0.3)
    sub = f"\n#v(4mm, weak: true)\n#text(font: {xf}, size: {sub_pt:.1f}pt)[{subtitle}]" if subtitle else ""
    inside = (f"#pad(x: 14mm, top: 14mm, bottom: 10mm)[#{art}]" if art else "")
    return (f"#block(width: 100%, height: 52%, fill: rgb({string(accent)}), inset: 0pt)[{inside}]\n"
            f"#pad(x: 14mm, bottom: 16mm)[#block(height: 1fr)[\n#v(1fr)\n"
            f"#text(font: {xf}, size: {author_pt:.1f}pt, weight: \"bold\")[{author}]\n#v(4mm, weak: true)\n"
            f"#text(font: {tf}, size: {size}, weight: \"bold\")[{title}]{sub}\n]]")


def _code(title, subtitle, author, art, ink, accent, tf, xf, size) -> str:
    # рэдактар кода: нумары радкоў, аўтар як каментарый, назва акцэнтам з курсорам
    dim = f"rgb({string(ink)}).transparentize(55%)"
    lines = [f"#text(fill: {dim})[\\/\\/ {author}]", "",
             f"#text(font: {tf}, size: {size}, fill: rgb({string(accent)}), weight: \"bold\")[{title}]"
             f"#text(fill: rgb({string(accent)}), size: {size})[▍]"]
    if subtitle:
        lines += ["", f"#text(fill: {dim})[\\/\\* {subtitle} \\*\\/]"]
    rows = ", ".join(f"text(fill: {dim})[{i}], [{line}]" for i, line in enumerate(lines, 1))
    # выява — усё вольнае месца пад тэкстам на шырыню калонкі (раўнавага з тэкстам уверсе)
    picture = f"#v(12mm)\n#block(width: 100%, height: 1fr)[#{art}]" if art else "#v(1fr)"
    return (f"#pad(x: 14mm, top: 22mm, bottom: 18mm)[#block(width: 100%, height: 100%)[\n"
            f"#set text(font: {xf}, size: 10pt)\n"
            f"#grid(columns: (6mm, 1fr), column-gutter: 5mm, row-gutter: 3.5mm, align: (right + top, left + top), {rows})\n"
            f"{picture}\n]]")


def png(cover: Cover, font_paths: list[str] | None = None, ppi: float = 200) -> bytes:
    """Вокладка асобна як PNG (для EPUB)."""
    import shutil
    import tempfile

    import typst

    root = tempfile.mkdtemp(prefix="belloc-cover-")
    try:
        for name, path in cover.files.items():
            shutil.copyfile(path, os.path.join(root, name))
        main = os.path.join(root, "cover.typ")
        with open(main, "w", encoding="utf-8", newline="\n") as f:
            f.write(cover.markup + "\n")
        out = typst.compile(main, root=root, format="png", ppi=ppi, font_paths=font_paths or [],
                            ignore_system_fonts=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return out[0] if isinstance(out, list) else out
