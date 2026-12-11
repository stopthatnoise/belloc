"""Шрыфты для іншых пісьменстваў у EPUB: толькі тыя, што ёсць у тэксце кнігі.

Чытанкі бяруць шрыфт з сістэмы; без шрыфту з іўрытам (тытул Моталі, імёны ў
зносках) чытач убачыць квадраты. Таму EPUB вязе з сабой шрыфт для кожнага
пісьменства з SCRIPTS, знакі якога ёсць у кнізе, — і толькі гэтыя знакі
(падмноства праз fontTools.subset: іўрыт Моталі — некалькі КБ замест сотні).

Сямейства для пісьменства — першае з book.json «fonts» («extra», потым «text»),
у якім ёсць усе патрэбныя знакі, інакш Noto з SCRIPTS (Google Fonts, google.fetch,
кэш у local/fonts/). Бярэцца звычайнае накрэсленне (400, без курсіву): тлусты і
курсіў чытанка домалюе сама.

Ліцэнзія: Noto і большасць Google Fonts — SIL OFL 1.1. OFL дазваляе ўбудоўваць
шрыфт, калі з ім ідуць аўтарскае права і ліцэнзія, у тым ліку ў метаданых самога
файла, — таму ў падмностве захоўваецца ўся табліца name (copyright, ліцэнзія,
спасылка на яе), а ў «Пра выданне» пішацца сямейства і ліцэнзія.
"""
from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass, field

from belloc.fonts import google

# пісьменства → (дыяпазоны кодаў, мовы для :lang(), сямейства па змаўчанні)
SCRIPTS: dict[str, tuple[tuple[tuple[int, int], ...], tuple[str, ...], str]] = {
    "hebrew": (((0x0590, 0x05FF), (0xFB1D, 0xFB4F)), ("he", "yi", "lad"), "Noto Serif Hebrew"),
    "arabic": (((0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)),
               ("ar", "fa", "ur"), "Noto Naskh Arabic"),
    "greek": (((0x0370, 0x03FF), (0x1F00, 0x1FFF)), ("el", "grc"), "Noto Serif"),
    "armenian": (((0x0530, 0x058F),), ("hy",), "Noto Serif Armenian"),
    "georgian": (((0x10A0, 0x10FF),), ("ka",), "Noto Serif Georgian"),
    "devanagari": (((0x0900, 0x097F),), ("hi", "sa", "mr"), "Noto Serif Devanagari"),
}


@dataclass
class Embedded:
    """Шрыфт для EPUB: падмноства звычайнага накрэслення."""
    script: str
    family: str
    langs: tuple[str, ...]
    data: bytes
    file: str                      # імя файла ў EPUB (fonts/<file>)
    license: str = ""
    chars: str = field(default="", repr=False)


def script_of(c: str) -> str:
    code = ord(c)
    for name, (ranges, _, _) in SCRIPTS.items():
        if any(lo <= code <= hi for lo, hi in ranges):
            return name
    return ""


def scripts_in(text: str) -> dict[str, str]:
    """{пісьменства → яго знакі ў тэксце па парадку кодаў}."""
    found: dict[str, set] = {}
    for c in set(text):
        s = script_of(c)
        if s:
            found.setdefault(s, set()).add(c)
    return {s: "".join(sorted(cs)) for s, cs in sorted(found.items())}


def regular(files: list[str]) -> str:
    """Звычайнае накрэсленне з файлаў google.fetch (<slug>-400.ttf); без яго — найбліжэйшае прамое."""
    def key(path):
        m = re.search(r"-(\d+)(i?)(?:-\d+)?\.[ot]tf$", os.path.basename(path))
        weight, italic = (int(m.group(1)), bool(m.group(2))) if m else (400, False)
        return (italic, abs(weight - 400), os.path.basename(path))
    return min(files, key=key) if files else ""


def license_of(path: str) -> str:
    from fontTools.ttLib import TTFont

    with TTFont(path, lazy=True) as font:
        name = font["name"] if "name" in font else None
        desc = (name.getDebugName(13) or "") if name else ""
        url = (name.getDebugName(14) or "") if name else ""
    if "Open Font License" in desc or "OFL" in url:
        return "SIL Open Font License 1.1"
    return url or desc.split("\n")[0][:120]


def subset(path: str, chars: str) -> bytes:
    """Толькі гэтыя знакі (з лігатурамі і знакамі націску праз GSUB/GPOS), name — цалкам."""
    from fontTools import subset as fts
    from fontTools.ttLib import TTFont

    opts = fts.Options()
    opts.name_IDs = ["*"]
    opts.name_languages = ["*"]
    opts.name_legacy = True
    opts.layout_features = ["*"]
    opts.notdef_outline = True
    opts.recalc_timestamp = False
    font = TTFont(path, recalcTimestamp=False)      # той жа ўваход — той жа файл (EPUB без даты ў шрыфце)
    try:
        sub = fts.Subsetter(opts)
        sub.populate(unicodes=[ord(c) for c in chars])
        sub.subset(font)
        out = io.BytesIO()
        font.save(out)
    finally:
        font.close()
    return out.getvalue()


def candidates(script: str, spec: dict | None) -> list[str]:
    own = google.families(spec, "extra") + google.families(spec, "text")
    out = [f for f in own if f not in google.BUILTIN]
    default = SCRIPTS[script][2]
    return out + ([default] if default not in out else [])


def for_text(text: str, spec: dict | None = None, root: str | None = None, get=None) -> list[Embedded]:
    """Шрыфты для ўсіх пісьменстваў SCRIPTS у тэксце. ValueError — калі шрыфт не знайшоўся."""
    from belloc.fonts.coverage import missing

    out = []
    for script, chars in scripts_in(text).items():
        tried = []
        for family in candidates(script, spec):
            files = google.fetch(family, root, get) if get else google.fetch(family, root)
            path = regular(files)
            if not path or missing(path, chars):
                tried.append(family)
                continue
            slug = os.path.basename(google.folder(family))
            out.append(Embedded(script, family, SCRIPTS[script][1], subset(path, chars), slug + ".ttf",
                                license_of(path), chars))
            break
        else:
            raise ValueError(f"няма шрыфту для пісьменства {script}: не хапае знакаў у {', '.join(tried)}")
    return out


def css(fonts: list[Embedded]) -> str:
    """@font-face, запасныя сямействы для body і :lang() для элементаў з мовай пісьменства."""
    if not fonts:
        return ""
    rules = [f'@font-face {{ font-family: "{f.family}"; font-style: normal; font-weight: normal; '
             f'src: url(fonts/{f.file}); }}' for f in fonts]
    stack = ", ".join(f'"{f.family}"' for f in fonts)
    rules.append(f"body {{ font-family: serif, {stack}; }}")
    for f in fonts:
        sel = ", ".join(f":lang({lang})" for lang in f.langs)
        rules.append(f'{sel} {{ font-family: "{f.family}", serif; }}')
    return "\n".join(rules) + "\n"
